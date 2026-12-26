"""Unit tests for the 4 Master Motivation & Growth Tools in master_maya.py & database.py:
1. Weekly Goal to Thursday ('goal')
2. Rebooking Plan with Personal Cycle & Ruble Upside ('rebook_plan' + '_repeat')
3. Empty Window Fill with Own Overdue Regulars ('fill_window' + window_fill_requests)
4. Personal Average Check & Add-on Conversion Tracker ('check_tracker')
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

try:
    import pii_crypto as _real_pii  # noqa: F401
except Exception:
    sys.modules.setdefault(
        "pii_crypto",
        SimpleNamespace(
            hash_phone=lambda v: "h-" + "".join(c for c in str(v or "") if c.isdigit())[-10:],
            encrypt_text=lambda s: s,
            decrypt_text=lambda s: s,
            encrypt=lambda s: s,
            decrypt=lambda s: s,
            is_ciphertext=lambda _s: False,
        ),
    )

import database
import master_maya as mm

MSK = ZoneInfo("Europe/Moscow")


class _FakeYC:
    def __init__(self, schedules, records, catalog):
        self.schedules = schedules
        self.records = records
        self.catalog = catalog

    def get_staff_schedule(self, sid, start, end):
        slots = self.schedules.get((sid, start))
        return [{"date": start, "is_working": bool(slots), "slots": slots or []}]

    def _records_for_schedule_change(self, sid, day):
        return [
            r for r in self.records
            if str(r.get("datetime") or "")[:10] == day
        ]

    def get_records_for_master(self, sid, start_date, end_date, max_pages=25):
        return [
            r for r in self.records
            if int(r.get("staff_id") or 0) == int(sid)
            and start_date <= str(r.get("datetime") or "")[:10] <= end_date
        ]

    def get_services(self, sid=None):
        return self.catalog

    def get_all_client_records(self, cid, limit=25, allow_fail=True):
        return [
            r for r in self.records
            if int((r.get("client") or {}).get("id") or 0) == int(cid)
        ]


class TestMasterFourTools(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.old_db_path = database.DB_PATH
        database.DB_PATH = os.path.join(self.tmpdir.name, "test_four_tools.db")
        database.init_db()
        # Friday 18 Dec 2026 11:00 MSK -> open cycle is Thu 17.12 .. Wed 23.12 (payday Thu 24.12)
        self.now = datetime(2026, 12, 18, 11, 0, tzinfo=MSK)
        self.sid = 1461618  # Алексей Дарма — 50%
        self.other_sid = 1460233  # Илья Третьяков — 60%
        self.catalog = [
            {"id": 101, "title": "Мужская стрижка", "price_min": 2000, "duration": 3600},
            {"id": 102, "title": "Моделирование бороды", "price_min": 1400, "duration": 1800},
            {"id": 103, "title": "Коррекция воском", "price_min": 500, "duration": 900},
        ]
        self.schedules = {
            (self.sid, "2026-12-18"): [{"from": "10:00", "to": "19:00"}],
        }
        self.records = [
            # Attended yesterday (Thu 17.12 — inside open cycle): 2000 + 1400 = 3400 gross -> 1700 earn
            {
                "id": 1,
                "company_id": 503759,
                "staff_id": self.sid,
                "datetime": "2026-12-17 14:00:00",
                "length": 5400,
                "attendance": 1,
                "client": {"id": 501, "name": "Дмитрий Соколов", "phone": "+79991112233"},
                "services": [
                    {"id": 101, "title": "Мужская стрижка", "cost": 2000},
                    {"id": 102, "title": "Моделирование бороды", "cost": 1400},
                ],
            },
            # Attended earlier today (Fri 18.12 10:00 — inside open cycle): 2000 gross -> 1000 earn
            {
                "id": 2,
                "company_id": 503759,
                "staff_id": self.sid,
                "datetime": "2026-12-18 10:00:00",
                "length": 3600,
                "attendance": 1,
                "client": {"id": 502, "name": "Кирилл Морозов", "phone": "+79992223344"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000}],
            },
            # Upcoming today at 15:00 (leaves 11:00–15:00 and 16:00–19:00 open windows!)
            {
                "id": 3,
                "company_id": 503759,
                "staff_id": self.sid,
                "datetime": "2026-12-18 15:00:00",
                "length": 3600,
                "attendance": 0,
                "client": {"id": 503, "name": "Артём Волков", "phone": "+79993334455"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000}],
            },
            # History for Артём Волков (21-day cycle: 06.11 and 27.11)
            {
                "id": 4,
                "company_id": 503759,
                "staff_id": self.sid,
                "datetime": "2026-11-06 15:00:00",
                "length": 3600,
                "attendance": 1,
                "client": {"id": 503, "name": "Артём Волков", "phone": "+79993334455"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000}],
            },
            {
                "id": 5,
                "company_id": 503759,
                "staff_id": self.sid,
                "datetime": "2026-11-27 15:00:00",
                "length": 3600,
                "attendance": 1,
                "client": {"id": 503, "name": "Артём Волков", "phone": "+79993334455"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000}],
            },
            # Own overdue regular Максим (3 past visits, last 33 days ago on 15.11, no future booking)
            {
                "id": 6,
                "company_id": 503759,
                "staff_id": self.sid,
                "datetime": "2026-10-15 13:00:00",
                "length": 3600,
                "attendance": 1,
                "client": {"id": 504, "name": "Руслан Белов", "phone": "+79994445566"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000}],
            },
            {
                "id": 7,
                "company_id": 503759,
                "staff_id": self.sid,
                "datetime": "2026-11-15 13:00:00",
                "length": 3600,
                "attendance": 1,
                "client": {"id": 504, "name": "Руслан Белов", "phone": "+79994445566"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000}],
            },
            # Previous week attended record (08.12) for check_tracker comparison
            {
                "id": 8,
                "company_id": 503759,
                "staff_id": self.sid,
                "datetime": "2026-12-08 13:00:00",
                "length": 3600,
                "attendance": 1,
                "client": {"id": 505, "name": "Павел Орлов", "phone": "+79995556677"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000}],
            },
            # Foreign master record — MUST NEVER leak into our master's tools!
            {
                "id": 99,
                "company_id": 503759,
                "staff_id": self.other_sid,
                "datetime": "2026-12-17 16:00:00",
                "length": 3600,
                "attendance": 1,
                "client": {"id": 599, "name": "ЧужойСекрет Петров", "phone": "+79998887766"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 9000}],
            },
        ]
        self.yc = _FakeYC(self.schedules, self.records, self.catalog)

    def tearDown(self):
        database.DB_PATH = self.old_db_path
        self.tmpdir.cleanup()

    def test_tool1_weekly_goal_set_and_chair_units_breakdown(self):
        # Open cycle Thu 17.12 + Fri 18.12 morning = (3400 + 2000) * 50% = 2 700 ₽ earned
        res = mm.answer(self.yc, self.sid, self.now, {"date": "2026-12-18", "question": "Поставь цель 40 000"})
        txt = res["reply"].replace("\xa0", " ")
        self.assertIn("40 000 ₽", txt)
        self.assertIn("2 700 ₽", txt)
        # Remaining: 40 000 - 2 700 = 37 300 ₽
        self.assertIn("37 300 ₽", txt)
        self.assertIn("стриж", txt)
        saved = database.get_master_weekly_goal(self.sid)
        self.assertIsNotNone(saved)
        self.assertEqual(saved["target_rub"], 40000)

    def test_tool2_rebook_plan_and_personal_cycle_ruble_upside(self):
        res = mm.answer(self.yc, self.sid, self.now, {"date": "2026-12-18", "question": "Кого перезаписать сегодня?"})
        txt = res["reply"].replace("\xa0", " ")
        self.assertIn("План перезаписи", txt)
        # Артём has 21-day cycle -> 18.12 + 21d = 08.01, +1 000 ₽
        self.assertIn("Артём", txt)
        self.assertIn("21 дн.", txt)
        self.assertIn("08.01", txt)
        self.assertIn("+1 000 ₽", txt)
        # Must not leak surname or phone
        self.assertNotIn("Волков", txt)
        self.assertNotIn("999333", txt)

    def test_tool3_fill_window_with_own_overdue_regulars_and_db_queue(self):
        res = mm.answer(self.yc, self.sid, self.now, {"date": "2026-12-18", "question": "Кем закрыть окно?"})
        txt = res["reply"].replace("\xa0", " ")
        self.assertIn("11:00–15:00", txt)
        # Руслан (2 visits, 33 days ago) is an overdue regular of sid; ЧужойСекрет must NOT appear!
        self.assertIn("Руслан", txt)
        self.assertNotIn("Белов", txt)
        self.assertNotIn("999444", txt)
        self.assertNotIn("ЧужойСекрет", txt)
        offer = res.get("window_fill_offer")
        self.assertIsInstance(offer, dict)
        self.assertEqual(offer["window"], "11:00–15:00")
        self.assertGreaterEqual(offer["candidates"], 1)

        # Verify database queue deduplication & resolution
        r1 = database.create_window_fill_request(self.sid, "Алексей Дарма", "2026-12-18", "11:00–15:00", 1, 1000)
        r2 = database.create_window_fill_request(self.sid, "Алексей Дарма", "2026-12-18", "11:00–15:00", 2, 1000)
        self.assertEqual(r1["id"], r2["id"])
        open_reqs = database.list_open_window_fill_requests("2026-12-18")
        self.assertEqual(len(open_reqs), 1)
        self.assertEqual(open_reqs[0]["candidate_count"], 2)
        self.assertTrue(database.resolve_window_fill_request(r1["id"]))
        self.assertEqual(len(database.list_open_window_fill_requests("2026-12-18")), 0)

    def test_tool4_personal_check_tracker_and_strict_scope_isolation(self):
        res = mm.answer(self.yc, self.sid, self.now, {"date": "2026-12-18", "question": "Мой средний чек"})
        txt = res["reply"].replace("\xa0", " ")
        # Current 7d: 3400 + 2000 = 5400 / 2 = 2 700 ₽ average check, 50% add-on conversion (1 of 2)
        # Prev 7d: 2 000 ₽ (+700 ₽ vs prev week)
        self.assertIn("2 700 ₽", txt)
        self.assertIn("1 350 ₽", txt)
        self.assertIn("50%", txt)
        self.assertNotIn("9 000", txt)
        self.assertNotIn("ЧужойСекрет", txt)

        # Salon-wide or colleague queries must STILL hit scope guard!
        for forbidden_q in (
            "Какой средний чек у Ильи?",
            "Средний чек салона за неделю",
            "Какая цель по выручке салона?",
            "Покажи телефоны остывающих клиентов",
        ):
            ans = mm.answer(self.yc, self.sid, self.now, {"date": "2026-12-18", "question": forbidden_q})
            self.assertIn("только ваши визиты", ans["reply"])


if __name__ == "__main__":
    unittest.main()
