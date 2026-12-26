"""Synthetic salon. No network, CRM, user profiles or real credentials."""
import json
import unittest
from contextlib import nullcontext
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_club_acceptance as base
base._ensure_test_config()
import advisor_operations as ops
import club_api as api
import club_insights as ci

TODAY, TOMORROW = '2026-12-17', '2026-12-18'
NOW = datetime(2026, 12, 17, 12, 0, tzinfo=ci.TZ)
OWNER, SECOND, THIRD, ADMIN = 99131, 99132, 99133, 99134
LABELS = {OWNER: 'М1', SECOND: 'М2', THIRD: 'М3'}
SERVICE = 'Мужская стрижка'
PRIVATE = 'Тест Секретов'
INCOME = 'get_owner_income'
PLAN = 'get_capacity_plan'
STARTS = 'get_service_starts'
MODEL = 'model_unit_economics'


def shift(day, *slots):
    return dict(date=day, is_working=bool(slots), slots=[{'from': s, 'to': e} for s, e in slots])


def record(n, hm, **kwargs):
    return dict(dict(id=n, datetime=TOMORROW + ' ' + hm, length=3600, staff_id=OWNER,
                     attendance=0, client={'name': PRIVATE}, services=[dict(title=SERVICE)]), **kwargs)


def payment(n, staff, amount, kind='service'):
    return dict(id=n, master=dict(id=staff, name=PRIVATE), date=TODAY, amount=amount, sold_item_type=kind)


class Operations(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        catalog = [dict(id=s, name=PRIVATE, rank='test') for s in LABELS]
        patch.multiple(api, CLUB_MASTERS_CATALOG=catalog, CLUB_MASTER_IDS=tuple(LABELS),
                       CLUB_MASTER_BY_ID={row['id']: row for row in catalog}).start()
        patch.multiple(api.business_rules, OWNER_STAFF_ID=OWNER,
                       MASTER_SALARY_DEFAULT=0.5, MASTER_SALARY_PCT={SECOND: 0.6}).start()
        patch.object(api.database, 'list_salary_payout_confirmations', return_value={}).start()
        patch.object(api.database, 'get_salary_payout_confirmation', return_value=None).start()
        self.db = Mock()
        self.rates = self.db.execute.return_value.fetchall
        self.rates.return_value = [(ADMIN, 2500), (ADMIN, 2500)]
        patch.object(api.database, '_db', return_value=nullcontext(self.db)).start()
        self.d = SimpleNamespace(now=NOW, day=NOW.date(), data={'branch': ci.BRANCH}, staff=LABELS)
        self.records = []
        self.payments = [payment(1, OWNER, 2600), payment(2, SECOND, 3000), payment(3, THIRD, 4000),
                       payment(4, SECOND, 10000, 'goods_transaction')]
        self.shifts = {ADMIN: [shift(TODAY, ('10:30', '11:30'), ('14:00', '19:00'))],
                     OWNER: [shift(TOMORROW, ('10:00', '13:00'), ('14:00', '16:00'))],
                     SECOND: [shift(TOMORROW, ('10:00', '15:00'))], THIRD: [shift(TOMORROW)]}
        self.prices = {sid: 2000 for sid in LABELS}
        self.yc = SimpleNamespace(company_id=ci.BRANCH,
                _get=Mock(side_effect=self.get),
                get_staff_schedule=Mock(side_effect=lambda sid, *a, **kw:self.shifts[sid]),
                _fetch_services=Mock(return_value=[dict(id=889, title=SERVICE, duration=3600)]))

    def get(self, path, params=None):
        if path.startswith(('records/', 'transactions/')):
            rows = self.records if path.startswith('records/') else self.payments
            return dict(success=True, data=rows, meta={'total_count': len(rows)})
        if path.startswith('book_services/'):
            price = self.prices[params['staff_id']]
            return dict(success=True, data=dict(services=[dict(title=SERVICE, price_min=price, price_max=price)]))
        if path.startswith('schedule/'):
            return dict(success=True, data=self.shifts[int(path.split('/')[2])])
        if path.startswith('book_times/'):
            return dict(success=True, data=[dict(time=h) for h in ['10:00', '11:00', '12:30', '14:00', '15:30']])
        self.fail('Unexpected route')

    def call(self, name, **args):
        if name in (INCOME, PLAN):
            default = TODAY if name == INCOME else TOMORROW
            args = dict(dict(start_date=default, end_date=default), **args)
        data = ops.execute(name, args, yc=self.yc, d=self.d, labels=LABELS, limit=60, price_cache={})
        text = json.dumps(data, ensure_ascii=False, allow_nan=False)
        for private in (PRIVATE, str(OWNER), str(SECOND), str(ADMIN), 'staff_id', 'client_id', 'phone', 'record_id', '"id"'):
            self.assertNotIn(private, text)
        return data

    def test_personal_income(self):
        result = self.call(INCOME, end_date='2026-12-31')
        self.assertEqual(result['end_date'], TODAY)
        self.assertEqual(result['own_services_rub'], 2600)
        self.assertEqual(result['team_after_admins_rub'], 700)
        self.assertEqual(result['admin_shifts'], 1)
        self.assertEqual(result['admin_payroll_rub'], 2500)
        self.assertEqual(result['service_revenue_rub'], 9600)
        self.assertEqual(result['owner_income_rub'], 3300)
        self.assertEqual(result['by_master']['М2']['owner_percent'], 40)
        self.assertEqual(result['by_master']['М3']['owner_rub'], 2000)
        self.assertEqual(result['by_master']['М1']['owner_percent'], 100)

    def test_admin_shift_starts_at_first_minute(self):
        self.shifts[ADMIN] = [shift(TODAY, ('12:01', '19:00'))]
        self.assertEqual(self.call(INCOME)['admin_shifts'], 0)
        self.shifts[ADMIN] = [shift(TODAY, ('12:00', '19:00'))]
        self.assertEqual(self.call(INCOME)['admin_shifts'], 1)

    def test_multiple_administrators_and_unassigned_payment(self):
        other = ADMIN + 1
        self.rates.return_value.append((other, 2200))
        self.shifts[other] = [shift(TODAY, ('11:00', '17:00'))]
        data = self.call(INCOME)
        self.assertEqual(data['admin_shifts'], 2)
        self.assertEqual(data['admin_payroll_rub'], 4700)
        self.assertEqual(data['owner_income_rub'], 1100)
        self.payments.append(payment(7, 0, 3000))
        with self.assertRaises(ops.Clarify):
            self.call(INCOME)

    def test_corrupt_or_incomplete_ledger(self):
        for anomaly in [
            dict(success=False, data=[]),
            dict(success=True, data=[], meta={'total_count': 2}),
            dict(success=True, data=self.payments, meta={'total_count': 9}),
            dict(success=True, data=[dict(self.payments[0], company_id=44)]),
            dict(success=True, data=self.payments + self.payments),
        ]:
            self.yc._get.side_effect = lambda *a, **kw: anomaly
            with self.assertRaises(ops.Clarify):
                self.call(INCOME)

    def test_paged_ledger(self):
        for has_count in [True, False]:
            def paged(path, params):
                if not path.startswith('transactions/'):
                    return self.get(path, params)
                index = params['page'] - 1
                meta = {'total_count': len(self.payments)} if has_count else {}
                return dict(success=True, data=self.payments[index:index + 1], meta=meta)
            self.yc._get.side_effect = paged
            self.assertEqual(self.call(INCOME)['owner_income_rub'], 3300)

    def test_incomplete_payroll(self):
        for rows in [[], [(ADMIN, 2500), (ADMIN, 2700)], [(None, 2500)], [(ADMIN, 0)], [(OWNER, 2500)]]:
            self.rates.return_value = rows
            with self.assertRaises(ops.Clarify):
                self.call(INCOME)
        self.rates.return_value = [(ADMIN, 2500)]
        self.shifts[ADMIN] = []
        with self.assertRaises(ops.Clarify):
            self.call(INCOME)
        self.shifts[ADMIN] = [shift(TODAY)]
        self.payments.append(payment(7, OWNER, -100))
        with self.assertRaises(ops.Clarify):
            self.call(INCOME)

    def test_capacity_and_scenario(self):
        self.records.extend([record(1, '10:00'), record(2, '10:30'), record(3, '11:00', services=[]),
            record(4, '11:30', deleted=1), record(5, '14:00', attendance=-1),
            record(6, '12:30'), record(7, '12:00', staff_id=SECOND, services=[{'title': 'Технический перерыв'}])])
        result = self.call(PLAN, hour_value_rub=2000)
        row = result['by_master']['М1']
        self.assertEqual((row['busy_minutes'], row['available_minutes'], row['utilization_pct']), (120, 300, 40))
        self.assertEqual(row['bookings'], 3)
        self.assertEqual(row['blocked_minutes'], 30)
        self.assertEqual(row['between_shifts_minutes'], 60)
        self.assertEqual(row['free_minutes'], 150)
        self.assertEqual(row['remaining_scenario_rub'], 5000)
        self.assertEqual(row['elapsed_scenario_rub'], 0)
        self.assertEqual(result['by_master']['М2']['blocked_minutes'], 60)
        self.assertIsNone(result['by_master']['М3']['utilization_pct'])
        self.assertEqual(result['total']['utilization_pct'], 20)
        self.assertEqual(result['total']['free_minutes'], 390)
        self.assertEqual(result['total']['remaining_scenario_rub'], 13000)

    def test_period_and_overnight(self):
        self.shifts[OWNER] = [shift(TODAY, ('10:00', '14:30')), shift(TOMORROW, ('00:00', '01:00'))]
        self.records.append(record(1, '00:00', datetime=TODAY + ' 23:45'))
        data = self.call(PLAN, start_date=TODAY, staff_code='М1')
        row = data['total']
        self.assertEqual(row['busy_minutes'], 45)
        self.assertEqual(row['remaining_free_minutes'], 165)
        self.assertEqual(row['elapsed_free_minutes'], 120)
        self.assertNotIn('elapsed_scenario_rub', row)

    def test_partial_availability(self):
        self.shifts[SECOND] = []
        result = self.call(PLAN)
        self.assertEqual(result['unverified_staff'], ['М2'])
        self.assertIsNone(result['total'])
        self.assertNotIn('М2', result['by_master'])
        with self.assertRaises(ops.Clarify):
            self.call(PLAN, staff_code='М2')
        self.records.append(record(1, '10:00', length=0))
        with self.assertRaises(ops.Clarify):
            self.call(PLAN)
        self.records.clear()
        self.yc._get.side_effect = lambda *a, **kw:dict(success=True, data=[], meta={'total_count': 5})
        with self.assertRaises(ValueError):
            self.call(PLAN)

    def test_exact_starts(self):
        self.records.append(record(1, '10:00'))
        data = self.call(STARTS, date=TOMORROW, service=SERVICE, staff_code='М1')
        self.assertEqual(data['by_master'], {'М1': dict(starts=['11:00', '14:00'], minutes=60)})
        with self.assertRaises(ops.Clarify):
            self.call(STARTS, date=TOMORROW, service='Неизвестная услуга')
        self.shifts[OWNER][0]['staff_id'] = SECOND
        with self.assertRaises(ops.Clarify):
            self.call(STARTS, date=TOMORROW, service=SERVICE, staff_code='М1')

    def test_same_day_starts_exclude_breaks_and_past(self):
        self.shifts[OWNER] = [shift(TODAY, ('10:00', '14:00')), shift(TODAY, ('15:00', '17:00'))]
        self.records.append(record(1, '00:00', datetime=TODAY + ' 12:45', services=[]))
        self.records.append(record(2, '00:00', datetime=TODAY + ' 15:30', visit_attendance=-1))
        data = self.call(STARTS, date=TODAY, service=SERVICE, staff_code='М1')
        self.assertEqual(data['by_master']['М1']['starts'], ['15:30'])
        self.records[0]['datetime'] = TODAY
        with self.assertRaises(ops.Clarify):
            self.call(STARTS, date=TODAY, service=SERVICE, staff_code='М1')

    def test_verified_duration_and_missing_data(self):
        data = self.call(MODEL, service=SERVICE, staff_code='М1', variable_cost_rub=125)
        self.assertEqual(data['catalogue_minutes'], 60)
        self.assertEqual(data['contribution_per_hour_rub'], 1875)
        self.yc._fetch_services.side_effect = lambda sid: [
            dict(id=889, title=SERVICE, duration=1800 if sid == SECOND else 3600)]
        self.assertNotIn('revenue_per_hour_rub', self.call(MODEL, service=SERVICE))
        self.yc._fetch_services.side_effect = TimeoutError('secret')
        self.assertNotIn('revenue_per_hour_rub', self.call(MODEL, service=SERVICE))
        with self.assertRaises(ops.Clarify):
            self.call(STARTS, date=TOMORROW, service=SERVICE)

    def test_economics_from_price_list(self):
        data = self.call(MODEL, service=SERVICE, staff_code='М2', price_delta_rub=200, discount_percent=25,
                       variable_cost_rub=160, fixed_cost_rub=10020, period_days=7, minutes=30, volume=30)
        self.assertEqual(data['base_price_rub'], 2000)
        self.assertEqual(data['price_after_rub'], 1650)
        self.assertEqual(data['owner_share_rule_percent'], 40)
        self.assertEqual(data['revenue_per_hour_rub'], 3300)
        self.assertEqual(data['contribution_per_service_rub'], 500)
        self.assertEqual(data['contribution_per_hour_rub'], 1000)
        self.assertEqual(data['break_even_services'], 21)
        self.assertEqual(data['break_even_revenue_rub'], 34650)
        self.assertEqual(data['break_even_average_daily_rub'], 4950)
        self.assertEqual(data['period_after_specified_costs_rub'], 4980)
        self.assertTrue(data['scenario_only'])

    def test_no_invented_margin_or_auto_percent(self):
        data = self.call(MODEL, price_rub=1000, price_delta_rub=200, volume=100)
        self.assertEqual(data['revenue_change_rub'], 20000)
        self.assertNotIn('margin_percent', data)
        self.assertNotIn('break_even_services', data)
        self.yc._get.assert_not_called()
        data = self.call(MODEL, price_rub=1555.50, discount_percent=25, owner_share_percent=40,
                       variable_cost_rub=1200, fixed_cost_rub=1000)
        self.assertEqual(data['price_after_rub'], 1166.63)
        self.assertNotIn('break_even_services', data)
        self.assertLess(data['margin_percent'], 0)
        self.prices[THIRD] = 2200
        with self.assertRaises(ops.Clarify):
            self.call(MODEL, service=SERVICE)

    def test_scope(self):
        for name, args in [(INCOME, dict(staff_code='М1')), (PLAN, dict(staff_code='М9')),
                          (MODEL, dict(volume=-1)), (STARTS, dict(service='x', date='wrong')),
                          (MODEL, dict(price_rub=float('nan'))), (MODEL, dict(price_rub=True)),
                          (PLAN, dict(start_date='2026-09-03'))]:
            with self.assertRaises(ops.Clarify):
                self.call(name, **args)
        self.yc._get.assert_not_called()
        self.yc.company_id = 999
        with self.assertRaises(PermissionError):
            self.call(PLAN)
