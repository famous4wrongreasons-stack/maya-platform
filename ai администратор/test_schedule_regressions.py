import importlib
import json
import os
import sys
import tempfile
import types
import unittest
from datetime import date


def _load_yclients_module():
    fake_requests = types.ModuleType("requests")

    class _DummyReqExc(Exception):
        pass

    fake_requests.Timeout = _DummyReqExc
    fake_requests.RequestException = _DummyReqExc
    fake_requests.get = lambda *args, **kwargs: None
    fake_requests.post = lambda *args, **kwargs: None
    fake_requests.put = lambda *args, **kwargs: None
    fake_requests.delete = lambda *args, **kwargs: None

    fake_config = types.ModuleType("config")
    fake_config.YCLIENTS_BASE_URL = "https://example.test/api/v1"
    fake_config.YCLIENTS_PARTNER_TOKEN = "partner"
    fake_config.YCLIENTS_USER_TOKEN = "user"
    fake_config.YCLIENTS_COMPANY_ID = 1
    fake_config.YCLIENTS_CASH_ACCOUNT_ID = 10
    fake_config.YCLIENTS_CASHLESS_ACCOUNT_ID = 11
    fake_config.ACTIVE_MASTER_IDS = [7]

    sys.modules["requests"] = fake_requests
    sys.modules["config"] = fake_config
    sys.modules.pop("yclients", None)
    return importlib.import_module("yclients")


def _load_claude_module():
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

    fake_database = types.ModuleType("database")
    fake_database.log_tool_call = lambda *args, **kwargs: None
    fake_database.is_admin = lambda _user_id: False
    fake_database.get_master_by_chat_id = lambda _user_id: None

    fake_config = types.ModuleType("config")
    fake_config.PROXY_URL = ""
    fake_config.OPENAI_API_KEY = ""
    fake_config.OPENAI_BASE_URL = "https://example.test/v1"
    fake_config.OPENAI_CHAT_MODEL = "gpt-test"
    fake_config.OPENAI_FAST_MODEL = "gpt-test-fast"
    fake_config.OPENAI_TELEGRAM_CHAT_MODEL = "gpt-test-telegram"
    fake_config.OPENAI_VOICE_CHAT_MODEL = "gpt-test-voice"

    fake_identity_utils = types.ModuleType("identity_utils")
    fake_identity_utils.resolve_ai_role = lambda **kwargs: "client"

    fake_memory = types.ModuleType("memory")
    fake_memory.build_context = lambda _user_id: ""

    fake_prompts = types.ModuleType("prompts")
    fake_prompts.SYSTEM_PROMPT = "test"

    fake_yclients = types.ModuleType("yclients")

    class _DummyYClientsAPI:
        def __init__(self, *args, **kwargs):
            pass

        def get_available_slots(self, *args, **kwargs):
            return []

    fake_yclients.YClientsAPI = _DummyYClientsAPI
    fake_yclients.get_schedule_from_file = lambda *args, **kwargs: []
    fake_yclients.get_day_hours = lambda *args, **kwargs: None

    sys.modules["anthropic"] = fake_anthropic
    sys.modules["httpx"] = fake_httpx
    sys.modules["ai_billing"] = fake_ai_billing
    sys.modules["database"] = fake_database
    sys.modules["config"] = fake_config
    sys.modules["identity_utils"] = fake_identity_utils
    sys.modules["memory"] = fake_memory
    sys.modules["prompts"] = fake_prompts
    sys.modules["yclients"] = fake_yclients
    sys.modules.pop("claude_ai", None)
    return importlib.import_module("claude_ai")


class ScheduleRegressionTests(unittest.TestCase):
    def test_schedule_reference_distinguishes_off_from_missing_master(self):
        yclients = _load_yclients_module()
        payload = {
            "updated": "2026-07-01",
            "masters": {
                "Илья Третьяков": {
                    "weekly": {"чт": None},
                    "overrides": {},
                },
            },
        }
        fd, path = tempfile.mkstemp(suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False)
            yclients.SCHEDULE_FILE = path

            off = yclients.get_schedule_reference(
                "Илья Третьяков", date(2026, 7, 16)
            )
            missing = yclients.get_schedule_reference(
                "Другой мастер", date(2026, 7, 16)
            )

            self.assertTrue(off["configured"])
            self.assertFalse(off["is_working"])
            self.assertIsNone(off["hours"])
            self.assertFalse(missing["configured"])
            self.assertIsNone(missing["is_working"])
        finally:
            os.unlink(path)

    def test_working_masters_rejects_schedule_row_for_another_date(self):
        yclients = _load_yclients_module()
        api = yclients.YClientsAPI(company_id=1, user_token="user", partner_token="partner")
        api.get_masters = lambda: [{"id": 7, "name": "Мастер"}]
        api.get_staff_schedule = lambda *args, **kwargs: [{
            "date": "2026-07-15",
            "is_working": 1,
            "slots": [{"from": "10:00", "to": "21:00"}],
        }]

        rows = api.get_working_masters("2026-07-16")

        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["is_working"])
        self.assertTrue(rows[0]["schedule_unknown"])

    def test_get_available_slots_filters_overlap_with_real_records(self):
        yclients = _load_yclients_module()
        yclients._day_records_cache.clear()

        api = yclients.YClientsAPI(company_id=1, user_token="user", partner_token="partner")
        api._get = lambda endpoint, params=None: {
            "data": [
                {
                    "time": "12:30",
                    "datetime": "2026-07-06T12:30:00+03:00",
                    "seance_length": 3600,
                },
                {
                    "time": "13:00",
                    "datetime": "2026-07-06T13:00:00+03:00",
                    "seance_length": 3600,
                },
                {
                    "time": "13:30",
                    "datetime": "2026-07-06T13:30:00+03:00",
                    "seance_length": 3600,
                },
                {
                    "time": "14:00",
                    "datetime": "2026-07-06T14:00:00+03:00",
                    "seance_length": 3600,
                },
            ]
        }
        api.get_records_for_master = lambda staff_id, start_date, end_date, max_pages=25: [
            {
                "id": 1001,
                "datetime": "2026-07-06T13:00:00+03:00",
                "seance_length": 3600,
                "deleted": False,
            }
        ]

        got = api.get_available_slots(7, "2026-07-06")

        self.assertEqual([slot["time"] for slot in got], ["14:00"])

    def test_shift_round_trip_first_write_updates_day_and_week(self):
        yc = _load_yclients_module()
        api = yc.YClientsAPI()
        day = "2099-07-15"
        week = ("2099-07-13", "2099-07-19")
        hours = [{"from": "10:00", "to": "21:00"}]
        writes = []

        def fetch(endpoint, params=None):
            return {"success": True, "data": [
                {"date": day, "is_working": True, "slots": hours.copy()},
            ]}

        def save(endpoint, payload):
            writes.append(payload)
            hours[:] = payload["schedules_to_set"][0]["slots"]
            return {"success": True}

        api._get = fetch
        api._put = save
        api._records_for_schedule_change = lambda *_: []
        api.get_staff_schedule(7, *week)
        for start, end in [("10:30", "21:00"), ("10:00", "21:00"), ("11:00", "20:00"), ("10:00", "21:00"), ("09:30", "21:30")]:
            expected = [{"from": start, "to": end}]
            preview = api.change_staff_day_schedule(7, day, "set_hours", start, end)
            self.assertEqual(preview["proposed_slots"], expected)
            result = api.change_staff_day_schedule(7, day, "set_hours", start, end, apply=True)
            self.assertTrue(result["verified"])
            self.assertEqual(hours, expected)
            self.assertEqual(api.get_staff_schedule(7, day, day)[0]["slots"], expected)
            self.assertEqual(api.get_staff_schedule(7, *week)[0]["slots"], expected)
        self.assertEqual(len(writes), 5)

    def test_shift_expands_outer_hours_and_keeps_internal_breaks(self):
        api = _load_yclients_module().YClientsAPI()
        day = "2099-07-15"
        slots = [{"from": "11:00", "to": "13:00"}, {"from": "14:00", "to": "16:00"},
                 {"from": "16:30", "to": "19:00"}]
        api.get_staff_schedule = lambda *_: [{"date": day, "slots": slots}]
        api._records_for_schedule_change = lambda *_: []
        def preview(start, end):
            return api.change_staff_day_schedule(7, day, "set_hours", start, end)
        self.assertEqual(preview("10:00", "21:00")["proposed_slots"], [
            {"from": "10:00", "to": "13:00"}, slots[1], {"from": "16:30", "to": "21:00"}])
        self.assertEqual(preview("14:00", "16:00")["proposed_slots"], [slots[1]])
        for start, end in [("13:20", "18:00"), ("12:00", "16:30"), ("13:00", "14:00")]:
            self.assertFalse(preview(start, end)["success"])
        self.assertEqual(slots[0]["from"], "11:00")

    def test_shift_cannot_cut_off_first_booking(self):
        api = _load_yclients_module().YClientsAPI()
        day = "2099-07-15"
        api.get_staff_schedule = lambda *_: [{"date": day, "slots": [{"from": "10:00", "to": "21:00"}]}]
        api._records_for_schedule_change = lambda *_: [
            {"datetime": day + "T10:00:00+03:00", "length": 1800}]
        writes = []
        api._put = lambda *args: writes.append(args)
        result = api.change_staff_day_schedule(7, day, "set_hours", "11:00", "21:00", apply=True)
        self.assertEqual(result["error"], "existing_records_conflict")
        self.assertEqual(writes, [])

    def test_shift_confirmation_retries_only_the_read(self):
        from unittest.mock import patch
        yc = _load_yclients_module()
        api = yc.YClientsAPI()
        day = "2099-07-15"
        old = [{"date": day, "is_working": 1, "slots": [{"from": "11:00", "to": "20:00"}]}]
        new = [{"date": day, "is_working": 1, "slots": [{"from": "10:00", "to": "20:00"}]}]
        api._records_for_schedule_change = lambda *_: []
        writes = []
        api._put = lambda *args: writes.append(args) or {"success": True}
        with patch.object(yc.time, "sleep"):
            for last, ok in [(new, True), (old, False), ([{"error": "offline"}], False)]:
                reads = iter([old, old, last])
                api.get_staff_schedule = lambda *_: next(reads)
                result = api.change_staff_day_schedule(7, day, "set_hours", "10:00", "20:00", apply=True)
                self.assertEqual(result["success"], ok)
                self.assertEqual(result["verified"], ok)
        self.assertEqual(len(writes), 3)

    def test_failed_read_is_not_a_confirmed_day_off(self):
        yc = _load_yclients_module()
        api = yc.YClientsAPI()
        day = "2099-07-15"
        api._records_for_schedule_change = lambda *_: []
        api._put = lambda *_: {"success": True}
        rows = [[{"date": day, "slots": [{"from": "10:00", "to": "20:00"}]}]]
        api.get_staff_schedule = lambda *_: rows.pop() if rows else [{"error": "offline"}]
        result = api.change_staff_day_schedule(7, day, "close_day", apply=True)
        self.assertFalse(result["success"])
        self.assertFalse(result["verified"])

    def test_fresh_schedule_sees_external_shift_change_and_updates_cache(self):
        api = _load_yclients_module().YClientsAPI()
        day = "2099-07-15"
        start = "10:00"
        calls = []

        def fetch(endpoint, params=None):
            calls.append(endpoint)
            return {"success": True, "data": [{
                "date": day, "is_working": True, "slots": [{"from": start, "to": "21:00"}],
            }]}

        api._get = fetch
        original = api.get_staff_schedule(7, day, day)
        self.assertEqual(original[0]["slots"][0]["from"], "10:00")
        start = "11:00"  # Edit in YCLIENTS, without local cache invalidation.
        self.assertEqual(api.get_staff_schedule(7, day, day), original)
        refreshed = api.get_staff_schedule(7, day, day, fresh=True)
        self.assertEqual(refreshed[0]["slots"][0]["from"], "11:00")
        self.assertEqual(api.get_staff_schedule(7, day, day), refreshed)
        self.assertEqual(len(calls), 2)

    def test_fresh_schedule_failure_does_not_return_warm_cache(self):
        api = _load_yclients_module().YClientsAPI()
        day = "2099-07-15"
        api._get = lambda *_: {"data": [{"date": day, "is_working": True,
                                         "slots": [{"from": "10:00", "to": "21:00"}]}]}
        self.assertTrue(api.get_staff_schedule(7, day, day)[0]["is_working"])

        def offline(*args, **kwargs):
            raise TimeoutError("offline")

        api._get = offline
        result = api.get_staff_schedule(7, day, day, fresh=True)
        self.assertTrue(result[0].get("error"))
        api._get = lambda *_: {"data": [{"date": day, "is_working": False, "slots": []}]}
        self.assertFalse(api.get_staff_schedule(7, day, day, fresh=True)[0]["is_working"])

    def test_fresh_schedule_rejects_concurrent_edit_without_caching_stale_rows(self):
        api = _load_yclients_module().YClientsAPI()
        day = "2099-07-15"
        calls = []

        def fetch(endpoint, params=None):
            calls.append(endpoint)
            if len(calls) == 1:
                api._clear_staff_day_caches(7, day)
            return {"data": [{"date": day, "revision": len(calls)}]}

        api._get = fetch
        self.assertTrue(api.get_staff_schedule(7, day, day, fresh=True)[0].get("error"))
        self.assertEqual(api.get_staff_schedule(7, day, day)[0]["revision"], 2)
        self.assertEqual(api.get_staff_schedule(7, day, day)[0]["revision"], 2)
        self.assertEqual(len(calls), 2)

    def test_stale_schedule_read_cannot_repopulate_week_after_save(self):
        api = _load_yclients_module().YClientsAPI()
        calls = []
        def fetch(endpoint, params=None):
            calls.append(endpoint)
            if len(calls) == 1:
                api._clear_staff_day_caches(7, "2099-07-15")
            return {"data": [{"date": "2099-07-15", "revision": len(calls)}]}
        api._get = fetch
        args = (7, "2099-07-13", "2099-07-19")
        api.get_staff_schedule(*args)
        self.assertEqual(api.get_staff_schedule(*args)[0]["revision"], 2)
        api._clear_staff_day_caches(8, "2099-07-15")
        api._clear_staff_day_caches(7, "2099-07-20")
        self.assertEqual(api.get_staff_schedule(*args)[0]["revision"], 2)

    def test_schedule_change_closes_day_with_new_yclients_endpoint(self):
        yclients = _load_yclients_module()
        api = yclients.YClientsAPI(company_id=1, user_token="user", partner_token="partner")
        applied = {"value": False}
        writes = []

        def _schedule(*_args, **_kwargs):
            return [{
                "date": "2099-07-20",
                "is_working": 0 if applied["value"] else 1,
                "slots": [] if applied["value"] else [{"from": "10:00", "to": "20:00"}],
            }]

        def _put(endpoint, payload):
            writes.append((endpoint, payload))
            applied["value"] = True
            return {"success": True, "data": []}

        api.get_staff_schedule = _schedule
        api._records_for_schedule_change = lambda *_args, **_kwargs: []
        api._put = _put

        preview = api.change_staff_day_schedule(7, "2099-07-20", "close_day")
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(preview["proposed_slots"], [])
        self.assertEqual(writes, [])

        result = api.change_staff_day_schedule(7, "2099-07-20", "close_day", apply=True)
        self.assertTrue(result["success"])
        self.assertFalse(result["is_working"])
        self.assertEqual(writes[0][0], "company/1/staff/schedule")
        self.assertEqual(writes[0][1], {
            "schedules_to_set": [],
            "schedules_to_delete": [{"staff_id": 7, "dates": ["2099-07-20"]}],
        })

    def test_schedule_change_adds_break_as_two_work_intervals(self):
        yclients = _load_yclients_module()
        api = yclients.YClientsAPI(company_id=1, user_token="user", partner_token="partner")
        api.get_staff_schedule = lambda *_args, **_kwargs: [{
            "date": "2099-07-20",
            "is_working": 1,
            "slots": [{"from": "10:00", "to": "20:00"}],
        }]
        api._records_for_schedule_change = lambda *_args, **_kwargs: []

        result = api.change_staff_day_schedule(
            7,
            "2099-07-20",
            "set_break",
            break_start="14:00",
            break_end="15:00",
        )

        self.assertEqual(result["proposed_slots"], [
            {"from": "10:00", "to": "14:00"},
            {"from": "15:00", "to": "20:00"},
        ])

    def test_schedule_change_blocks_existing_record_outside_new_hours(self):
        yclients = _load_yclients_module()
        api = yclients.YClientsAPI(company_id=1, user_token="user", partner_token="partner")
        api.get_staff_schedule = lambda *_args, **_kwargs: [{
            "date": "2099-07-20",
            "is_working": 1,
            "slots": [{"from": "10:00", "to": "20:00"}],
        }]
        api._records_for_schedule_change = lambda *_args, **_kwargs: [{
            "id": 1001,
            "datetime": "2099-07-20T18:30:00+03:00",
            "seance_length": 3600,
            "attendance": 0,
            "deleted": False,
        }]
        writes = []
        api._put = lambda endpoint, payload: writes.append((endpoint, payload))

        result = api.change_staff_day_schedule(
            7,
            "2099-07-20",
            "set_hours",
            work_start="10:00",
            work_end="18:00",
            apply=True,
        )

        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "existing_records_conflict")
        self.assertEqual(result["conflict_times"], ["18:30"])
        self.assertEqual(writes, [])

    def test_request_booking_recheck_rejects_time_missing_in_live_slots(self):
        claude_ai = _load_claude_module()
        claude_ai.yclients.get_available_slots = lambda staff_id, date, service_ids=None: [
            {"time": "12:00", "datetime": "2026-07-06T12:00:00+03:00", "seance_length": 3600},
            {"time": "14:00", "datetime": "2026-07-06T14:00:00+03:00", "seance_length": 3600},
        ]

        err = claude_ai._recheck_requested_slot(
            1461615,
            "Стас Мосин",
            [7572285],
            "2026-07-06T13:00:00+03:00",
        )

        self.assertIsNotNone(err)
        self.assertEqual(err["error"], "slot_taken")
        self.assertIn("13:00", err["message"])
        self.assertIn("12:00, 14:00", err["message"])

    def test_get_client_bookings_prefers_exact_client_id_lookup(self):
        yclients = _load_yclients_module()

        api = yclients.YClientsAPI(company_id=1, user_token="user", partner_token="partner")
        api.search_clients = lambda query, limit=8: [
            {"id": 104585657, "name": "Заеду в Озон", "phone": "+79620259888"}
        ]

        seen_params = []

        def _fake_get(endpoint, params=None):
            seen_params.append((endpoint, params or {}))
            return {
                "data": [
                    {
                        "id": 9001,
                        "datetime": "2026-07-06T13:00:00+03:00",
                        "attendance": 0,
                        "client": {
                            "id": 104585657,
                            "name": "Заеду в Озон",
                            "phone": "",
                        },
                        "staff": {"id": 1460233, "name": "Илья Третьяков"},
                        "services": [{"title": "Мужская стрижка"}],
                    }
                ]
            }

        api._get = _fake_get

        got = api.get_client_bookings("79620259888", days_back=1, days_ahead=7)

        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["record_id"], 9001)
        self.assertEqual(got[0]["client_id"], 104585657)
        self.assertEqual(got[0]["master"], "Илья Третьяков")
        self.assertTrue(any((params or {}).get("client_id") == 104585657 for _, params in seen_params))

    def test_get_client_bookings_falls_back_to_phone_scan(self):
        yclients = _load_yclients_module()

        api = yclients.YClientsAPI(company_id=1, user_token="user", partner_token="partner")
        api.search_clients = lambda query, limit=8: []
        api._get = lambda endpoint, params=None: {
            "data": [
                {
                    "id": 9002,
                    "datetime": "2026-07-06T18:00:00+03:00",
                    "attendance": 1,
                    "client": {
                        "id": 77,
                        "name": "Стас",
                        "phone": "79620259888",
                    },
                    "staff": {"id": 1461615, "name": "Стас Мосин"},
                    "services": [{"title": "Мужская стрижка"}],
                }
            ]
        }

        got = api.get_client_bookings("+7 962 025-98-88", days_back=1, days_ahead=7)

        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["record_id"], 9002)
        self.assertEqual(got[0]["client_name"], "Стас")


if __name__ == "__main__":
    unittest.main()
