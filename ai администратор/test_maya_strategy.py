"""Offline checks with fake appointments and no outbound messages."""
import asyncio
import unittest
import json
import os
import sys
import types
from datetime import timedelta, datetime
from unittest.mock import Mock,patch

import test_club_acceptance as base
from test_owner_growth import audience_fixture

class Strategy(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        suite=base.ClubAcceptanceTestCase()
        await suite.asyncSetUp()
        self.addAsyncCleanup(suite.asyncTearDown)
        self.current_now=suite.current_now
        self.client=suite.client
        self.database=suite.database
        self.proofs=suite.proofs
        self.yc=suite.yc
        self.sent_admin_messages=suite.sent_admin_messages
        import maya_strategy as ms
        import owner_growth as gr
        self.ms=ms
        self.gr=gr
        self.owner=await suite._login_via_telegram_bot(base.OWNER_TG_ID,'Стас')
        self.guest=await audience_fixture(suite)
        self.ai=Mock()
        self.ai.OPENAI_BASE_URL=self.ai.DEEPSEEK_BASE_URL='https://example.invalid'
        self.ai._deepseek_client.post.return_value.json.return_value={'choices':[{'message':{'content':'План A','reasoning_content':'hidden'}}]}
        self.ai._openai_client.post.return_value.json.return_value={'choices':[{'message':{'content':'План B'}}]}
        self.market=Mock()
        self.market.market_snapshot.return_value=dict(status='ok',observed_at=self.current_now.isoformat(),summary=dict(competitors_scanned=10,market_median_haircut_price_rub=1800),
          leaders=[dict(branch_id='700',name='Нельзя в модель',url='https://bad.test/token')])
        mocks=patch.dict(sys.modules,dict(claude_ai=self.ai,ai_billing=Mock(),market_intelligence=self.market))
        mocks.start()
        self.addCleanup(mocks.stop)

    async def post(self,op,status=200,guest=False,**body):
        t=self.guest if guest else self.owner
        r=await self.client.post('/api/club/report',headers={'X-Session-Token':t},
            json=dict(mode='growth',operation=op,**body))
        value=await r.json()
        self.assertEqual(r.status,status,value.get('message'))
        return value

    def data(self,now,records):
        return types.SimpleNamespace(day=now.date(),now=now,data={'payments':{str(i):p for i,(_,_,p) in enumerate(records) if p is not None}},
           people={1:dict(past=[[i,501,7,(now-timedelta(days=age)).strftime('%Y-%m-%d 12:00'),1,60,amount]
                            for i,(age,amount,p) in enumerate(records)])})
    @patch.dict(os.environ,{'MAYA_STRATEGY_OPENAI':'1'})
    async def test_models_match(self):
        s=(await self.post('plan'))['strategy']
        key=s['key']
        self.assertIn('Нельзя в модель',str(s['market']))
        self.assertNotIn('1800',str(s['market']))
        self.assertIsNone(s['market']['median'])
        public=self.ms.facts(s)['market_2gis']
        self.assertNotIn('median',public)
        self.assertEqual(public['haircut_comparison']['state'],'not_comparable')
        await self.post('compare',409,confirm=True,snapshot=key)
        for op in ('strategy','strategy','compare','compare'):
            x=await self.post(op,confirm=True,snapshot=key,prompt='Чужой текст',phone='90000000000')
        a=self.ai._deepseek_client.post
        b=self.ai._openai_client.post
        self.assertEqual((a.call_count,b.call_count),(1,1))
        q=a.call_args.kwargs['json']
        self.assertEqual(q['messages'],b.call_args.kwargs['json']['messages'])
        self.assertEqual(q['thinking'],{'type':'enabled'})
        self.assertEqual(q['reasoning_effort'],'high')
        self.assertEqual(q['model'],'deepseek-v4-pro')
        self.assertNotIn('hidden',str(x))
        self.assertNotIn('tools',q)
        for word in ('Чужой','Дмитрий','Стас','Нельзя','bad.test','90000000000','112233','1460233','branch_id','phone','record_id'):
            self.assertNotIn(word,str(q))
        self.assertNotIn('1800',str(q))
        self.assertIn('not_comparable',str(q))
        self.assertEqual(len(x['analysis']['models']),2)
        self.assertFalse(self.sent_admin_messages or self.yc.create_calls)
        await self.post('compare',409,confirm=True,snapshot='invalid')

    async def test_comparison_without_openai(self):
        s=(await self.post('plan'))['strategy']
        key=s['key']
        self.assertFalse(s['analysis']['enabled'][self.ms.SECOND])
        self.assertTrue(s['analysis']['enabled'][self.ms.FLASH])
        await self.post('compare_flash',409,confirm=True,snapshot=key)
        await self.post('strategy',confirm=True,snapshot=key)
        await self.post('compare',503,confirm=True,snapshot=key)
        await self.post('compare_flash',409,confirm=True,snapshot='invalid')
        for _ in range(2):
            x=await self.post('compare_flash',confirm=True,snapshot=key,model='gpt-5.5')
        self.assertEqual(set(x['analysis']['models']),{self.ms.PRO,self.ms.FLASH})
        a,b=[c.kwargs['json'] for c in self.ai._deepseek_client.post.call_args_list]
        self.assertEqual(a['messages'],b['messages'])
        self.assertNotIn('План A',str(b))
        self.assertEqual(b['model'],'deepseek-flash')
        self.assertEqual(b['thinking'],{'type':'disabled'})
        self.assertNotIn('reasoning_effort',b)
        self.assertFalse(self.ai._openai_client.post.called)

    async def test_controls(self):
        for op in ('strategy','track','compare','compare_flash','market','research_status'):
            await self.post(op,403,guest=True,confirm=True)
            if op!='research_status':
                await self.post(op,400)
        self.assertFalse(self.market.refresh_market_snapshot.called)
        self.assertFalse(self.ai._deepseek_client.post.called)
        self.proofs[self.owner].pop('finance_grant')
        await self.post('research_status',423)

    async def test_degraded(self):
        self.ai.OPENAI_API_KEY=''
        self.ai._deepseek_client.post.side_effect=ValueError('secret')
        key=(await self.post('plan'))['strategy']['key']
        data=await self.post('strategy',confirm=True,snapshot=key)
        self.assertEqual(data['analysis']['models'][self.ms.PRO]['state'],'failed')
        self.assertNotIn('secret',str(data))
        await self.post('compare',503,confirm=True,snapshot=key)
        await self.post('strategy',409,confirm=True,snapshot=key)
        self.assertFalse(self.ai._openai_client.post.called)

    async def test_draft(self):
        await self.post('draft',confirm=True)
        req=self.ai._deepseek_client.post.call_args.kwargs['json']
        self.assertEqual(req['model'],'deepseek-flash')
        self.assertEqual(req['thinking']['type'],'disabled')

    def test_days_and_hours(self):
        d=self.data(self.current_now,[(0,1,1),(1,1,1),(28,1,1),(29,1,1),(56,1,1),(57,1,1)])
        for row,h in zip(d.people[1]['past'],('11:30','13:00','17:00','12:59','16:59','17:00')):
            row[3]=row[3][:11]+h
        pattern=self.ms.facts(self.ms.review(d))['pattern']
        self.assertEqual(pattern['current']['evening'],1)
        self.assertEqual(pattern['current']['daytime'],1)
        self.assertEqual(pattern['previous']['morning'],1)
        self.assertEqual(pattern['previous']['daytime'],1)
        for block in pattern.values():
            self.assertEqual(sum(block['weekdays']),2)
            self.assertEqual(block['weekdays'][d.day.weekday()],1)

    def test_calendar(self):
        d=self.data(self.current_now,[(0,100,1),(1,2000,1),(28,3000,0),(29,5000,None),(401,4000,1),(1273,1000,1)])
        r=self.ms.review(d)
        self.assertEqual(r['services_recent']['amount'],2000)
        self.assertEqual(r['services_recent']['services'],5000)
        self.assertTrue(r['services_recent']['complete'])
        self.assertIsNone(r['services_prior']['amount'])
        self.assertEqual(len(r['years']),4)
        self.assertTrue(r['years'][-1]['partial'])
        self.assertEqual(sum(x['visits'] for x in r['years']),5)
        self.assertEqual(self.ms.dates_back(datetime(2024,2,29).date(),1).day,28)
        self.assertFalse(self.ms.review(self.data(self.current_now,[]))['years'])

    def test_payment_refresh(self):
        ci=self.ms.ci
        now=self.current_now
        def rec(n,age,p):
            return dict(id=n,staff_id=1,datetime=(now-timedelta(days=age)).isoformat(),
                client={'id':501},attendance=1,paid_full=p,services=[dict(cost=1500,title='Стрижка')])
        with patch.object(ci,'_pages',side_effect=[[self.yc.clients[501]],[rec(101,100,1)],
               [rec(102,2,1),rec(103,2,None)],[rec(102,2,0)]]):
            source=ci.build(self.yc,now)
            self.assertEqual(source['payments'],{'101':1,'102':1})
            after=ci.build(self.yc,now,source)
            self.assertEqual(after['payments'],{'101':1,'102':0})
            self.assertTrue(after['payment_scan'])

    def test_reconsider(self):
        m=self.ms
        now=self.current_now
        d=self.data(now,[(1,2000,1),(7,2000,1)])
        s=m.review(d)
        body=dict(step=s['code'],day=s['asof'])
        for _ in range(2):m.track(d,s,body)
        later=now+timedelta(days=8)
        waiting=m.review(self.data(later,[(1,5000,None)]))
        self.assertTrue(waiting['tracking'])
        reviewed=m.review(self.data(later,[(1,1500,1),(8,7000,1),(11,2000,1),(15,2000,1)]))
        self.assertFalse(reviewed['tracking'])
        self.assertEqual(len(reviewed['decisions']),1)
        self.assertEqual(reviewed['decisions'][0]['outcome']['delta'],-2500)
        self.assertNotEqual(reviewed['code'],s['code'])
        self.assertIn('другую гипотезу',reviewed['why'])
        self.assertEqual(m.review(d)['decisions'][0]['outcome']['delta'],-2500)
        with self.assertRaises(self.gr.Stop):
            m.track(d,s,dict(body,step='fake'))

    def test_ads_and_market(self):
        d=self.data(self.current_now,[(2,4500,1)])
        self.gr.ad_test(dict(channel='maps',token='mapstesting123',visits=2,sales=4500,costs=3000,spend=2500,target=100),d.now)
        s=self.ms.review(d)
        self.assertEqual(s['ads'][0]['net'],-1000)
        self.assertIn('убыток',s['action'])
        self.market.market_snapshot.return_value['observed_at']=(d.now-timedelta(days=4)).isoformat()
        s=self.ms.review(d)
        self.assertTrue(s['market']['stale'])
        self.assertNotIn('market_2gis',self.ms.facts(s))
        self.market.market_snapshot.side_effect=TimeoutError()
        self.assertIsNone(self.ms.review(d)['market'])

    async def test_monitor_is_local(self):
        m=self.ms
        index=Mock()
        async def get(now,require_payments):
            self.assertTrue(require_payments)
            return self.data(now,[(1,1500,1)])
        index.get=get
        for _ in range(2):await m.cycle(index,self.current_now)
        with self.database._db() as c:
            self.assertEqual(c.execute('select count(*) from strategy_days').fetchone()[0],1)
        self.assertFalse(self.ai._deepseek_client.post.called or self.sent_admin_messages)

    async def test_previous_analysis_and_restricted_read(self):
        m=self.ms
        key=(await self.post('strategy_view'))['strategy']['key']
        await self.post('strategy',confirm=True,snapshot=key)
        status=await self.post('research_status',snapshot=key)
        self.assertEqual(status['analysis']['models'][m.PRO]['state'],'done')
        self.assertNotIn('План A',str(await self.post('research_status',snapshot='f'*64)))
        await self.post('research_status',400,snapshot='oops')
        self.market.market_snapshot.return_value['summary']['competitors_scanned']=12
        review=(await self.post('strategy_view'))['strategy']
        self.assertEqual(review['previous_analysis']['models'][m.PRO],'План A')
        await self.post('compare',409,confirm=True,snapshot=key)
        self.assertFalse(self.ai._openai_client.post.called)

    def test_missing_status_does_not_block_future_reviews(self):
        m=self.ms
        d=self.data(self.current_now,[(2,2000,1)])
        s=m.review(d)
        m.track(d,s,dict(step=s['code'],day=s['asof']))
        empty=m.review(self.data(self.current_now+timedelta(days=12),[]))
        self.assertFalse(empty['tracking'])
        self.assertEqual(empty['decisions'][0]['outcome']['result'],'unknown')

    def test_paid_decline_not_hidden_by_visits(self):
        d=self.data(self.current_now,[(2,2000,0),(30,2000,1)])
        s=self.ms.review(d)
        self.assertEqual(s['code'],'check')
        self.assertIn('статусы оплаты',s['why'])

    async def test_search_failure(self):
        m=self.ms
        with patch.object(m,'_last_market',0),patch.object(m,'_market_error',False),patch.object(m,'_market_task',None):
            self.market.refresh_market_snapshot.side_effect=TimeoutError()
            await self.post('market',confirm=True)
            await m._market_task
            self.assertTrue(m._market_error)
            self.market.refresh_market_snapshot.assert_called_once_with(force=True)
            await self.post('market',409,confirm=True)

    def test_walk_ins_and_unpaid(self):
        today=self.current_now
        def visit(i,cid,age,done,amount):
            return [i,cid,7,(today-timedelta(days=age)).strftime('%Y-%m-%d 11:00'),done,60,amount]
        source=dict(updated=today.timestamp(),payments={'1':1,'2':1,'3':0,'4':1,'5':1},
            contacts={'1':['Гость','','']},
            events=[visit(1,1,1,1,2000),visit(2,0,2,1,1200),visit(3,333,33,1,500),
                    visit(4,0,2,0,900),visit(5,0,-1,1,1000)])
        d=self.ms.ci.Directory(source,today,{7:dict(name='Тест')})
        current,old=self.gr.period(d)
        self.assertEqual((current['visits'],current['new'],current['unlinked'],current['gross']),(2,1,1,3200))
        self.assertEqual((old['visits'],old['repeat'],old['unlinked'],old['gross']),(1,0,1,500))
        self.assertEqual(len(d.people),1)
        self.assertEqual(self.gr.staff_changes(d)[0]['current'],2)
        report=self.ms.review(d)
        self.assertEqual(report['services_recent']['amount'],3200)
        self.assertEqual(report['services_prior']['amount'],0)
        self.assertNotIn('Гость',str(self.ms.facts(report)))

    def test_payment_window_migration(self):
        ci=self.ms.ci
        today=self.current_now
        old=dict(contacts={'501':['Тест','','']},events=[[9,501,7,(today-timedelta(days=87)).strftime('%Y-%m-%d 10:00'),1,60,500]],full=today.timestamp())
        with patch.object(ci,'_pages',return_value=[]) as pages:
            new=ci.build(self.yc,today,old)
            self.assertEqual(pages.call_args.args[1],(today.date()-timedelta(days=56)).isoformat())
            self.assertFalse(new['payment_scan'])
            ci.build(self.yc,today,new)
            self.assertEqual(pages.call_args.args[1],(today.date()-timedelta(days=8)).isoformat())
