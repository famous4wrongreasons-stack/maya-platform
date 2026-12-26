"""Unit and integration tests for Visit Atmosphere («Атмосфера визита»):
- SQLite storage (set_visit_atmosphere / get_visit_atmosphere / get_visit_atmospheres)
- Non-destructive YClients comment sync preserving multi-service discounted costs & human comment
- Ownership & active-future checks via client_record_actions._owned_upcoming_record
- Upsell suppression in club_insights.offer() and master_maya shift assistant when 'quiet' is set
"""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

try:
    import pii_crypto as _real_pii  # noqa: F401
    _PII_PATCH = {}
except Exception:
    _PII_PATCH = {
        "pii_crypto": SimpleNamespace(
            hash_phone=lambda v: "h-" + "".join(c for c in str(v or "") if c.isdigit())[-10:],
            encrypt_text=lambda s: s,
            decrypt_text=lambda s: s,
            encrypt=lambda s: s,
            decrypt=lambda s: s,
            is_ciphertext=lambda _s: False,
        )
    }

try:
    import requests as _real_req  # noqa: F401
except Exception:
    _PII_PATCH["requests"] = SimpleNamespace(Session=object, exceptions=SimpleNamespace(RequestException=Exception))

try:
    import dotenv as _real_dotenv  # noqa: F401
except Exception:
    _PII_PATCH["dotenv"] = SimpleNamespace(load_dotenv=lambda *a, **kw: None)

try:
    import config as _real_cfg  # noqa: F401
except Exception:
    _PII_PATCH["config"] = SimpleNamespace(
        YCLIENTS_BASE_URL="https://api.yclients.com/api/v1",
        YCLIENTS_PARTNER_TOKEN="test",
        YCLIENTS_USER_TOKEN="test",
        YCLIENTS_COMPANY_ID=503759,
        YCLIENTS_CASH_ACCOUNT_ID=0,
        YCLIENTS_CASHLESS_ACCOUNT_ID=0,
        ACTIVE_MASTER_IDS=[1461615, 1461618, 1460233, 1461621, 3278920],
        FOUNDER_IDS=[948205934],
    )

for _mod_name, _mod_stub in _PII_PATCH.items():
    sys.modules.setdefault(_mod_name, _mod_stub)

import database
import yclients
import client_record_actions
import club_insights as ci
import master_maya


class _StubYCForPut(yclients.YClientsAPI):
    def __init__(self, initial_record: dict):
        self.company_id = 503759
        self.stored = json.loads(json.dumps(initial_record))
        self.put_calls: list[tuple[str, dict]] = []
        self.cleared_caches: list[tuple[int, str]] = []

    def _get(self, path: str, params=None):
        assert path == f"record/503759/{self.stored['id']}"
        return {"success": True, "data": json.loads(json.dumps(self.stored))}

    def _put(self, path: str, payload: dict):
        self.put_calls.append((path, json.loads(json.dumps(payload))))
        self.stored.update(json.loads(json.dumps(payload)))
        return {"success": True, "data": json.loads(json.dumps(self.stored))}

    def _clear_staff_day_caches(self, staff_id: int, date_str: str):
        self.cleared_caches.append((int(staff_id), date_str))


class VisitAtmosphereTests(unittest.TestCase):
    def setUp(self):
        if _PII_PATCH:
            p = patch.dict(sys.modules, _PII_PATCH)
            p.start()
            self.addCleanup(p.stop)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.db_path = os.path.join(self.tmpdir.name, "test_atmo.db")
        db_patch = patch.object(database, "DB_PATH", self.db_path)
        db_patch.start()
        self.addCleanup(db_patch.stop)

    def test_database_roundtrip_and_validation(self):
        self.assertIsNone(database.get_visit_atmosphere(9001))
        saved = database.set_visit_atmosphere(9001, "quiet", updated_at="2026-12-18T12:00:00+03:00")
        self.assertEqual(saved["atmosphere"], "quiet")
        self.assertEqual(database.get_visit_atmosphere(9001), "quiet")

        database.set_visit_atmosphere(9002, "talk", updated_at="2026-12-18T12:01:00+03:00")
        batch = database.get_visit_atmospheres([9001, 9002, 9999])
        self.assertEqual(batch, {9001: "quiet", 9002: "talk"})

        database.set_visit_atmosphere(9001, "normal", updated_at="2026-12-18T12:02:00+03:00")
        self.assertEqual(database.get_visit_atmosphere(9001), "normal")

        with self.assertRaises(ValueError):
            database.set_visit_atmosphere(9001, "party")

    def test_non_destructive_yclients_put_preserves_discounts_and_comment(self):
        initial = {
            "id": 77501,
            "company_id": 503759,
            "staff_id": 1460233,
            "datetime": "2026-12-20T15:00:00+03:00",
            "seance_length": 5400,
            "attendance": 2,
            "notify_by_sms": 3,
            "comment": "Средний фейд, укладка матовой глиной",
            "client": {
                "id": 501,
                "name": "Алексей",
                "surname": "Иванов",
                "phone": "+79620001122",
            },
            "services": [
                {"id": 101, "title": "Мужская стрижка", "cost": 1700, "first_cost": 2000, "discount": 15, "amount": 1},
                {"id": 102, "title": "Моделирование бороды", "cost": 1020, "first_cost": 1200, "discount": 15, "amount": 1},
            ],
        }
        yc = _StubYCForPut(initial)

        # 1. Set 'quiet' -> prepends tag, preserves exact discounted service costs & human comment
        r1 = yc.set_record_atmosphere(77501, "quiet")
        self.assertTrue(r1["success"])
        self.assertEqual(len(yc.put_calls), 1)
        _, payload1 = yc.put_calls[-1]
        self.assertEqual(payload1["comment"], "[Атмосфера: в тишине] Средний фейд, укладка матовой глиной")
        self.assertEqual(payload1["services"][0]["cost"], 1700)
        self.assertEqual(payload1["services"][0]["first_cost"], 2000)
        self.assertEqual(payload1["services"][0]["discount"], 15)
        self.assertEqual(payload1["services"][1]["cost"], 1020)
        self.assertEqual(payload1["notify_by_sms"], 3)
        self.assertEqual(payload1["client"]["surname"], "Иванов")
        self.assertEqual(yc.parse_atmosphere_from_comment(payload1["comment"]), "quiet")

        # 2. Repeat 'quiet' -> idempotent noop (no extra PUT)
        r_noop = yc.set_record_atmosphere(77501, "quiet")
        self.assertTrue(r_noop.get("noop"))
        self.assertEqual(len(yc.put_calls), 1)

        # 3. Switch to 'talk' -> replaces tag cleanly without duplicating
        r2 = yc.set_record_atmosphere(77501, "talk")
        self.assertTrue(r2["success"])
        self.assertEqual(yc.stored["comment"], "[Атмосфера: открыт к беседе] Средний фейд, укладка матовой глиной")
        self.assertEqual(yc.parse_atmosphere_from_comment(yc.stored["comment"]), "talk")

        # 4. Switch back to 'normal' -> strips tag and leaves human comment intact
        r3 = yc.set_record_atmosphere(77501, "normal")
        self.assertTrue(r3["success"])
        self.assertEqual(yc.stored["comment"], "Средний фейд, укладка матовой глиной")
        self.assertEqual(yc.parse_atmosphere_from_comment(yc.stored["comment"]), "")

    def test_ownership_and_status_guards(self):
        now = datetime(2026, 12, 18, 12, 0, tzinfo=client_record_actions.MOSCOW_TZ)
        records = {
            1: {"id": 1, "datetime": "2026-12-19T14:00:00+03:00", "attendance": 0, "client": {"phone": "+79621112233"}},
            2: {"id": 2, "datetime": "2026-12-19T14:00:00+03:00", "attendance": 0, "client": {"phone": "+79998887766"}},
            3: {"id": 3, "datetime": "2026-12-18T11:30:00+03:00", "attendance": 0, "client": {"phone": "+79621112233"}},
            4: {"id": 4, "datetime": "2026-12-19T16:00:00+03:00", "attendance": -1, "client": {"phone": "+79621112233"}},
        }
        fake_yc = SimpleNamespace(get_record=lambda rid: records.get(rid))

        # Own upcoming record succeeds
        own = client_record_actions._owned_upcoming_record(
            fake_yc, 1, "+7 (962) 111-22-33", action="atmosphere", now=now
        )
        self.assertEqual(own["id"], 1)

        # Another guest's record -> 403 not_yours
        with self.assertRaises(client_record_actions.ClientRecordError) as ctx403:
            client_record_actions._owned_upcoming_record(
                fake_yc, 2, "+79621112233", action="atmosphere", now=now
            )
        self.assertEqual(ctx403.exception.status, 403)
        self.assertEqual(ctx403.exception.code, "not_yours")

        # Past/started record -> 400 too_late_to_change
        with self.assertRaises(client_record_actions.ClientRecordError) as ctx400:
            client_record_actions._owned_upcoming_record(
                fake_yc, 3, "+79621112233", action="atmosphere", now=now
            )
        self.assertEqual(ctx400.exception.status, 400)
        self.assertEqual(ctx400.exception.code, "too_late_to_change")

        # Cancelled record -> 409 record_cancelled
        with self.assertRaises(client_record_actions.ClientRecordError) as ctx409:
            client_record_actions._owned_upcoming_record(
                fake_yc, 4, "+79621112233", action="atmosphere", now=now
            )
        self.assertEqual(ctx409.exception.status, 409)
        self.assertEqual(ctx409.exception.code, "record_cancelled")

    def test_quiet_atmosphere_suppresses_upsell_and_informs_master_maya(self):
        now = datetime(2026, 12, 18, 13, 50, tzinfo=ci.TZ)
        sid = 1460233
        rec = {
            "id": 8801,
            "company_id": 503759,
            "staff_id": sid,
            "datetime": "2026-12-18T14:00:00+03:00",
            "seance_length": 3600,
            "attendance": 0,
            "client": {"id": 301, "name": "Дмитрий", "phone": "+79623334455"},
            "services": [{"id": 10, "title": "Мужская стрижка", "cost": 2000}],
        }
        catalog = [
            {"id": 10, "title": "Мужская стрижка", "duration": 3600, "price_min": 2000},
            {"id": 20, "title": "Массаж головы", "duration": 600, "price_min": 500},
        ]
        slots = [(10 * 60, 21 * 60)]

        # Normal atmosphere -> upsell offer is generated (10 min scalp massage fits 15:00..21:00)
        normal_offer = ci.offer(rec, [], catalog, slots, [rec], now)
        self.assertIsNotNone(normal_offer)
        self.assertEqual(normal_offer["title"], "Массаж головы")

        # Quiet atmosphere via field OR YClients comment -> upsell is suppressed (None)
        self.assertIsNone(ci.offer(dict(rec, atmosphere="quiet"), [], catalog, slots, [rec], now))
        self.assertIsNone(ci.offer(dict(rec, comment="[Атмосфера: в тишине]"), [], catalog, slots, [rec], now))

        # Master MAYA shift assistant shows quiet note and suppresses automatic push upsell
        database.set_visit_atmosphere(8801, "quiet", updated_at="2026-12-18T13:45:00+03:00")
        fake_yc = SimpleNamespace(
            _records_for_schedule_change=lambda _sid, _day: [rec],
            get_staff_schedule=lambda _sid, _d1, _d2: [{"date": "2026-12-18", "is_working": True, "slots": [{"from": "10:00", "to": "21:00"}]}],
            get_all_client_records=lambda _cid, _mp, _r: [rec],
            get_services=lambda _sid: catalog,
        )
        ans = master_maya.answer(fake_yc, sid, now, {"date": "2026-12-18", "record_id": 8801, "question": "Карточка"})
        self.assertIn("В тишине", ans["reply"])
        self.assertNotIn("Можно предложить", ans["reply"])

        offer_ans = master_maya.answer(fake_yc, sid, now, {"date": "2026-12-18", "record_id": 8801, "question": "Что предложить?"})
        self.assertIn("визит в тишине", offer_ans["reply"].lower())
        self.assertNotIn("advice_key", offer_ans)


if __name__ == "__main__":
    unittest.main()
