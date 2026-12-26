"""Offline tests for the local audit, with only invented amounts and labels."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import owner_audit as m


CODES = {'М1', 'М2'}


def side(start, end, a, b):
    return dict(start_date=start, end_date=end, visits=a[0]+b[0], services_rub=a[1]+b[1],
                by_master={'М1':dict(visits=a[0],services_rub=a[1]),
                           'М2':dict(visits=b[0],services_rub=b[1])})


def compare():
    return dict(source='compare_visit_metrics', result=dict(
        compare_to='year', staff_code=None, hour_from=0, hour_to=24, weekday=None,
        baseline=side('2024-08-01', '2024-08-31', (40, 40000), (60, 80000)),
        current=side('2025-08-01', '2025-08-31', (50, 65000), (30, 39000))))


def extras():
    dates = dict(start_date='2025-08-01', end_date='2025-08-31')
    return [
        dict(source='investigate_performance_drop', result=dict(
            scope='salon', compare_to='year', baseline_history_incomplete=False,
            previous_period=dict(start_date='2024-08-01', end_date='2024-08-31',
                                 visits_count=100, services_rub=120000),
            current_period=dict(**dates, visits_count=80, services_rub=104000),
            prior_cohort_followup=dict(prior_unique_guests_count=61,
                                       returned_in_current_count=21, not_in_current_count=40))),
        dict(source='analyze_guest_loyalty', result=dict(**dates,
            salon=dict(retention=dict(within_30_days=dict(eligible=30, returned=12))))),
        dict(source='analyze_visit_quality', result=dict(**dates, summary=dict(attended=80, no_shows=5))),
        dict(source='analyze_guest_flow', result=dict(**dates, current_as_of='2025-09-01',
             lost_from_days=60, risk_by_last_master={'М1':{'lost':17}, 'М2':{'lost':5},'other':{'lost':1}})),
    ]


class AuditTest(unittest.TestCase):
    def test_full(self):
        original = [compare(), *extras()]
        rows = deepcopy(original)
        result = m.calculate(rows, CODES)
        self.assertEqual(rows, original)
        self.assertEqual(result['services_delta_rub'], -16000)
        self.assertEqual(result['visits_volume_effect_rub'], -24000)
        self.assertEqual(result['avg_ticket_effect_rub'], 8000)
        self.assertEqual(result['by_master']['М2']['services_delta_rub'], -41000)
        self.assertEqual(result['average_check_rub'], 1300)
        self.assertEqual(result['cohort']['missing'], 40)
        self.assertEqual(result['retention']['eligible'], 30)
        self.assertEqual(result['absence']['guests'], 23)
        self.assertEqual(result['no_shows'], 5)
        self.assertEqual(result['scenarios'][0], {'extra_visits':2, 'potential_rub':2600})
        self.assertEqual(result['scenarios'][-1]['potential_rub'], 2080)
        text = m.render(result)
        self.assertEqual(text.count('•'), 5)
        for word in ('М1', 'М2', '01.08.2024', '31.08.2025', '01.09.2025', 'Гипотезы', 'Складывать'):
            self.assertIn(word, text)
        self.assertLess(len(text), 3000)

    def test_valid_previous_and_year_priority(self):
        prev = compare()
        prev['result'].update(compare_to='previous',baseline=side(
            '2025-07-01','2025-07-31',(30,36000),(30,35000)))
        self.assertEqual(m.calculate([prev], CODES)['services_delta_rub'], 33000)
        for pair in ([prev, compare()], [compare(), prev]):
            self.assertEqual(m.calculate(pair,CODES)['services_delta_rub'], -16000)

    def test_exclude_partial_views(self):
        for change in [dict(hour_from=11), dict(hour_to=20), dict(weekday=4), dict(staff_code='М1'),
                       dict(source_group_count=0), dict(last_day_cutoff_msk='16:20'),
                       dict(baseline_history_incomplete=True), dict(notes=['Обновление задерживается.'])]:
            r = compare()
            r['result'].update(change)
            self.assertEqual(m.calculate([r,*extras()], CODES), {})
        self.assertEqual(m.render({}), '')

    def test_invalid_period_or_numbers(self):
        for change in [dict(start_date='2025-08-02'), dict(end_date='2025-10-30'), dict(visits=True),
                       dict(visits=0), dict(services_rub=float('inf')), dict(services_rub=-1),
                       dict(by_master={}), dict(services_rub=1), dict(services_rub=104001)]:
            r = compare()
            r['result']['current'].update(change)
            self.assertEqual(m.calculate([r], CODES), {})
        self.assertEqual(m.calculate([compare()], {'М1','М2','личное'}), {})

    def test_optional_data_are_scoped(self):
        partial = extras()
        partial[0]['result']['scope'] = 'М1'
        partial[1]['result']['salon']['retention']['within_30_days']['eligible'] = 0
        partial[2]['result']['start_date'] = '2025-08-16'
        partial[3]['result']['staff_code'] = 'М2'
        self.assertEqual(m.calculate([compare(),*partial], CODES), m.calculate([compare()], CODES))
        conflict = extras()
        conflict[0]['result']['current_period']['visits_count'] = 79
        self.assertEqual(m.calculate([compare(),*conflict], CODES), {})

    def test_unrounded_ticket_and_no_free_text(self):
        r = compare()
        r['result']['note'] = 'DO_NOT_ECHO'
        r['result']['baseline'].update(services_rub=120049,visits=101)
        r['result']['current']['by_master']['М2']['name'] = 'DO_NOT_ECHO'
        result = m.calculate([r], CODES)
        self.assertNotIn('DO_NOT_ECHO',json.dumps(result)+m.render(result))
        self.assertEqual(result['visits_volume_effect_rub'], round(-21*120049/101))
        self.assertEqual(result['by_master']['other']['visits_delta'],-1)
        self.assertEqual(result['avg_ticket_effect_rub']+result['visits_volume_effect_rub'],-16049)


if __name__ == '__main__':
    unittest.main()
