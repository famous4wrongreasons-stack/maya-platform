"""Offline tests for read-only MAYA CEO reports."""
import json
import sqlite3
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import test_club_acceptance as base
base._ensure_test_config()
import ad_performance as ad
import advisor_growth as ag
from advisor_growth import ci

TODAY = datetime(2026,12,17,18,21,tzinfo=ci.TZ)
DAY = timedelta(days=1)
SPAN = dict(start_date='2026-09-01',end_date='2026-12-17')


class Growth(unittest.TestCase):
    def setUp(self):
        self.labels={901:'М1',902:'М2'}
        self.yc=SimpleNamespace(company_id=ci.BRANCH)
        self.history([])

    def history(self, visits):
        events=[[i,guest,sid,str(TODAY.date()-age*DAY)+' 10:00',done,60,gross]
                for i,(guest,sid,age,done,gross) in enumerate(visits,1)]
        contacts={str(e[1]):['СекретноеИмя '+str(e[1]),'СекретныйХеш'+str(e[1]),'4578'] for e in events if e[1]}
        data=dict(events=events,branch=ci.BRANCH,contacts=contacts,payments={},receipts={},updated=TODAY.timestamp())
        self.d=ci.Directory(data,TODAY,{k:{'name':'СекретныйМастер'} for k in self.labels})

    def call(self,name,**args):
        response=ag.execute('analyze_'+name,args,yc=self.yc,d=self.d,labels=self.labels,limit=60)
        out=json.dumps(response,ensure_ascii=False,allow_nan=False)
        for marker in ('Секрет','4578','8899776655','https://'):
            self.assertNotIn(marker,out)
        return response

    def test_cohort_windows_and_payments(self):
        self.history([(1,901,104,1,500),(1,901,104,1,500),(1,902,74,1,1000),(1,901,50,1,1000),
                      (2,901,104,1,2000),(3,902,30,1,2000),(3,902,-1,0,2000),
                      (0,901,72,1,800),(4,901,160,1,100),(4,901,22,1,600)])
        self.d.data['receipts']={'1':[45010,None]}
        self.d.data['payments']={str(i):1 for i in range(2,6)}
        rep=self.call('guest_loyalty',**SPAN)
        self.assertEqual(rep['unlinked_salon_visits'],1)
        self.assertEqual(rep['salon']['new_guests'],3)
        self.assertEqual(rep['salon']['mean_services_rub'],2333.33)
        self.assertEqual(rep['salon']['unconfirmed_full_payments'],1)
        self.assertIsNone(rep['salon']['mean_paid_ltv_rub'])
        m1=rep['by_master']['М1']
        self.assertEqual(m1['mean_paid_ltv_rub'],2475.05)
        self.assertEqual(m1['retention']['within_30_days'],dict(eligible=2,returned=1,returned_pct=50,
                                    same_master=0,same_master_pct=0,mean_paid_ltv_rub=1975.05))
        self.assertEqual(m1['retention']['within_60_days']['same_master'],1)
        self.assertEqual(m1['retention']['within_60_days']['mean_paid_ltv_rub'],2475.05)
        self.assertEqual(m1['retention']['within_90_days']['eligible'],2)
        self.assertIsNone(rep['by_master']['М2']['retention']['within_30_days']['returned_pct'])

    def test_ambiguous_visit_day(self):
        self.history([(1,901,91,1,500),(1,902,91,1,500),(1,902,3,1,500)])
        rep=self.call('guest_loyalty',**SPAN,staff_code='М2')
        self.assertEqual(rep['unassigned_first_master'],1)
        self.assertEqual(rep['by_master']['М2']['new_guests'],0)
        self.assertEqual(self.call('guest_flow',**SPAN)['ambiguous_salon_transitions'],1)

    def test_merged_identity_and_missing_later_receipt(self):
        self.history([(1,901,91,1,1000),(2,902,60,1,700)])
        data=self.d.data
        data['contacts']['2']=data['contacts']['1']
        data['receipts']={'1':[100000,None],'2':[None,None]}
        self.d=ci.Directory(data,TODAY,self.d.staff)
        result=self.call('guest_loyalty',**SPAN)['salon']
        self.assertEqual(result['new_guests'],1)
        self.assertIsNone(result['mean_paid_ltv_rub'])
        self.assertEqual(result['retention']['within_30_days']['mean_paid_ltv_rub'],1000)
        self.assertEqual(result['retention']['within_60_days']['returned'],1)
        self.assertIsNone(result['retention']['within_60_days']['mean_paid_ltv_rub'])

    def test_flow_transfers_and_current_risk(self):
        self.history([(1,901,90,1,500),(1,901,60,1,500),(1,902,16,1,500),
                      (2,901,60,1,500),(3,901,30,1,500),(4,901,100,1,500),(4,901,-2,0,500),
                      (5,901,90,1,500),(5,901,2,0,500),(6,901,45,1,500),(6,901,30,1,500),
                      (6,901,15,1,500),(7,901,40,1,500),(7,901,25,1,500),(7,901,10,1,500)])
        rep=self.call('guest_flow',**SPAN)
        self.assertEqual(rep['changes_from_to'],{'М1':{'М2':1}})
        self.assertEqual(rep['former_primary_to'],rep['changes_from_to'])
        self.assertEqual(rep['risk_by_last_master']['М1'],dict(booked=1,check=1,risk=1,lost=1,
                                                             overdue_cycle=1,due_14d=1,active=2))

    def test_guard_parameters_and_freshness(self):
        self.history([(1,901,45,1,900)])
        for args in ({'staff_code':'М3'},{'phone':'8899776655'}):
            with self.assertRaises(ag.Clarify):
                self.call('guest_flow',**SPAN,**args)
        with self.assertRaises(ag.Clarify):
            self.call('reviews',days=True)
        self.d.data['updated']-=901
        self.assertIn('error',self.call('guest_loyalty',**SPAN))
        self.yc.company_id=0
        with self.assertRaises(PermissionError):
            self.call('guest_flow',**SPAN)

    def test_visit_quality_and_duration(self):
        def visit(i,**overrides):
            return dict(dict(id=i,staff_id=901,date='2026-12-15 10:00',attendance=1,length=1800,
                             services=[dict(title='Мужская стрижка',cost='1200.55')]),**overrides)
        data=[visit(1),visit(2,attendance=-1),visit(3,is_deleted='true'),visit(4,visit_attendance=-1),
              visit(5,services=[dict(title='Секрет',cost=750)]),
              visit(6,services=[dict(title='Укладка',cost=600),dict(title='Стрижка',cost=1200)]),
              visit(7,length=0),visit(8,date='2026-12-17 20:00'),visit(9,staff_id=902)]
        with patch.object(ci,'_pages',return_value=data):
            rep=self.call('visit_quality',start_date='2026-12-01',end_date='2026-12-17',staff_code='М1')
            with self.assertRaises(ag.Clarify):
                self.call('visit_quality',**SPAN)
        total=rep['summary']
        self.assertEqual([total[k] for k in ('attended','no_shows','deleted_seen','unclosed_or_conflicting',
                                             'no_show_pct','measured_visits','minutes')],[4,1,1,1,20,3,90])
        self.assertEqual(total['services_rub'],3750.55)
        self.assertEqual(len(rep['single_service']),1)
        self.assertEqual(rep['single_service'][0]['gross_per_hour_rub'],2401.1)

    def test_ads_from_real_aggregator(self):
        self.history([(1,901,2,1,1000)])
        end=TODAY.date()-DAY
        rows=[dict(id=1,client={'id':1},date=str(end-DAY)+' 10:00',attendance=1,paid_full=1,
                   services=[dict(title='Секрет',cost=1000)],
                   from_url=ad.TARGET+'?utm_medium=cpc&utm_campaign=maya_local&utm_source=vk&utm_content=ad_8899776655')]
        prepared=ad.collect(self.d,rows,end)
        stats={'vk':('ok',{('8899776655',end):(21,20010)}),'direct':('missing',{})}
        period=ad.measure(prepared,stats,end-27*DAY,end)
        period['inquiries']=dict(total=3,booked=1,ads=[dict(id='8899776655',total=2,booked=1)])
        report=dict(period=period,lifetime=ad.lifetime(prepared,end,False))
        with patch.object(ad,'last',return_value=(TODAY.timestamp(),report)):
            rep=self.call('ad_performance')
            vk=rep['channels']['vk']['ads'][0]
            self.assertEqual((vk['sales_rub'],vk['cac_rub'],vk['roas_pct'],vk['code']),(1000,200.1,499.8,'VK-1'))
            self.assertEqual(vk['by_origin']['link']['paid'],1)
            self.assertEqual(vk['inquiries']['booked_pct'],50)
            self.assertEqual(rep['channels']['vk']['inquiries']['booked_pct'],33.3)
            self.assertNotIn('spend_rub',rep['channels']['direct']['totals'])
            life=self.call('ad_performance',period='lifetime',source='vk')
            self.assertTrue(life['partial_history'])
            self.assertNotIn('roas_pct',life['channels']['vk']['totals'])
            self.assertNotIn('direct',life['channels'])

    def test_yesterday_and_empty_ads(self):
        with patch.object(ad,'last',return_value=(None,None)):
            self.assertIn('error',self.call('ad_performance'))
        src=dict(source='direct',state='ok',spend=0,roas=99999,paid=1)
        report=dict(yesterday=dict(start='2026-12-16',end='2026-12-16',channels=[src]))
        with patch.object(ad,'last',return_value=(TODAY.timestamp()-1200,report)):
            rep=self.call('ad_performance',period='yesterday')
            self.assertEqual(rep['state'],'cached')
            self.assertIsNone(rep['channels']['direct']['totals']['roas_pct'])
            self.assertNotIn('inquiries',rep['channels']['direct'])

    def test_ads_suggestions_and_incomplete_data(self):
        src=dict(source='direct',state='ok',ads=[dict(id='Секрет'),dict(id='8899776655')])
        report=dict(period=dict(start='2026-11-19',end='2026-12-16',channels=[src]),
                    moves=[dict(source='direct',donor='Секрет',recipient='8899776655',
                                old=75000,target=36000,test=61500)])
        with patch.object(ad,'last',return_value=(TODAY.timestamp(),report)):
            move=self.call('ad_performance')['suggested_moves'][0]
            self.assertEqual((move['donor'],move['recipient'],move['suggested_test_rub']),('ЯД-1','ЯД-2',615))
            src.update(unknown=1,roas=476,paid=1)
            rep=self.call('ad_performance')
            self.assertEqual(rep['suggested_moves'],[])
            self.assertIsNone(rep['channels']['direct']['totals']['roas_pct'])
            report['period']['end']='2026-12-12'
            self.assertIn('error',self.call('ad_performance'))

    def test_reviews_only_aggregate(self):
        rows=[dict(source='yandex',rating=2,review_text='СекретноеИмя, долго ждал 8899776655'),
              dict(source='2gis',rating=5,review_text='Хорошая стрижка!')]
        with patch.object(ag,'_review_rows',return_value=rows):
            rep=self.call('reviews')
            self.assertEqual((rep['avg_rating'],rep['positive_count'],rep['negative_count']),(3.5,1,1))
            self.assertNotIn('negative_excerpts',rep)
        with patch.object(ag,'_review_rows',side_effect=sqlite3.OperationalError()):
            self.assertIn('error',self.call('reviews'))

    def test_reviews_sql_only_selected_sources_and_dates(self):
        import database
        db=sqlite3.connect(':memory:')
        db.execute('CREATE TABLE external_reviews(source, rating, review_text, published_at, imported_at)')
        db.executemany('INSERT INTO external_reviews VALUES(?,?,?,?,?)',[
            ('yandex',4,'СекретноеИмя','2026-11-17','2026-12-12'),
            ('2gis',2,'Секрет долго ждал','','2026-11-18'),
            ('vk',5,'Секрет','2026-12-15','2026-12-16'),
            ('yandex',5,'Секрет','2026-12-18','2026-12-19')])
        db.execute('PRAGMA query_only=1')
        with patch.object(database,'DB_PATH','synthetic.sqlite'),patch.object(sqlite3,'connect',return_value=db) as connect:
            result=self.call('reviews',days=30)
            self.assertIn('?mode=ro',connect.call_args.args[0])
            self.assertEqual((result['reviews_count'],result['avg_rating'],result['dated_by_import']),(1,2,1))
            self.assertEqual(result['themes'][0]['theme'],'ожидание')

