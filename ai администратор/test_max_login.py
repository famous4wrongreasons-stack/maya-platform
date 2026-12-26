import asyncio
import hmac
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import max_login as ml

TESTING=("id1234_bot","t"*36,"s"*48)
DEVICE="c"*32
USER=501
CHAT=350
PHONE="79991112233"

def signed(phone=PHONE):
    vcf=f"BEGIN:VCARD\r\nVERSION:3.0\r\nTEL;TYPE=cell:{phone}\r\nFN:Test\r\nEND:VCARD\r\n"
    return {"type":"contact","payload":{"vcf_info":vcf,"max_info":{"user_id":USER},
        "hash":hmac.digest(TESTING[1].encode(),vcf.encode(),"sha256").hex()}}

def action(kind, uid=USER, chat=CHAT, payload=None, attachment=None):
    user={"user_id":uid}
    event={"update_type":kind, "timestamp":int(time.time()*1000)}
    if kind=="bot_started":
        return dict(event,chat_id=chat,user=user,payload=payload)
    event["message"]={"sender":user,"recipient":{"chat_id":chat,"chat_type":"dialog"},
                      "body":{"attachments":[attachment or signed()]}}
    if kind=="message_callback":
        event["callback"]={"user":user,"callback_id":"click", "payload":payload}
    return event

class MaxCases(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.send=AsyncMock()
        self.issue=Mock(return_value={"ok":True,"token":"session-test"})
        self.mx=ml.MaxLogin(TESTING,lambda obj,code=200:dict(obj,http=code),self.send,self.issue)

    def launch(self,device=DEVICE):
        return self.mx.start({"unlock_device":device})

    def start(self):
        self.r=self.launch()
        self.key=self.r["nonce"]
        self.link=self.r["deep_link"].split("?start=")[1]
        self.event=action("bot_started",payload=self.link)

    async def poll(self,device=DEVICE,**kw):
        return await self.mx.poll(self.key,dict(kw,unlock_device=device))

    async def contact(self):
        self.start()
        await self.mx.handle(self.event)
        await self.mx.handle(action("message_created"))
        self.buttons=self.send.await_args.args[3]["attachments"][0]["payload"]["buttons"]
        self.yes=self.buttons[0][0]["payload"]
        self.no=self.buttons[1][0]["payload"]

    async def test_disabled(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertIsNone(ml.settings())
            os.environ.update(MAYA_MAX_LOGIN_ENABLED="1",MAYA_MAX_BOT_NAME=TESTING[0],MAYA_MAX_BOT_TOKEN=TESTING[1])
            self.assertIsNone(ml.settings())
            os.environ["MAYA_MAX_HOOK_SECRET"]=TESTING[2]
            self.assertEqual(ml.settings(),TESTING)
        self.mx.config=None
        self.assertEqual(self.launch()["http"],503)
        self.assertEqual(len(self.mx.pending),0)

    async def test_no_session_from_link_alone(self):
        self.start()
        self.assertNotIn(self.key,self.r["deep_link"])
        self.assertNotIn(TESTING[1],str(self.r))
        self.assertNotIn(self.r["pair"],self.r["deep_link"].split("?")[0])
        await self.mx.handle(self.event)
        await self.mx.handle(self.event)
        self.assertEqual(self.send.await_count,1)
        self.assertEqual((await self.poll())["status"],"awaiting_phone")
        self.issue.assert_not_called()

    async def test_confirm_and_collect_once(self):
        await self.contact()
        self.assertIn(self.r["pair"],self.send.await_args.args[3]["text"])
        self.assertEqual((await self.poll())["status"],"confirm")
        await self.mx.handle(action("message_callback",payload=self.yes))
        self.issue.assert_not_called()
        self.assertEqual((await self.poll(device="b"*32))["status"],"expired")
        r=await asyncio.gather(self.poll(),self.poll())
        self.assertEqual(sorted(x["status"] for x in r),["expired","ready"])
        self.issue.assert_called_once_with(PHONE)
        self.assertFalse(self.mx.pending)

    async def test_expiry(self):
        await self.contact()
        a=self.mx.pending[self.key]
        a.expires=0
        await self.mx.handle(action("message_callback",payload=self.yes))
        self.assertEqual((await self.poll())["status"],"expired")
        self.issue.assert_not_called()
        self.mx.forget(a)
        self.assertFalse(a.phone)

    async def test_app_cancel(self):
        await self.contact()
        await self.poll(cancel=True)
        await self.mx.handle(action("message_callback",payload=self.yes))
        self.assertEqual((await self.poll())["status"],"expired")
        self.issue.assert_not_called()

    async def test_bot_cancel(self):
        await self.contact()
        await self.mx.handle(action("message_callback",payload=self.no))
        await self.mx.handle(action("message_callback",payload=self.yes))
        self.assertEqual((await self.poll())["status"],"expired")

    async def test_previous_callback_and_other_chats(self):
        await self.contact()
        previous=self.yes
        await self.contact()
        for event in (action("message_callback",uid=USER+1,payload=self.yes),
                      action("message_callback",chat=CHAT+1,payload=self.yes),
                      action("message_callback",payload=previous)):
            await self.mx.handle(event)
        self.assertEqual((await self.poll())["status"],"confirm")
        self.issue.assert_not_called()

    async def test_contact_ownership(self):
        self.start()
        await self.mx.handle(self.event)
        item=signed()
        del item["payload"]["hash"]
        bad=signed()
        bad["payload"]["vcf_info"]=bad["payload"]["vcf_info"].replace(PHONE,"79994445566")
        for attachment in [bad,item,signed("123"),signed("79999999999\r\nTEL:79999999999")]:
            await self.mx.handle(action("message_created",attachment=attachment))
        await self.mx.handle(action("message_created",uid=USER+1))
        event=action("message_created")
        event["message"]["link"]={"type":"forward"}
        await self.mx.handle(event)
        event=action("message_created")
        event["message"]["recipient"]["chat_type"]="chat"
        await self.mx.handle(event)
        self.assertEqual((await self.poll())["status"],"awaiting_phone")
        self.assertIsNone(ml.verified_phone(signed()["payload"], USER+1, TESTING[1]))
        self.assertIsNone(ml.verified_phone(signed()["payload"], USER, "wrong"))
        self.issue.assert_not_called()

    async def test_concurrent_devices(self):
        self.start()
        await self.mx.handle(self.event)
        other=self.launch("b"*32)
        await self.mx.handle(action("bot_started",payload=other["deep_link"].split("=")[1]))
        self.assertNotIn(other["nonce"],self.mx.pending)
        self.assertEqual((await self.poll())["status"],"awaiting_phone")

    async def test_hook(self):
        import sys,types
        web=SimpleNamespace(Response=lambda status:status)
        req=SimpleNamespace(headers={},content_length=340,content_type="application/json")
        self.start()
        req.json=AsyncMock(return_value=self.event)
        fake=types.ModuleType("aiohttp")
        fake.web=web
        with patch.dict(sys.modules,{"aiohttp":fake}):
            self.assertEqual(await self.mx.hook(req),404)
            req.json.assert_not_called()
            req.headers={"X-Max-Bot-Api-Secret":TESTING[2]}
            self.assertEqual(await self.mx.hook(req),200)
            req.content_length=100000
            self.assertEqual(await self.mx.hook(req),413)
        self.assertEqual((await self.poll())["status"],"awaiting_phone")

    async def test_delivery_retry_and_cancel(self):
        self.start()
        self.send.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            await self.mx.handle(self.event)
        self.assertEqual((await self.poll())["status"],"pending")
        self.send.side_effect=None
        await self.mx.handle(self.event)
        self.assertEqual((await self.poll())["status"],"awaiting_phone")
        await self.poll(cancel=True)
        await self.mx.handle(self.event)
        self.assertFalse(self.mx.pending)

