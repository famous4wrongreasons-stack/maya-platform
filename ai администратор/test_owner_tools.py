"""Offline tests of native MAYA CEO tools. No CRM, API or actual users."""
import json
import sqlite3
import unittest
from contextlib import nullcontext
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_club_acceptance as base
base._ensure_test_config()

import app_consent
import club_insights as ci
import database
import owner_tools as tools

NOW = datetime(2026, 12, 16, 13, 24, tzinfo=ci.TZ)
MONTH = dict(start_date='2026-12-01', end_date='2026-12-31')
FINANCE = 'get_finance_report'
VISITS = 'compare_visit_metrics'
SHIFTS = 'get_staff_shifts_and_windows'
DAY = 'get_today_live_status'
FORECAST = 'get_month_forecast'
APP = 'get_app_audience_and_consents'
MARKET = 'get_market_and_ads_summary'
PRIVATE = 'Проверочный Секретов'


def crm_booking(rid, when, **changes):
    return dict(dict(id=rid, client={'name':PRIVATE}, staff_id=101, datetime=when,
                     attendance=0, length=3600, services=[{'title':'Стрижка'}]), **changes)


class Tools(unittest.TestCase):
    def setUp(self):
        self.staff = {101: {'name': PRIVATE}, 102: {'name': PRIVATE}}
        self.labels = {101:'М1', 102:'М2'}
        self.events = []
        self.add('2022-01-01 11:00', cid=3)
        self.add('2025-12-01 10:00')
        self.add('2025-12-16 13:24', cid=2)
        self.add('2025-12-16 13:25', cid=2)
        self.add('2026-12-01 14:00', cid=2)
        self.add('2026-12-02 14:00', cid=2)
        self.add('2026-12-16 13:24', cid=4, amount=4000)
        self.add('2026-12-16 13:25', cid=5, sid=102, done=0)
        self.add('2027-01-01 14:00', cid=6, done=0)
        self.reset_directory()
        self.yc = SimpleNamespace(company_id=ci.BRANCH, _get=Mock(), get_staff_schedule=Mock())
        self.records([])
        self.yc.get_staff_schedule.return_value = [
            {'date':'2026-12-16','is_working':True,'slots':[{'from':'10:00','to':'18:00'}]},
            {'date':'2026-12-17','is_working':True,'slots':[{'from':'11:00','to':'17:00'}]},
            {'date':'2026-12-18','is_working':False,'slots':[]}]
        self.finance = dict(total_revenue=12340, service_revenue=10000, goods_revenue=2000,
                            certificate_revenue=40, abonement_revenue=300, hired_salary_total=3500,
                            by_staff_id={101: dict(gross=3000, salary=3000, is_owner=True, name=PRIVATE),
                                         102: dict(gross=7000, salary=3500, name=PRIVATE)},
                            records_in_window=[dict(client=PRIVATE)])

    def add(self, when, *, cid=1, sid=101, done=1, amount=1000):
        self.events.append([len(self.events)+1, cid, sid, when, done, 60, amount])

    def reset_directory(self):
        self.d = ci.Directory(dict(branch=ci.BRANCH, events=self.events, updated=NOW.timestamp(),
                                   contacts={str(i):[PRIVATE, '', ''] for i in range(1,11)},
                                   payments={str(e[0]):1 for e in self.events}), NOW, self.staff)

    def records(self, rows):
        self.yc._get.return_value = dict(success=True, data=rows, meta={'total_count':len(rows)})

    def call(self, name, **args):
        result = tools.execute(name, args, d=self.d, labels=self.labels, limit=120, yc=self.yc)
        public = {k:v for k,v in result.items() if not k.startswith('_')}
        self.assertNotIn(PRIVATE, json.dumps(public, ensure_ascii=False, allow_nan=False))
        return result

    def test_schema_and_scope(self):
        by_name = {t['function']['name']:t['function']['parameters'] for t in tools.TOOLS}
        self.assertEqual(set(by_name), {FINANCE, VISITS, DAY, FORECAST, SHIFTS, APP, MARKET, 'get_service_prices'})
        for schema in by_name.values():
            self.assertFalse(schema['additionalProperties'])
            self.assertTrue(set(schema['required']) <= set(schema['properties']))
        self.d.data['branch'] = 99
        with self.assertRaises(PermissionError):
            self.call(FORECAST)
        self.d.data['branch'] = ci.BRANCH
        self.yc.company_id = 99
        with self.assertRaises(PermissionError):
            self.call(DAY)
        self.yc.company_id = ci.BRANCH
        self.labels[101] = PRIVATE
        with self.assertRaises(PermissionError):
            self.call(SHIFTS, date_from='2026-12-15', date_to='2026-12-16')

    def test_invalid_calls_have_no_side_effects(self):
        wrong = [
            ('send', {}), (FORECAST, {'company_id':ci.BRANCH}), (DAY, {'date':'20251216'}),
            (FINANCE, {}), (FINANCE, dict(MONTH, include_payroll=1)),
            (FINANCE, dict(MONTH, start_date='2026-10-01')),
            (VISITS, dict(MONTH, staff_code='М9')), (VISITS, dict(MONTH, weekday=True)),
            (VISITS, dict(MONTH, hour_from=17, hour_to=15)),
            (VISITS, dict(MONTH, start_date='2026-12-33')),
            (VISITS, dict(MONTH, end_date='2027-01-01')), (VISITS, dict(MONTH, compare_to='week')),
            (SHIFTS, dict(date_from='2026-12-14', date_to='2026-12-28')),
        ]
        for name, args in wrong:
            with self.subTest(name=name, args=args), self.assertRaises(tools.Clarify):
                self.call(name, **args)
        self.yc._get.assert_not_called()
        self.yc.get_staff_schedule.assert_not_called()

    def test_finance(self):
        with patch('club_api.calculate_period_finance', return_value=self.finance) as calc:
            report = self.call(FINANCE, **MONTH)
            calc.assert_called_once_with(self.yc, '2026-12-01', '2026-12-16', now_dt=NOW)
            self.assertEqual(report['revenue_after_hired_payroll'], 8840)
            self.assertEqual(report['by_master']['М2']['accrued'], 3500)
            self.assertTrue(report['by_master']['М1']['owner'])
            for field in ('total_revenue','service_revenue','goods_revenue','certificate_revenue','abonement_revenue'):
                self.assertEqual(report[field], self.finance[field])
            self.assertNotIn('by_master', self.call(FINANCE, **MONTH, include_payroll=False))
            one = self.call(FINANCE, **MONTH, staff_code='M2', include_payroll=False)
            self.assertEqual(one['by_master'], {'М2':dict(service_revenue=7000)})
            self.assertNotIn('total_revenue', one)
            self.finance['unassigned_service_gross'] = 100
            self.assertNotIn('revenue_after_hired_payroll', self.call(FINANCE, **MONTH))
            self.finance['service_issue'] = 'refund'
            with self.assertRaises(tools.Clarify):
                self.call(FINANCE, **MONTH)
            self.finance['records_in_window'] = [dict(company_id=111)]
            with self.assertRaises(PermissionError):
                self.call(DAY)

    def test_equal_windows_across_february_29(self):
        report = self.call(VISITS, start_date='2024-02-01',end_date='2024-02-29',compare_to='year')
        self.assertEqual(report['baseline']['start_date'], '2023-01-31')
        self.assertEqual(report['baseline']['end_date'], '2023-02-28')
        self.assertIn('високосного', str(report['notes']))
        self.assertIsNone(report['last_day_cutoff_msk'])

    def test_aligned_comparison(self):
        report = self.call(VISITS, **MONTH, compare_to='year', group_by_master=True)
        self.assertEqual(report['last_day_cutoff_msk'], '13:24')
        before, after = report['baseline'], report['current']
        self.assertEqual((before['start_date'], before['end_date']), ('2025-12-01', '2025-12-16'))
        self.assertEqual((before['visits'], after['visits']), (2, 3))
        self.assertEqual((after['services_rub'], after['average_check_rub']), (6000, 2000))
        self.assertEqual((after['unique_guests'], after['new_guests'], after['returning_guests']), (2,1,1))
        self.assertEqual(after['by_master']['М2']['visits'], 0)
        self.assertIsNone(after['by_master']['М2']['average_check_rub'])
        self.assertIn('+50,0%', report['_card'])
        filtered = self.call(VISITS, **MONTH, staff_code='М1', weekday=3, hour_from=14, hour_to=15)
        self.assertEqual((filtered['baseline']['start_date'], filtered['baseline']['end_date']),
                         ('2026-11-15', '2026-11-30'))
        self.assertEqual(filtered['current']['visits'], 1)

    def test_incomplete_and_duplicate_history(self):
        self.d.data['contacts'] = {}
        self.d.data['payments'] = {}
        report = self.call(VISITS, **MONTH, compare_to='year')
        self.assertIsNone(report['current']['paid_services_rub'])
        self.assertIsNone(report['current']['unique_guests'])
        self.assertEqual(report['current']['visits'], 3)
        with self.assertRaises(tools.Clarify):
            self.call(VISITS, start_date='2022-02-01', end_date='2022-02-02', compare_to='year')
        self.events.append(self.events[0])
        with self.assertRaises(tools.Clarify):
            self.call(VISITS, **MONTH)


    def test_day(self):
        rows = [
            crm_booking(1, '2026-12-16 10:00', attendance=1, paid_full=0),
            crm_booking(2, '2026-12-16 11:00'),
            crm_booking(3, '2026-12-16 12:25'),
            crm_booking(4, '2026-12-16 14:30', staff_id=102),
            crm_booking(5, '2026-12-16 16:00', attendance=-1),
            crm_booking(6, '2026-12-16 17:00', services=[{'title':'Технический перерыв'}]),
        ]
        self.finance['records_in_window'] = rows
        with patch('club_api.calculate_period_finance', return_value=self.finance):
            report = self.call(DAY)
        self.assertEqual(report['paid_cash_rub'], 12340)
        self.assertEqual(report['total'], dict(completed=1, upcoming=1, in_progress=1, overdue_unclosed=1,
                                                unpaid_completed=1, payment_unknown=0, visits=4))
        self.assertEqual(report['by_master']['М2']['upcoming'], 1)
        self.assertEqual(report['by_master']['М1']['shifts'], ['10:00–18:00'])
        self.yc._get.assert_not_called()
        self.records(rows)
        with patch('club_api.calculate_period_finance', side_effect=RuntimeError(PRIVATE)):
            report = self.call(DAY)
        self.assertIsNone(report['paid_cash_rub'])
        self.assertEqual(report['total']['visits'], 4)
        with self.assertRaises(tools.Clarify):
            self.call(DAY, date='2026-12-17')

    def test_windows(self):
        self.records([
            crm_booking(1, '2026-12-16 13:00'),
            crm_booking(2, '2026-12-16 15:00', services=[]),
            crm_booking(3, '2026-12-16 17:00', deleted=1),
            crm_booking(4, '2026-12-17 12:00', length=0),
        ])
        args = dict(staff_code='М1', date_from='2026-12-16', date_to='2026-12-29')
        report = self.call(SHIFTS, **args)['by_master']
        self.assertEqual(list(report), ['М1'])
        days = report['М1']
        self.assertEqual(len(days), 14)
        self.assertEqual(days['2026-12-16']['free'], ['14:00–15:00','16:00–18:00'])
        self.assertIsNone(days['2026-12-17']['free'])
        self.assertEqual(days['2026-12-18']['shifts'], [])
        self.assertIsNone(days['2026-12-19']['shifts'])
        self.yc.get_staff_schedule.assert_called_once_with(101, '2026-12-16', '2026-12-29', fresh=True)
        self.yc.get_staff_schedule.side_effect = RuntimeError(PRIVATE)
        self.assertIsNone(self.call(SHIFTS, **args)['by_master']['М1']['2026-12-16']['shifts'])

    def test_bad_schedule_does_not_offer_time(self):
        rows = self.yc.get_staff_schedule.return_value
        rows[0]['is_working'] = '0'
        rows[1]['slots'][0]['from'] = 'broken'
        rows[2]['is_working'] = '1'
        rows[2]['slots'] = [{'from':'13:00','to':'16:00'}]
        days = self.call(SHIFTS, date_from='2026-12-16', date_to='2026-12-18')['by_master']['М1']
        self.assertEqual(days['2026-12-16']['free'], [])
        self.assertIsNone(days['2026-12-17']['free'])
        self.assertEqual(days['2026-12-18']['free'], ['13:00–16:00'])

    def test_forecast(self):
        for day in ('01','15','29'):
            self.add('2026-11-' + day + ' 12:00', cid=7)
        self.add('2026-11-16 10:00', cid=8)
        self.add('2026-10-30 10:00', cid=8)
        self.add('2026-10-18 11:00', cid=9)
        self.add('2026-10-17 11:00', cid=10)
        self.reset_directory()
        report = self.call(FORECAST)
        self.assertEqual(report['actual']['visits'], 3)
        self.assertEqual(report['booked']['visits'], 1)
        self.assertEqual(report['actual_plus_booked']['services_rub'], 7000)
        self.assertEqual(report['prior_to_date']['visits'], 2)
        self.assertEqual(report['prior_rest']['visits'], 1)
        self.assertEqual(report['projected_month_end']['services_rub'], 9000)
        waiting = report['no_visit_this_month_or_future_booking']
        self.assertEqual(waiting['risk_30_59'], 2)
        self.assertEqual(waiting['due_by_cycle'], 1)
        self.assertEqual(waiting['risk_repeat_guests'], 1)
        self.assertEqual(waiting['regulars_due_or_at_risk'], 2)
        self.assertEqual(report['prior_month']['services_rub'], 3000)

    def test_forecast_incomplete(self):
        self.events[:] = [e for e in self.events if e[3].startswith('2026-12')]
        self.reset_directory()
        report = self.call(FORECAST)
        self.assertIsNone(report['projected_month_end']['services_rub'])
        self.assertIsNone(report['prior_to_date'])

    def test_audience(self):
        c = sqlite3.connect(':memory:')
        self.addCleanup(c.close)
        c.row_factory = sqlite3.Row
        c.executescript("""
            CREATE TABLE clients(id INTEGER PRIMARY KEY, phone_hash TEXT, telegram_chat_id INTEGER);
            INSERT INTO clients VALUES(1, 'hash1', 7),(2, 'hash2', -2),(3, '', 8);
            CREATE TABLE web_sessions(chat_id INTEGER, phone_hash TEXT, revoked INTEGER, expires_at TEXT);
            INSERT INTO web_sessions VALUES(7,'hash1',0,'2027-01-01'),(7,'hash1',0,'2027-01-02'),
                (8,'hash3',1,'2027-01-01'),(-2,'hash2',0,'2026-12-01'),
                (NULL,'hash1',0,'2027-01-01'),(NULL,'hash4',0,'2027-01-01');
            CREATE TABLE consents(id INTEGER PRIMARY KEY, client_id INTEGER, consent_version TEXT, consent_given INTEGER);
            CREATE TABLE notify_prefs(client_id INTEGER, prefs TEXT);
            CREATE TABLE maya_stops(fingerprint TEXT);
            INSERT INTO maya_stops VALUES('hash1');
        """)
        with patch.object(database, '_db', return_value=nullcontext(c)):
            app_consent.install(database)
            for cid in (1,2):
                c.execute('INSERT INTO consents VALUES(NULL,?,?,1)', (cid, database.CONSENT_VERSION))
                for name, version in app_consent.VERSIONS.items():
                    row = c.execute('INSERT INTO app_consent_events VALUES(NULL,?,?,1,?,?,?,?)',
                                    (cid,name,version,'2026-12-10',PRIVATE,PRIVATE))
                    c.execute('INSERT INTO maya_consent_context VALUES(?,?,?)',
                              (row.lastrowid,'hash'+str(cid),PRIVATE))
            c.execute("INSERT INTO app_consent_events VALUES(NULL,2,'account',0,?,?,?,?)",
                      (app_consent.VERSIONS['account'],'2026-12-13',PRIVATE,PRIVATE))
            c.execute("INSERT INTO app_consent_events VALUES(NULL,1,'whatsapp',0,?,?,?,?)",
                      (app_consent.VERSIONS['whatsapp'],'2026-12-14',PRIVATE,PRIVATE))
            c.execute('PRAGMA query_only = 1')
            report = self.call(APP)
            self.assertEqual(report['client_cards'], 3)
            self.assertEqual(report['pwa_signed_in'], 2)
            self.assertEqual(report['active_sessions'], 4)
            self.assertEqual(report['pdn'], 1)
            self.assertEqual(report['marketing_consents'], dict(app_and_push=1, telegram=1, whatsapp=0, sms=None, max=None))
            self.assertEqual(report['app_after_opt_outs'], 0)

    @patch('competitor_prices.verified_haircuts', return_value=[])
    @patch('competitor_prices.prefetch_haircuts')
    def test_market_and_ads(self, prefetch, rates):
        snapshot = dict(observed_at=datetime.fromtimestamp(NOW.timestamp()).isoformat(),
                        status='ok', summary=dict(competitors_scanned=10, market_median_haircut_price_rub=900),
                        leaders=[dict(branch_id='12345',name=PRIVATE,haircut_price_from_rub=850,reviews_count=43)],
                        review_themes=[dict(theme=PRIVATE,negative=4),dict(theme='цена',negative=2)])
        period = dict(start='2026-12-15', end='2026-12-15', summary={'attended':2,'unknown':PRIVATE},
                      channels=[dict(source='vk',paid=1,ads=[PRIVATE]),dict(source='direct',spend=70)])
        with patch('market_intelligence.market_snapshot',return_value=snapshot), \
             patch('ad_performance.last',return_value=(NOW.timestamp(), dict(yesterday=period,period=period))):
            report = self.call(MARKET)
            self.assertEqual(report['market']['negative_mentions'], {'цена':2})
            self.assertEqual(report['market']['leaders'][0]['code'], 'К1')
            self.assertNotIn('850',str(report['market']))
            self.assertNotIn('900',str(report['market']))
            self.assertEqual(report['competitor_haircuts']['state'],'unavailable')
            self.assertEqual(report['_sources'][0]['url'], 'https://2gis.ru/stavropol/firm/12345')
            period = report['ad_performance']['period']
            self.assertEqual(period['summary']['attended'], 2)
            self.assertIsNone(period['summary']['unknown'])
            self.assertEqual(period['by_source']['direct']['spend'], 0.70)  # 70 коп.
            self.assertEqual(report['ad_performance']['currency'], 'RUB')
        with patch('market_intelligence.market_snapshot',side_effect=Exception(PRIVATE)), \
             patch('ad_performance.last',return_value=(None,None)):
            report = self.call(MARKET)
        self.assertEqual(report['market']['state'], 'unavailable')
        self.assertEqual(report['ad_performance']['state'], 'unavailable')

