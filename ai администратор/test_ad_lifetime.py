"""Offline end-to-end cohorts. No API traffic, no real guests, no production paths."""
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import test_club_acceptance as base

base._ensure_test_config()
import ad_performance as a


NOW = datetime(2026, 12, 17, 10, tzinfo=a.ci.TZ)
END = NOW.date() - a.DAY
VK = a.TARGET + '?utm_source=vk&utm_medium=cpc&utm_campaign=maya_local&utm_content=ad_19'
DIRECT = VK.replace('source=vk', 'source=yandex').replace('ad_19', 'ad_27')


def row(rid, cid, age, value, url='', **fields):
    item = dict(id=rid, client={'id': cid}, date=f'{END-age*a.DAY} 11:00', attendance=1,
                services=[{'title':'Стрижка', 'cost':value}], paid_full=1, from_url=url)
    return dict(item, **fields)


class Lifetime(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        a.install(self.db)
        self.rows = []
        self.patches = [
            patch.object(a.db, '_db', return_value=self.db),
            patch.object(a.ci, '_pages', side_effect=self.pages),
            patch.object(a, 'platform', return_value=('missing', {})),
            patch.object(a, 'capacity', return_value={'people':[], 'missing':0}),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def pages(self, yc, start=None, end=None):
        if not start:
            return [dict(id=cid, name=f'Гость {cid}') for cid in range(1, 11)]
        return [r for r in self.rows if start <= r['date'][:10] <= end]

    def snapshot(self, previous=None):
        data = a.ci.build(None, NOW, previous)
        # Match the disk snapshot representation (tuples become lists).
        return a.ci.Directory(json.loads(json.dumps(data)), NOW, {})

    def result(self, directory=None):
        return a.compute(None, directory or self.snapshot(), NOW)

    def test_years_of_untagged_repeats_and_another_provider(self):
        self.rows = [row(1, 1, 800, '100.55', VK+'&yclid=secret'),
                     row(2, 1, 800, 200, VK),
                     row(3, 1, 400, 500),
                     row(4, 1, 90, 800),
                     row(5, 1, 89, 900),
                     row(6, 1, 0, 150, DIRECT), row(7, 1, 0, 50, DIRECT),
                     row(8, 1, 2, 200, paid_full=0),
                     row(9, 1, 1, 100, attendance=-1),
                     row(10, 1, -1, 50, VK)]
        full = self.snapshot()
        inc = self.snapshot(full.data)
        self.assertNotIn('secret', json.dumps(inc.data))
        self.assertNotIn('https', json.dumps(inc.data))
        report = self.result(inc)
        self.assertNotIn('Гость', json.dumps(report, ensure_ascii=False))
        hist = report['lifetime']
        self.assertFalse(hist['partial'])
        self.assertEqual(hist['start'], str(END-800*a.DAY))
        self.assertEqual(hist['end'], str(END))
        vk, direct = hist['channels']
        self.assertEqual(vk['new'], 1)
        self.assertEqual((vk['repeaters'], vk['returns'], vk['unknown']), (1, 4, 1))
        self.assertEqual((vk['firstSales'], vk['returnSales'], vk['sales']), (30055, 240000, 270055))
        self.assertEqual(hist['summary']['sales'], vk['sales'])
        self.assertEqual(vk['ads'][0]['id'], '19')
        self.assertEqual(vk['ads'][0]['sales'], vk['sales'])
        self.assertEqual(direct['sales'], 0)
        self.assertEqual(hist['summary']['byOrigin']['link'], dict(bookings=2, paid=1, sales=30055))
        # These are separate views of the SAME visit, not additional revenue.
        for period in (report['period'], report['yesterday']):
            vk, direct = period['channels']
            self.assertEqual((vk['returns'], vk['returnSales'], vk['sales']), (1, 20000, 0))
            self.assertEqual((direct['new'], direct['paid'], direct['sales']), (0, 1, 20000))
            self.assertEqual(period['summary']['sales'], 20000)

    def test_no_invented_acquisition_or_partial_day_revenue(self):
        self.rows = [row(1, 1, 800, 100), row(2, 1, 3, 100, VK),
                     row(3, 2, 400, 100, VK), row(4, 2, 400, 100, DIRECT), row(5, 2, 0, 100),
                     row(6, 3, 300, 100, VK), row(7, 3, 300, 100), row(8, 3, 0, 100),
                     row(9, 4, 120, 100, VK, paid_full=None), row(10, 4, 0, 100, VK),
                     row(11, 0, 120, 100, DIRECT), row(12, 5, 1, 150, DIRECT),
                     row(13, 5, 0, 500), row(14, 5, 0, 200, paid_full=0),
                     row(15, 6, 10, 0, VK)]
        hist = self.result()['lifetime']
        self.assertEqual((hist['unmarked'], hist['unlinked'], hist['missing']), (3, 1, 2))
        self.assertEqual(hist['summary']['unknown'], 2)
        self.assertEqual((hist['summary']['new'], hist['summary']['sales']), (1, 15000))
        self.assertEqual(hist['summary']['returns'], 0)
        self.assertEqual(hist['channels'][0]['sales'], 0)

    def test_unmigrated_snapshot_does_not_infer_a_known_guest_is_new(self):
        self.rows = [row(1, 1, 300, 2000, VK), row(2, 1, 0, 2000, VK)]
        old = self.snapshot().data
        del old['receipts'], old['receipt_scan']
        hist = self.result(self.snapshot(old))['lifetime']
        self.assertTrue(hist['partial'])
        self.assertEqual(hist['summary']['new'], 0)
        self.assertEqual(hist['missing'], 1)
        hist = self.result()['lifetime']
        self.assertFalse(hist['partial'])
        self.assertEqual(hist['summary']['returns'], 1)

    def test_manual_site_app_and_verified_vk_messages(self):
        self.rows = [row(i, i, 0, 100*i) for i in range(1, 6)]
        self.assertTrue(a.remember_source('vk', 1, END))
        self.assertTrue(a.remember_source('direct', 2, END, '27', 'site'))
        self.assertTrue(a.remember_source('vk', 3, END, '19', 'message'))
        self.assertTrue(a.remember(a.link('vk', '33'), 4, str(END)))
        self.assertTrue(a.remember_source('vk', 1, END))
        self.assertFalse(a.remember_source('direct', 1, END))
        self.assertFalse(a.remember_source('vk', 5, END, '', 'message'))
        self.assertFalse(a.remember_source('direct', 5, END, '1', 'message'))
        self.assertFalse(a.remember_source('vk', 5, END, 'bad', 'manual'))
        self.assertFalse(a.remember_source('vk', 5, END, '1', 'untrusted'))
        self.assertFalse(a.remember('vk.44.'+'0'*32, 5, END))
        report = self.result()
        hist = report['lifetime']
        expected = dict(manual=10000, site=20000, message=30000, app=40000, link=0)
        for data in [report['period'], report['yesterday'], hist['summary']]:
            self.assertEqual({k:v['sales'] for k,v in data['byOrigin'].items()}, expected)
            self.assertEqual(data['byOrigin']['manual']['paid'], 1)
        self.assertEqual(report['yesterday']['overall']['linked'], 2)
        self.assertEqual(hist['unmarked'], 1)
        self.assertEqual({v['id'] for v in hist['channels'][0]['ads']}, {'19','33'})
        self.assertEqual(hist['summary']['sales'], sum(expected.values()))

    def test_proof_bound_to_record_and_ambiguous_source_excluded(self):
        self.rows = [row(1, 1, 0, 150, DIRECT), row(2, 2, 0, 250)]
        a.remember_source('vk', 1, END, '19', 'site')
        ref = self.db.execute('SELECT ref FROM maya_ad_bookings').fetchone()[0]
        self.assertIsNone(a.read_link(ref))
        self.db.execute('INSERT INTO maya_ad_bookings VALUES (?,?,?)',
                        (a.digest('booking/2'), ref, str(END)))
        report = self.result()
        self.assertEqual(report['lifetime']['unmarked'], 2)
        self.assertIsNone(report['period']['summary']['sales'])

    def test_keep_prior_proof_only_while_attended_and_remove_cancelled(self):
        first = END - 800*a.DAY
        self.rows = [row(1, 1, 800, 500), row(2, 1, 0, 100),
                     row(3, 2, 800, 500, attendance=-1), row(4, 3, 800, 100)]
        self.assertTrue(a.remember_source('direct', 1, first))
        self.assertTrue(a.remember_source('vk', 3, first))
        # Legacy signed proofs remain valid after migration.
        self.db.execute('INSERT INTO maya_ad_bookings VALUES (?,?,?)',
                        (a.digest('booking/4'), a.link('vk', '19'), str(first + 90*a.DAY)))
        self.assertFalse(a.booking_refs(END))
        directory = self.snapshot()
        report = self.result(directory)
        a.save(report, NOW, directory)
        self.assertEqual(len(a.booking_refs(END,history=True)), 2)
        self.assertEqual(a.last(NOW)[1], report)
        self.assertEqual(report['lifetime']['summary']['sales'], 70000)
        self.assertEqual(report['period']['channels'][1]['returnSales'], 10000)
        self.assertNotIn(a.digest('booking/1'), json.dumps(report))
        self.rows = [row(2, 1, 0, 100)]
        directory = self.snapshot()
        report = self.result(directory)
        a.save(report, NOW, directory)
        self.assertFalse(a.booking_refs(END, history=True))
        self.assertFalse(report['lifetime']['summary']['sales'])

    def test_corrected_historical_bill_and_rescheduled_visit(self):
        self.rows = [row(1, 1, 250, 300, VK), row(2, 1, 200, 100)]
        prev = self.snapshot().data
        self.rows[1] = row(2, 1, 0, 1000)
        report = self.result(self.snapshot(prev))
        self.assertEqual(report['lifetime']['summary']['sales'], 130000)
        self.assertEqual(report['lifetime']['summary']['returns'], 1)
        self.rows[0] = row(1, 1, 250, 300, VK, paid_full=0)
        self.assertFalse(self.result()['lifetime']['summary']['sales'])

    def test_one_message_link_one_booking_without_reading_chat(self):
        nonce='bc'*16
        issued=NOW-a.DAY
        details=a.register_inquiry('19', nonce, issued)
        self.assertEqual(details, a.register_inquiry('19', nonce, NOW))
        with self.assertRaises(ValueError):
            a.register_inquiry('27', nonce, NOW)
        ref=details['ref']
        self.assertRegex(ref, r'^msg\.19\.[0-9a-f]{32}\.[0-9a-f]{32}$')
        self.assertIsNone(a.read_link(ref))
        self.assertFalse(a.remember(ref.replace('19.', '27.', 1), 1, END, now=NOW))
        self.assertFalse(a.remember(ref[:-1]+('1' if ref[-1]=='0' else '0'),1,END,now=NOW))
        self.assertFalse(a.remember(ref, 1, END, now=issued-a.DAY))
        self.assertTrue(a.remember(ref, 1, END, now=NOW))
        self.assertTrue(a.remember(ref, 1, END, now=NOW))
        self.assertFalse(a.remember(ref, 2, END, now=NOW))
        self.assertFalse(a.remember_source('vk', 1, END, '20', 'site'))
        # Staff-sourced bookings are not invented chat inquiries.
        self.assertTrue(a.remember_source('vk', 2, END, '20', 'message'))
        self.rows=[row(1,1,0,100),row(2,2,0,200)]
        report=self.result()
        expected=dict(total=1,booked=1,ads=[dict(id='19',total=1,booked=1)])
        self.assertEqual(report['yesterday']['inquiries'], expected)
        self.assertEqual(report['period']['inquiries'], expected)
        self.assertEqual(report['period']['byOrigin']['message'], dict(bookings=2,paid=2,sales=30000))
        self.assertEqual(report['lifetime']['summary']['new'], 2)
        self.assertNotIn(nonce, json.dumps(report))
        self.assertNotIn(nonce, '\n'.join(self.db.iterdump()))

    def test_inquiry_cohort_by_moscow_creation_date_not_visit(self):
        first=NOW.replace(hour=0)
        for index, age in enumerate((28, 27, 1, 1, 0)):
            details=a.register_inquiry('27' if age==27 else '19', str(index)*32, first-age*a.DAY)
            if index==2:
                # The visit is several months away. The inquiry counts as
                # converted to a booking, never an arrival or a payment.
                self.assertTrue(a.remember(details['ref'], 7, END+120*a.DAY, now=NOW))
        self.rows=[row(7,1,-120,100)]
        result=self.result()
        yesterday=dict(id='19',total=2,booked=1)
        self.assertEqual(result['yesterday']['inquiries'], dict(total=2,booked=1,ads=[yesterday]))
        self.assertEqual(result['period']['inquiries'], dict(total=4,booked=1,ads=[
            dict(id='19',total=3,booked=1),dict(id='27',total=1,booked=0)]))
        self.assertEqual(result['lifetime']['summary']['sales'], 0)
        self.assertIsNone(result['period']['summary']['sales'])

    def test_inquiry_expiry_retention_and_nonce_reuse(self):
        nonce='c'*32
        first=NOW-7*a.DAY
        details=a.register_inquiry('19', nonce, first)
        for bad in ('', '901', 'Z'*32, 591):
            with self.assertRaises(ValueError):
                a.register_inquiry('19', bad, NOW)
        for bad in ('0', '1.0', 'bad', 19, '12345678901234567890'):
            with self.assertRaises(ValueError):
                a.register_inquiry(bad, nonce, NOW)
        with self.assertRaises(ValueError):
            a.register_inquiry('19', nonce, NOW)
        self.assertFalse(a.remember(details['ref'], 1, END, now=NOW))
        self.rows=[row(1,1,0,300)]
        a.save(self.result(), first+46*a.DAY)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM maya_ad_inquiries').fetchone()[0], 0)
        later=first+47*a.DAY
        current=a.register_inquiry('19', nonce, later)
        self.assertNotEqual(current, details)
        self.assertFalse(a.remember(details['ref'], 1, END, now=later))
        self.assertTrue(a.remember(current['ref'], 1, END, now=later))

    def test_inquiry_collision_is_atomic_and_does_not_consume_the_unused_link(self):
        ref=a.register_inquiry('19','a'*32,NOW-a.DAY)['ref']
        self.assertTrue(a.remember_source('direct', 1, END))
        self.assertFalse(a.remember(ref, 1, END, now=NOW))
        self.assertEqual(a.inquiries(END,END)['booked'],0)
        self.db.execute("""CREATE TRIGGER fail_inquiry BEFORE UPDATE ON maya_ad_inquiries
                        BEGIN SELECT raise(ABORT, 'interrupted'); END""")
        self.assertFalse(a.remember(ref, 2, END, now=NOW))
        self.assertEqual(len(a.booking_refs(END,history=True)),1)
        self.db.execute("DROP TRIGGER fail_inquiry")
        self.assertTrue(a.remember(ref, 2, END, now=NOW))
        self.assertEqual(a.inquiries(END,END)['booked'],1)
        self.assertEqual(len(a.booking_refs(END,history=True)),2)

    def test_preflight_without_new_table_stays_read_only(self):
        self.db.execute('DROP TABLE maya_ad_inquiries')
        self.rows=[row(1,1,0,100,VK)]
        report=self.result()
        self.assertEqual(report['period']['inquiries'],dict(total=0,booked=0,ads=[]))
        self.assertEqual(report['period']['summary']['sales'],10000)
        self.assertFalse(self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='maya_ad_inquiries'").fetchone())

    def test_two_workers_cannot_redeem_one_inquiry_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            @contextmanager
            def fixture_db():
                with closing(sqlite3.connect(Path(tmp)/'inquiries-fixture.db')) as c, c:
                    yield c
            with fixture_db() as c:
                a.install(c)
            with patch.object(a.db,'_db',fixture_db):
                ref=a.register_inquiry('19','a'*32,NOW-a.DAY)['ref']
                barrier=Barrier(2)
                def claim(rid):
                    barrier.wait(timeout=3)
                    return a.remember(ref,rid,END,now=NOW)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    self.assertCountEqual(pool.map(claim,[1,2]),[True,False])
                self.assertEqual(a.inquiries(END,END)['booked'],1)
                self.assertEqual(len(a.booking_refs(END,history=True)),1)
