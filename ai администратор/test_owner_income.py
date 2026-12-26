"""Owner service earnings and shift boundaries. No CRM requests or database reads."""

from datetime import datetime
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from test_club_acceptance import _ensure_test_config


MSK = ZoneInfo("Europe/Moscow")
NOW = datetime(2026, 12, 17, 12, 0, tzinfo=MSK)
TODAY = NOW.date().isoformat()
YESTERDAY = "2026-12-16"
TOMORROW = "2026-12-18"
OWNER, FIRST, SECOND, ADMIN = 11, 12, 13, 21


def payment(number, amount, staff, kind="service"):
    return {"id": number, "date": YESTERDAY, "amount": amount,
            "sold_item_type": kind, "master": {"id": staff}}


def shift(day):
    return {"date": day, "is_working": True,
            "slots": [{"from": "10:30", "to": "13:00"},
                      {"from": "15:00", "to": "19:00"}]}


class OwnerIncomeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _ensure_test_config()
        import club_api
        cls.api = club_api

    def setUp(self):
        catalog = [{"id": i, "name": str(i), "rank": "test"}
                   for i in (OWNER, FIRST, SECOND)]
        for stub in (
            patch.multiple(self.api, CLUB_MASTERS_CATALOG=catalog,
                           CLUB_MASTER_IDS=tuple(m["id"] for m in catalog),
                           CLUB_MASTER_BY_ID={m["id"]: m for m in catalog}),
            patch.multiple(self.api.business_rules, OWNER_STAFF_ID=OWNER,
                           MASTER_SALARY_DEFAULT=0.5, MASTER_SALARY_PCT={SECOND: 0.6}),
            patch.object(self.api.database, "list_salary_payout_confirmations", return_value={}),
            patch.object(self.api.database, "get_salary_payout_confirmation", return_value=None),
        ):
            stub.start()
            self.addCleanup(stub.stop)
        self.yc = Mock(spec=["get_company_transactions", "get_company_records", "get_staff_schedule"])
        self.yc.get_company_records.return_value = [{"id": 80, "staff_id": SECOND}]
        self.yc.get_staff_schedule.return_value = [shift(YESTERDAY)]
        self.yc.get_company_transactions.return_value = [
            payment(1, 2600, OWNER),
            payment(2, 4000, FIRST),
            {"id": 3, "date": YESTERDAY, "sold_item_type": "service",
             "amount": 3000, "record_id": 80},
            payment(4, 700, OWNER, "goods_transaction"),
            payment(5, 5000, OWNER, "loyalty_certificate"),
            payment(6, 1000, FIRST, "loyalty_abonement"),
        ]

    def finance(self, start=YESTERDAY, end=YESTERDAY):
        return self.api.calculate_period_finance(self.yc, start, end, now_dt=NOW)

    def admin(self, now=NOW, start=YESTERDAY, end=YESTERDAY):
        return self.api.calculate_admin_period_salary(
            self.yc, ADMIN, 2500, start, end, name="test", now_dt=now)

    def unavailable(self, fin, admins):
        result = self.api.owner_income(fin, admins, TODAY)
        self.assertNotEqual(result["status"], "ok")
        self.assertNotIn("total", result)

    def test_own_services_once_and_only_team_wages_deducted(self):
        confirmation = {"confirmed_at": TODAY, "amount_rub": 2000}
        self.api.database.list_salary_payout_confirmations.return_value = {FIRST: confirmation}
        self.api.database.get_salary_payout_confirmation.return_value = dict(confirmation, amount_rub=2500)
        fin = self.finance()
        self.assertEqual(fin["service_issue"], "")
        self.assertEqual(fin["service_revenue"], 9600)
        self.assertEqual(fin["hired_salary_total"], 3800)
        result = self.api.owner_income(fin, [self.admin()], TODAY)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["through"], YESTERDAY)
        self.assertEqual(result["own"], 2600)
        self.assertEqual(result["from_team"], 700)  # 7000 - 3800 - 2500
        self.assertEqual(result["total"], 3300)

    def test_open_period_uses_today_and_keeps_negative_contribution(self):
        fin = self.finance(end=TOMORROW)
        self.yc.get_company_transactions.assert_called_once_with(YESTERDAY, TODAY, raise_on_error=True)
        admins = [self.admin(end=TOMORROW), {"staff_id": ADMIN + 1, "salary": 3500}]
        result = self.api.owner_income(fin, admins, TODAY)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["through"], TODAY)
        self.assertEqual(result["from_team"], -2800)
        self.assertEqual(result["total"], -200)

    def test_previous_cycle_every_day_and_across_year(self):
        for day in range(17,24):
            d = self.api.resolve_report_period({"period":"prev_pay_cycle"}, now_dt=NOW.replace(day=day))
            self.assertEqual((d["start"],d["end"]),("2026-12-10","2026-12-16"))
        d = self.api.resolve_report_period({"period":"prev_pay_cycle"}, now_dt=NOW.replace(year=2027,month=1,day=7))
        self.assertEqual((d["start"],d["end"]),("2026-12-31","2027-01-06"))

    def test_future_period_has_no_total(self):
        self.unavailable(self.finance(TOMORROW, TOMORROW), [])
        self.yc.get_company_transactions.assert_not_called()

    def test_service_refund_is_not_ignored(self):
        self.yc.get_company_transactions.return_value.append(payment(7, -500, OWNER))
        fin = self.finance()
        self.assertEqual(fin["service_issue"], "refund")
        self.unavailable(fin, [self.admin()])

    def test_incomplete_service_data_has_no_total(self):
        payments = self.yc.get_company_transactions.return_value
        for bad in ({"amount": None}, {"amount": "bad"}, {"amount": "NaN"}, {"date": ""}):
            with self.subTest(bad=bad):
                self.yc.get_company_transactions.return_value = payments + [
                    dict(payment(7, 100, FIRST), **bad)]
                fin = self.finance()
                self.assertEqual(fin["service_issue"], "incomplete")
                self.unavailable(fin, [self.admin()])

    def test_inconsistent_ledger_or_duplicate_admin_has_no_total(self):
        fin, admin = self.finance(), self.admin()
        self.unavailable(dict(fin, owner_personal=None), [admin])
        self.unavailable(dict(fin, service_revenue=9700), [admin])
        self.unavailable(fin, [admin, dict(admin)])

    def test_unassigned_service_has_no_total(self):
        self.yc.get_company_transactions.return_value.append(payment(7, 900, 999))
        fin = self.finance()
        self.assertEqual(fin["unassigned_service_gross"], 900)
        self.unavailable(fin, [self.admin()])

    def test_shift_counts_once_from_first_start_in_moscow(self):
        self.yc.get_staff_schedule.return_value = [shift(YESTERDAY), shift(TODAY), shift(TOMORROW)]
        for hour, minute, worked in ((10, 29, 1), (10, 30, 2), (14, 0, 2), (15, 0, 2)):
            with self.subTest(hour=hour, minute=minute):
                now = NOW.replace(hour=hour, minute=minute).astimezone(ZoneInfo("UTC"))
                row = self.admin(now, end=TOMORROW)
                self.assertEqual(row["shifts_worked"], worked)
                self.assertEqual(row["salary"], worked * 2500)
                self.assertEqual(row["shifts_scheduled"], 3)
                self.assertEqual(row["projected_salary"], 7500)
                self.assertEqual(row["shifts_breakdown"][1]["worked"], worked == 2)

    def test_schedule_failure_is_not_zero_salary(self):
        self.yc.get_staff_schedule.return_value = [shift(YESTERDAY), {"error": "offline"}]
        with self.assertRaises(self.api.CRMUnavailableError):
            self.admin()
        self.yc.get_staff_schedule.side_effect = RuntimeError("offline")
        with self.assertRaises(self.api.CRMUnavailableError):
            self.admin()


if __name__ == "__main__":
    unittest.main()
