"""Isolated reporting examples. No advertising account or customer data required."""
import json
import unittest
from datetime import datetime
from unittest.mock import patch

import test_club_acceptance as base
base._ensure_test_config()
import ad_performance as ads


NOW = datetime(2026, 12, 17, 10, tzinfo=ads.ci.TZ)
END = NOW.date() - ads.DAY
START = END - 27*ads.DAY
SITE = 'https://malesthetic.pro/?utm_source=yandex&utm_medium=cpc&utm_campaign=maya_local&utm_content=ad_19'
VK = ads.TARGET + '?utm_source=vk&utm_medium=cpc&utm_campaign=maya_local&utm_content=ad_17'


def record(rid, cid, url='', amount=2000, days=0, paid=1, attendance=1):
    day = END - ads.DAY*days
    return dict(id=rid, client={'id':cid}, date=f'{day} 11:00', attendance=attendance, paid_full=paid,
                from_url=url, services=[{'title':'Стрижка','cost':amount}])


def report(records, vk=None, direct=None):
    events=[[r['id'],r['client']['id'],1,r['date'],1,60,1] for r in records if ads.ci.attended(r)]
    contacts={str(r['client']['id']):['Тест','',''] for r in records}
    data=dict(contacts=contacts, events=events, updated=NOW.timestamp())
    d=ads.ci.Directory(data,NOW,{1:{'name':'Мастер'}})
    stats={'vk':vk or ('ok',{}), 'direct':direct or ('ok',{})}
    return ads.measure(ads.collect(d,records,END),stats,START,END)


class AdResults(unittest.TestCase):
    def test_external_landing_page_requires_the_markers(self):
        self.assertEqual(ads.tag(SITE),('direct','19'))
        self.assertEqual(ads.tag(SITE.replace('=yandex','=vk')),('vk','19'))
        for url in ('https://malesthetic.pro/', 'https://vk.ru/ma13sthetic',
                    SITE.replace('.pro/', '.pro.other/'), SITE.replace('.pro/', '.pro/app/'),
                    SITE.replace('https:', 'http:'), SITE.replace('maya_local', 'organic'),
                    SITE+'&utm_campaign=maya_local', SITE+'&utm_content=ad_18',
                    SITE.replace('ad_19','ad_{ad_id}')):
            self.assertIsNone(ads.tag(url))

    def test_visits_sales_and_repeats_are_not_double_counted(self):
        records=[record(1,1,VK,1200,2), record(2,1,VK,800,2), record(3,1,amount=1700),
                 record(4,2,SITE,1500), record(5,3,amount=5000),
                 record(6,4,SITE,paid=0), record(7,5,SITE,attendance=0),
                 record(8,6,SITE,attendance=-1)]
        data=report(records,('ok',{('17',END-ads.DAY*2):(31,40000)}),('ok',{('19',END):(12,60000)}))
        self.assertEqual(data['summary'],dict(bookings=5,attended=3,paid=2,unknown=1,new=2,
            sales=350000,spend=100000,clicks=43,returns=1,repeaters=1,returnSales=170000,
            cac=50000,balance=250000,roas=350.0))
        self.assertEqual(data['overall']['sales'],1020000)
        self.assertEqual(len(data['adSeries']),28)
        self.assertEqual(data['adSeries'][-1],dict(day=str(END),sales=150000,spend=60000))
        self.assertEqual(data['adSeries'][-2],dict(day=str(END-ads.DAY),sales=None,spend=0))
        self.assertEqual(data['adSeries'][-3]['sales'],200000)
        self.assertEqual(data['channels'][0]['ads'][0]['roas'],500.0)
        self.assertEqual(data['channels'][1]['attended'],2)
        self.assertNotIn(SITE,json.dumps(data))

    def test_provider_unavailable_keeps_attributed_sales(self):
        data=report([record(1,1,VK)],('ok',{('17',END):(40,1000)}),('pending',{}))
        self.assertEqual(data['summary']['sales'],200000)
        self.assertEqual(data['channels'][0]['spend'],1000)
        for key in ('clicks','spend','roas','cac','balance'):
            self.assertIsNone(data['summary'][key])
        self.assertTrue(all(day['spend'] is None for day in data['adSeries']))
        self.assertEqual(data['adSeries'][-1]['sales'],200000)

    def test_no_attribution_is_not_negative_return(self):
        data=report([record(1,1)],('ok',{('17',END):(14,30000)}))
        self.assertEqual(data['summary']['spend'],30000)
        self.assertEqual(data['summary']['bookings'],0)
        for field in ('sales','roas','cac','balance'):
            self.assertIsNone(data['summary'][field])
        self.assertEqual(ads.advice(data,dict(people=[{}],missing=0)),[])
        self.assertEqual(data['channels'][0]['ads'][0]['signal'],'check_link')
        mixed=report([record(1,1,VK)],('ok',{('17',END):(16,15000)}),('ok',{('19',END):(12,27000)}))
        self.assertEqual(mixed['channels'][0]['balance'],185000)
        self.assertIsNone(mixed['channels'][1]['balance'])
        self.assertIsNone(mixed['summary']['balance'])
        self.assertIsNone(mixed['summary']['roas'])

    def test_zero_spend_does_not_imply_a_free_acquisition(self):
        data=report([record(1,1,SITE)])
        self.assertEqual(data['summary']['spend'],0)
        self.assertEqual(data['summary']['new'],1)
        self.assertIsNone(data['summary']['cac'])
        self.assertIsNone(data['summary']['roas'])

    def test_old_cache_cannot_mix_salon_and_advertising_totals(self):
        with patch.object(ads.db,'_db') as db, patch('pii_crypto.decrypt',return_value='{"period":{"series":[12345]}}'):
            db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value=(1,'fixture')
            self.assertEqual(ads.last(NOW),(None,None))
