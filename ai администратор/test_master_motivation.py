"""Unit tests for ruble-driven master upsell motivation & shift earnings potential."""
from __future__ import annotations

from datetime import datetime
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

try:
    import pii_crypto as _real_pii  # noqa: F401
except Exception:
    sys.modules["pii_crypto"] = SimpleNamespace(
        hash_phone=lambda v: "h-" + "".join(c for c in str(v or "") if c.isdigit())[-10:],
        encrypt_text=lambda s: s,
        decrypt_text=lambda s: s,
    )

import club_insights as ci
import master_maya as mm


class TestMasterMotivation(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 18, 11, 0, tzinfo=ci.TZ)
        self.catalog = [
            {"id": 101, "title": "Мужская стрижка", "price_min": 2000, "duration": 3600},
            {"id": 202, "title": "Моделирование бороды", "price_min": 1600, "duration": 1800},
            {"id": 303, "title": "Коррекция воском", "price_min": 500, "duration": 900},
            {"id": 404, "title": "Массаж головы", "price_min": 700, "duration": 600},
        ]

    def test_exact_50pct_dual_historical_addons_beard_and_wax(self):
        # Алексей Дарма (1461618) -> 50%
        sid = 1461618
        rec = {
            "id": 9001,
            "staff_id": sid,
            "company_id": 503759,
            "client": {"id": 55, "name": "Дмитрий", "phone": "+79991112233"},
            "datetime": "2026-12-18 13:00:00",
            "length": 3600,
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000}],
            "attendance": 0,
        }
        history = [
            {
                "id": 8001,
                "staff_id": sid,
                "company_id": 503759,
                "client": {"id": 55, "name": "Дмитрий"},
                "datetime": "2026-11-20 14:00:00",
                "services": [
                    {"id": 101, "title": "Мужская стрижка", "cost": 2000},
                    {"id": 202, "title": "Моделирование бороды", "cost": 1600},
                ],
                "attendance": 1,
            },
            {
                "id": 8002,
                "staff_id": sid,
                "company_id": 503759,
                "client": {"id": 55, "name": "Дмитрий"},
                "datetime": "2026-10-15 15:00:00",
                "services": [
                    {"id": 101, "title": "Мужская стрижка", "cost": 2000},
                    {"id": 202, "title": "Моделирование бороды", "cost": 1600},
                    {"id": 303, "title": "Коррекция воском", "cost": 500},
                ],
                "attendance": 1,
            },
        ]
        # Shift 10:00-21:00 -> plenty of room (45 min needed for beard 30m + wax 15m)
        adv = ci.offer(rec, history, self.catalog, [(600, 1260)], [rec], self.now)
        self.assertIsNotNone(adv)
        self.assertEqual(adv["rate_pct"], 50)
        self.assertEqual(adv["base_gross"], 2000)
        self.assertEqual(adv["base_earn"], 1000)
        self.assertEqual(adv["title"], "Моделирование бороды")
        self.assertEqual(adv["extra_earn"], 800)
        self.assertEqual(adv["total_earn"], 1800)
        # Combo: beard (800) + wax (250) = +1050 -> total 2050!
        self.assertEqual(adv["combo_extra_earn"], 1050)
        self.assertEqual(adv["combo_total_earn"], 2050)
        self.assertEqual([a["title"] for a in adv["past_addons"]], ["Моделирование бороды", "Коррекция воском"])
        self.assertIn("2\u00a0000\u00a0₽", adv["motivation"])
        self.assertIn("1\u00a0000\u00a0₽", adv["motivation"])
        self.assertIn("Моделирование бороды", adv["motivation"])
        self.assertIn("Коррекция воском", adv["motivation"])
        self.assertIn("2\u00a0050\u00a0₽", adv["motivation"])

    def test_exact_60pct_for_ilya_and_100pct_for_owner(self):
        # Илья Третьяков (1460233) -> 60%
        rec_ilya = {
            "id": 9002,
            "staff_id": 1460233,
            "company_id": 503759,
            "client": {"id": 56, "name": "Артём"},
            "datetime": "2026-12-18 15:00:00",
            "length": 3600,
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2500}],
            "attendance": 0,
        }
        adv_ilya = ci.offer(rec_ilya, [], self.catalog, [(600, 1260)], [rec_ilya], self.now)
        self.assertIsNotNone(adv_ilya)
        self.assertEqual(adv_ilya["rate_pct"], 60)
        self.assertEqual(adv_ilya["base_earn"], 1500)
        self.assertEqual(adv_ilya["extra_earn"], 420)  # 700 * 0.60
        self.assertEqual(adv_ilya["total_earn"], 1920)

        # Стас Мосин (1461615) -> 100%
        rec_owner = dict(rec_ilya, id=9003, staff_id=1461615)
        adv_owner = ci.offer(rec_owner, [], self.catalog, [(600, 1260)], [rec_owner], self.now)
        self.assertIsNotNone(adv_owner)
        self.assertEqual(adv_owner["rate_pct"], 100)
        self.assertEqual(adv_owner["base_earn"], 2500)
        self.assertEqual(adv_owner["extra_earn"], 700)
        self.assertEqual(adv_owner["total_earn"], 3200)

    def test_shift_potential_and_scope_guard_in_master_maya(self):
        sid = 1461618  # 50%
        rec1 = {
            "id": 9101,
            "staff_id": sid,
            "company_id": 503759,
            "client": {"id": 71, "name": "Сергей", "phone": "+79990001122"},
            "datetime": "2026-12-18 13:00:00",
            "length": 3600,
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000}],
            "attendance": 0,
        }
        rec2_quiet = {
            "id": 9102,
            "staff_id": sid,
            "company_id": 503759,
            "client": {"id": 72, "name": "Максим", "phone": "+79990003344"},
            "datetime": "2026-12-18 15:00:00",
            "length": 3600,
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000}],
            "comment": "[Атмосфера: в тишине]",
            "attendance": 0,
        }
        past1 = {
            "id": 8101,
            "staff_id": sid,
            "company_id": 503759,
            "client": {"id": 71, "name": "Сергей"},
            "datetime": "2026-11-10 13:00:00",
            "length": 3600,
            "services": [{"id": 202, "title": "Моделирование бороды", "cost": 1600}],
            "attendance": 1,
        }
        fake_yc = SimpleNamespace(
            _records_for_schedule_change=lambda s, d: [rec1, rec2_quiet],
            get_staff_schedule=lambda s, d1, d2: [{"date": "2026-12-18", "is_working": 1, "slots": [{"from": "12:00", "to": "18:00"}]}],
            get_services=lambda s: self.catalog,
            get_all_client_records=lambda cid, *a: [past1] if cid == 71 else [],
        )
        fake_db = SimpleNamespace(
            get_visit_atmosphere=lambda rid: "quiet" if rid == 9102 else "",
            get_client_wishes=lambda **kw: {},
            get_master_client_note=lambda *a, **kw: {},
        )
        with patch.dict("sys.modules", {"database": fake_db}):
            pot = mm.answer(fake_yc, sid, self.now, {"date": "2026-12-18", "question": "Потенциал смены сегодня"})
            self.assertIn("ваша ставка 50%", pot["reply"])
            self.assertIn("2\u00a0000\u00a0₽", pot["reply"])  # base earn (2 * 2000 * 50% = 2000)
            self.assertIn("Сергей", pot["reply"])
            self.assertIn("+800\u00a0₽", pot["reply"])
            self.assertNotIn("Максим", pot["reply"])  # quiet guest excluded from upsells!
            self.assertNotIn("7999000", pot["reply"])  # phone never leaked!

            ups = mm.answer(fake_yc, sid, self.now, {"date": "2026-12-18", "question": "Кому предложить допродажи сегодня?"})
            self.assertIn("Сергей", ups["reply"])
            self.assertIn("2\u00a0800\u00a0₽", ups["reply"])

            # Salon-wide or other master revenue remains strictly blocked!
            blocked1 = mm.answer(fake_yc, sid, self.now, {"date": "2026-12-18", "question": "Выручка салона"})
            self.assertIn("только ваши визиты", blocked1["reply"])
            blocked2 = mm.answer(fake_yc, sid, self.now, {"date": "2026-12-18", "question": "Сколько заработал Илья?"})
            self.assertIn("только ваши визиты", blocked2["reply"])


if __name__ == "__main__":
    unittest.main()
