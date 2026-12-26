import asyncio
from datetime import timedelta
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import test_club_acceptance as base
base._ensure_test_config()
import app_consent
import haircut_reminders as h


class Reminders(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        s = self.s = base.ClubAcceptanceTestCase('runTest')
        await s.asyncSetUp()
        self.addAsyncCleanup(s.asyncTearDown)
        self.db = s.database
        self.now = lambda: s.current_now
        self.token = await s._login_via_telegram_bot(base.GUEST_1_TG_ID, "Гость")
        self.cid = self.db.get_or_create_client(base.GUEST_1_TG_ID)
        self.send = AsyncMock(return_value=1)
        self.view = dict(last_date="2026-12-22",last_id="11",booked=False,client_key="42")
        mock = patch.object(h.cal,"read",return_value=self.view)
        self.read = mock.start()
        self.addCleanup(mock.stop)
        self.choice=dict(requested=True,channel='app',plan='weeks2',revision=0)
        self.endpoint = "https://web.push.apple.com/fixture12345678"
        self.sub = dict(endpoint=self.endpoint, keys=dict(p256dh="B"*87,auth="A"*22))

    async def post(self, op='get', status=200, token=None, **kw):
        r = await self.s.client.post("/api/club/push", headers={"X-Session-Token":self.token if token is None else token},
                                    json=dict({"audience":"guest", "mode":"haircut_reminder","op":op},**kw))
        data = await r.json()
        self.assertEqual(r.status,status,str(data.get("error")))
        self.assertEqual(data["ok"],status==200)
        return data.get("haircutReminder")

    async def save(self,status=200,**changes):
        return await self.post('save',status,**dict(self.choice,**changes))

    async def hook(self):
        return await h.tick(self.db, self.s.yc, self.s.open_push_db, self.send, self.now)

    async def bind(self):
        await self.post(mode='subscribe',subscription=self.sub)

    def advance(self,days=1,hour=10):
        self.s.current_now=(self.now()+timedelta(days=days)).replace(hour=hour)

    async def test_default_is_private_and_disabled(self):
        self.assertFalse((await self.post())['enabled'])
        self.assertFalse(await self.hook())
        self.read.assert_not_called()
        await self.post(status=401,token='')
        await self.save(status=403,audience='staff')
        other=await self.s._login_via_telegram_bot(base.GUEST_2_TG_ID, "Другой")
        r=await self.save()
        self.assertEqual(r["nextDate"],"2027-01-05")
        self.assertFalse((await self.post(token=other))['enabled'])
        self.assertFalse(app_consent.may_send(self.db,self.cid,"app_push"))
        self.send.assert_not_called()

    async def test_explicit_request_and_validation(self):
        for override in (dict(requested=False),dict(requested=1),dict(days=4),dict(plan="days",days=181),
                         dict(plan="days",days=True),dict(plan="days",days=0),dict(channel="telegram"),
                         dict(plan="holiday",date="2027-01-04"),dict(plan="holiday",date="2028-01-06"),
                         dict(plan="holiday",date="2027-02-29"),dict(plan="other")):
            await self.save(400,**override)
        await self.save(409,channel="push")
        await self.save(409,revision=False)
        self.read.assert_not_called()
        self.assertFalse((await self.post())['enabled'])

    async def test_profile_and_dismiss(self):
        await self.save()
        self.advance(hour=9)
        self.assertFalse(await self.hook())
        self.advance(days=0)
        self.assertTrue(await self.hook())
        self.assertFalse(await self.hook())
        self.send.assert_not_called()
        r=await self.s.client.post("/api/club/me",headers={"X-Session-Token":self.token},json={})
        self.assertEqual((await r.json())["haircutReminder"]["notice"],h.NOTICE)
        a=await self.post("dismiss",revision=1)
        self.assertTrue(a['enabled'])
        self.assertEqual(a['notice'],'')
        await self.save(409,revision=1)
        self.advance()
        self.view.update(last_date="2027-01-05",last_id="12")
        await self.hook()
        self.assertEqual((await self.post())['nextDate'],"2027-01-19")

    async def test_push_only_this_session_once(self):
        await self.bind()
        self.assertTrue((await self.post())['hasPush'])
        await self.save(channel="push")
        self.advance()
        self.assertEqual(sum(await asyncio.gather(self.hook(),self.hook())),1)
        self.send.assert_awaited_once()
        args,kw=self.send.await_args
        self.assertEqual(args,(base.GUEST_1_TG_ID,))
        self.assertEqual(kw['only_endpoint'],self.endpoint)
        self.assertEqual(kw['only_session'],self.token)
        self.assertEqual(kw['body'],h.NOTICE)
        self.assertTrue(h.allowed(self.db,args[0],self.token,kw["tag"],self.now()))
        self.assertFalse(h.allowed(self.db,args[0],'other',kw["tag"],self.now()))
        await self.post('disable',revision=1)
        self.assertFalse(h.allowed(self.db,args[0],self.token,kw["tag"],self.now()))
        await self.save(revision=2,plan="weeks3",channel="push")
        self.advance(days=7)
        await self.hook()
        self.send.assert_awaited_once()
        self.assertFalse((await self.post())['notice'])
        with self.db._db() as c:
            events=c.execute("SELECT action,wording,device FROM haircut_requests ORDER BY rev").fetchall()
            self.assertEqual([r[0] for r in events],['save','disable','save'])
            self.assertEqual(events[0][1],h.REQUEST)
            self.assertNotEqual(events[0][2],self.token)

    async def test_unsubscribe_and_booking(self):
        await self.bind()
        await self.save(channel="push")
        await self.post(mode='unsubscribe',endpoint=self.endpoint)
        self.assertFalse((await self.post())['hasPush'])
        self.advance()
        await self.hook()
        self.send.assert_not_called()
        self.assertTrue((await self.post())["notice"])

    async def test_booking_since_request(self):
        await self.bind()
        await self.save(channel='push')
        self.view.update(booked=True)
        self.advance()
        await self.hook()
        self.assertEqual((await self.post())["status"],'booked')
        self.assertFalse((await self.post())["notice"])
        self.send.assert_not_called()

    async def test_unknown_calendar_then_recovery(self):
        await self.save()
        self.advance()
        self.read.side_effect=h.cal.Unavailable()
        await self.hook()
        self.assertEqual((await self.post())["status"],"unavailable")
        self.assertFalse((await self.post())['notice'])
        self.read.side_effect=None
        self.advance(0,11)
        await self.hook()
        self.assertTrue((await self.post())['notice'])

    async def test_no_past_or_missing_visits(self):
        self.view.update(last_id=None,last_date=None)
        self.assertEqual((await self.save())["status"],"waiting")
        self.view.update(last_id="99",last_date="2026-01-28")
        self.advance()
        await self.hook()
        self.assertEqual((await self.post())["status"],"waiting")
        self.assertFalse((await self.post())["notice"])

    async def test_single_date(self):
        self.view.update(last_id=None,last_date=None)
        await self.save(plan='holiday',date='2027-01-08')
        self.advance()
        self.assertFalse(await self.hook())
        self.advance(3)
        self.assertTrue(await self.hook())
        self.assertTrue((await self.post())["notice"])
        self.advance()
        self.assertFalse(await self.hook())
        self.assertEqual((await self.post())['status'],"done")
        self.assertFalse((await self.post())["notice"])

    async def test_disable_during_check(self):
        await self.save()
        self.advance()
        async def concurrent(*a):
            await self.post('disable',revision=1)
            return self.view
        with patch.object(asyncio,'to_thread',side_effect=concurrent):
            await self.hook()
        self.assertFalse((await self.post())["enabled"])
        self.assertFalse((await self.post())["notice"])

    async def test_phone_change_cancels(self):
        await self.save()
        self.db.update_client(self.cid,phone='+79991110011')
        self.assertFalse(h.profile(self.db,self.cid,self.now())['enabled'])
        self.advance()
        self.assertFalse(await self.hook())

    async def test_account_withdrawal_cancels(self):
        await self.save()
        status=await self.s._open_app(self.token)
        r=await self.s._entry(self.token,decision=self.s._decision(status,"account",False))
        self.assertEqual(r.status,200)
        self.assertFalse(h.profile(self.db,self.cid,self.now())['enabled'])
        self.advance()
        self.assertFalse(await self.hook())

    async def test_fixed_recipient_text_and_private_greeting(self):
        await self.save(400,client_id=2)
        await self.save(400,text="любой текст")
        self.db.update_client(self.cid,name="Артём")
        await self.bind()
        await self.save(channel="push")
        self.advance()
        await self.hook()
        self.assertEqual(h.profile(self.db,self.cid,self.now())['notice'], 'Артём, вы просили напомнить о стрижке сегодня.')
        self.assertNotIn('Артём',str(self.send.await_args))
        self.db.update_client(self.cid,name="Гость")
        self.assertEqual(h.profile(self.db,self.cid,self.now())['notice'], h.NOTICE)

    def transport(self):
        import ast, json, logging
        from pathlib import Path
        code = ast.parse(Path(__file__).with_name("webhook_server.py").read_text())
        code.body = [n for n in code.body if getattr(n,'name','') in ('_send_client_push','_is_app_offer')]
        scope = dict(database=self.db,_push_db=self.s.open_push_db,logger=logging.getLogger(__name__),
                     _json=json,normalize_chat_widget=lambda x:None,asyncio=asyncio,
                     WEBPUSH_VAPID_PRIVATE_KEY='fixture',_fresh_push_claims=lambda:{},
                     _may_offer_in_app=lambda *a:False)
        exec(compile(code,'webhook_server.py','exec'),scope)
        return scope['_send_client_push']

    async def test_webpush_boundary(self):
        import sys, json, types
        from unittest.mock import Mock
        await self.bind()
        await self.save(channel="push")
        self.advance()
        await self.hook()
        call=self.transport()
        args,kw=self.send.await_args
        transport=Mock()
        with patch.dict(sys.modules,pywebpush=types.SimpleNamespace(webpush=transport)), patch.object(self.s.club_api,'now_moscow',side_effect=self.now):
            self.assertEqual(await call(*args, **dict(kw,body='Скидка')),0)
            self.assertEqual(await call(*args, **dict(kw,only_session='')),0)
            self.assertEqual(await call(*args, **dict(kw,tag='other')),0)
            self.assertEqual(await call(*args, **dict(kw,data={'event':'marketing.campaign'})),0)
            self.assertEqual(await call(*args, **kw),1)
            await self.post('disable',revision=1)
            self.assertEqual(await call(*args, **kw),0)
        transport.assert_called_once()
        payload=json.loads(transport.call_args.kwargs["data"])
        self.assertEqual(payload,dict(title=h.TITLE,body=h.NOTICE,event=h.EVENT,tag=kw['tag'],url='/app/?tab=card'))

    async def test_android_boundary(self):
        await self.post(mode="native_bind",fcm_token='X'*48,binding='f173fed1-926a-40d5-897a-4f8131164131')
        await self.save(channel='push')
        self.advance()
        await self.hook()
        args,kw=self.send.await_args
        with patch.object(self.s.club_api,'now_moscow',side_effect=self.now),patch('native_fcm.send',return_value='sent') as transport:
            self.assertEqual(await self.transport()(*args, **kw),1)
        self.assertEqual(transport.call_args.args[1:],(0,'team_chat',kw['tag']))

    async def test_new_cut_resets_due_date(self):
        await self.save()
        self.view.update(last_id="12",last_date="2027-01-04")
        self.advance()
        await self.hook()
        r=await self.post()
        self.assertEqual(r['nextDate'],"2027-01-18")
        self.assertFalse(r['notice'])

    async def test_no_night_delivery(self):
        await self.save()
        self.advance(hour=20)
        self.assertFalse(await self.hook())
        self.advance()
        await self.hook()
        self.assertEqual((await self.post())['status'],'waiting')
        self.assertFalse((await self.post())['notice'])
