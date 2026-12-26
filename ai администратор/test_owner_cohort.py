"""No CRM calls, local anonymized directory fixture."""
import json
import sys
import unittest
from unittest.mock import Mock, patch

from test_return_groups import directory, STAS, ci, COUNTS

with patch.dict(sys.modules,club_insights=ci):
    import owner_cohort as tools


class CohortTests(unittest.TestCase):
    def setUp(self):
        stub = patch.dict(sys.modules, owner_cohort=tools)
        stub.start()
        self.addCleanup(stub.stop)
        self.d = directory(23)
        self.d.data["branch"] = 503759
        self.code = "М" + str(sorted(self.d.staff).index(STAS) + 1)

    def ask(self, **values):
        return tools.query(self.d, dict(status="lost", staff_code=self.code, relation="primary") | values, limit=60)

    def card(self, request, **params):
        # Natural text must never override typed filters, even when an old UI
        # sends both an utterance and an approved, validated cohort request.
        return ci.maya_answer(self.d, dict(inline=True, question="клиент «другой» 2026", **request) | params,
                              60, review=Mock(return_value=COUNTS))

    def test_select_and_page_without_contact_leak(self):
        count, req = self.ask(rank_by_visits=True, reference_count=300)
        self.assertEqual({"count": 23}, count)
        self.assertEqual(STAS, req["context_staff"])
        self.assertTrue(req["context_rank"])
        self.assertEqual("primary", req["context_filters"]["relation"])
        first = self.card(req)
        self.assertIn("300", first["reply"])
        self.assertEqual(len(first["directory"]["items"]), 15)
        self.assertTrue(first["directory"]["more"])
        last = self.card(req, page=2)
        self.assertEqual(len(last["directory"]["items"]), 8)
        self.assertFalse(last["directory"]["more"])
        self.assertEqual(last["directory"]["items"][0]["name"], "Гость 16")
        self.assertNotIn("search", last["filters"])
        combined = json.dumps([count, req], ensure_ascii=False)
        for secret in ("Стас", "Илья", "Гость", "hash-", "tail"):
            self.assertNotIn(secret, combined)

    def test_top_and_minimum_and_preview(self):
        count, req = self.ask(top_n=11, min_days_absent=69, groups_of_ten=True)
        self.assertEqual(count, {"count": 11})
        page = self.card(req, return_group=2, page=2)["directory"]
        self.assertEqual(page["total"], 11)
        self.assertEqual(page["cohort_total"], 14)
        self.assertEqual(page["return_group"]["total"], 2)
        self.assertEqual([i["days"] for i in page["items"]], [79])
        count, req = self.ask(top_n=2)
        self.assertEqual(self.card(req)["total"], count["count"])
        self.assertTrue(self.card(req)["directory"]["rank"])

    def test_every_status_and_alias(self):
        for state in tools.STATUSES:
            with self.subTest(state=state):
                count, req = tools.query(self.d, {"status": state}, limit=60)
                self.assertEqual(self.card(req)["total"], count["count"])
                self.assertEqual(req["context_staff"], 0)
        self.assertEqual(self.ask(staff_code=self.code.replace("М", "M")), self.ask())
        with self.assertRaises(ValueError):
            self.ask(staff_code=None)

    def test_invalid_filters_no_fallback_to_entire_database(self):
        for opts in [dict(status="personal"), dict(status=["lost"]), dict(staff_code=STAS),
                     dict(staff_code="М886"), dict(staff_code=True), dict(staff_code=""),
                     dict(top_n=True), dict(top_n=-1), dict(rank_by_visits=3), dict(groups_of_ten=1),
                     dict(min_days_absent=20001), dict(reference_count="5"), dict(relation="other"),
                     dict(status="active", groups_of_ten=True), dict(search="Гость"), dict(action="send")]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.ask(**opts)
        _, req = self.ask()
        for override in [dict(context_status="invalid"), dict(context_staff=12345), dict(context_rank="true"),
                         dict(context_filters={"search":"Иван"}), dict(context_filters={"relation":"malformed"}),
                         dict(top_visits=-5), dict(page=False)]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.card(req, **override)
        self.d.data["branch"] = 500000
        with self.assertRaises(ValueError):
            self.ask()

    def test_private_keys_only_and_no_search_echo(self):
        for text, key in [('Найди клиента «Антон Петров»', 'антон петров'), ('Гость 4455', '4455'), ('номер 2026', '2026'),
                          ('последние 4 цифры телефона 1985', '1985'),
                          ('+7 (900) 111-22-33', '79001112233'), ('1234','1234'),
                          ('Майя, найди гостя "Игорь", пожалуйста!', 'игорь')]:
            self.assertTrue(tools.private_lookup(text))
            self.assertEqual(tools.lookup_key(text), key)
        for text in ('Кто из этих 300?', '2025', '2026?', 'что в 2026?', 'в 2025 г. 1000 ₽?',
                     'за 01-12-2026 - 30-12-2026', 'за 01.12.2026 – 30.12.2026', '1 234 567 890 руб.', 'сколько клиентов в 2026?', 'кто работал 2026-12-14 11:30?',
                     'Найди клиента по имени', 'Дай список гостей', 'Запомни пароль 2457', '«Такая идея»',
                     'Найди клиента в базе', 'Кто работает завтра и в воскресенье?', 'кто был у Ильи?'):
            self.assertFalse(tools.private_lookup(text), text)
        got=ci.maya_answer(self.d, dict(inline=True, private_search=True, question='0004'), 60)
        self.assertEqual(got["total"], 1)
        self.assertEqual(got["directory"]["items"][0]["name"], 'Гость 4')
        self.assertNotIn("0004", str([got["reply"], got["filters"]]))
        self.assertNotIn("directory", ci.maya_answer(self.d, dict(inline=True, private_search=True, question=""), 60))

