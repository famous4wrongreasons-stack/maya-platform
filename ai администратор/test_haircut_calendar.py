"""Fictional payloads only. No config, storage, clock or external services."""
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import Mock

import haircut_calendar as cal

TODAY = datetime(2026, 12, 17, 12, 0, tzinfo=cal.MSK)
PHONE = "+7 (900) 000-00-01"


def page(*rows, total=None):
    return dict(success=True, data=list(rows), meta=dict(total_count=len(rows) if total is None else total))


def rec(rid=1, stamp="2026-12-10 10:15", service="Мужская стрижка", **changes):
    return dict(dict(id=rid, client=dict(id=42), datetime=stamp, attendance=1, services=[dict(title=service)]),
                **changes)


class DueDate(TestCase):
    def test_calendar_month(self):
        for start, end in (("2024-01-31", "2024-02-29"), ("2026-01-30", "2026-02-28"),
                           ("2026-12-25", "2027-01-25"), ("2026-03-31", "2026-04-30")):
            self.assertEqual(cal.due_date("month", None, None, start), end)

    def test_intervals_after_cut_only(self):
        for plan, days, end in (("weeks2", None, "2026-12-31"), ("weeks3", None, "2027-01-07"),
                                ("days", 1, "2026-12-18"), ("days", 180, "2027-06-15")):
            self.assertEqual(cal.due_date(plan, days, None, "2026-12-17"), end)
            self.assertIsNone(cal.due_date(plan, days, None, None))

    def test_one_off_independent_of_history(self):
        self.assertEqual(cal.due_date("holiday", None, "2026-12-27", None), "2026-12-27")
        self.assertEqual(cal.due_date("holiday", None, "2026-12-27", "2026-12-20"), "2026-12-27")

    def test_unsupported(self):
        for days in (0, -2, None, "14", 181, True, 1.5):
            self.assertRaises(ValueError, cal.due_date, "days", days, None, "2026-12-17")
        self.assertRaises(ValueError, cal.due_date, "holiday", None, "2026-02-29", None)
        self.assertRaises(ValueError, cal.due_date, "holiday", None, None, None)
        self.assertRaises(ValueError, cal.due_date, "unknown", None, None, None)


class ReadCalendar(TestCase):
    def setUp(self):
        self.yc = Mock(company_id=cal.BRANCH)
        self.card = dict(id=42, phone="89000000001")
        self.yc._post.return_value = page(self.card)
        self.yc._get.return_value = page(rec())

    def read(self, *rows):
        if rows:
            self.yc._get.return_value = page(*rows)
        return cal.read(self.yc, PHONE, TODAY)

    def test_scoped_matching_and_output(self):
        result = self.read(rec(10, "2026-12-11T23:15:00Z", client_id=42), rec())
        self.assertEqual(result, dict(last_date="2026-12-12", last_id="10", booked=False, client_key="42"))
        self.yc._post.assert_called_once_with("company/503759/clients/search", {
            "fields": ["id", "phone"], "page": 1, "page_size": 20,
            "filters": [{"type": "quick_search", "state": {"value": "9000000001"}}]})
        self.assertEqual(self.yc._get.call_args.args[0], "records/503759")
        self.assertEqual(self.yc._get.call_args.args[1]["client_id"], 42)

    def test_wait_for_first_cut_or_first_card(self):
        self.yc._get.return_value = page()
        self.assertEqual(self.read(), dict(last_date=None, last_id=None, booked=False, client_key="42"))
        self.yc._post.side_effect = [page(), page(self.card)]
        self.assertEqual(self.read()["client_key"], "42")
        self.yc._post.side_effect = [page(), page()]
        self.assertIsNone(self.read()["client_key"])
        self.assertEqual(self.yc._get.call_count, 2)

    def test_appointments_and_skips(self):
        for future in (rec(stamp="2026-12-17T12:00:00+03:00"), rec(stamp="2026-12-31", attendance=2),
                       rec(stamp="2026-12-17 10:00", attendance=0),
                       rec(stamp="2026-12-17 11:45", attendance=1, length=3600),
                       rec(stamp="2026-12-17 14:00", service="Укладка", attendance=0)):
            result = self.read(future)
            self.assertTrue(result["booked"])
            self.assertIsNone(result["last_date"])
        for changes in (dict(deleted=1), dict(is_deleted="1"), dict(attendance=-1)):
            self.assertFalse(self.read(rec(stamp="2026-12-31", **changes))["booked"])
            self.assertIsNone(self.read(rec(**changes))["last_date"])

    def test_latest_true_cut_only(self):
        result = self.read(rec(), rec(2, "2026-12-16", "Стрижка бороды"),
                           rec(3, "2026-12-15", "Укладка"), rec(4, "2026-12-14", "Моделирование бороды"),
                           rec(7, "2026-12-15", "Стрижка и укладка бороды"),
                           rec(5, "2026-12-13", attendance=0), rec(6, "2026-12-12", attendance=2))
        self.assertEqual(result["last_id"], "1")
        for title in ("Стрижка машинкой + фейд", "Детская стрижка", "Стрижка под одну насадку",
                      "Комплекс: мужская стрижка + борода"):
            self.assertEqual(self.read(rec(service=title, visit_attendance=1, attendance=0))["last_id"], "1")

    def test_timezone_and_fallback_fields(self):
        self.yc._get.return_value = page(dict(id="1", client_id=42, date="2026-12-17 10:30",
                                           visit_attendance="1", services=[dict(title="Стрижка")]))
        now = datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc)
        self.assertEqual(cal.read(self.yc, PHONE, now)["last_date"], "2026-12-17")

    def test_no_lookup_on_invalid_identity(self):
        for phone in (None, "", "0001", "+1 9000000001", "9000000001 ext.12"):
            self.assertRaises(cal.Unavailable, cal.read, self.yc, phone, TODAY)
        self.yc.company_id = 99
        self.assertRaises(cal.Unavailable, self.read)
        self.yc._post.assert_not_called()

    def test_ambiguous_or_unverified_search(self):
        for response in (page(self.card, dict(self.card, id=43)), page(dict(self.card, phone="79000000002")),
                         page(dict(self.card, company_id=9)), page(self.card, total=2), {"data": []},
                         dict(page(), success=False), dict(page(), error="expired")):
            self.yc._post.return_value = response
            self.assertRaises(cal.Unavailable, self.read)
        self.yc._get.assert_not_called()

    def test_other_clients_and_malformed_records(self):
        for row in (rec(company_id=505), rec(client_id=93), rec(client=dict(id=43)), rec(client=None),
                    rec(client=dict(id=42, phone="+19000000001")), rec(stamp="yesterday"),
                    rec(stamp="2024-01-01"),
                    rec(id=0), rec(services=None), rec(visit_attendance=-1), rec(deleted="?")):
            self.assertRaises(cal.Unavailable, self.read, row)

    def test_full_pagination_and_no_partial_answers(self):
        self.yc._get.side_effect = [page(rec(), total=2), page(rec(2, "2026-12-27", attendance=0), total=2)]
        self.assertTrue(self.read()["booked"])
        self.assertEqual(self.yc._get.call_args.args[1]["page"], 2)
        for last in (page(rec(), total=2), page(total=2), page(rec(2)), dict(page(), success=False),
                     TimeoutError("sensitive"), dict(page(), meta=None)):
            self.yc._get.side_effect = [page(rec(), total=2), last]
            self.assertRaises(cal.Unavailable, self.read)

    def test_no_contact_details_in_failures(self):
        self.yc._post.side_effect = TimeoutError(PHONE)
        with self.assertRaises(cal.Unavailable) as raised:
            self.read()
        self.assertNotIn(PHONE, str(raised.exception))
        self.assertTrue(raised.exception.__suppress_context__)
