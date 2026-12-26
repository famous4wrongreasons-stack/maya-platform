"""Unit tests for advisor_intelligence: cohort slicing & LTV, drop investigation,
cash/record anomaly audit, price-change breakeven simulator, and accusative declension.
"""
import json
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

with patch.dict(sys.modules, pii_crypto=SimpleNamespace(
    hash_phone=lambda v: "h-" + str(v)[-10:],
    encrypt=lambda s: s,
    decrypt=lambda s: s,
)):
    import club_insights as ci
    import owner_cohort
    import owner_grounding as grounding
    import advisor_intelligence as intel

STAS = 1461615
ILYA = 1460233
ALEXEY = 1461618


class AdvisorIntelligenceTests(unittest.TestCase):
    def setUp(self):
        stub = patch.dict(sys.modules, owner_cohort=owner_cohort, club_insights=ci)
        stub.start()
        self.addCleanup(stub.stop)
        now = datetime(2026, 12, 18, 12, 0, tzinfo=ci.TZ)
        staff = {
            ILYA: {"name": "Илья Третьяков"},
            STAS: {"name": "Стас Мосин"},
            ALEXEY: {"name": "Алексей Дарма"},
        }
        # Sorted staff IDs -> М1=1460233 (Илья), М2=1461615 (Стас), М3=1461618 (Алексей)
        self.labels = {sid: f"М{i}" for i, sid in enumerate(sorted(staff), 1)}
        contacts = {
            "1": ["Виктор Постоянный", "h-9000000001", "0001"],
            "2": ["Олег Редкий", "h-9000000002", "0002"],
            "3": ["Денис Перешедший", "h-9000000003", "0003"],
            "4": ["Артём Активный", "h-9000000004", "0004"],
        }
        events = []
        # Guest 1: 12 visits to STAS, all > 90 days ago (lost, >10 visits, 24 000 rub)
        for idx in range(12):
            day_s = f"2026-06-{idx+1:02d} 12:00"
            events.append([len(events) + 1, 1, STAS, day_s, 1, 60, 2000])
        # Guest 2: 2 visits to STAS, > 90 days ago (lost, <=10 visits, 4 000 rub)
        for idx in range(2):
            day_s = f"2026-07-{idx+1:02d} 14:00"
            events.append([len(events) + 1, 2, STAS, day_s, 1, 60, 2000])
        # Guest 3: 11 visits to STAS in 2025-12 & 2026-10, then latest visit on 2026-12-10 to ILYA!
        for idx in range(11):
            day_s = f"2025-12-{idx+1:02d} 15:00"
            events.append([len(events) + 1, 3, STAS, day_s, 1, 60, 2000])
        events.append([len(events) + 1, 3, ILYA, "2026-12-10 16:00", 1, 60, 2200])
        # Guest 4: visited STAS in Dec 2025 and Dec 2026
        events.append([len(events) + 1, 4, STAS, "2025-12-05 11:00", 1, 60, 2000])
        events.append([len(events) + 1, 4, STAS, "2026-12-05 11:00", 1, 60, 2500])
        # Extra completed visits in Nov/Dec 2026 for price simulation baseline (last 30 days: Nov 18..Dec 17)
        events.append([len(events) + 1, 4, ALEXEY, "2026-11-25 13:00", 1, 60, 1800])

        payments = {str(e[0]): 1 for e in events}
        self.d = ci.Directory(
            {"branch": 503759, "contacts": contacts, "events": events, "payments": payments, "updated": now.timestamp()},
            now,
            staff,
        )

    def test_cohort_memory_narrowing_money_and_switching(self):
        stas_code = self.labels[STAS]  # М2
        ilya_code = self.labels[ILYA]  # М1

        # Step 1: All lost clients of Stas -> Guest 1 (12 visits) + Guest 2 (2 visits) = 2 guests
        all_lost = intel.execute(
            "analyze_cohort_slice",
            {"status": "lost", "staff_code": stas_code},
            yc=None, d=self.d, labels=self.labels, limit=60,
        )
        self.assertEqual(all_lost["guests_count"], 2)
        self.assertEqual(all_lost["master_services_rub"], 28000)

        # Step 2: Narrow to >10 visits (min_visits=11) with show_list=True -> Guest 1 only (24 000 rub)
        loyal_lost = intel.execute(
            "analyze_cohort_slice",
            {"status": "lost", "staff_code": stas_code, "min_visits": 11, "show_list": True},
            yc=None, d=self.d, labels=self.labels, limit=60,
        )
        self.assertEqual(loyal_lost["guests_count"], 1)
        self.assertEqual(loyal_lost["master_visits_count"], 12)
        self.assertEqual(loyal_lost["master_services_rub"], 24000)
        self.assertIn("_directory_request", loyal_lost)
        dir_req = loyal_lost.pop("_directory_request")
        # Verify the private UI card also filters down to 1 guest and never leaks names into tool JSON
        self.assertNotIn("Виктор", json.dumps(loyal_lost, ensure_ascii=False))
        card = ci.maya_answer(self.d, {"inline": True, "question": "оставь >10", **dir_req}, 60)
        self.assertEqual(card["total"], 1)
        self.assertEqual(card["directory"]["items"][0]["name"], "Виктор Постоянный")

        # Step 3: Who among Stas's >10-visit clients now goes to Ilya? -> Guest 3 (22 000 rub past with Stas)
        switched = intel.execute(
            "analyze_cohort_slice",
            {"status": "other", "staff_code": stas_code, "min_visits": 11, "switched_to_code": ilya_code, "show_list": True},
            yc=None, d=self.d, labels=self.labels, limit=60,
        )
        self.assertEqual(switched["guests_count"], 1)
        self.assertEqual(switched["master_services_rub"], 22000)
        self.assertEqual(switched["switched_by_master"][ilya_code]["guests_count"], 1)
        sw_card = ci.maya_answer(self.d, {"inline": True, "question": "кто у Ильи", **switched["_directory_request"]}, 60)
        self.assertEqual(sw_card["total"], 1)
        self.assertEqual(sw_card["directory"]["items"][0]["name"], "Денис Перешедший")

    def test_investigate_performance_drop_decomposes_volume_ticket_and_migration(self):
        stas_code = self.labels[STAS]
        ilya_code = self.labels[ILYA]
        res = intel.execute(
            "investigate_performance_drop",
            {"start_date": "2026-12-01", "end_date": "2026-12-18", "compare_to": "year", "staff_code": stas_code},
            yc=None, d=self.d, labels=self.labels, limit=60,
        )
        # Dec 2025: 12 visits (11 by Guest 3 + 1 by Guest 4) = 24 000 rub; Dec 2026: 1 visit (Guest 4) = 2 500 rub
        self.assertEqual(res["previous_period"]["visits_count"], 12)
        self.assertEqual(res["current_period"]["visits_count"], 1)
        self.assertEqual(res["revenue_decomposition"]["total_services_delta_rub"], -21500)
        self.assertEqual(res["prior_cohort_followup"]["visited_colleague_count"], 1)
        self.assertEqual(res["prior_cohort_followup"]["visited_colleague_by_master"][ilya_code], 1)
        self.assertIn("guests_visited_other_barbers_in_salon", res["confirmed_drivers"])
        # Verify grounding accepts prose using these numbers
        prose = f"У {stas_code} визиты снизились с 12 до 1, выручка услуг упала на 21 500 ₽, а 1 постоянный клиент перешёл к {ilya_code}."
        self.assertTrue(grounding.grounded(prose, [res]))

    def test_simulate_price_change_uses_real_shares_and_breakeven(self):
        # Last 30 days (Nov 18..Dec 17):
        # Ilya (60% master / 40% owner): 1 visit @ 2200 (+200 -> 2400, owner gain = 200 * 0.4 = 80)
        # Stas (100% owner): 1 visit @ 2500 (+300 -> 2800, owner gain = 300 * 1.0 = 300)
        # Alexey (50% master / 50% owner): 1 visit @ 1800 (+200 -> 2000, owner gain = 200 * 0.5 = 100)
        # Total owner gain at 0% churn = 80 + 300 + 100 = 480 rub!
        res = intel.execute(
            "simulate_price_change",
            {"owner_delta_rub": 300, "team_delta_rub": 200, "baseline_days": 30},
            yc=None, d=self.d, labels=self.labels, limit=60,
        )
        self.assertEqual(res["total_services_count"], 3)
        self.assertEqual(res["zero_churn_services_gain_rub"], 700.0)
        self.assertEqual(res["zero_churn_owner_gain_rub"], 480.0)
        self.assertIsNotNone(res["breakeven_max_churn_pct"])
        self.assertGreater(res["breakeven_max_churn_pct"], 10.0)
        prose = "При сохранении потока твой доход вырастет на 480 ₽, а порог безубыточности по оттоку — 10,8%."
        self.assertTrue(grounding.grounded(prose, [res]))

    def test_audit_cash_and_records_detects_unclosed_unpaid_zero_and_discounts_without_pii(self):
        stas_code = self.labels[STAS]
        fake_records = [
            # 1. Overdue unclosed record (10:00-11:00 on 2026-12-18, attendance=0)
            {
                "id": 901, "company_id": 503759, "staff_id": STAS, "datetime": "2026-12-18T10:00:00+03:00",
                "length": 3600, "attendance": 0, "visit_attendance": 0, "deleted": 0,
                "client": {"name": "Секретный Клиент", "phone": "79998887766"},
                "services": [{"id": 1, "title": "Мужская стрижка", "cost": 2500, "first_cost": 2500}],
            },
            # 2. Attended but unpaid + discounted below catalog (catalog 2500 -> charged 1500, paid_full=0)
            {
                "id": 902, "company_id": 503759, "staff_id": STAS, "datetime": "2026-12-18T09:00:00+03:00",
                "length": 3600, "attendance": 1, "visit_attendance": 1, "paid_full": 0, "deleted": 0,
                "client": {"name": "Второй Секрет", "phone": "79991112233"},
                "services": [{"id": 1, "title": "Мужская стрижка", "cost": 1500, "first_cost": 2500}],
            },
            # 3. Attended with 0 rub check
            {
                "id": 903, "company_id": 503759, "staff_id": STAS, "datetime": "2026-12-17T18:00:00+03:00",
                "length": 3600, "attendance": 1, "visit_attendance": 1, "paid_full": 1, "deleted": 0,
                "client": {"name": "Третий Секрет"},
                "services": [{"id": 1, "title": "Мужская стрижка", "cost": 0, "first_cost": 2500}],
            },
        ]
        fake_yc = SimpleNamespace(
            company_id=503759,
            get_services=lambda sid: [{"id": 1, "title": "Мужская стрижка", "price_min": 2500}],
        )
        fake_club_api = SimpleNamespace(
            calculate_period_finance=lambda src, a, b, now_dt=None: {
                "total_revenue": 5000, "service_revenue": 5000, "unassigned_service_gross": 0,
                "service_issue": False, "records_in_window": fake_records,
            }
        )
        fake_ops = SimpleNamespace(_LedgerSource=lambda yc: yc)
        with patch.dict(sys.modules, club_api=fake_club_api, advisor_operations=fake_ops):
            res = intel.execute(
                "audit_cash_and_records",
                {"start_date": "2026-12-17", "end_date": "2026-12-18"},
                yc=fake_yc, d=self.d, labels=self.labels, limit=60,
            )
        self.assertEqual(res["unclosed_overdue_count"], 1)
        self.assertEqual(res["unclosed_overdue_services_rub"], 2500.0)
        self.assertEqual(res["unpaid_attended_count"], 1)
        self.assertEqual(res["zero_check_attended_count"], 1)
        self.assertEqual(res["below_catalog_records_count"], 2)
        self.assertEqual(res["below_catalog_discount_rub"], 3500.0)
        self.assertEqual(res["below_catalog_by_master"][stas_code]["records_count"], 2)
        dumped = json.dumps(res, ensure_ascii=False)
        for secret in ("Секрет", "7999", "901", "902"):
            self.assertNotIn(secret, dumped)

    def test_accusative_verb_declension_in_visible(self):
        fake_db = SimpleNamespace()
        fake_pii = SimpleNamespace(encrypt=lambda s: s, decrypt=lambda s: s, hash_phone=lambda v: "h")
        with patch.dict(sys.modules, database=fake_db, pii_crypto=fake_pii):
            import owner_dialogue as od
        text = "Хочешь поставить М2, загрузить М1 и записать М3?"
        rendered = od.visible(text, self.d)
        self.assertEqual(
            rendered,
            "Хочешь поставить Стаса Мосина, загрузить Илью Третьякова и записать Алексея Дарму?",
        )


if __name__ == "__main__":
    unittest.main()
