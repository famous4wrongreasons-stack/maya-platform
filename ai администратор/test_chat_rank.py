"""CEO directory replies with a synthetic visit history and no network."""
from datetime import datetime, timedelta
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

with patch.dict(sys.modules, pii_crypto=SimpleNamespace(hash_phone=lambda value: "fixture-" + value[-10:])):
    import club_insights as ci


STAS, ILYA = 1461615, 1460233
QUESTION = "Дай список тех кто чаще всего ходит из этих300"


class ChatRanking(unittest.TestCase):
    def setUp(self):
        now = datetime(2026, 12, 17, 14, tzinfo=ci.TZ)
        contacts, events = {}, []

        def visits(cid, count, days, sid=STAS, done=1):
            contacts[str(cid)] = [f"Гость {cid}", "", ""]
            for n in range(count):
                stamp = (now - timedelta(days=days+n)).strftime("%Y-%m-%d %H:%M")
                events.append([len(events)+1, cid, sid, stamp, done, 60, 2000])

        # Two full pages plus a partial page. The most frequent guest has
        # the oldest last visit, and two guests are tied on total visit count.
        for i in range(1, 32):
            visits(i, i, 119+i)
        visits(32, 20, 200, ILYA)
        visits(32, 20, 225)
        visits(33, 15, 180, ILYA)
        visits(33, 25, 225)
        visits(34, 17, 200, ILYA)
        visits(34, 3, 225)
        visits(35, 80, 119)  # risk
        visits(36, 70, 1)    # active
        visits(37, 60, 120)
        visits(37, 1, -1, done=0)  # booked
        visits(38, 50, 120)
        visits(38, 1, 1, done=0)   # attendance unknown
        visits(39, 0, 0)
        contacts["1"] = ci._contact({"name": "Пример", "phone": "79001239876"})
        contacts["2"] = ci._contact({"name": "Номер +7 (900) 123-45-67"})
        data = {"contacts": contacts, "events": events, "updated": now.timestamp()}
        self.d = ci.Directory(data, now, {STAS: {"name": "Стас"}, ILYA: {"name": "Илья"}})

    def ask(self, question, **context):
        return ci.maya_answer(self.d, dict(inline=True, question=question, **context), 120)

    def test_offer_then_confirmation_and_accidental_missing_space(self):
        first = self.ask("Посмотри", context_status="lost", context_rank=True, context_count=300)
        second = self.ask(QUESTION, context_status="lost")
        self.assertEqual(first, second)
        self.assertIn("300", first["reply"])
        self.assertIn("34", first["reply"])
        self.assertNotIn("Баз", first["reply"])
        result = first["directory"]
        self.assertTrue(result["rank"])
        self.assertEqual((result["total"], result["status"]), (34, "lost"))
        self.assertEqual([p["name"] for p in result["items"][:3]], ["Гость 33", "Гость 32", "Гость 31"])
        front, tied = result["items"][:2]
        self.assertEqual((front["visits"], front["usual"], front["usual_count"]), (40, "Стас", 25))
        self.assertEqual((tied["visits"], tied["usual"], tied["usual_count"]), (40, "", 0))

    def test_rank_whole_cohort_before_paging(self):
        pages = [self.ask(QUESTION, context_status="lost", page=i)["directory"] for i in (1, 2, 3)]
        self.assertEqual([len(p["items"]) for p in pages], [15, 15, 4])
        self.assertEqual([p["more"] for p in pages], [True, True, False])
        rows = [p for page in pages for p in page["items"]]
        self.assertEqual(len(set(p["name"] for p in rows)), 34)
        self.assertEqual([p["count"] for p in rows], sorted([*range(1, 32), 40, 40, 20], reverse=True))
        self.assertTrue(all(p["status"] == "lost" for p in rows))

    def test_master_followup_includes_visitors_whose_primary_barber_is_someone_else(self):
        expected = self.ask("А у Ильи?", context_status="lost", context_rank=True, context_count=300)
        self.assertNotIn("300", expected["reply"])
        result = expected["directory"]
        self.assertEqual((result["staff_id"], result["total"]), (ILYA, 3))
        self.assertEqual([p["count"] for p in result["items"]], [20, 17, 15])
        self.assertEqual([p["visits"] for p in result["items"]], [40, 20, 40])
        for q in ["Кто из этих 300 чаще всего ходил к Илье Третьякову?", "Посмотри"]:
            got = self.ask(q, context_status="lost", context_rank=True, context_staff=ILYA)
            self.assertEqual(got["directory"], result)
        primary = self.ask("Постоянные клиенты Ильи", context_status="lost", context_rank=True)
        self.assertEqual(primary["total"], 1)

    def test_unknown_group_does_not_leak_an_arbitrary_list(self):
        for q in (QUESTION, "Кто из этих 300 чаще всего был у Ильи?", "Посмотри", "Кто из них?"):
            answer = self.ask(q)
            self.assertNotIn("directory", answer)
            self.assertIn("групп", answer["reply"])
        self.assertNotIn("directory", self.ask(QUESTION, context_status="all"))
        self.assertNotIn("directory", self.ask("Да", context_count=300))

    def test_risk_overrides_prior_lost_and_respects_boundaries(self):
        result = self.ask("Покажи гостей из группы риска", context_status="lost", context_rank=True)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["directory"]["items"][0]["days"], 119)
        named = self.ask("Покажи группу «вероятно потеряны»")
        self.assertEqual(named["total"], 34)
        self.assertEqual(named["directory"]["items"][0]["days"], 120)
        self.assertFalse(named["directory"]["rank"])

    def test_followups_keep_only_safe_filters(self):
        filters = {"min_days": 130, "max_days": 10000000, "since_days": -1,
                   "search": "79001239876", "staff_id": ILYA, "page": 99}
        got = self.ask("Кто из них чаще бывал у мастера?", context_status="all", context_filters=filters)
        self.assertEqual(got["filters"], {"status": "all", "staff_id": 0, "min_days": 130, "page": 1})
        self.assertEqual(got["total"], 24)
        narrowed = self.ask("А по Илье?", context_status="lost",
                            context_filters={"relation": "primary", "max_days": 201})
        self.assertEqual(narrowed["total"], 1)
        replaced = self.ask("кто не приходил 180 дней?", context_filters={"min_days": 90})
        self.assertEqual(replaced["filters"]["min_days"], 180)
        for q in ("из этих 300", "Посмотри", "список всех клиентов", "кто из них чаще бывал у мастера"):
            self.assertEqual(self.ask(q, context_staff=ILYA, context_status="lost")["total"], 3)
        self.assertEqual(self.ask("дай список из группы риска")["total"], 1)
        self.assertEqual(self.ask("покажи тех кто давно не был")["total"], 35)

    def test_search_without_full_phone_or_hash_in_payload(self):
        for q in ("Когда был Пример?", "Найди 9876", "Найди 79001239876"):
            got = self.ask(q)
            self.assertEqual(got["total"], 1)
            self.assertEqual(got["directory"]["items"][0]["tail"], "9876")
            self.assertNotIn("search", got["filters"])
            self.assertNotIn("fixture-", json.dumps(got))
            self.assertNotIn("79001239876", json.dumps(got))
        self.assertNotIn("123-45-67", json.dumps(self.ask("Покажи потерянных")))
        legacy = ci.maya_answer(self.d, {"question": "Найди 9876"}, 120)
        self.assertNotIn("directory", legacy)
        self.assertIn("Пример", legacy["reply"])

    def test_size_reference_does_not_cut_off_the_cohort(self):
        x=self.ask("Дай список кто ходил чаще из этих 17",context_status="lost")
        self.assertEqual(x["total"],34)
        self.assertEqual(x["directory"]["suggest_top"],17)
        for q,kw in [("Дай список кто ходил чаще из этих 17",{"top_visits":17}),
                     ("Покажи 17 самых частых гостей из потерянных",{})]:
            first=self.ask(q,context_status="lost",**kw)["directory"]
            second=self.ask(q,context_status="lost",page=2,**kw)["directory"]
            self.assertEqual((first["total"],first["cohort_total"],first["more"]),(17,34,True))
            self.assertEqual((len(second["items"]),second["more"]),(2,False))
        self.assertEqual(self.ask("По всему салону", context_status="lost",context_staff=ILYA)["total"],34)

    def test_keep_the_selected_top_before_switching_barbers(self):
        answer=self.ask("Покажи 2 самых частых гостей из потерянных")
        self.assertEqual(answer["total"],2)
        subset=self.ask("А у Ильи?",context_status="lost",context_rank=True,context_filters=answer["filters"])
        self.assertEqual(subset["total"],2)
        self.assertEqual([p["count"] for p in subset["directory"]["items"]],[20,15])
        risk=self.ask("Покажи группу риска",context_filters=subset["filters"])
        self.assertEqual(risk["total"],1)
        self.assertNotIn("scope",risk["filters"])
