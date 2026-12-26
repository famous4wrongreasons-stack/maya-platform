"""Exercise production clock and delivery functions offline, with a temporary registry."""
import ast
import asyncio
import contextlib
from datetime import date, datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import re
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

def runtime():
    src=ast.parse(Path(__file__).with_name('webhook_server.py').read_text())
    names={'_master_staff_id','_salon_clock','_seconds_to_tick','_claim_shift_alert',
        '_send_shift_reminders_once','_parse_work_start','_master_work_start',
        '_send_master_day_briefs_once','_master_day_brief_send_hour','_deliver_staff_push'}
    src.body=[n for n in src.body if getattr(n,'name','') in names or
             isinstance(n,ast.Assign) and getattr(n.targets[0],'id','') in ('_SALON_TZ','_SHIFT_REMINDER_OFFSETS')]
    scope=dict(globals(),_json=json,Application=object,Any=object,logger=logging.getLogger('test'),
               _master_day_brief_send_hour=lambda:8)
    exec(compile(src,'webhook_server.py','exec'),scope)
    scope['_master_day_brief_send_hour']=lambda:8
    return scope


class SalonClockTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        @contextlib.contextmanager
        def open_db():
            with contextlib.closing(sqlite3.connect(self.tmp.name+'/test.db')) as c,c:
                yield c
        with open_db() as c:
            c.execute("create table settings (key text primary key,value text,updated_at text)")
        self.now=datetime(2026,12,17,6,0,0,tzinfo=timezone.utc)
        self.m={'yclients_staff_id':33,'telegram_chat_id':42,'is_active':1}
        self.db=SimpleNamespace(_db=open_db,list_masters=lambda:[self.m],is_master_muted=lambda _:False)
        self.case=runtime()
        self.push=AsyncMock(return_value=1)
        self.tg=AsyncMock()
        self.app=SimpleNamespace(bot=SimpleNamespace(send_message=self.tg))
        self.rows=[{'is_working':True,'date':'2026-12-17','slots':[{'from':'15:00'},{'from':'10:00'}]}]
        self.case.update(database=self.db,_yc=SimpleNamespace(get_staff_schedule=lambda *a,**kw:self.rows),
                         _send_master_push=self.push)

    async def fire(self,delta=0):
        return await self.case['_send_shift_reminders_once'](self.app,now=self.now+timedelta(seconds=delta))

    async def test_utc_msk_and_no_restart_duplicates(self):
        self.assertEqual(await self.fire(-1),0)
        self.assertEqual(await self.fire(),2)
        self.assertIn('10:00',self.tg.await_args.kwargs['text'])
        self.assertIn('\n',self.tg.await_args.kwargs['text'])
        self.assertEqual(self.push.await_args.kwargs['data']['minutes'],60)
        self.case.update({k:v for k,v in runtime().items() if k=='_SALON_TZ'})
        self.assertEqual(await self.fire(60),0)
        self.assertEqual(await self.fire(1800),2)
        self.assertEqual(self.push.await_args.kwargs['data']['minutes'],30)
        self.assertEqual(await self.fire(10800),0)
        self.assertEqual(self.push.await_count,2)

    async def test_overlap(self):
        self.assertEqual(sum(await asyncio.gather(self.fire(),self.fire(2))),2)
        self.push.assert_awaited_once()

    async def test_late_after_restart(self):
        self.assertEqual(await self.fire(120),0)
        self.assertEqual(await self.fire(1800+119),2)
        self.assertEqual(await self.fire(1800+150),0)

    async def test_changed_start(self):
        self.rows[0]['slots']=[{'from':'10:30'}]
        self.assertEqual(await self.fire(),0)
        self.assertEqual(await self.fire(1800),2)
        self.assertIn('10:30',self.push.await_args.kwargs['body'])
        self.assertEqual(await self.fire(3600),2)

    async def test_start_slips_after_hour_notice_even_after_restart(self):
        self.assertEqual(await self.fire(),2)  # 09:00 for 10:00
        self.rows[0]['slots']=[{'from':'11:00'}]
        restart=runtime()
        for key in ('database','_yc','_send_master_push'):
            restart[key]=self.case[key]
        self.case=restart
        for delta in (1800,3600,5400,5460):
            self.assertEqual(await self.fire(delta),0)
        self.tg.assert_awaited_once()
        self.push.assert_awaited_once()
        self.rows[0]['date']='2026-12-18'
        self.assertEqual(await self.fire(86400+3600),2)
        self.assertEqual(await self.fire(86400+5400),2)

    async def test_start_slips_after_half_hour_notice_only(self):
        self.assertEqual(await self.fire(1800),2)
        self.rows[0]['slots']=[{'from':'11:00'}]
        self.assertEqual(await self.fire(3600),0)
        self.assertEqual(await self.fire(5400),0)

    async def test_legacy_mark_survives_upgrade(self):
        with self.db._db() as c:
            c.execute('INSERT INTO settings VALUES(?,?,?)',
                      ('maya_shift_notice:33:60','2026-12-17','2026-12-17T06:00:00+00:00'))
        self.rows[0]['slots']=[{'from':'11:00'}]
        self.assertEqual(await self.fire(5400),0)
        self.rows[0]['slots']=[{'from':'10:00'}]
        self.assertEqual(await self.fire(1800),2)

    async def test_daily_guard_is_per_master(self):
        self.assertEqual(await self.fire(),2)
        self.m['yclients_staff_id']=77
        self.rows[0]['slots']=[{'from':'11:00'}]
        self.assertEqual(await self.fire(5400),2)

    async def test_changed_back_before_original_half_hour(self):
        self.assertEqual(await self.fire(),2)
        self.rows[0]['slots']=[{'from':'10:15'}]
        self.assertEqual(await self.fire(900),0)
        self.rows[0]['slots']=[{'from':'10:00'}]
        self.assertEqual(await self.fire(1800),2)

    async def test_broken_first_interval_is_not_a_later_start(self):
        self.rows[0]['slots']=[{'from':'invalid'},{'from':'10:00'}]
        self.assertEqual(await self.fire(),0)

    async def test_telegram_timestamp_in_salon_zone(self):
        self.tg.return_value=SimpleNamespace(date=self.now+timedelta(seconds=2))
        log=Mock()
        self.case['logger']=log
        self.assertEqual(await self.fire(),2)
        self.assertIn('2026-12-17T09:00:02+03:00',log.info.call_args_list[0].args)

    async def test_fresh_check_required_before_claim(self):
        for replacement in ([],[{'error':'unavailable'}],[dict(self.rows[0], slots=[{'from':'11:00'}])]):
            self.case['_yc'].get_staff_schedule=lambda *a,fresh=False: replacement if fresh else self.rows
            self.assertEqual(await self.fire(),0)
        self.case['_yc'].get_staff_schedule=lambda *a,**k:self.rows
        self.assertEqual(await self.fire(60),2)

    async def test_blocked_claim_must_not_send_stale_warning(self):
        clock=self.case['_salon_clock']
        simulated=[self.now]
        claim=self.case['_claim_shift_alert']
        def delay(*args,**kw):
            result=claim(*args,**kw)
            simulated[0]+=timedelta(hours=1,minutes=30)
            return result
        self.case.update(_salon_clock=lambda now=None:clock(simulated[0] if now is None else now),
                         _claim_shift_alert=delay)
        self.assertEqual(await self.case['_send_shift_reminders_once'](self.app),0)
        self.assertGreater(simulated[0],self.now)
        self.tg.assert_not_awaited()
        self.push.assert_not_awaited()

    async def test_muted_telegram_keeps_phone(self):
        self.db.is_master_muted=lambda _:True
        self.assertEqual(await self.fire(),1)
        self.tg.assert_not_awaited()
        self.push.assert_awaited_once()

    async def test_delivery_independent(self):
        self.tg.side_effect=TimeoutError()
        self.assertEqual(await self.fire(),1)
        self.push.assert_awaited_once()

    async def test_days_off_missing_time_and_wrong_date(self):
        for bad in (dict(is_working=False),dict(slots=[]),dict(error='temporary'),
                    dict(date='2026-12-18'),dict(slots=[{'from':'xx'}])):
            self.rows[0]=dict({'is_working':True,'slots':[{'from':'10:00'}]},**bad)
            self.assertEqual(await self.fire(),0)
        self.push.assert_not_awaited()

    def test_clock_and_iso(self):
        parse=self.case['_parse_work_start']
        day=self.now.date()
        for val in ('10:00','2026-12-17 10:00:00+03:00','2026-12-17T07:00:00Z',{'from':'10:00'}):
            self.assertEqual(parse(val,day),self.now+timedelta(hours=1))
        self.assertEqual(self.case['_salon_clock'](self.now+timedelta(hours=16)).date(),day+timedelta(days=1))
        with patch.object(time,'time',return_value=3664.0):
            self.assertEqual(self.case['_seconds_to_tick'](60),56)
            self.assertEqual(self.case['_seconds_to_tick'](600),536)

    async def test_morning_window(self):
        import master_briefing
        collect=AsyncMock(return_value=[])
        self.case.update(master_briefing=master_briefing,_collect_master_day_forecasts=collect)
        run=self.case['_send_master_day_briefs_once']
        await run(self.app,now=self.now-timedelta(hours=1,seconds=1))
        collect.assert_not_awaited()
        await run(self.app,now=self.now-timedelta(hours=1))
        collect.assert_awaited_once_with('2026-12-17',only_staff_id=None)
        await run(self.app,now=self.now+timedelta(hours=2))
        self.assertEqual(collect.await_count,1)

    def test_android_expiry(self):
        import native_fcm
        sub=native_fcm.subscription('x'*100,'ee582706-5703-40c5-9293-1b3aad547b30',33)
        for event,ttl in [('shift.reminder','120s'),('master.day_plan','600s'),
                          ('record.update','3600s'),('push.test','60s')]:
            self.assertEqual(native_fcm.message(sub,33,event,'tag')['android']['ttl'],ttl)

    async def test_web_expiry(self):
        import sys
        webpush=Mock()
        self.case.update(WEBPUSH_VAPID_PRIVATE_KEY='fixture',_fresh_push_claims=lambda:{})
        with patch.dict(sys.modules,{'pywebpush':SimpleNamespace(WebPushException=Exception,webpush=webpush)}):
            for event,ttl in [('shift.reminder',120),('master.day_plan',600),('record.update',3600)]:
                sent=await self.case['_deliver_staff_push']([{'endpoint':'https://example.org/demo'}],
                      33,'title','body',data={'event':event})
                self.assertEqual(sent,1)
                self.assertEqual(webpush.call_args.kwargs['ttl'],ttl)
