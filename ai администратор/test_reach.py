import ast, asyncio, contextlib, json, sys, types
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch, Mock, AsyncMock
import test_club_acceptance as base

class Reach(base.ClubAcceptanceTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        import app_consent, owner_growth, guest_push
        self.ac,self.gr,self.gp=app_consent,owner_growth,guest_push
        self.uid=base.GUEST_1_TG_ID
        self.token=await self._login_via_telegram_bot(self.uid,'Тест')
        self.cid=self.database.get_client(self.uid)['id']
        self.sub=dict(endpoint='https://web.push.apple.com/'+'A'*110,keys=dict(p256dh='B'*87,auth='X'*22))

    async def call(self,mode,status=200,user=None,**data):
        r=await self.client.post('/api/club/push',headers={'X-Session-Token':user or self.token},
                                  json=dict(mode=mode,audience='guest',**data))
        self.assertEqual(r.status,status,(mode,(await r.json()).get('error')))
        return await r.json()

    async def choose(self,yes,source):
        state=(await (await self._entry(self.token)).json())['consents']
        r=await self._entry(self.token,decision=self._decision(state,'ads',yes),consent_entry=source)
        self.assertEqual(r.status,200)
        self.assertIs((await r.json())['consents']['ads'],yes)

    def devices(self):
        return list(self.gp.bound(self.open_push_db,self.database,self.uid))

    async def test_session_isolation(self):
        other=await self._login_via_telegram_bot(base.GUEST_2_TG_ID,'Тест')
        ep=self.sub['endpoint']
        await self.call('subscribe',400,subscription=dict(self.sub,endpoint='https://example.org/x'))
        await self.call('subscribe',400,subscription=dict(self.sub,keys={}))
        await self.call('subscribe',subscription=self.sub)
        self.assertEqual(self.devices(),[(self.sub,self.token)])
        self.assertFalse((await self.call('status',user=other,endpoint=ep))['subscribed'])
        await self.call('test',409,user=other,endpoint=ep,this_device=True)
        await self.call('subscribe',409,user=other,subscription=self.sub)
        await self.call('unsubscribe',user=other,endpoint=ep)
        self.assertTrue((await self.call('status',endpoint=ep))['subscribed'])
        self.database.revoke_web_session(self.token)
        self.assertFalse(self.devices())

    async def test_native_rotation(self):
        key='d8b04564-cef4-4dd9-8eaf-c0db8fad7546'
        await self.call('native_bind',400,fcm_token='invalid',binding=key)
        for t in ('a','b'):
            await self.call('native_bind',fcm_token=t*150,binding=key)
            self.assertTrue((await self.call('status',android=True))['native'])
            self.assertEqual(len(self.devices()),1)
            self.assertEqual(self.devices()[0][0]['token'],t*150)
        await self.call('unsubscribe',android=True)
        self.assertFalse(self.devices())

    async def test_consent_channels_sources_stop(self):
        db=self.database
        db.set_marketing_consent(self.cid,True)
        self.assertFalse(db.may_promote(self.cid,'app_push'))
        await self.choose(True,'reception')
        for ch in ['app','app_push','sms','telegram','whatsapp','telegram_bot','push','email']:
            self.assertEqual(db.may_promote(self.cid,ch),ch in ('app','app_push'))
        db.set_notify_prefs(self.cid,{'marketing':False})
        self.assertFalse(db.may_promote(self.cid,'app'))
        db.set_notify_prefs(self.cid,{'marketing':True})
        self.assertTrue(db.may_promote(self.cid,'app'))
        with db._db() as c:
            c.execute("INSERT INTO maya_stops SELECT phone_hash,'telegram',123 FROM clients WHERE id=?",(self.cid,))
        self.assertFalse(db.may_promote(self.cid,'app'))
        await self.choose(False,'booking')
        with db._db() as c:
            self.assertEqual([x[0] for x in c.execute("SELECT entry FROM maya_consent_context ORDER BY event_id DESC LIMIT 4")],
                             ['booking','booking','reception','reception'])

    async def test_bot_stop_and_no_legacy_grant(self):
        await self.choose(True,"reception")
        self.database.set_marketing_consent(self.cid,False)
        self.assertFalse(self.database.may_promote(self.cid,"app_push"))
        self.database.set_marketing_consent(self.cid,True)
        self.assertFalse(self.database.may_promote(self.cid,"app"))
        await self.choose(True,"booking")
        self.assertTrue(self.database.may_promote(self.cid,"app"))

    async def test_net_change(self):
        now=self.current_now
        first=self.gr.sample(now,True)
        self.assertIsNone(first['month'])
        self.assertEqual(first['available'],0)
        await self.choose(True,'booking')
        b=self.gr.sample(now+timedelta(days=7),True)
        self.assertEqual((b['week'],b['available'],b['delta']),(1,1,1))
        await self.choose(False,'profile')
        c=self.gr.sample(now+timedelta(days=30),True)
        self.assertEqual((c['available'],c['month'],c['delta']),(0,0,0))

    def sender(self):
        # Load the real routing functions without starting the webhook server.
        script=Path(__file__).with_name('webhook_server.py')
        parsed=ast.parse(script.read_text())
        parsed.body=[n for n in parsed.body if getattr(n,'name',None) in
                     ('_may_offer_in_app','_is_app_offer','_send_client_push')]
        env=dict(asyncio=asyncio,database=self.database,_push_db=self.open_push_db,
            _json=json,WEBPUSH_VAPID_PRIVATE_KEY='fixture',normalize_chat_widget=lambda w:None,
            logger=Mock(),_fresh_push_claims=lambda:{})
        exec(compile(parsed,str(script),'exec'),env)
        return env['_send_client_push']

    async def test_dispatch(self):
        await self.call('subscribe',subscription=self.sub)
        send=self.sender()
        web=Mock()
        with patch.dict(sys.modules,{'pywebpush':types.SimpleNamespace(webpush=web)}):
            async def dispatch(tag):
                return await send(self.uid,'team','text',tag=tag)
            self.assertEqual(await dispatch('client-rec-create-1'),1)
            self.assertEqual(await dispatch('marketing-invite'),0)
            await self.choose(True,'reception')
            self.assertEqual(await dispatch('marketing-invite'),1)
            await self.choose(False,'profile')
            self.assertEqual(await dispatch('marketing-invite'),0)
            self.assertEqual(await dispatch('appointment-reminder-1'),1)
            self.assertEqual(web.call_count,3)
            self.assertEqual(await dispatch('team-chat'),0)
            await self.call('unsubscribe',endpoint=self.sub['endpoint'])
            self.assertEqual(await dispatch('appointment-reminder-1'),0)

    async def test_unregistered_and_test_binding(self):
        await self.call('native_bind',binding='d8b04564-cef4-4dd9-8eaf-c0db8fad7546',fcm_token='t'*150)
        send=self.sender()
        with patch('native_fcm.send',return_value='unregistered') as f:
            ep=self.devices()[0][0]['endpoint']
            for token in ['another',self.token]:
                await send(self.uid,'test','test',tag='guest-test',data={'event':'push.test'},
                           only_endpoint=ep,only_session=token)
            f.assert_called_once()
            self.assertEqual(f.call_args.args[1:3],(0,'push.test'))
            self.assertFalse(self.devices())

for name in dir(base.ClubAcceptanceTestCase):
    if name.startswith('test_'):setattr(Reach,name,None)
