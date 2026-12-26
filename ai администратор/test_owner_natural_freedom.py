"""Regression tests for Stas's natural-language MAYA CEO screenshots + live thought stream."""
from __future__ import annotations

from datetime import datetime
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_club_acceptance as base
base._ensure_test_config()

import club_insights as ci
import owner_dialogue as od
import owner_agent as agent
import owner_grounding as proof


class TestOwnerNaturalFreedom(unittest.TestCase):
    def setUp(self):
        now = datetime(2026, 12, 18, 16, 1, tzinfo=ci.TZ)
        self.d = ci.Directory(
            dict(
                branch=ci.BRANCH,
                events=[[1, 10, 1461615, "2026-12-10 12:00", 1, 60, 2200]],
                updated=now.timestamp(),
                payments={"1": 1},
                # Realistic CRM contacts containing "Виктория", "Вика", and stray words
                contacts={
                    "10": ["Виктория Клиент", "h1", "1111"],
                    "11": ["Вика", "h2", "2222"],
                    "12": ["Чистая", "h3", "3333"],
                    "13": ["Раза", "h4", "4444"],
                    "14": ["Был", "h5", "5555"],
                    "15": ["Ходил", "h6", "6666"],
                },
            ),
            now,
            {
                1461615: dict(name="Стас Мосин"),
                1460233: dict(name="Илья Третьяков"),
                1461618: dict(name="Алексей Дарма"),
                3278920: dict(name="Александр Киянский"),
            },
        )
        self.yc = SimpleNamespace(company_id=ci.BRANCH)
        self.addCleanup(patch.stopall)
        patch.object(od, "context_for", side_effect=lambda o, d, q, x: dict(question=q, notes=[], history=[])).start()
        patch.object(od.db, "get_setting", return_value="60").start()

    def test_exact_screenshot_phrases_never_trigger_false_pii_block(self):
        phrases = [
            "Зарплату Вики ты вычитаешь когда присылаешь мне чистую прибыль",
            "А ты зарплату админа Вики оттуда вычла?",
            "Вика работает 2/2 и получает 2500₽ за выход",
            "2500₽ за смену Вика получает",
            "Зарплату Ильи покажи за декабрь",
            "График Стаса на сегодня",
            "Загрузка Алексея за эту неделю",
            "Дай мне список клиентов Саши  кто был у него больше одного раза И чтобы преимущественно клиент ходил только к нему",
            "А ты имя этих людей вставила?",
            "Отправь этим 11 людям пуш уведомление Уважаемый (вставь сюда имя ) ! «Мужская эстетика» поздравляет вас с наступающим! До Нового года всё меньше свободных слотов — успейте забронировать визит.",
            "Подставь имя каждого человека [имя] в пуш уведомление",
        ]
        for q in phrases:
            with self.subTest(question=q):
                with patch.object(agent.llm, "complete", return_value=dict(role="assistant", content="Считаю свободно.")) as mock_llm:
                    res = od.reply(self.yc, self.d, 1, q, None, rid="a" * 32)
                    self.assertFalse(res.get("private"), f"False PII block on: {q} -> {res}")
                    self.assertNotIn("Вижу личные данные", res.get("reply", ""))
                    mock_llm.assert_called()
                    # Ensure raw staff names never leak to external LLM
                    user_sent = str(mock_llm.call_args.args[0][-1]["content"]).lower()
                    self.assertNotIn("вики", user_sent)
                    self.assertNotIn("вика", user_sent)
                    self.assertNotIn("ильи", user_sent)
                    self.assertNotIn("стаса", user_sent)

    def test_conversational_math_with_2_2_schedule_and_2500_is_grounded_and_not_replaced_by_canned_card(self):
        facts = [
            {
                "start_date": "2026-12-01",
                "end_date": "2026-12-18",
                "total_revenue": 529980,
                "service_revenue": 529980,
                "hired_salary_total": 189980,
                "revenue_after_hired_payroll": 340000,
                "admin_staff_code": "А1",
                "admin_shift_rate_rub": 2500,
            }
        ]
        question = "А1 работает 2/2 и получает 2500₽ за выход"
        llm_answer = (
            "При графике 2/2 за 18 дней декабря у А1 выходит 9 смен по 2 500 ₽ — это 22 500 ₽. "
            "Если вычесть 22 500 ₽ из остатка после мастеров 340 000 ₽, чистый остаток до аренды и налогов составит 317 500 ₽."
        )
        self.assertTrue(proof.grounded(llm_answer, facts, question=question))

        # Full agent turn test: verify answer is NOT replaced with "Показываю проверенные цифры YCLIENTS."
        tool_call_msg = dict(
            role="assistant",
            content=None,
            tool_calls=[
                dict(
                    type="function",
                    id="tc_fin_1",
                    function=dict(
                        name="get_finance_report",
                        arguments=json.dumps({"start_date": "2026-12-01", "end_date": "2026-12-18"}),
                    ),
                )
            ],
        )
        final_msg = dict(role="assistant", content=llm_answer)
        fake_report = {
            **facts[0],
            "goods_revenue": 0,
            "certificate_revenue": 0,
            "abonement_revenue": 0,
            "_card": "Финансовый отчёт · 01.12.2026 – 18.12.2026\nВыручка · 529 980 ₽",
        }
        thoughts_seen = []
        with patch.object(agent.llm, "complete", side_effect=[tool_call_msg, final_msg]), \
             patch.object(agent.owner_tools, "execute", return_value=dict(fake_report)):
            orig_ctx = od.context_for
            with patch.object(od, "context_for", side_effect=lambda o, d, q, x: {**orig_ctx(o, d, q, x), "_thought_cb": thoughts_seen.append}):
                res = od.reply(self.yc, self.d, 1, "Вика работает 2/2 и получает 2500₽ за выход", None)
        self.assertIn("317 500 ₽", res["reply"])
        self.assertIn("Виктории", res["reply"])
        self.assertNotIn("Показываю проверенные цифры YCLIENTS", res["reply"])
        self.assertTrue(any("YCLIENTS" in t for t in thoughts_seen), f"Expected YCLIENTS tool thought in {thoughts_seen}")


if __name__ == "__main__":
    unittest.main()
