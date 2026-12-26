"""Use disposable acceptance fixtures. No remote pushes, YCLIENTS calls or payments."""
import unittest
from contextlib import closing
from datetime import datetime, timezone
import json
import uuid
from unittest.mock import AsyncMock
import admin_push as ap
import test_club_acceptance as cases


class AdminTools(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.case = t = cases.ClubAcceptanceTestCase()
        await t.asyncSetUp()
        self.addAsyncCleanup(t.asyncTearDown)
        self.db, self.open_db = t.database, t.open_push_db
        self.chat, self.token = -8300101, 'adm_session_one'
        self.phone = '70000001551'
        self.contact = self.db.upsert_salon_admin_contact(phone=self.phone, label='Тест')
        cid = self.db.get_or_create_client(self.chat)
        self.db.update_client(cid,name='Тест',phone=self.phone)
        await self.login(self.token)
        self.sub = dict(endpoint='https://web.push.apple.com/demo_device_001',
                        keys=dict(p256dh='A'*87,auth='F'*22))
        self.sender = AsyncMock(return_value=1)
        self.now = datetime(2026,12,16,10,tzinfo=timezone.utc)
        ap._recent.clear()

    async def login(self, token):
        self.db.create_web_session(token, chat_id=self.chat, display_name='Тест')
        await self.case._open_app(token)
        me = await self.call(token=token, path='me')
        self.assertEqual(me['role'],'admin')
        self.assertIsNone(me['staff_id'])

    async def call(self, mode='status', *, path='push', code=200, token=None, **data):
        token = self.token if token is None else token
        res = await self.case.client.post('/api/club/'+path, headers={'X-Session-Token': token} if token else {},
                                          json=dict(mode=mode, **data))
        obj = await res.json()
        self.assertEqual(res.status,code,(mode, obj.get('error'), obj.get('message')))
        return obj

    async def event(self, kind='record.create',rid=13,date='2026-12-17T12:10:00+00:00'):
        return await ap.notify(self.db,self.open_db,self.sender,kind,rid,1461615,date,'private service',self.now)

    async def test_browser_device_scope_and_logout(self):
        self.assertFalse((await self.call())['subscribed'])
        self.assertTrue((await self.call(path='push_key'))['public_key'])
        self.assertTrue((await self.call('subscribe',subscription=self.sub))['subscribed'])
        self.assertTrue((await self.call(endpoint=self.sub['endpoint']))['subscribed'])
        await self.login('adm_session_two')
        self.assertFalse((await self.call(token='adm_session_two',endpoint=self.sub['endpoint']))['subscribed'])
        await self.call('test',token='adm_session_two',endpoint=self.sub['endpoint'],code=409)
        await self.call('unsubscribe',token='adm_session_two')
        self.assertEqual(await self.event(),1)
        await self.call(path='logout')
        self.assertEqual(await self.event(rid=15),0)
        with closing(self.open_db()) as c:
            self.assertEqual(c.execute("select count(*) from master_push_subscriptions where staff_id<0").fetchone()[0],0)

    async def test_operational_only(self):
        await self.call('subscribe',subscription=self.sub)
        for e in ('record.create','record.update','record.transfer','record.delete'):
            self.assertEqual(await self.event(e),1)
            self.assertEqual(await self.event(e),0)
            event = self.sender.await_args.kwargs
            self.assertEqual(event['data'],dict(event=e,date='2026-12-17'))
            self.assertNotIn('private',json.dumps(event))
            self.assertLess(self.sender.await_args.args[1],0)
        self.assertEqual(await self.event('marketing'),0)
        self.assertEqual(await self.event(date='2026-12-14T17:10:00+03:00'),0)
        await self.call('unsubscribe')
        self.assertEqual(await self.event(rid=15),0)

    async def test_access_removed(self):
        await self.call('subscribe',subscription=self.sub)
        self.assertEqual(await self.event(),1)
        self.db.remove_salon_admin_contact(self.db.get_salon_admin_contact(phone=self.phone)['id'])
        self.assertEqual(await self.event(rid=25),0)

    async def test_revoked_session(self):
        await self.call('subscribe',subscription=self.sub)
        self.db.revoke_web_session(self.token)
        self.assertEqual(await self.event(),0)

    async def test_foreign_or_invalid_subscription(self):
        await self.call(token='',code=401)
        await self.call(audience='guest',code=403)
        await self.call('subscribe',subscription=dict(self.sub,endpoint='https://example.org/device'),code=400)
        await self.call('native_bind',fcm_token='bad',binding='bad',code=400)
        await self.call('test',android=True,code=409)
        await self.call('subscribe',subscription=self.sub)
        await self.call('test',endpoint=self.sub['endpoint']+'other',code=409)
        await self.call('test',endpoint=self.sub['endpoint'],code=503)  # Acceptance fixture has no admin sender.

    async def test_android_ticket(self):
        ticket=(await self.call('android_start'))['ticket']
        sub=dict(self.sub,endpoint='https://fcm.googleapis.com/fcm/send/fake_123456789')
        await self.call('android_key',ticket=ticket,token='')
        await self.call('android_bind',ticket=ticket,token='',subscription=sub)
        await self.call('android_bind',ticket=ticket,token='',subscription=sub,code=403)
        self.assertTrue((await self.call(android=True))['subscribed'])

    async def test_native_rotation_and_single_device_test(self):
        import native_fcm
        for ch in 'ab':
            await self.call('native_bind',fcm_token=ch*120,binding=str(uuid.uuid4()))
            st=await self.call(android=True)
            self.assertTrue(st['subscribed'] and st['native'])
            self.assertEqual(st['devices_count'],1)
        self.assertEqual(await self.event(),1)
        subs, key = self.sender.await_args.args
        self.assertEqual(subs[0]['token'],'b'*120)
        self.assertEqual(native_fcm.message(subs[0],key,'record.update','tag')['data']['event'],'record.update')
        obj = await ap.handle({'android':True},dict(role='admin',chat_id=self.chat,session_token=self.token,
                              admin_staff_id=-key),'test',{},'',self.db,self.open_db,self.sender,
                              lambda obj,status=200:obj)
        self.assertEqual(obj['sent'],1)
        self.assertEqual(self.sender.await_args.kwargs['only_endpoint'],subs[0]['endpoint'])
        await self.call('unsubscribe',android=True)
        self.assertFalse((await self.call(android=True))['subscribed'])

    async def test_blocked_admin(self):
        import club_security as guard
        await self.call('subscribe',subscription=self.sub)
        with self.db._db() as c:
            c.execute("INSERT INTO me_staff_blocks VALUES (?,?,?,?)",
                      (guard.digest('actor/admin/'+str(self.chat)), 'admin', 6047940, guard.stamp()))
        self.assertEqual(await self.event(),0)
        await self.call(code=401)

    async def test_salon_hooks_and_isolation(self):
        import ast
        from pathlib import Path
        import asyncio
        import logging
        from unittest.mock import patch
        src=ast.parse(Path(__file__).with_name('webhook_server.py').read_text())
        scope=dict(database=self.db,_push_db=self.open_db,_deliver_staff_push=self.sender,
                   logger=logging.getLogger(__name__),_json=json)
        names={'_admin_record_alert','_is_gift_cert_record','_services_signature','_list_master_push_subscriptions_sqlite'}
        src.body=[n for n in src.body if getattr(n,'name','') in names]
        exec(compile(src,'webhook_server.py','exec'),scope)
        await self.call('subscribe',subscription=self.sub)
        self.assertFalse(scope['_list_master_push_subscriptions_sqlite'](None,self.chat))
        with patch.object(self.case.club_api,'now_moscow',return_value=self.now):
            event=scope['_admin_record_alert']
            minimal=dict(date='2026-12-20T14:00:00+03:00')
            event('record.delete',13,1461615,minimal)
            event('record.delete',14,999,minimal)
            event('record.create',15,1461615,dict(minimal,services=[dict(title='Сертификат')]))
            event('record.create',16,1461615,dict(minimal,services=[dict(title='Стрижка')]))
            await asyncio.gather(*tuple(ap._tasks))
        self.assertCountEqual([a.kwargs['data']['event'] for a in self.sender.await_args_list],
                              ['record.delete','record.create'])
