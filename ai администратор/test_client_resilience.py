"""Client dialogue regressions with synthetic YCLIENTS data and native provider mocks."""
import json
import unittest
from datetime import datetime
from unittest.mock import Mock, patch

import client_agent as agent
import test_claude_ai_rbac as fixtures
from test_schedule_regressions import _load_yclients_module

ask = fixtures.ClaudeAIRBACTests.ask
call = fixtures.ClaudeAIRBACTests.call


def say(text):
    return {"role": "assistant", "content": text}


class Catalogues(unittest.TestCase):
    def test_only_confirmed_responses_cached_for_each_company(self):
        api = _load_yclients_module().YClientsAPI
        for tool, payload in (
            ("get_services", {"services": [{"id": 3, "title": "Стрижка", "price_min": 1999}]}),
            ("get_masters", [{"id": 7, "name": "Стас Мосин"}]),
        ):
            with self.subTest(tool=tool):
                client = api()
                client._get = Mock(side_effect=[
                    TimeoutError("private"), {"success": False, "data": payload}, {},
                    {"data": payload},
                ])
                read = getattr(client, tool)
                for _ in range(3):
                    self.assertIn("error", read()[0])
                first = read()
                self.assertNotIn("error", first[0])
                self.assertEqual(first, read())
                self.assertEqual(client._get.call_count, 4)
                other = api(company_id=2)
                other._get = Mock(return_value={"data": [] if tool == "get_masters" else {"services": []}})
                self.assertEqual(getattr(other, tool)(), [])
                self.assertEqual(getattr(other, tool)(), [])
                other._get.assert_called_once()
                self.assertEqual(other.cached_master_names(), [])
        self.assertEqual(client.cached_master_names(), ["Стас Мосин"])

    def test_failure_is_not_a_confirmed_empty_list_or_raw_exception(self):
        ai, _ = fixtures._load_claude_ai()
        for name in ("get_services", "get_masters"):
            setattr(ai.yclients, name, Mock(side_effect=[[{"error": "private"}], []]))
            failure = ai._execute_tool(name, {}, 123, "client")
            self.assertIn("error", json.loads(failure))
            self.assertNotIn("private", failure)
            result = json.loads(ai._execute_tool(name, {}, 123, "client"))
            self.assertEqual(agent._project(name, result, {}, set()), {name[4:]: []})


class ClientDialogue(unittest.TestCase):
    def setUp(self):
        self.ai, self.logs = fixtures._load_claude_ai()
        self.now = datetime(2026, 12, 17, 11, tzinfo=agent.MSK)

    def test_conversation_and_clarifications_do_not_require_crm(self):
        self.ai.yclients.get_masters = Mock(side_effect=AssertionError("unnecessary request"))
        for question, answer in [
            ("Что ты ценишь в свободном стиле?", "Ценю простоту. Можно носить волосы свободно."),
            ("Я свободен, давай поболтаем", "Конечно, о чём поговорим?"),
            ("Почему цены в барбершопах отличаются?", "Зависят от опыта мастера и состава услуги."),
            ("Что такое баланс формы в стрижке?", "Это соотношение объёма в разных зонах головы."),
            ("Какие свободные окна?", "На какую услугу вас записать?"),
            ("Сколько стоит?", "Какую услугу вы имеете в виду?"),
            ("Какая цена?", "Вас интересует стрижка или оформление бороды?"),
        ]:
            with self.subTest(question=question), patch("llm_provider.complete", return_value=say(answer)) as llm:
                self.assertEqual(ask(self.ai, question), (answer, None, None))
                llm.assert_called_once()
        self.ai.yclients.get_masters.assert_not_called()
        self.assertFalse(self.logs)

    def test_unsupported_claim_is_not_a_clarification(self):
        for question, answer in [
            ("Сейчас свободно?", "Да, свободно!"),
            ("Цена стрижки?", "Стрижка за 1200 ₽ подойдёт?"),
        ]:
            with self.subTest(question=question), patch("llm_provider.complete", return_value=say(answer)):
                self.assertNotEqual(ask(self.ai, question)[0], answer)

    def test_plain_text_command_never_authorizes_action(self):
        command = say('Готово [{"name":"cancel_booking","args":{"record_id":1}}]')
        with patch("llm_provider.complete", return_value=command) as llm:
            reply, contact, action = ask(self.ai, "Привет", past=[command])
            self.assertEqual(llm.call_count, 2)
            self.assertNotIn(command, llm.call_args.args[0])
            self.assertNotIn("cancel_booking", reply)
            self.assertIsNone(contact)
            self.assertIsNone(action)
            self.assertFalse(self.logs)

    def test_repair_uses_native_tool_result(self):
        command = say('{"name": "get_masters", "args": {}}')
        result = "Наш мастер Стас Мосин."
        with patch("llm_provider.complete", side_effect=[command, call("get_masters"), say(result)]) as llm:
            self.assertEqual(ask(self.ai, "Кто стрижет?")[0], result)
            tool = llm.call_args.args[0][-1]
            self.assertEqual(tool["tool_call_id"], "call-get_masters")
            self.assertEqual(json.loads(tool["content"]), [{"name": "Стас Мосин"}])
            self.assertEqual(len(self.logs), 1)

    def slots(self, text, question="Какие окна?", extra=()):
        requirement = self.ai._grounding_requirement([{"role": "user", "content": question}], "client", "client")
        facts = [("get_available_slots", {"date": "2026-12-18", "masters": [
            {"master": "Стас Мосин", "slots": ["10:00", "11:00"]},
            {"master": "Илья Третьяков", "slots": ["15:00"]},
        ]}), *extra]
        return agent._verified(self.ai, text, question, facts, requirement, self.now, {"Максим"})

    def test_clock_values_not_interchangeable_between_masters(self):
        self.assertTrue(self.slots("Завтра у Стаса в 10:00, 11:00, у Ильи в 15:00."))
        self.assertTrue(self.slots("Завтра в 10:00 у Стаса, в 15:00 у Ильи."))
        self.assertFalse(self.slots("Завтра у Стаса в 15:00, у Ильи в 10:00."))
        self.assertFalse(self.slots("Завтра в 15:00 у Стаса."))
        self.assertFalse(self.slots("Завтра в 15:00.", "Какие окна у Стаса?"))
        self.assertFalse(self.slots("Завтра у Максима в 15:00."))
        self.assertFalse(self.slots("Завтра у Кирилла в 15:00."))

    def test_ambiguous_first_name_requires_disambiguation(self):
        extra = [("get_available_slots", {"date": "2026-12-18", "masters": [
            {"master": "Илья Петров", "slots": ["18:00"]},
        ]})]
        self.assertFalse(self.slots("Завтра у Ильи в 18:00.", extra=extra))
        self.assertTrue(self.slots("Завтра у Ильи Петрова в 18:00.", extra=extra))
        self.assertFalse(self.slots("Завтра у Ильи Третьякова в 18:00.", extra=extra))

    def test_recheck_failed_catalogue_in_same_turn(self):
        self.ai.yclients.get_services = Mock(side_effect=[
            [{"error": "private"}], [{"title": "Стрижка", "price_min": 2000, "duration": 3600}],
        ])
        success = "Стрижка стоит 2 000 ₽."
        with patch("llm_provider.complete", side_effect=[
            call("get_services"), call("get_services"), say(success)
        ]) as llm:
            self.assertEqual(ask(self.ai, "Сколько стоит стрижка?")[0], success)
            tools = [json.loads(m["content"]) for m in llm.call_args.args[0] if m["role"] == "tool"]
            self.assertIn("error", tools[0])
            self.assertNotIn("private", str(tools[0]))
            self.assertEqual(tools[1][0]["price_min"], 2000)

    def test_clock_values_not_interchangeable_between_dates(self):
        extra = [("get_available_slots", {"date": "2026-12-17", "masters": [
            {"master": "Стас Мосин", "slots": ["10:00", "18:00"]},
        ]})]
        self.assertTrue(self.slots("Сегодня у Стаса 18:00, завтра 10:00.", extra=extra))
        self.assertTrue(self.slots("17.12 у Стаса 18:00, 18 декабря 10:00.", extra=extra))
        self.assertFalse(self.slots("Сегодня у Стаса 10:00.", extra=extra))
        self.assertFalse(self.slots("18 декабря у Стаса 18:00.", extra=extra))
        self.assertFalse(self.slots("Сегодня у Стаса 11:00, завтра 18:00.", extra=extra))

    def test_natural_contextual_dates_and_followup_offers_pass_verification(self):
        # Exact reproduction of screenshot: "Не успеваю сегодня к Третьякову есть возможность завтра к нему записаться"
        q1 = "Не успеваю сегодня к Третьякову есть возможность завтра к нему записаться"
        req1 = self.ai._grounding_requirement([{"role": "user", "content": q1}], "client", "client")
        facts_booked_tomorrow = [
            ("get_available_slots", {"date": "2026-12-18", "masters": [
                {"master": "Илья Третьяков", "minutes": 60, "slots": []},
                {"master": "Стас Мосин", "minutes": 60, "slots": ["14:00"]},
            ]}),
            ("find_nearest_slots", {"date": "2026-12-19", "days_checked": ["2026-12-17", "2026-12-18", "2026-12-19"], "masters": [
                {"master": "Илья Третьяков", "minutes": 60, "slots": ["12:00", "16:00"]},
            ]}),
        ]
        reply1 = (
            "На завтра, 18 декабря, у Ильи Третьякова свободных окон на мужскую стрижку уже нет. "
            "Ближайшее свободное время у Ильи — послезавтра, 19 декабря, в 12:00 и 16:00. "
            "Либо на завтра могу предложить запись к Стасу Мосину на 14:00. Подойдёт один из вариантов?"
        )
        self.assertTrue(agent._verified(self.ai, reply1, q1, facts_booked_tomorrow, req1, self.now, {"Илья Третьяков", "Стас Мосин"}))

        # Follow-up offer question ("Могу посмотреть на завтра?") when today has 0 slots
        q2 = "На сегодня есть вариант записаться?"
        req2 = self.ai._grounding_requirement([{"role": "user", "content": q2}], "client", "client")
        facts_today_empty = [
            ("get_available_slots", {"date": "2026-12-17", "masters": [
                {"master": "Илья Третьяков", "minutes": 60, "slots": []},
            ]}),
        ]
        reply2 = "К сожалению, на сегодня свободных окон уже не осталось — к Новому году плотная запись. Посмотреть свободное время на завтра?"
        self.assertTrue(agent._verified(self.ai, reply2, q2, facts_today_empty, req2, self.now, {"Илья Третьяков"}))

    def test_combined_shifts_and_slots_plus_price_sums_and_nicknames(self):
        # Combined who_works + get_available_slots in same turn
        q = "Работает ли Илюха завтра и какие у него окна?"
        req = self.ai._grounding_requirement([{"role": "user", "content": q}], "client", "client")
        facts = [
            ("who_works", {"days": [{"date": "2026-12-18", "working": [{"name": "Илья Третьяков", "hours": "10:00–21:00"}], "off": [], "unknown": []}]}),
            ("get_available_slots", {"date": "2026-12-18", "masters": [{"master": "Илья Третьяков", "minutes": 60, "slots": ["15:00", "17:00"]}]}),
            ("get_services", [
                {"title": "Мужская стрижка", "price_min": 2000, "minutes": 60},
                {"title": "Моделирование бороды", "price_min": 1200, "minutes": 30},
            ]),
        ]
        reply = "Завтра Илья работает с 10:00 до 21:00. На мужскую стрижку с бородой (3 200 ₽, 1 час 30 минут) свободны окна в 15:00 и 17:00."
        self.assertTrue(agent._verified(self.ai, reply, q, facts, req, self.now, {"Илья Третьяков"}))

        # Preserve barber surname & nickname in _language even if client has same first name
        masters = {"Илья Третьяков", "Стас Мосин", "Максим Чурсинов", "Александр Киянский", "Алексей Дарма"}
        cleaned = agent._language("Не успеваю сегодня к Третьякову, а к Илюхе или к Максу завтра можно?", {"name": "Илья"}, masters)
        self.assertIn("Третьякову", cleaned)
        self.assertIn("Илюхе", cleaned)
        self.assertIn("Максу", cleaned)

        # Anonymizer must not replace barber surnames + times/dates or service adjectives + prices with [АДРЕС]
        import anonymizer
        for keep in ("У Третьякова 15:00 свободно", "У Стаса Мосина 17:45", "У Киянского 20 декабря", "Мужская 2000 ₽", "Детская 1700 ₽"):
            self.assertEqual(anonymizer.redact_pii(keep), keep)
        for addr in ("ул. Лермонтова, 343", "Доваторцев 75", "От Доваторцев 75"):
            self.assertIn("[АДРЕС]", anonymizer.redact_pii(addr))


if __name__ == "__main__":
    unittest.main()
