"""Offline owner ranking, using only synthetic YCLIENTS rows."""
from datetime import datetime
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_club_acceptance as base
base._ensure_test_config()

import club_insights as ci
import owner_tools as tools


class GuestRanking(unittest.TestCase):
    def setUp(self):
        self.labels = {901: 'М1', 902: 'М2', 903: 'М3'}
        now = datetime(2026, 12, 17, 18, 21, tzinfo=ci.TZ)
        self.events = []
        self.add(1, 901, '2023-06-01 12:00')
        contacts = {'1': ['Гость Один', 'private_hash', '1212'],
                    '2': ['ГОСТЬ ОДИН', 'private_hash', '1212'],
                    '3': ['Гость Два', 'private_hash', '1212'],
                    '4': ['Гость Один', 'different_hash', '3333']}
        self.d = SimpleNamespace(now=now, day=now.date(), staff=self.labels,
                                 data=dict(events=self.events, contacts=contacts,
                                           updated=now.timestamp(), payments={}))

    def add(self, cid, sid, date='2026-12-16 12:00', done=1):
        self.events.append([len(self.events)+1, cid, sid, date, done, 40, 1350])

    def report(self, **kw):
        args = dict(start_date='2026-12-01', end_date='2026-12-31',
                    metric='guests', group_by_master=True)
        args.update(kw)
        return tools.execute('compare_visit_metrics', args, yc=SimpleNamespace(company_id=ci.BRANCH),
                             d=self.d, labels=self.labels, limit=120)

    def test_more_visits_but_fewer_guests(self):
        for cid in (1, 2, 1):
            self.add(cid, 901)
        for cid in (1, 3):
            self.add(cid, 902)
        self.add(4, 903, done=0)
        self.add(4, 903, '2026-12-17 18:22')
        result = self.report()
        current = result['current']
        self.assertEqual(current['guest_leaders'], ['М2'])
        self.assertEqual(current['visits'], 5)
        self.assertEqual(current['unique_guests'], 2)
        self.assertEqual(current['new_guests'], 1)
        staff = current['by_master']
        self.assertEqual(staff['М1']['visits'], 3)
        self.assertEqual(staff['М1']['unique_guests'], 1)
        self.assertEqual(staff['М2']['new_guests'], 2)
        self.assertEqual(staff['М3']['visits'], 0)
        self.assertIn('Лидер М2', result['_card'])
        self.assertIn('По мастерам · уникальные гости', result['_card'])
        self.assertIn('М2 0 → 2', result['_card'])
        self.assertEqual(result['_filters']['metric'], 'guests')
        public = json.dumps(result, ensure_ascii=False)
        for private in ('Гость Один', 'private_hash', '1212', '901'):
            self.assertNotIn(private, public)
        self.assertEqual(self.report(metric='visits')['current'], current)
        self.assertIn('По мастерам · визиты', self.report(metric='overview')['_card'])
        self.assertIn('Лидер М1', self.report(metric='repeat')['_card'])
        self.assertIn('Лидер М2', self.report(metric='new')['_card'])

    def test_ties_and_unknown_staff(self):
        self.add(1, 901)
        self.add(4, 902)
        for cid in (1, 3, 4):
            self.add(cid, 987)
        result = self.report()
        current = result['current']
        self.assertEqual(current['guest_leaders'], ['М1', 'М2'])
        self.assertEqual(current['unique_guests'], 3)
        self.assertEqual(set(current['by_master']), set(self.labels.values()))
        self.assertIn('Первое место делят М1, М2', result['_card'])
        self.assertEqual(self.report(staff_code='М1')['current']['unique_guests'], 1)
        self.assertNotIn('by_master', self.report(staff_code='М1')['current'])

    def test_multiple_services_in_one_record(self):
        record = dict(id=81, attendance=1, staff_id=901, client_id=3,
                      datetime='2026-12-04 12:00', length=3600,
                      services=[dict(title='Стрижка', cost=1550),
                                dict(title='Укладка', cost=400)])
        with patch.object(ci, '_pages', return_value=[record]):
            self.events.extend(ci._events(None, self.d.data['contacts'], '2026-12-01', '2026-12-17'))
        current = self.report()['current']['by_master']['М1']
        self.assertEqual((current['unique_guests'], current['visits'], current['services_rub']),
                         (1, 1, 1950))

    def test_unlinked_and_no_winner(self):
        self.assertEqual(self.report()['current']['guest_leaders'], [])
        self.add(0, 901)
        self.add(999, 901)
        current = self.report()['current']
        self.assertEqual(current['unlinked_visits'], 2)
        self.assertIsNone(current['unique_guests'])
        self.assertEqual(current['guest_leaders'], [])
        self.add(1, 902)
        result = self.report()
        self.assertIn('нет данных', result['_card'])
        self.assertEqual(result['current']['guest_leaders'], ['М2'])
        self.assertEqual(result['current']['unique_guests'], 1)

    def test_same_time_cutoff_and_filters(self):
        self.add(1, 901, '2025-12-17 18:21')
        self.add(4, 902, '2025-12-17 18:22')
        self.add(3, 902, '2026-12-17 18:21')
        self.add(1, 901, '2026-12-17 17:21')
        result = self.report(compare_to='year', hour_from=18)
        self.assertEqual(result['baseline']['guest_leaders'], ['М1'])
        self.assertEqual(result['current']['guest_leaders'], ['М2'])
        self.assertEqual(self.report(start_date='2026-12-17', weekday=3)['current']['guest_leaders'], [])
        with self.assertRaises(tools.Clarify):
            self.report(metric='contacts')
