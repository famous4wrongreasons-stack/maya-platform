import importlib
import json
import sys
import types
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


def _load_claude_ai():
    logs = []
    admin_ids = {948205934, 339683535}

    fake_anthropic = types.ModuleType("anthropic")

    class _DummyAnthropic:
        def __init__(self, *args, **kwargs):
            pass

    fake_anthropic.Anthropic = _DummyAnthropic

    fake_httpx = types.ModuleType("httpx")

    class _DummyClient:
        def __init__(self, *args, **kwargs):
            pass

    fake_httpx.Client = _DummyClient
    fake_httpx.Response = type("Response", (), {})

    fake_ai_billing = types.ModuleType("ai_billing")
    fake_ai_billing.log_openai_usage = lambda *args, **kwargs: None
    fake_ai_billing.log_anthropic_usage = lambda *args, **kwargs: None

    fake_database = types.ModuleType("database")
    fake_database.log_tool_call = lambda *args, **kwargs: logs.append(args)
    fake_database.get_client = lambda uid: None
    fake_database.is_admin = lambda user_id: int(user_id) in admin_ids
    fake_database.get_master_by_chat_id = lambda user_id: None
    fake_database.get_maya_audience_stats = lambda: {
        "telegram_connected": 22,
        "identified_clients": 13,
        "marketing_consented": 14,
        "reactivation_reachable": 7,
    }

    fake_config = types.ModuleType("config")
    fake_config.PROXY_URL = ""
    fake_config.OPENAI_API_KEY = ""
    fake_config.OPENAI_BASE_URL = "https://example.test/v1"
    fake_config.OPENAI_CHAT_MODEL = "gpt-test"
    fake_config.OPENAI_FAST_MODEL = "gpt-test-fast"
    fake_config.OPENAI_TELEGRAM_CHAT_MODEL = "gpt-test-telegram"
    fake_config.OPENAI_PWA_CHAT_MODEL = "gpt-5.5-pro"
    fake_config.OPENAI_CLIENT_REASONING_EFFORT = "medium"
    fake_config.OPENAI_VOICE_CHAT_MODEL = "gpt-test-voice"
    fake_config.DEEPSEEK_API_KEY = "deepseek-test-key"
    fake_config.DEEPSEEK_BASE_URL = "https://deepseek.example.test"
    fake_config.DEEPSEEK_PROXY_URL = ""
    fake_config.DEEPSEEK_THINKING = "disabled"

    fake_identity_utils = types.ModuleType("identity_utils")

    def _resolve_ai_role(*, is_founder: bool, is_admin: bool, is_master: bool):
        if is_founder:
            return "founder"
        if is_admin:
            return "manager"
        if is_master:
            return "master"
        return "client"

    fake_identity_utils.resolve_ai_role = _resolve_ai_role

    fake_memory = types.ModuleType("memory")
    fake_memory.build_context = lambda user_id: ""

    fake_prompts = types.ModuleType("prompts")
    fake_prompts.SYSTEM_PROMPT = "test"

    fake_yclients = types.ModuleType("yclients")

    class _DummyYClientsAPI:
        company_id = 503759
        def __init__(self, *args, **kwargs):
            pass

        def get_services(self, *args, **kwargs):
            return []

        def get_masters(self, *args, **kwargs):
            return [{"id": 7, "name": "Стас Мосин"}]

        def change_staff_day_schedule(self, **kwargs):
            return {
                "success": True,
                "status": "applied" if kwargs.get("apply") else "preview",
                "staff_id": kwargs.get("staff_id"),
                "date": kwargs.get("date_str"),
                "proposed_slots": [],
            }

    fake_yclients.YClientsAPI = _DummyYClientsAPI
    fake_yclients.get_schedule_from_file = lambda *args, **kwargs: []
    fake_yclients.get_day_hours = lambda *args, **kwargs: None

    fake_owner_ai = types.ModuleType("owner_ai")
    fake_owner_ai.daily_briefing = lambda: {"date": "2026-07-08", "ok": True}
    fake_owner_ai.command_center = lambda: {
        "version": "owner_command_center_v1",
        "control_focus": {"headline": "Фокус контроля", "items": [{"title": "Контроль"}]},
        "summary": {"top_control": {"title": "Контроль"}},
        "control_queue": [{"title": "Контроль"}],
    }
    fake_owner_ai.run_autonomous_director_tick = lambda **kwargs: {
        "ok": True,
        "mode": "supervised_autopilot",
        "created_count": min(int(kwargs.get("limit") or 5), 2),
        "created": [],
        "note": "Созданы только внутренние контрольные задачи.",
    }
    fake_owner_ai.run_autopilot_supervision_tick = lambda **kwargs: {
        "ok": True,
        "mode": "internal_supervision",
        "applied_count": min(int(kwargs.get("limit") or 8), 3),
        "created_count": 1,
        "updated_count": 2,
        "note": "Внутренний контроль проведён.",
    }
    fake_owner_ai.run_execution_loop_tick = lambda **kwargs: {
        "ok": True,
        "mode": "closed_loop_control",
        "created_count": min(int(kwargs.get("limit") or 6), 2),
        "skipped_count": 0,
        "note": "Замкнутый цикл проверен.",
    }
    fake_owner_ai.run_operating_rhythm_tick = lambda **kwargs: {
        "ok": True,
        "mode": "safe_scheduler",
        "skipped": False,
        "summary": {"created_count": 1, "updated_count": 1, "safe_only": True},
        "note": "Операционный ритм выполнен.",
    }
    fake_owner_ai.create_control_task = lambda **kwargs: {
        "ok": True,
        "task_id": 7,
        "control_item": {
            "title": kwargs.get("title"),
            "status": kwargs.get("priority") or "medium",
        },
    }
    fake_owner_ai.update_control_task = lambda **kwargs: {
        "ok": True,
        "task": {
            "id": kwargs.get("task_id"),
            "status": "done" if kwargs.get("action") == "complete" else "pending",
        },
    }
    fake_owner_ai.master_performance = lambda: {
        "top_profit_master": {"name": "Мастер 1", "profit_after_salary_rub": 26000},
        "top_gross_master": {"name": "Мастер 1", "gross_rub": 40000},
        "note": "Вклад после процента.",
    }
    fake_owner_ai.owner_action_payload = lambda task, **kwargs: {
        "kind": "run_job",
        "job": task,
        "label": "Запустить",
        "title": kwargs.get("title") or "Тест",
    }
    fake_growth_planner = types.ModuleType("growth_planner")
    fake_growth_planner.get_growth_plan = lambda **kwargs: {
        "version": "maya_growth_plan_v1",
        "role": kwargs.get("role"),
        "masters": [],
    }
    fake_growth_planner.set_growth_goal = lambda **kwargs: {
        "ok": True,
        "goal": {"target_rub": kwargs.get("target_rub")},
    }

    for name, module in {
        "anthropic": fake_anthropic,
        "httpx": fake_httpx,
        "ai_billing": fake_ai_billing,
        "database": fake_database,
        "config": fake_config,
        "identity_utils": fake_identity_utils,
        "memory": fake_memory,
        "prompts": fake_prompts,
        "yclients": fake_yclients,
        "owner_ai": fake_owner_ai,
        "growth_planner": fake_growth_planner,
    }.items():
        sys.modules[name] = module

    sys.modules.pop("claude_ai", None)
    mod = importlib.import_module("claude_ai")
    mod._ROLE_TOOLS_CACHED.clear()
    mod._ROLE_MODE_TOOLS_CACHED.clear()
    return mod, logs


class ClaudeAIRBACTests(unittest.TestCase):
    def native(self, *replies):
        provider = patch("llm_provider.complete", side_effect=replies)
        self.addCleanup(provider.stop)
        return provider.start()

    @staticmethod
    def call(name, **params):
        return {"role": "assistant", "content": None, "reasoning_content": "internal",
                "tool_calls": [{"id": "call-" + name, "type": "function",
                                "extra_content": {"google": {"thought_signature": "native"}},
                                "function": {"name": name, "arguments": json.dumps(params)}}]}

    @staticmethod
    def ask(ai, text, past=None, uid=123):
        return ai.get_ai_response([*(past or []), {"role": "user", "content": text}], user_id=uid, mode="client")

    def test_manager_gets_only_role_aware_growth_plan(self):
        claude_ai, _ = _load_claude_ai()
        result = json.loads(claude_ai._execute_tool("get_growth_plan", {}, user_id=339683535))
        self.assertEqual(result["role"], "manager")
        self.assertTrue(claude_ai._authorize("manager", "get_growth_plan"))
        self.assertFalse(claude_ai._authorize("client", "get_growth_plan"))

    def test_founder_can_set_growth_goal(self):
        claude_ai, _ = _load_claude_ai()
        result = json.loads(claude_ai._execute_tool(
            "set_growth_goal",
            {"target_rub": 1500000, "workstations_count": 5},
            user_id=948205934,
        ))
        self.assertTrue(result["ok"])
        self.assertEqual(result["goal"]["target_rub"], 1500000)

    def test_manager_can_read_maya_audience_stats(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool("get_maya_audience_stats", {}, user_id=339683535)
        )

        self.assertEqual(result["telegram_connected"], 22)
        self.assertEqual(result["reactivation_reachable"], 7)
        self.assertEqual(logs[-1][1], "manager")
        self.assertEqual(logs[-1][2], "get_maya_audience_stats")
        self.assertEqual(logs[-1][3], "read")
        self.assertTrue(logs[-1][4])

    def test_client_cannot_read_maya_audience_stats(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool("get_maya_audience_stats", {}, user_id=123456)
        )

        self.assertIn("error", result)
        self.assertEqual(logs[-1][1], "client")
        self.assertEqual(logs[-1][2], "get_maya_audience_stats")
        self.assertEqual(logs[-1][3], "read")
        self.assertFalse(logs[-1][4])

    def test_manager_admin_cannot_call_owner_director_tools(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(claude_ai._execute_tool("get_daily_briefing", {}, user_id=339683535))

        self.assertIn("error", result)
        self.assertTrue(logs)
        self.assertEqual(logs[-1][1], "manager")
        self.assertEqual(logs[-1][2], "get_daily_briefing")
        self.assertFalse(logs[-1][4])

        result = json.loads(
            claude_ai._execute_tool("run_autonomous_director_tick", {"limit": 2}, user_id=339683535)
        )
        self.assertIn("error", result)
        self.assertEqual(logs[-1][1], "manager")
        self.assertEqual(logs[-1][2], "run_autonomous_director_tick")
        self.assertFalse(logs[-1][4])

        result = json.loads(
            claude_ai._execute_tool("run_autopilot_supervision_tick", {"limit": 3}, user_id=339683535)
        )
        self.assertIn("error", result)
        self.assertEqual(logs[-1][1], "manager")
        self.assertEqual(logs[-1][2], "run_autopilot_supervision_tick")
        self.assertFalse(logs[-1][4])

        result = json.loads(
            claude_ai._execute_tool("run_execution_loop_tick", {"limit": 2}, user_id=339683535)
        )
        self.assertIn("error", result)
        self.assertEqual(logs[-1][1], "manager")
        self.assertEqual(logs[-1][2], "run_execution_loop_tick")
        self.assertFalse(logs[-1][4])

        result = json.loads(
            claude_ai._execute_tool("run_operating_rhythm_tick", {"force": True}, user_id=339683535)
        )
        self.assertIn("error", result)
        self.assertEqual(logs[-1][1], "manager")
        self.assertEqual(logs[-1][2], "run_operating_rhythm_tick")
        self.assertFalse(logs[-1][4])

    def test_founder_can_prepare_salon_action_without_execution(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool(
                "salon_action",
                {"task": "reactivation", "title": "Вернуть клиентов"},
                user_id=948205934,
            )
        )

        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["kind"], "run_job")
        self.assertEqual(result["job"], "reactivation")
        self.assertTrue(logs)
        self.assertEqual(logs[-1][1], "founder")
        self.assertEqual(logs[-1][2], "salon_action")
        self.assertTrue(logs[-1][4])

    def test_founder_can_read_master_performance(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool("get_master_performance", {}, user_id=948205934)
        )

        self.assertEqual(result["top_profit_master"]["name"], "Мастер 1")
        self.assertEqual(result["top_profit_master"]["profit_after_salary_rub"], 26000)
        self.assertTrue(logs)
        self.assertEqual(logs[-1][1], "founder")
        self.assertEqual(logs[-1][2], "get_master_performance")
        self.assertTrue(logs[-1][4])

    def test_manager_business_report_view_redacts_salary_and_profit(self):
        claude_ai, _logs = _load_claude_ai()

        result = claude_ai._manager_business_report_view({
            "total_gross": 100000,
            "salary_total": 35000,
            "profit_after_salary_total_rub": 65000,
            "masters": [
                {
                    "name": "Мастер 1",
                    "gross": 60000,
                    "salary": 21000,
                    "percent": 35,
                    "profit_after_salary_rub": 39000,
                }
            ],
        })

        self.assertEqual(result["total_gross"], 100000)
        self.assertNotIn("salary_total", result)
        self.assertNotIn("profit_after_salary_total_rub", result)
        self.assertEqual(result["masters"][0]["gross"], 60000)
        self.assertNotIn("salary", result["masters"][0])
        self.assertNotIn("profit_after_salary_rub", result["masters"][0])

    def test_founder_can_read_owner_command_center(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool("get_owner_command_center", {}, user_id=948205934)
        )

        self.assertEqual(result["version"], "owner_command_center_v1")
        self.assertEqual(result["control_focus"]["headline"], "Фокус контроля")
        self.assertEqual(result["summary"]["top_control"]["title"], "Контроль")
        self.assertEqual(result["control_queue"][0]["title"], "Контроль")
        self.assertTrue(logs)
        self.assertEqual(logs[-1][1], "founder")
        self.assertEqual(logs[-1][2], "get_owner_command_center")
        self.assertTrue(logs[-1][4])

    def test_founder_can_create_owner_control_task(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool(
                "create_owner_control_task",
                {"title": "Проверить план-факт", "priority": "high", "due_in_days": 1},
                user_id=948205934,
            )
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["task_id"], 7)
        self.assertEqual(result["control_item"]["title"], "Проверить план-факт")
        self.assertEqual(logs[-1][1], "founder")
        self.assertEqual(logs[-1][2], "create_owner_control_task")
        self.assertEqual(logs[-1][3], "write")
        self.assertTrue(logs[-1][4])

    def test_founder_can_update_owner_control_task(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool(
                "update_owner_control_task",
                {"task_id": 7, "action": "complete", "note": "Проверено"},
                user_id=948205934,
            )
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["task"]["id"], 7)
        self.assertEqual(result["task"]["status"], "done")
        self.assertEqual(logs[-1][1], "founder")
        self.assertEqual(logs[-1][2], "update_owner_control_task")
        self.assertEqual(logs[-1][3], "write")
        self.assertTrue(logs[-1][4])

    def test_founder_can_run_autonomous_director_tick(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool(
                "run_autonomous_director_tick",
                {"limit": 2},
                user_id=948205934,
            )
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "supervised_autopilot")
        self.assertEqual(result["created_count"], 2)
        self.assertEqual(logs[-1][1], "founder")
        self.assertEqual(logs[-1][2], "run_autonomous_director_tick")
        self.assertEqual(logs[-1][3], "write")
        self.assertTrue(logs[-1][4])

    def test_founder_can_run_autopilot_supervision_tick(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool(
                "run_autopilot_supervision_tick",
                {"limit": 3},
                user_id=948205934,
            )
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "internal_supervision")
        self.assertEqual(result["applied_count"], 3)
        self.assertEqual(result["created_count"], 1)
        self.assertEqual(result["updated_count"], 2)
        self.assertEqual(logs[-1][1], "founder")
        self.assertEqual(logs[-1][2], "run_autopilot_supervision_tick")
        self.assertEqual(logs[-1][3], "write")
        self.assertTrue(logs[-1][4])

    def test_founder_can_run_execution_loop_tick(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool(
                "run_execution_loop_tick",
                {"limit": 2},
                user_id=948205934,
            )
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "closed_loop_control")
        self.assertEqual(result["created_count"], 2)
        self.assertEqual(logs[-1][1], "founder")
        self.assertEqual(logs[-1][2], "run_execution_loop_tick")
        self.assertEqual(logs[-1][3], "write")
        self.assertTrue(logs[-1][4])

    def test_founder_can_run_operating_rhythm_tick(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool(
                "run_operating_rhythm_tick",
                {"force": True},
                user_id=948205934,
            )
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "safe_scheduler")
        self.assertFalse(result["skipped"])
        self.assertEqual(logs[-1][1], "founder")
        self.assertEqual(logs[-1][2], "run_operating_rhythm_tick")
        self.assertEqual(logs[-1][3], "write")
        self.assertTrue(logs[-1][4])

    def test_pro_model_uses_responses_api_route(self):
        claude_ai, _logs = _load_claude_ai()
        seen = {}

        def _fake_responses_completion(body):
            seen["body"] = body
            return {
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "Готово."}],
                    },
                    {
                        "type": "function_call",
                        "call_id": "call_1",
                        "name": "salon_action",
                        "arguments": json.dumps({"task": "reactivation"}),
                    },
                ],
            }

        claude_ai._responses_completion = _fake_responses_completion
        claude_ai._chat_completion = lambda _body: self.fail("Chat Completions route must not be used for -pro models")

        text, tool_uses = claude_ai._brain_turn(
            [{"role": "user", "content": "Покажи action"}],
            user_id=948205934,
            role="founder",
            mdl="gpt-5.5-pro",
            max_tokens=420,
            disabled_tools=set(),
            mode="staff",
        )

        self.assertEqual(text, "Готово.")
        self.assertEqual(len(tool_uses), 1)
        self.assertEqual(tool_uses[0].name, "salon_action")
        self.assertEqual(tool_uses[0].input, {"task": "reactivation"})
        self.assertEqual(seen["body"]["model"], "gpt-5.5-pro")
        self.assertIn("input", seen["body"])
        self.assertNotIn("messages", seen["body"])
        self.assertGreaterEqual(seen["body"]["max_output_tokens"], 2048)

    def test_client_pro_keeps_model_and_uses_medium_reasoning(self):
        claude_ai, _logs = _load_claude_ai()

        body = claude_ai._responses_body(
            [{"role": "user", "content": "Хочу записаться на стрижку"}],
            user_id=123,
            role="client",
            model="gpt-5.5-pro",
            mode="client",
        )

        self.assertEqual(body["model"], "gpt-5.5-pro")
        self.assertEqual(body["reasoning"], {"effort": "medium"})
        self.assertTrue(body["parallel_tool_calls"])

    def test_staff_pro_does_not_get_client_reasoning_override(self):
        claude_ai, _logs = _load_claude_ai()

        body = claude_ai._responses_body(
            [{"role": "user", "content": "Покажи отчёт"}],
            user_id=948205934,
            role="founder",
            model="gpt-5.5-pro",
            mode="staff",
        )

        self.assertNotIn("reasoning", body)

    def test_deepseek_pro_uses_chat_completions_without_thinking(self):
        claude_ai, _logs = _load_claude_ai()

        body = claude_ai._openai_body(
            [{"role": "user", "content": "Хочу записаться на стрижку"}],
            user_id=123,
            role="client",
            model="deepseek-v4-pro",
            mode="client",
        )

        self.assertFalse(claude_ai._uses_responses_api(body["model"]))
        self.assertIn("messages", body)
        self.assertNotIn("input", body)
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertEqual(body["max_tokens"], 1024)

    def test_deepseek_request_uses_direct_endpoint_and_separate_client(self):
        claude_ai, _logs = _load_claude_ai()
        seen = {}

        class _Response:
            status_code = 200

            @staticmethod
            def json():
                return {"choices": [{"message": {"content": "Готово."}}]}

        class _Client:
            @staticmethod
            def post(url, headers, json):
                seen.update(url=url, headers=headers, body=json)
                return _Response()

        claude_ai._deepseek_client = _Client()
        claude_ai._openai_client = object()
        data = claude_ai._chat_completion({
            "model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": "Привет"}],
        })

        self.assertEqual(data["choices"][0]["message"]["content"], "Готово.")
        self.assertEqual(seen["url"], "https://deepseek.example.test/chat/completions")
        self.assertEqual(seen["headers"]["Authorization"], "Bearer deepseek-test-key")

    def test_deepseek_tool_call_uses_existing_server_tool_loop(self):
        claude_ai, _logs = _load_claude_ai()
        claude_ai._responses_completion = lambda _body: self.fail(
            "DeepSeek V4 Pro must not use OpenAI Responses API"
        )
        claude_ai._chat_completion = lambda _body: {
            "choices": [{
                "message": {
                    "content": "",
                    "tool_calls": [{
                        "id": "call_ds_1",
                        "type": "function",
                        "function": {
                            "name": "get_services",
                            "arguments": "{}",
                        },
                    }],
                }
            }],
            "usage": {},
        }

        text, tool_uses = claude_ai._brain_turn(
            [{"role": "user", "content": "Сколько стоит стрижка?"}],
            user_id=123,
            role="client",
            mdl="deepseek-v4-pro",
            max_tokens=1024,
            disabled_tools=set(),
            mode="client",
        )

        self.assertEqual(text, "")
        self.assertEqual(len(tool_uses), 1)
        self.assertEqual(tool_uses[0].name, "get_services")
        self.assertEqual(tool_uses[0].input, {})

    def test_factual_price_reply_is_blocked_when_model_skips_tool(self):
        claude_ai, _logs = _load_claude_ai()
        calls = self.native(*([{"role": "assistant", "content": "Стрижка стоит 9 999 ₽."}] * 2))

        text, contact_request, action = claude_ai.get_ai_response(
            [{"role": "user", "content": "Сколько стоит стрижка?"}],
            user_id=123,
            model="deepseek-v4-pro",
            mode="client",
        )

        self.assertEqual(calls.call_count, 2)
        self.assertIn("не буду ничего додумывать", text)
        self.assertNotIn("9 999", text)
        self.assertIsNone(contact_request)
        self.assertIsNone(action)

    def test_factual_price_reply_accepts_only_numbers_from_tool_result(self):
        claude_ai, _logs = _load_claude_ai()
        claude_ai.yclients.get_services = lambda sid: [{"title": "Мужская стрижка", "price_min": 2000}]
        call = self.call("get_services")
        provider = self.native(call, {"role": "assistant", "content": "Мужская стрижка стоит 2 000 ₽."})
        text, _contact_request, _action = claude_ai.get_ai_response(
            [{"role": "user", "content": "Сколько стоит стрижка?"}],
            user_id=123,
            model="deepseek-v4-pro",
            mode="client",
        )

        self.assertEqual(text, "Мужская стрижка стоит 2 000 ₽.")
        self.assertEqual(provider.call_args.args[0][-2], call)
        self.assertEqual(provider.call_args.args[0][-1]["role"], "tool")
        self.assertIsNone(provider.call_args.kwargs["model"])
        self.assertEqual(provider.call_args.kwargs["role"], "client")

    def test_grounded_numeric_mismatch_fails_closed_after_tool_call(self):
        claude_ai, _logs = _load_claude_ai()
        claude_ai.yclients.get_services = lambda sid: [{"title": "Стрижка", "price_min": 2000}]
        invented = {"role": "assistant", "content": "Стрижка стоит 9 999 ₽."}
        self.native(self.call("get_services"), invented, invented)
        text, _contact_request, _action = claude_ai.get_ai_response(
            [{"role": "user", "content": "Сколько стоит стрижка?"}],
            user_id=123,
            model="deepseek-v4-pro",
            mode="client",
        )

        self.assertIn("не буду ничего додумывать", text)
        self.assertNotIn("9 999", text)

    def test_stream_never_exposes_unverified_factual_text_and_fails_closed(self):
        claude_ai, _logs = _load_claude_ai()
        self.native(*([{"role": "assistant", "content": "Стрижка стоит 9 999 ₽."}] * 2))
        events = list(claude_ai.get_ai_response_stream(
            [{"role": "user", "content": "Сколько стоит стрижка?"}],
            user_id=123,
            model="deepseek-v4-pro",
            mode="client",
        ))

        self.assertNotIn("9 999", json.dumps(events, ensure_ascii=False))
        self.assertEqual(events[-1]["type"], "meta")
        self.assertIn("не буду ничего додумывать", events[-1]["text"])
        self.assertNotIn("9 999", events[-1]["text"])

    def test_generic_client_request_sends_full_safe_tool_catalog(self):
        claude_ai, _logs = _load_claude_ai()

        body = claude_ai._responses_body(
            [{"role": "user", "content": "Привет, как дела?"}],
            user_id=123,
            role="client",
            model="gpt-5.5-pro",
            mode="client",
        )
        names = {tool["name"] for tool in body["tools"]}

        self.assertEqual(names, claude_ai._CLIENT_CHAT_TOOLS)
        self.assertNotIn("check_birthday_promo", names)

    def test_internal_client_policy_does_not_turn_greeting_into_availability_request(self):
        claude_ai, _logs = _load_claude_ai()
        policy = (
            "\n\n[Это клиентский кабинет MAYA. Здесь отвечай про запись, услуги, "
            "мастеров и свободное время.]"
        )
        messages = [{"role": "user", "content": "Привет" + policy}]

        requirement = claude_ai._grounding_requirement(
            messages, "founder", "client", user_id=339683535,
        )
        body = claude_ai._responses_body(
            messages,
            user_id=339683535,
            role="founder",
            model="gpt-5.5-pro",
            mode="client",
        )

        self.assertIsNone(requirement)
        self.assertEqual(
            {tool["name"] for tool in body["tools"]},
            claude_ai._CLIENT_CHAT_TOOLS,
        )

    def test_real_availability_request_remains_grounded_with_internal_policy(self):
        claude_ai, _logs = _load_claude_ai()
        messages = [{
            "role": "user",
            "content": (
                "Покажи ближайшее свободное окно"
                "\n\n[Это клиентский кабинет MAYA. Здесь отвечай про свободное время.]"
            ),
        }]

        requirement = claude_ai._grounding_requirement(
            messages, "founder", "client", user_id=339683535,
        )

        self.assertIsNotNone(requirement)
        self.assertEqual(requirement.domain, "booking_availability")

    def test_booking_client_request_keeps_booking_tools(self):
        claude_ai, _logs = _load_claude_ai()

        body = claude_ai._responses_body(
            [{"role": "user", "content": "Запиши меня завтра на стрижку"}],
            user_id=123,
            role="client",
            model="gpt-5.5-pro",
            mode="client",
        )
        names = {tool["name"] for tool in body["tools"]}

        self.assertIn("get_available_slots", names)
        self.assertIn("find_nearest_slots", names)
        self.assertIn("request_booking", names)
        self.assertIn("show_subscription_plans", names)
        self.assertNotIn("check_birthday_promo", names)

    def test_client_booking_requires_single_use_explicit_confirmation(self):
        ai, _ = _load_claude_ai()
        args = {"staff_name": "Стас Мосин", "service_names": ["Мужская стрижка"],
                "datetime_str": "2099-07-11T10:00:00"}
        payload = {"staff_id": 7, "service_ids": [1], "pay_with_points": [],
                   "pay_with_points_quotes": [], **args}
        ai.database.get_client = lambda uid: {"id": uid, "phone": "+79990001122"}
        calls = self.native(self.call("request_booking", **args))
        with patch.object(ai, "_execute_tool", return_value=json.dumps({"status": "ready", **payload})) as tool:
            preview, contact, action = self.ask(ai, "Оформляй")
            self.assertIsNone(contact)
            self.assertIsNone(action)
            self.assertIn("Подтверждаю", preview)
            self.assertIn("Мужская стрижка", preview)
            history = [{"role": "assistant", "content": preview}]
            self.assertIsNone(self.ask(ai, "Подтверждаю", history, uid=456)[1])
            self.assertEqual(self.ask(ai, "Подтверждаю", history)[1], payload)
            self.assertIsNone(self.ask(ai, "Подтверждаю", history)[1])
            import client_agent
            self.assertTrue(client_agent.consume_app_selection(123, ai.database.get_client(123), payload))
            self.assertFalse(client_agent.consume_app_selection(123, ai.database.get_client(123), payload))
            self.assertEqual(tool.call_count, 2)
            self.assertEqual(calls.call_count, 1)


    @staticmethod
    def calendar(ai):
        now = datetime.now(ZoneInfo("Europe/Moscow"))
        days = [(now.date() + timedelta(days=i)).isoformat() for i in range(3)]
        reads = []
        def schedule(sid, start, finish, *, fresh):
            reads.append((sid, start, finish, fresh))
            return [{"date": days[0], "is_working": True, "slots": [
                        {"from": "10:30", "to": "13:00"}, {"from": "14:30", "to": "20:00"}]},
                    {"date": days[1], "is_working": False}]
        ai.yclients.get_staff_schedule = schedule
        return days, reads

    def test_who_works_one_fresh_range_per_master_and_missing_day_is_unknown(self):
        ai, _ = _load_claude_ai()
        days, reads = self.calendar(ai)
        for args in ({"dates": days[::-1]}, {"date_from": days[0], "date_to": days[2]}):
            data = json.loads(ai._execute_tool("who_works", args, 123, "client"))
            self.assertEqual([d["date"] for d in data["days"]], days)
            self.assertEqual(data["days"][0]["working"][0]["hours"], "10:30–13:00, 14:30–20:00")
            self.assertEqual(data["days"][1]["off"], ["Стас Мосин"])
            self.assertEqual(data["days"][2]["unknown"], ["Стас Мосин"])
        self.assertEqual(reads, [(7, days[0], days[2], True)] * 2)
        for args in ({}, {"dates": ["invalid"]}, {"date": days[0], "dates": days},
                     {"date_from": days[0], "date_to": "2100-01-01"}):
            self.assertIn("error", json.loads(ai._execute_tool("who_works", args, 123, "client")))
        self.assertEqual(len(reads), 2)

    def test_followup_with_old_hours_retries_then_shows_only_current_shifts(self):
        ai, _ = _load_claude_ai()
        days, _ = self.calendar(ai)
        old = {"role": "assistant", "content": "Сегодня (1 января) Стас работает с 08:00."}
        reply = "Сегодня Стас работает 10:30–13:00 и 14:30–20:00. Завтра у него выходной."
        self.native(old, self.call("who_works", dates=days[:2]), {"role": "assistant", "content": reply})
        events = list(ai.get_ai_response_stream(
            [old, {"role": "user", "content": "А севодня и завтра кто в смене?"}], user_id=123, mode="client"))
        self.assertEqual(events[-1]["text"], reply)
        self.assertNotIn("08:00", json.dumps(events))

    def test_shift_times_are_not_evidence_of_free_slots(self):
        ai, _ = _load_claude_ai()
        days, _ = self.calendar(ai)
        bad = {"role": "assistant", "content": "Свободные окна в 10:30 и 14:30."}
        self.native(self.call("who_works", date=days[0]), bad, bad)
        text, contact, _ = self.ask(ai, "Какие свободные окна сегодня?")
        self.assertNotIn("10:30", text)
        self.assertIsNone(contact)

    @staticmethod
    def slots(ai, day):
        ai.yclients.get_services = lambda sid: [
            {"id": 11, "title": "Мужская стрижка", "duration": 3600, "price_min": 2200},
            {"id": 12, "title": "Борода", "duration": 1800, "price_min": 1200}]
        records = [{"staff_id": 7, "datetime": day + "T11:00:00+03:00", "length": 3600,
                    "client": {"name": "Личный Гость", "phone": "+79991112233"}}]
        ai.yclients.get_company_records = lambda *a, **k: records
        def read(path, params=None):
            if path.startswith("schedule/"):
                return {"data": [{"date": day, "is_working": 1, "slots": [{"from": "10:00", "to": "14:00"}]}]}
            if path.startswith("book_times/"):
                return {"data": [{"time": t} for t in ("09:00", "10:00", "11:00", "12:00", "13:00")]}
            raise AssertionError(path)
        ai.yclients._get = read
        return records

    def test_windows_for_multiple_services_intersect_live_times_shifts_and_actual_records(self):
        ai, _ = _load_claude_ai()
        day = "2099-07-11"
        self.slots(ai, day)
        args = {"date": day, "service_names": ["Мужская стрижка", "Борода"]}
        result = json.loads(ai._execute_tool("get_available_slots", args, 123, "client"))
        self.assertEqual(result["masters"][0]["slots"], ["12:00"])
        self.assertEqual(result["masters"][0]["minutes"], 90)
        self.assertNotIn("79991112233", json.dumps(result))
        args["service_names"].append("не существует")
        self.assertIn("error", json.loads(ai._execute_tool("get_available_slots", args, 123, "client")))

    def test_guest_pii_excluded_and_booking_references_are_ephemeral(self):
        ai, _ = _load_claude_ai()
        record = self.booking_record(ai)
        old = {"role": "assistant", "content": "иванов иван иванович, +79990001122, guest@example.org"}
        provider = self.native(self.call("get_my_bookings"), {"role": "assistant", "content": "Ваша запись в 11:00."})
        answer, *_ = self.ask(ai, "Мои записи? Я Иван Иванович Иванов, почта guest@example.org", [old])
        self.assertIn("11:00", answer)
        wire = json.dumps(provider.call_args.args[0], ensure_ascii=False).casefold()
        for secret in ("иван", "79990001122", "guest@example.org", "приватный", str(record["id"])):
            self.assertNotIn(secret, wire)
        self.assertEqual(json.loads(provider.call_args.args[0][-1]["content"])["bookings"][0]["record_id"], 1)

    @staticmethod
    def booking_record(ai):
        client = {"id": 1, "name": "Иван Иванович Иванов", "phone": "+79990001122"}
        ai.database.get_client = lambda uid: client
        record = {"id": 87654321, "datetime": "2099-07-10T11:00:00+03:00",
                  "client": dict(client), "staff": {"name": "Стас Мосин", "id": 7},
                  "services": [{"id": 11, "title": "Мужская стрижка", "notes": "приватный"}]}
        ai.yclients.get_record = lambda rid: record
        ai.yclients.get_client_bookings = lambda *a, **kw: [
            dict(record, record_id=record["id"], master=record["staff"]["name"], comment="приватный")]
        return record

    def test_verified_booking_edit_requires_next_user_turn_and_rechecks_ownership(self):
        for name in ("reschedule_booking", "cancel_booking"):
            for changed in ("none", "phone", "slot", "preview"):
                with self.subTest(name=name, changed=changed):
                    ai, _ = _load_claude_ai()
                    record = self.booking_record(ai)
                    self.slots(ai, "2099-07-11")
                    writes = []
                    def write(*args):
                        writes.append(args)
                        return {"success": True}
                    setattr(ai.yclients, name, write)
                    args = {"record_id": 1}
                    if name == "reschedule_booking":
                        args["new_datetime_str"] = "2099-07-11T09:00:00Z"
                    self.native(self.call("get_my_bookings"), self.call(name, **args))
                    preview, _, _ = self.ask(ai, "Перенеси" if name == "reschedule_booking" else "Отмени")
                    self.assertIn("Подтверждаю", preview)
                    self.assertEqual(writes, [])
                    if changed == "phone":
                        record["client"]["phone"] = "+79992223344"
                    if changed == "slot":
                        record["datetime"] = "2099-07-10T16:00:00+03:00"
                    if changed == "preview":
                        preview += " изменено"
                    history = [{"role": "assistant", "content": preview}]
                    self.ask(ai, "Подтверждаю", history)
                    self.ask(ai, "Подтверждаю", history)
                    if changed == "none":
                        self.assertEqual(len(writes), 1)
                        self.assertEqual(writes[0][0], record["id"])
                        if name == "reschedule_booking":
                            self.assertEqual(writes[0][1], "2099-07-11 12:00:00")
                    else:
                        self.assertEqual(writes, [])

    def test_private_flags_wrong_branch_and_founder_tools_cannot_authorize_changes(self):
        ai, logs = _load_claude_ai()
        ai.yclients.cancel_booking = lambda *a: self.fail("unauthorized write")
        self.native(self.call("cancel_booking", record_id=1, _owner_confirmed=True),
                    self.call("get_business_report"))
        text, contact, signal = self.ask(ai, "Сделай", uid=339683535)
        self.assertIsNone(contact)
        self.assertIsNone(signal)
        self.assertIn("не буду ничего додумывать", text)
        self.assertEqual(logs[-1][-1], "rbac")
        ai.yclients.company_id = 999
        self.assertIn("не буду ничего додумывать", self.ask(ai, "Привет")[0])

    def test_telegram_has_no_pwa_widget_and_app_contact_uses_profile(self):
        ai, _ = _load_claude_ai()
        args = {"staff_name": "Стас", "service_names": ["Стрижка"], "datetime_str": "2099-12-12T11:00"}
        provider = self.native({"role": "assistant", "content": "Здравствуйте!"}, self.call("request_booking", **args))
        text, _, _ = ai.get_ai_response([{"role": "user", "content": "Привет"}], user_id=321)
        self.assertEqual(text, "Здравствуйте!")
        self.assertNotIn("show_chat_widget", {t["function"]["name"] for t in provider.call_args.args[1]})
        self.assertEqual(self.ask(ai, "Запиши меня", uid=321)[2], {"kind": "contact"})

    def test_points_spend_requires_same_quote_and_new_verification(self):
        ai, _ = _load_claude_ai()
        ai.database.get_client = lambda uid: {"id": uid, "phone": "+79990001122"}
        args = {"staff_name": "Стас", "service_names": ["Патчи"], "datetime_str": "2099-12-12T11:00",
                "pay_with_points": ["Патчи"]}
        def offer(price):
            return json.dumps({"status": "ready", "staff_id": 7, "service_ids": [1], **args,
                               "pay_with_points_quotes": [{"title": "Патчи", "price": price}]})
        self.native(self.call("request_booking", **args))
        with patch.object(ai, "_execute_tool", side_effect=[offer(100), offer(150)]):
            preview, contact, _ = self.ask(ai, "Запиши с оплатой баллами", uid=981)
            self.assertIn("100 баллов", preview)
            self.assertIsNone(contact)
            past = [{"role": "assistant", "content": preview}]
            self.assertIsNone(self.ask(ai, "Подтверждаю", past, uid=981)[1])

    def test_tool_response_cannot_lend_a_duration_to_a_price(self):
        ai, _ = _load_claude_ai()
        ai.yclients.get_services = lambda sid: [{"title": "Стрижка", "price_min": 2000, "duration": 3600}]
        fake = {"role": "assistant", "content": "Стрижка стоит 3 600 ₽."}
        self.native(self.call("get_services"), fake, fake)
        self.assertNotIn("3 600", self.ask(ai, "Сколько стоит стрижка?")[0])

    def test_client_surface_limits_founder_to_client_tools(self):
        claude_ai, _logs = _load_claude_ai()

        names = {
            t["function"]["name"]
            for t in claude_ai._tools_for_openai("founder", mode="client")
        }

        self.assertIn("request_booking", names)
        self.assertIn("get_my_bookings", names)
        self.assertNotIn("check_birthday_promo", names)
        self.assertNotIn("get_business_report", names)
        self.assertNotIn("get_daily_briefing", names)
        self.assertNotIn("get_owner_command_center", names)
        self.assertNotIn("create_owner_control_task", names)
        self.assertNotIn("update_owner_control_task", names)
        self.assertNotIn("run_autonomous_director_tick", names)
        self.assertNotIn("run_autopilot_supervision_tick", names)
        self.assertNotIn("run_execution_loop_tick", names)
        self.assertNotIn("run_operating_rhythm_tick", names)
        self.assertNotIn("get_master_performance", names)
        self.assertNotIn("salon_action", names)

    def test_missing_surface_keeps_founder_role_tools_for_telegram(self):
        claude_ai, _logs = _load_claude_ai()

        names = {
            t["function"]["name"]
            for t in claude_ai._tools_for_openai("founder", mode=None)
        }

        self.assertIn("request_booking", names)
        self.assertIn("get_business_report", names)
        self.assertIn("get_daily_briefing", names)
        self.assertIn("get_owner_command_center", names)
        self.assertIn("create_owner_control_task", names)
        self.assertIn("update_owner_control_task", names)
        self.assertIn("run_autonomous_director_tick", names)
        self.assertIn("run_autopilot_supervision_tick", names)
        self.assertIn("run_execution_loop_tick", names)
        self.assertIn("run_operating_rhythm_tick", names)
        self.assertIn("get_master_performance", names)
        self.assertIn("salon_action", names)

    def test_staff_surface_removes_client_booking_tools_for_founder(self):
        claude_ai, _logs = _load_claude_ai()

        names = {
            t["function"]["name"]
            for t in claude_ai._tools_for_openai("founder", mode="staff")
        }

        self.assertIn("get_business_report", names)
        self.assertIn("get_daily_briefing", names)
        self.assertIn("get_owner_command_center", names)
        self.assertIn("create_owner_control_task", names)
        self.assertIn("update_owner_control_task", names)
        self.assertIn("run_autonomous_director_tick", names)
        self.assertIn("run_autopilot_supervision_tick", names)
        self.assertIn("run_execution_loop_tick", names)
        self.assertIn("run_operating_rhythm_tick", names)
        self.assertIn("salon_action", names)
        self.assertNotIn("request_booking", names)
        self.assertNotIn("find_nearest_slots", names)
        self.assertNotIn("get_my_bookings", names)
        self.assertNotIn("start_gift_cert_purchase", names)
        self.assertNotIn("show_subscription_plans", names)

    def test_founder_prompt_forbids_inferred_staff_schedule_names(self):
        claude_ai, _logs = _load_claude_ai()

        prompt = json.dumps(
            claude_ai._build_system_prompt(339683535, "founder", "staff"),
            ensure_ascii=False,
        )

        self.assertIn("today.staff_schedule.working", prompt)
        self.assertIn("слово «ты» тоже считается", prompt)
        self.assertIn("status=conflict", prompt)
        self.assertIn("infer_staff_names", prompt)

    def test_client_prompt_adds_admin_persona_after_security_core(self):
        claude_ai, _logs = _load_claude_ai()

        prompt = claude_ai._build_system_prompt(None, "client", "client")[0]["text"]

        self.assertTrue(prompt.startswith("test"))
        self.assertIn("── РОЛЬ: АДМИНИСТРАТОР ──", prompt)
        self.assertIn("request_client_contact", prompt)
        self.assertNotIn("── РОЛЬ: ДИРЕКТОР ──", prompt)
        self.assertLess(prompt.index("test"), prompt.index("── РОЛЬ: АДМИНИСТРАТОР ──"))

    def test_staff_prompt_adds_director_persona_after_security_core(self):
        claude_ai, _logs = _load_claude_ai()

        prompt = claude_ai._build_system_prompt(None, "founder", "staff")[0]["text"]

        self.assertTrue(prompt.startswith("test"))
        self.assertIn("── РОЛЬ: ДИРЕКТОР ──", prompt)
        self.assertIn("ТОЛЬКО из результатов инструментов", prompt)
        self.assertNotIn("── РОЛЬ: АДМИНИСТРАТОР ──", prompt)
        self.assertLess(prompt.index("test"), prompt.index("── РОЛЬ: ДИРЕКТОР ──"))

    def test_staff_surface_blocks_booking_tool_even_if_called_directly(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(
            claude_ai._execute_tool(
                "request_booking",
                {
                    "staff_name": "Стас Мосин",
                    "service_names": ["Мужская стрижка"],
                    "datetime_str": "2026-07-08T14:00:00",
                },
                user_id=948205934,
                mode="staff",
            )
        )

        self.assertIn("error", result)
        self.assertTrue(logs)
        self.assertEqual(logs[-1][1], "founder")
        self.assertEqual(logs[-1][2], "request_booking")
        self.assertFalse(logs[-1][4])
        self.assertEqual(logs[-1][5], "surface")

    def test_founder_can_preview_staff_schedule_change(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(claude_ai._execute_tool(
            "manage_staff_schedule",
            {
                "staff_name": "Стас",
                "date": "2099-07-20",
                "action": "close_day",
                "apply": False,
            },
            user_id=948205934,
            mode="staff",
        ))

        self.assertEqual(result["status"], "preview")
        self.assertEqual(result["staff_id"], 7)
        self.assertEqual(result["staff_name"], "Стас")
        self.assertEqual(logs[-1][3], "write")
        self.assertTrue(logs[-1][4])

    def test_schedule_apply_is_ignored_without_new_user_confirmation(self):
        claude_ai, _logs = _load_claude_ai()

        result = json.loads(claude_ai._execute_tool(
            "manage_staff_schedule",
            {
                "staff_name": "Стас",
                "date": "2099-07-20",
                "action": "close_day",
                "apply": True,
            },
            user_id=948205934,
            mode="staff",
        ))

        self.assertEqual(result["status"], "preview")
        self.assertTrue(result["apply_ignored"])

    def test_schedule_confirmation_requires_prior_preview_and_new_yes(self):
        claude_ai, _logs = _load_claude_ai()
        tool_use = claude_ai._ToolUse(
            id="schedule",
            name="manage_staff_schedule",
            input={"apply": True},
        )
        messages = [
            {"role": "assistant", "content": "Стас, 2099-07-20: график был 10:00–20:00; станет день закрыт. Применить?"},
            {"role": "user", "content": "Да, применяй"},
            {"role": "assistant", "content": claude_ai._assistant_blocks("", [tool_use])},
        ]

        self.assertTrue(claude_ai._schedule_confirmation_verified(messages))

        messages[1]["content"] = "Закрой Стасу завтра"
        self.assertFalse(claude_ai._schedule_confirmation_verified(messages))

    def test_manager_cannot_change_staff_schedule(self):
        claude_ai, logs = _load_claude_ai()

        result = json.loads(claude_ai._execute_tool(
            "manage_staff_schedule",
            {
                "staff_name": "Стас",
                "date": "2099-07-20",
                "action": "close_day",
            },
            user_id=339683535,
            mode="staff",
        ))

        self.assertIn("error", result)
        self.assertEqual(logs[-1][1], "manager")
        self.assertFalse(logs[-1][4])

    def test_schedule_change_tool_only_appears_in_owner_staff_surface(self):
        claude_ai, _logs = _load_claude_ai()

        staff_names = {
            tool["function"]["name"]
            for tool in claude_ai._tools_for_openai("founder", mode="staff")
        }
        client_names = {
            tool["function"]["name"]
            for tool in claude_ai._tools_for_openai("founder", mode="client")
        }

        self.assertIn("manage_staff_schedule", staff_names)
        self.assertNotIn("manage_staff_schedule", client_names)

    def test_director_prompt_requires_preview_then_confirmation(self):
        claude_ai, _logs = _load_claude_ai()

        prompt = claude_ai._build_system_prompt(948205934, "founder", "staff")[0]["text"]

        self.assertIn("manage_staff_schedule", prompt)
        self.assertIn("apply=false", prompt)
        self.assertIn("apply=true", prompt)
        self.assertIn("Применить?", prompt)


if __name__ == "__main__":
    unittest.main()
