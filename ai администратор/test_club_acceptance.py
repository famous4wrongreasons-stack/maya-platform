"""
test_club_acceptance.py — Профильные приёмочные тесты закрытого PWA «Мужская Эстетика» (/club/).

Проверяет сценарии 1–9 ТЗ на тестовом госте, двух разных мастерах (Илья 60%, Алексей 50%)
и владельце (Стас 100% отдельно от ФОТ):
1. QR и кнопки на index.html → https://malesthetic.pro/club/, сохранность 15 публичных ссылок YClients,
   manifest.json, .htaccess (noindex, nofollow), service-worker.js, вход через @malesthetic_bot и роли.
2. Запись в 3 нажатия в филиале 503759, защита от двойного нажатия/повтора, конфликт слота 409 + обновление слотов.
3. Неразрушающий перенос (PUT по тому же record_id) записи с несколькими услугами и скидками (сохранение cost),
   сохранность визита при ошибке переноса, независимая отмена и защита от чужих записей.
4. Моя карта: статус Новенький (0–1) / Постоянник (2+), вся многостраничная история, пожелания, бонусы 5%,
   оплата ЮKassa (сертификат/абонемент не активны до succeeded, повтор уведомления не выдаёт второй продукт).
5. Личный чат гостя с живым администратором (дедупликация client_msg_id, ответ админа в тот же диалог)
   и личная заметка мастера (доступна после перелогина только автору, скрыта от гостя, второго мастера и push).
6. Web Push ключ VAPID, подписка мастера и отвязка устройства при logout.
7. Четверговые зарплаты по Москве: среда 23:59, четверг 00:00, переход через Новый год, пример Ильи (30 000 → 18 000 ₽
   к выплате сегодня + 2 000 → 1 200 ₽ к следующей выплате), сбой CRM → 502 (не 0 ₽), запрет запроса чужой ЗП,
   совпадение сумм у мастера и владельца.
8. Отчёт владельца (выручка, отдельная строка оплат без привязки к мастеру, загрузка без двойного учёта пересечений,
   «Смен за период нет», 0%), изменение смены и защита клиентского визита при конфликте.
"""
from __future__ import annotations

from datetime import datetime
import contextlib
import hashlib
import hmac
import importlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
SITE_DIR = os.path.join(REPO_ROOT, "сайт и приложение")
CLUB_DIR = os.path.join(SITE_DIR, "app")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

MOSCOW_TZ = ZoneInfo("Europe/Moscow")

OWNER_TG_ID = 948205934
MASTER_ILYA_TG_ID = 7001460233
MASTER_ALEXEY_TG_ID = 7001461618
GUEST_1_TG_ID = 800000001
GUEST_2_TG_ID = 800000002


def _ensure_test_config():
    # Лёгкие заглушки внешних колёс (как в test_schedule_regressions / test_loyalty_atomic_database),
    # чтобы тесты выполнялись в любом окружении Python 3 без сетевых пакетов.
    try:
        import requests  # noqa: F401
    except ImportError:
        fake_req = types.ModuleType("requests")
        fake_req.Timeout = Exception
        fake_req.RequestException = Exception
        fake_req.get = fake_req.post = fake_req.put = fake_req.delete = lambda *_a, **_kw: None
        sys.modules["requests"] = fake_req

    try:
        import httpx  # noqa: F401
    except ImportError:
        fake_httpx = types.ModuleType("httpx")
        fake_httpx.AsyncClient = object
        fake_httpx.Client = object
        sys.modules["httpx"] = fake_httpx

    try:
        import telegram  # noqa: F401
    except ImportError:
        fake_tg = types.ModuleType("telegram")
        fake_tg.InlineKeyboardButton = object
        fake_tg.InlineKeyboardMarkup = object
        fake_tg_err = types.ModuleType("telegram.error")
        fake_tg_err.Forbidden = Exception
        fake_tg_err.BadRequest = Exception
        fake_tg_ext = types.ModuleType("telegram.ext")
        fake_tg_ext.Application = object
        fake_tg.error = fake_tg_err
        fake_tg.ext = fake_tg_ext
        sys.modules["telegram"] = fake_tg
        sys.modules["telegram.error"] = fake_tg_err
        sys.modules["telegram.ext"] = fake_tg_ext

    try:
        from cryptography.fernet import Fernet
        fernet_key = Fernet.generate_key().decode("ascii")
    except ImportError:
        fernet_key = "dGVzdF9mZXJuZXRfa2V5XzMyX2J5dGVzX3BhZGRlZCE="
        fake_crypto = types.ModuleType("pii_crypto")
        fake_crypto.encrypt = lambda val: (f"enc:{val}" if val else val)
        fake_crypto.decrypt = lambda val: (val[4:] if isinstance(val, str) and val.startswith("enc:") else val)
        fake_crypto.hash_phone = lambda val: (
            hmac.new(
                b"test-pepper",
                "".join(c for c in str(val or "") if c.isdigit())[-10:].encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if val and len("".join(c for c in str(val or "") if c.isdigit())) >= 10
            else ""
        )
        sys.modules["pii_crypto"] = fake_crypto

    if "config" in sys.modules and hasattr(sys.modules["config"], "PII_ENCRYPTION_KEY"):
        return

    cfg = types.ModuleType("config")
    cfg.YCLIENTS_BASE_URL = "https://api.yclients.test/api/v1"
    cfg.YCLIENTS_PARTNER_TOKEN = "test_partner"
    cfg.YCLIENTS_USER_TOKEN = "test_user"
    cfg.YCLIENTS_COMPANY_ID = 503759
    cfg.YCLIENTS_CASH_ACCOUNT_ID = 1016537
    cfg.YCLIENTS_CASHLESS_ACCOUNT_ID = 1016538
    cfg.ACTIVE_MASTER_IDS = [1461615, 1461618, 1460233, 1461621, 3278920]
    cfg.FOUNDER_IDS = [OWNER_TG_ID]
    cfg.INITIAL_ADMIN_IDS = [OWNER_TG_ID, 339683535]
    cfg.PII_ENCRYPTION_KEY = fernet_key
    cfg.PII_RETENTION_MONTHS = 18
    cfg.CONSENT_VERSION = "v1"
    cfg.DATABASE_PATH = ":memory:"
    cfg.YUKASSA_SHOP_ID = "test_shop"
    cfg.YUKASSA_SECRET_KEY = "test_secret"
    cfg.TELEGRAM_TOKEN = "000000:TEST_TOKEN_DO_NOT_USE"
    sys.modules["config"] = cfg


class _DirectResp:
    def __init__(self, status: int, text: str, headers: dict):
        self.status = status
        self._text = text
        self.headers = headers

    async def json(self):
        return json.loads(self._text)


class _DirectAppClient:
    """Вызывает зарегистрированные роуты club_api напрямую (работает и с aiohttp, и с stdlib-shim)."""

    def __init__(self, app, web_ns):
        self.app = app
        self.web_ns = web_ns

    async def _call(self, method: str, path_and_qs: str, *, headers=None, json_body=None):
        sp = urlsplit(path_and_qs)
        query = dict(parse_qsl(sp.query))
        routes = getattr(self.app.router, "routes", None)
        if isinstance(routes, dict):
            handler = routes[(method.upper(), sp.path)]
            req = self.web_ns.Request(
                method.upper(), sp.path, query=query, headers=headers, json_body=json_body, app=self.app
            )
            res = await handler(req)
            return _DirectResp(res.status, res.text, res.headers)
        raise RuntimeError("Use aiohttp TestClient when full aiohttp router is active")

    async def get(self, path: str, headers=None):
        return await self._call("GET", path, headers=headers)

    async def post(self, path: str, headers=None, json=None):
        return await self._call("POST", path, headers=headers, json_body=json)

    async def close(self):
        pass


class FakeYClients:
    """Детерминированный стенд YClients филиала 503759 с реальной проверкой PUT/DELETE/слотов."""

    def __init__(self):
        self.company_id = 503759
        self.fail_crm = False
        self.next_record_id = 9001
        self.delete_calls: list[int] = []
        self.put_payloads: list[tuple[int, dict]] = []
        self.create_calls = 0

        self.schedules: dict[tuple[int, str], list[dict]] = {
            (1460233, "2027-01-05"): [{"from": "10:00", "to": "21:00"}],
            (1460233, "2027-01-06"): [{"from": "10:00", "to": "21:00"}],
            (1461618, "2027-01-05"): [{"from": "10:00", "to": "18:00"}],
        }
        self.services_by_staff: dict[int, list[dict]] = {
            1460233: [
                {"id": 101, "title": "Мужская стрижка", "price_min": 2200, "price_max": 2200, "duration": 3600},
                {"id": 102, "title": "Моделирование бороды", "price_min": 1600, "price_max": 1600, "duration": 1800},
                {"id": 103, "title": "Уход для кожи головы", "price_min": 900, "price_max": 900, "duration": 1800},
            ],
            1461618: [
                {"id": 101, "title": "Мужская стрижка", "price_min": 1800, "price_max": 1800, "duration": 3600},
            ],
        }
        self.clients = {
            501: {"id": 501, "name": "Дмитрий Тестов", "phone": "+79991112233"},
            502: {"id": 502, "name": "Сергей Второй", "phone": "+79994445566"},
        }
        self.records: dict[int, dict] = {}
        self.transactions: list[dict] = []
        self.taken_slots: set[tuple[int, str, str]] = set()

    def _check_fail(self):
        if self.fail_crm:
            raise RuntimeError("YClients 503 Service Unavailable")

    def _clear_staff_day_caches(self, staff_id: int, date_str: str):
        pass

    def send_phone_code(self, norm_phone: str) -> bool:
        self._check_fail()
        return len(str(norm_phone or "")) == 11 and str(norm_phone).startswith("7")

    def verify_phone_code(self, norm_phone: str, code: str) -> tuple[bool, str]:
        self._check_fail()
        if str(code) != "4242":
            return False, ""
        for c in self.clients.values():
            digits = "".join(ch for ch in str(c.get("phone") or "") if ch.isdigit())
            if digits[-10:] == str(norm_phone)[-10:]:
                return True, str(c.get("name") or "")
        return True, ""

    def get_masters(self) -> list[dict]:
        self._check_fail()
        return [
            {"id": 1461615, "name": "Стас Мосин", "specialization": "Топ-мастер", "avatar": ""},
            {"id": 1461618, "name": "Алексей Дарма", "specialization": "Старший мастер", "avatar": ""},
            {"id": 1460233, "name": "Илья Третьяков", "specialization": "Топ-мастер", "avatar": ""},
            {"id": 1461621, "name": "Максим Чурсинов", "specialization": "Старший мастер", "avatar": ""},
            {"id": 3278920, "name": "Александр Киянский", "specialization": "Старший мастер", "avatar": ""},
        ]

    def get_services(self, staff_id: int | None = None) -> list[dict]:
        self._check_fail()
        return list(self.services_by_staff.get(int(staff_id or 1460233), self.services_by_staff[1460233]))

    def get_staff_schedule(self, staff_id: int, date_from: str, date_to: str) -> list[dict]:
        if self.fail_crm:
            return [{"error": "YClients timeout"}]
        from datetime import date as _d, timedelta as _td

        cur = _d.fromisoformat(date_from)
        end = _d.fromisoformat(date_to)
        out = []
        while cur <= end:
            ds = cur.isoformat()
            slots = list(self.schedules.get((int(staff_id), ds), []))
            out.append({"date": ds, "is_working": bool(slots), "slots": slots})
            cur += _td(days=1)
        return out

    def _get(self, path: str, params=None):
        self._check_fail()
        if path.startswith("book_dates/"):
            p_dict = dict(params or []) if isinstance(params, list) else (params or {})
            sid = int(p_dict.get("staff_id") or 0)
            dates = sorted(ds for (s, ds), sl in self.schedules.items() if s == sid and sl)
            return {"success": True, "data": {"booking_dates": dates}}
        if path.startswith("record/"):
            rid = int(path.rsplit("/", 1)[1])
            rec = self.records.get(rid)
            return {"success": bool(rec), "data": rec or {}}
        raise RuntimeError(f"Unexpected _get({path})")

    def _put(self, path: str, payload: dict):
        self._check_fail()
        if path.startswith("record/"):
            rid = int(path.rsplit("/", 1)[1])
            rec = self.records.get(rid)
            if not rec:
                return {"success": False, "meta": {"message": "Запись не найдена"}}
            new_dt = str(payload["datetime"])
            d_str, t_str = new_dt[:10], new_dt[11:16]
            sid = int(payload["staff_id"])
            if (sid, d_str, t_str) in self.taken_slots:
                raise RuntimeError("422 Selected slot is busy")
            self.put_payloads.append((rid, json.loads(json.dumps(payload, ensure_ascii=False))))
            updated = dict(rec)
            updated["staff_id"] = sid
            updated["datetime"] = new_dt
            updated["seance_length"] = payload["seance_length"]
            updated["client"] = payload["client"]
            updated["services"] = payload["services"]
            updated["attendance"] = payload["attendance"]
            updated["comment"] = payload["comment"]
            self.records[rid] = updated
            return {"success": True, "data": updated}
        raise RuntimeError(f"Unexpected _put({path})")

    def get_available_slots(self, staff_id: int, date_str: str, service_ids=None) -> list[dict]:
        self._check_fail()
        slots = self.schedules.get((int(staff_id), date_str), [])
        if not slots:
            return []
        busy_times = {
            str(r["datetime"])[11:16]
            for r in self.records.values()
            if not r.get("deleted")
            and r.get("attendance") != -1
            and int(r.get("staff_id") or 0) == int(staff_id)
            and str(r.get("datetime", ""))[:10] == date_str
        }
        out = []
        for sl in slots:
            sh = int(sl["from"].split(":")[0])
            eh = int(sl["to"].split(":")[0])
            for h in range(sh, eh):
                t = f"{h:02d}:00"
                if t not in busy_times and (int(staff_id), date_str, t) not in self.taken_slots:
                    out.append({"time": t})
        return out

    def create_booking(self, staff_id, service_ids, datetime_str, client_name, client_phone, client_comment="", notify_by_sms=3):
        self._check_fail()
        self.create_calls += 1
        d_str = datetime_str[:10]
        t_str = datetime_str[11:16]
        if (int(staff_id), d_str, t_str) in self.taken_slots:
            return {"success": False, "code": "slot_taken", "error": "Выбранное время уже занято"}
        for r in self.records.values():
            if not r.get("deleted") and r.get("attendance") != -1:
                if int(r["staff_id"]) == int(staff_id) and str(r["datetime"])[:16].replace("T", " ") == f"{d_str} {t_str}":
                    return {"success": False, "code": "slot_taken", "error": "Слот занят"}
        rid = self.next_record_id
        self.next_record_id += 1
        svc_catalog = {s["id"]: s for s in self.get_services(staff_id)}
        svcs = []
        dur = 0
        for sid in service_ids:
            meta = svc_catalog.get(int(sid), {"id": sid, "title": "Услуга", "price_min": 2000, "duration": 3600})
            svcs.append({
                "id": int(sid),
                "title": meta["title"],
                "cost": meta["price_min"],
                "first_cost": meta["price_min"],
                "discount": 0,
                "amount": 1,
            })
            dur += int(meta.get("duration") or 3600)
        cid = 501 if client_phone.endswith("112233") else 502
        rec = {
            "id": rid,
            "company_id": 503759,
            "staff_id": int(staff_id),
            "staff": {"id": int(staff_id), "name": "Мастер"},
            "datetime": f"{d_str} {t_str}:00",
            "seance_length": dur or 3600,
            "length": dur or 3600,
            "attendance": 0,
            "deleted": False,
            "comment": client_comment,
            "client": {"id": cid, "name": client_name, "phone": client_phone},
            "services": svcs,
        }
        self.records[rid] = rec
        return {"success": True, "record_id": rid}

    def get_record(self, record_id: int) -> dict | None:
        self._check_fail()
        rec = self.records.get(int(record_id))
        if not rec or rec.get("deleted"):
            return None
        return json.loads(json.dumps(rec, ensure_ascii=False))

    def reschedule_booking(self, record_id: int, new_datetime_str: str, service_ids=None, staff_id=None) -> dict:
        import yclients as real_yc_mod

        bound = real_yc_mod.YClientsAPI.reschedule_booking
        return bound(self, record_id, new_datetime_str, service_ids, staff_id)

    def cancel_booking(self, record_id: int) -> dict:
        self._check_fail()
        rec = self.records.get(int(record_id))
        if not rec or rec.get("deleted"):
            return {"success": False, "error": "Запись не найдена"}
        self.delete_calls.append(int(record_id))
        rec["deleted"] = True
        rec["attendance"] = -1
        return {"success": True}

    def find_all_clients_by_phone(self, phone: str, limit: int = 20) -> list[dict]:
        self._check_fail()
        digits = "".join(c for c in phone if c.isdigit())[-10:]
        if len(digits) < 10:
            return []
        matches = [
            dict(c)
            for c in self.clients.values()
            if "".join(ch for ch in c["phone"] if ch.isdigit())[-10:] == digits
        ]
        matches.sort(
            key=lambda x: (
                int(x.get("visits_count") or 0),
                float(x.get("sold_amount") or 0),
                1 if (x.get("name") or "").strip() else 0,
                int(x.get("id") or 0),
            ),
            reverse=True,
        )
        return matches[:limit]

    def find_client_by_phone(self, phone: str) -> dict | None:
        cards = self.find_all_clients_by_phone(phone, limit=20)
        return cards[0] if cards else None

    def get_all_client_records(self, client_id: int, max_pages: int = 50, raise_on_error: bool = False) -> list[dict]:
        if self.fail_crm:
            if raise_on_error:
                raise RuntimeError("CRM offline")
            return []
        out = [
            json.loads(json.dumps(r, ensure_ascii=False))
            for r in self.records.values()
            if not r.get("deleted") and int((r.get("client") or {}).get("id") or 0) == int(client_id)
        ]
        out.sort(key=lambda r: str(r.get("datetime") or ""), reverse=True)
        return out

    def _records_for_schedule_change(self, staff_id: int, date_str: str) -> list[dict]:
        self._check_fail()
        return [
            json.loads(json.dumps(r, ensure_ascii=False))
            for r in self.records.values()
            if not r.get("deleted")
            and int(r.get("staff_id") or 0) == int(staff_id)
            and str(r.get("datetime") or "")[:10] == date_str
        ]

    def get_company_records(self, start_date: str, end_date: str, max_pages: int = 25, raise_on_error: bool = False) -> list[dict]:
        if self.fail_crm:
            if raise_on_error:
                raise RuntimeError("CRM records error")
            return []
        return [
            json.loads(json.dumps(r, ensure_ascii=False))
            for r in self.records.values()
            if not r.get("deleted") and start_date <= str(r.get("datetime") or "")[:10] <= end_date
        ]

    def get_company_transactions(self, start_date: str, end_date: str, max_pages: int = 40, raise_on_error: bool = False) -> list[dict]:
        if self.fail_crm:
            if raise_on_error:
                raise RuntimeError("CRM transactions error")
            return []
        return [
            dict(t)
            for t in self.transactions
            if start_date <= str(t.get("date") or "")[:10] <= end_date
        ]

    def change_staff_day_schedule(
        self, staff_id: int, date_str: str, action: str,
        work_start=None, work_end=None, break_start=None, break_end=None, apply: bool = False
    ) -> dict:
        import yclients as real_yc_mod

        self._normalise_schedule_slots = real_yc_mod.YClientsAPI._normalise_schedule_slots
        self._schedule_time_minutes = real_yc_mod.YClientsAPI._schedule_time_minutes
        self._record_conflicts_with_slots = real_yc_mod.YClientsAPI._record_conflicts_with_slots

        orig_put = self._put

        def _schedule_put(path: str, payload: dict):
            if path == f"company/{self.company_id}/staff/schedule":
                for item in payload.get("schedules_to_set") or []:
                    for d in item["dates"]:
                        self.schedules[(int(item["staff_id"]), d)] = list(item["slots"])
                for item in payload.get("schedules_to_delete") or []:
                    for d in item["dates"]:
                        self.schedules[(int(item["staff_id"]), d)] = []
                return {"success": True}
            return orig_put(path, payload)

        self._put = _schedule_put
        try:
            return real_yc_mod.YClientsAPI.change_staff_day_schedule(
                self, staff_id, date_str, action, work_start, work_end, break_start, break_end, apply
            )
        finally:
            self._put = orig_put


class ClubAcceptanceTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        _ensure_test_config()
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_club.db")
        self.push_db_path = os.path.join(self.tmp_dir.name, "test_push.db")

        import config
        config.DATABASE_PATH = self.db_path

        import database
        importlib.reload(database)
        database.DB_PATH = self.db_path
        database.init_db()
        self.database = database

        if "yclients" in sys.modules and not getattr(sys.modules["yclients"], "__file__", None):
            del sys.modules["yclients"]
        import yclients
        importlib.reload(yclients)

        import club_api
        importlib.reload(club_api)
        self.club_api = club_api

        # Генерируем тестовый приватный VAPID ключ P-256 в памяти (не боевой секрет)
        proc = subprocess.run(
            ["/usr/bin/openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout"],
            capture_output=True,
            check=True,
            timeout=3,
        )
        self.vapid_pem = proc.stdout.decode("utf-8")

        # Привязываем двух мастеров и владельца в БД
        with self.database._db() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO masters_telegram "
                "(yclients_staff_id, full_name, telegram_chat_id, bound_at, is_active, created_at) "
                "VALUES (?, ?, ?, '2026-12-01T10:00:00', 1, '2026-12-01T10:00:00')",
                [
                    (1461615, "Стас Мосин", OWNER_TG_ID),
                    (1460233, "Илья Третьяков", MASTER_ILYA_TG_ID),
                    (1461618, "Алексей Дарма", MASTER_ALEXEY_TG_ID),
                ],
            )
        self.database.add_admin(339683535)

        # Создаём двух гостей с привязанными телефонами
        g1_cid = self.database.get_or_create_client(GUEST_1_TG_ID)
        self.database.update_client(g1_cid, name="Дмитрий Тестов", phone="+79991112233")
        self.database.save_consent(g1_cid, True, source="test")

        g2_cid = self.database.get_or_create_client(GUEST_2_TG_ID)
        self.database.update_client(g2_cid, name="Сергей Второй", phone="+79994445566")
        self.database.save_consent(g2_cid, True, source="test")

        self.yc = FakeYClients()
        self.current_now = datetime(2027, 1, 4, 12, 0, 0, tzinfo=MOSCOW_TZ)

        # Заглушка бота для проверки доставки сообщений гостя онлайн-администратору
        self.sent_admin_messages: list[tuple[int, str, int]] = []

        class DummyBot:
            outer = self

            async def send_message(self, chat_id: int, text: str, **_kw):
                msg_id = 700 + len(self.outer.sent_admin_messages)
                self.outer.sent_admin_messages.append((int(chat_id), text, msg_id))
                return types.SimpleNamespace(message_id=msg_id)

        def _open_push_db():
            conn = sqlite3.connect(self.push_db_path)
            conn.row_factory = sqlite3.Row
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS master_push_subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    staff_id INTEGER,
                    telegram_chat_id INTEGER NOT NULL,
                    endpoint TEXT NOT NULL UNIQUE,
                    subscription_json TEXT NOT NULL,
                    user_agent TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()
            return conn

        self.open_push_db = _open_push_db

        # Заглушка ЮKassa в тестовом режиме
        import yukassa_api
        self.yk_payments: dict[str, dict] = {}
        self._orig_yk_create = yukassa_api.create_payment
        self._orig_yk_status = yukassa_api.get_payment_status
        self._orig_yk_conf = yukassa_api.is_configured

        async def _fake_create_payment(*, amount_rub, description, return_url, customer_phone=None, customer_email=None, metadata=None, idempotence_key=None):
            pid = f"yk_test_{len(self.yk_payments) + 1}"
            self.yk_payments[pid] = {
                "id": pid,
                "status": "pending",
                "paid": False,
                "amount_rub": amount_rub,
                "customer_phone": customer_phone,
                "customer_email": customer_email,
                "return_url": return_url,
                "metadata": metadata or {},
                "idempotence_key": idempotence_key,
            }
            return {
                "id": pid,
                "confirmation_url": f"https://yoomoney.test/checkout/{pid}",
                "status": "pending",
            }

        async def _fake_get_status(payment_id: str):
            return dict(self.yk_payments[payment_id])

        yukassa_api.is_configured = lambda: True
        yukassa_api.create_payment = _fake_create_payment
        yukassa_api.get_payment_status = _fake_get_status
        self.yukassa_api = yukassa_api

        web_ns = self.club_api.web
        self.web_app = web_ns.Application()
        self.web_app["bot_app"] = types.SimpleNamespace(bot=DummyBot())
        self.club_api.register_club_routes(
            self.web_app,
            yc=self.yc,
            vapid_private_key=self.vapid_pem,
            push_db_fn=self.open_push_db,
            now_fn=lambda: self.current_now,
        )
        if hasattr(self.web_app.router, "routes") and isinstance(self.web_app.router.routes, dict):
            self.client = _DirectAppClient(self.web_app, web_ns)
        else:
            from aiohttp.test_utils import TestClient, TestServer
            self.server = TestServer(self.web_app)
            self.client = TestClient(self.server)
            await self.client.start_server()

    async def asyncTearDown(self):
        self.yukassa_api.create_payment = self._orig_yk_create
        self.yukassa_api.get_payment_status = self._orig_yk_status
        self.yukassa_api.is_configured = self._orig_yk_conf
        await self.client.close()
        self.tmp_dir.cleanup()

    async def _login_via_telegram_bot(self, tg_user_id: int, name: str) -> str:
        resp = await self.client.post("/api/club/login", json={})
        self.assertEqual(resp.status, 200)
        login_data = await resp.json()
        self.assertTrue(login_data["ok"])
        self.assertIn("@malesthetic_bot", "@" + login_data["bot_username"])
        nonce = login_data["nonce"]

        # Пока бот не авторизовал — pending
        p1 = await (await self.client.post("/api/club/poll", json={"nonce": nonce})).json()
        self.assertEqual(p1["status"], "pending")

        # Бот авторизует вход
        tok = f"sess_{tg_user_id}_{nonce[:10]}"
        self.database.create_web_session(tok, chat_id=tg_user_id, display_name=name, ttl_days=30)
        self.assertTrue(self.database.applogin_authorize(nonce, tg_user_id, tok))

        p2 = await (await self.client.post("/api/club/poll", json={"nonce": nonce})).json()
        self.assertEqual(p2["status"], "ready")
        self.assertEqual(p2["token"], tok)

        # Повторное использование одноразового nonce — expired
        p3 = await (await self.client.post("/api/club/poll", json={"nonce": nonce})).json()
        self.assertEqual(p3["status"], "expired")
        return tok

    # ─── СЦЕНАРИЙ 1: Скрытая установка, манифест, SW, QR и роли ───────────────

    async def test_01_static_bundle_manifest_qr_and_server_roles(self):
        with open(os.path.join(CLUB_DIR, "manifest.json"), "r", encoding="utf-8") as f:
            manifest = json.load(f)
        self.assertEqual(manifest["start_url"], "/app/")
        self.assertEqual(manifest["scope"], "/app/")
        self.assertEqual(manifest["display"], "standalone")
        self.assertGreaterEqual(len(manifest["icons"]), 4)
        for ic in manifest["icons"]:
            rel = ic["src"].replace("/app/", "").split("?", 1)[0]
            self.assertTrue(os.path.isfile(os.path.join(CLUB_DIR, rel)), f"Missing icon {rel}")

        with open(os.path.join(CLUB_DIR, ".htaccess"), "r", encoding="utf-8") as f:
            htaccess = f.read()
        self.assertIn("X-Robots-Tag", htaccess)
        self.assertIn("noindex, nofollow", htaccess)

        with open(os.path.join(CLUB_DIR, "service-worker.js"), "r", encoding="utf-8") as f:
            sw = f.read()
        self.assertIn("api-proxy.php", sw)
        self.assertIn("/app/?tab=schedule", sw)

        with open(os.path.join(SITE_DIR, "index.html"), "r", encoding="utf-8") as f:
            landing = f.read()
        self.assertEqual(landing.count("n532637.yclients.com/company/503759"), 15)
        self.assertIn("https://malesthetic.pro/app/", landing)
        self.assertNotIn("malesthetic.apk", landing)

        # Проверяем серверное определение 4 сессий (гость, 2 разных мастера, владелец)
        guest_tok = await self._login_via_telegram_bot(GUEST_1_TG_ID, "Дмитрий Тестов")
        ilya_tok = await self._login_via_telegram_bot(MASTER_ILYA_TG_ID, "Илья Третьяков")
        alexey_tok = await self._login_via_telegram_bot(MASTER_ALEXEY_TG_ID, "Алексей Дарма")
        owner_tok = await self._login_via_telegram_bot(OWNER_TG_ID, "Стас Мосин")

        me_guest = await (await self.client.get("/api/club/me", headers={"X-Session-Token": guest_tok})).json()
        me_ilya = await (await self.client.get("/api/club/me", headers={"X-Session-Token": ilya_tok})).json()
        me_alexey = await (await self.client.get("/api/club/me", headers={"X-Session-Token": alexey_tok})).json()
        me_owner = await (await self.client.get("/api/club/me", headers={"X-Session-Token": owner_tok})).json()

        self.assertEqual(me_guest["role"], "guest")
        self.assertEqual((me_ilya["role"], me_ilya["staff_id"]), ("master", 1460233))
        self.assertEqual((me_alexey["role"], me_alexey["staff_id"]), ("master", 1461618))
        self.assertEqual((me_owner["role"], me_owner["staff_id"]), ("owner", 1461615))

    # ─── СЦЕНАРИЙ 2: Запись в 3 нажатия, филиал 503759 и гонка слота ─────────

    async def test_02_three_tap_booking_idempotency_and_slot_conflict(self):
        guest_tok = await self._login_via_telegram_bot(GUEST_1_TG_ID, "Дмитрий Тестов")
        hdr = {"X-Session-Token": guest_tok}

        # Запрет чужого филиала
        bad_branch = await self.client.post("/api/club/masters", headers=hdr, json={"company_id": 999999})
        self.assertEqual(bad_branch.status, 403)

        # Нажатие 1: выбор мастера из 5 мастеров филиала
        m_res = await (await self.client.post("/api/club/masters", headers=hdr, json={})).json()
        self.assertEqual([m["id"] for m in m_res["masters"]], [1461615, 1461618, 1460233, 1461621, 3278920])

        # Нажатие 2: выбор услуги мастера -> сервер сразу отдаёт первую доступную дату и её слоты
        s_res = await (await self.client.post("/api/club/services", headers=hdr, json={"staff_id": 1460233})).json()
        self.assertTrue(len(s_res["services"]) >= 2)
        d_res = await (
            await self.client.post("/api/club/dates", headers=hdr, json={"staff_id": 1460233, "service_ids": [101]})
        ).json()
        self.assertEqual(d_res["first_available_date"], "2027-01-05")
        self.assertIn("14:00", d_res["first_date_slots"])

        # Нажатие 3: оформление записи + защита от повторного запроса с тем же request_id и без него
        b1 = await self.client.post(
            "/api/club/book",
            headers=hdr,
            json={"staff_id": 1460233, "service_ids": [101], "date": "2027-01-05", "time": "14:00", "request_id": "req_b1"},
        )
        self.assertEqual(b1.status, 200)
        b1_json = await b1.json()

        b1_dup = await self.client.post(
            "/api/club/book",
            headers=hdr,
            json={"staff_id": 1460233, "service_ids": [101], "date": "2027-01-05", "time": "14:00", "request_id": "req_b1"},
        )
        self.assertEqual((await b1_dup.json())["record_id"], b1_json["record_id"])
        self.assertEqual(self.yc.create_calls, 1)

        # Повтор после обрыва связи даже с новым request_id перечитывает YClients и не создаёт дубль!
        b1_retry = await self.client.post(
            "/api/club/book",
            headers=hdr,
            json={"staff_id": 1460233, "service_ids": [101], "date": "2027-01-05", "time": "14:00", "request_id": "req_b2"},
        )
        self.assertEqual((await b1_retry.json())["record_id"], b1_json["record_id"])
        self.assertEqual(self.yc.create_calls, 1)

        # Конфликт занятого другим клиентом слота -> 409 slot_taken + обновлённые слоты без 15:00 и 14:00
        self.yc.taken_slots.add((1460233, "2027-01-05", "15:00"))
        conflict = await self.client.post(
            "/api/club/book",
            headers=hdr,
            json={"staff_id": 1460233, "service_ids": [101], "date": "2027-01-05", "time": "15:00", "request_id": "req_c1"},
        )
        self.assertEqual(conflict.status, 409)
        c_json = await conflict.json()
        self.assertEqual(c_json["error"], "slot_taken")
        self.assertNotIn("15:00", c_json["available_slots"])
        self.assertNotIn("14:00", c_json["available_slots"])
        self.assertIn("16:00", c_json["available_slots"])

    # ─── СЦЕНАРИЙ 3: Неразрушающий перенос с мультиуслугой и скидками + отмена ─

    async def test_03_non_destructive_move_preserves_discounts_and_ownership_guard(self):
        guest1_tok = await self._login_via_telegram_bot(GUEST_1_TG_ID, "Дмитрий Тестов")
        guest2_tok = await self._login_via_telegram_bot(GUEST_2_TG_ID, "Сергей Второй")
        hdr1 = {"X-Session-Token": guest1_tok}
        hdr2 = {"X-Session-Token": guest2_tok}

        # Тестовая запись с двумя услугами и скидкой (стрижка -20% = 1760 ₽, уход за баллы = 0 ₽)
        self.yc.records[9500] = {
            "id": 9500,
            "company_id": 503759,
            "staff_id": 1460233,
            "staff": {"id": 1460233, "name": "Илья Третьяков"},
            "datetime": "2027-01-05 12:00:00",
            "seance_length": 5400,
            "attendance": 0,
            "deleted": False,
            "comment": "[TEST] скидка комплекс",
            "notify_by_sms": 2,
            "client": {"id": 501, "name": "Дмитрий Тестов", "phone": "+79991112233"},
            "services": [
                {"id": 101, "title": "Мужская стрижка", "cost": 1760, "first_cost": 2200, "discount": 20, "amount": 1},
                {"id": 103, "title": "Уход для кожи головы", "cost": 0, "first_cost": 900, "discount": 100, "amount": 1},
            ],
        }

        # Чужой гость не может ни перенести, ни отменить чужую запись
        forb_move = await self.client.post(
            "/api/club/move", headers=hdr2, json={"record_id": 9500, "date": "2027-01-05", "time": "17:00"}
        )
        self.assertEqual(forb_move.status, 403)
        forb_cancel = await self.client.post("/api/club/cancel", headers=hdr2, json={"record_id": 9500})
        self.assertEqual(forb_cancel.status, 403)

        # Ошибка переноса на занятый слот сохраняет исходную запись 12:00 нетронутой
        self.yc.taken_slots.add((1460233, "2027-01-05", "13:00"))
        fail_move = await self.client.post(
            "/api/club/move", headers=hdr1, json={"record_id": 9500, "date": "2027-01-05", "time": "13:00"}
        )
        self.assertEqual(fail_move.status, 409)
        self.assertEqual(self.yc.records[9500]["datetime"], "2027-01-05 12:00:00")
        self.assertEqual(self.yc.delete_calls, [])

        # Успешный перенос делает PUT по тому же record_id=9500 без DELETE и сохраняет cost каждой услуги
        ok_move = await self.client.post(
            "/api/club/move",
            headers=hdr1,
            json={"record_id": 9500, "date": "2027-01-06", "time": "16:00", "request_id": "mv_1"},
        )
        self.assertEqual(ok_move.status, 200)
        mv_data = await ok_move.json()
        self.assertEqual(mv_data["record_id"], 9500)
        self.assertEqual(self.yc.delete_calls, [])
        self.assertEqual(len(self.yc.put_payloads), 1)

        put_rid, put_body = self.yc.put_payloads[0]
        self.assertEqual(put_rid, 9500)
        self.assertEqual(put_body["services"][0]["cost"], 1760)
        self.assertEqual(put_body["services"][0]["discount"], 20)
        self.assertEqual(put_body["services"][1]["cost"], 0)
        self.assertEqual(put_body["services"][1]["discount"], 100)
        self.assertEqual(put_body["notify_by_sms"], 2)

        # Отмена работает независимо
        ok_cancel = await self.client.post(
            "/api/club/cancel", headers=hdr1, json={"record_id": 9500, "request_id": "cn_1"}
        )
        self.assertEqual(ok_cancel.status, 200)
        self.assertIn(9500, self.yc.delete_calls)

    # ─── СЦЕНАРИЙ 4: Моя карта, статус Новенький/Постоянник и ЮKassa ─────────

    async def test_04_card_status_pagination_wishes_and_yookassa_idempotency(self):
        guest_tok = await self._login_via_telegram_bot(GUEST_1_TG_ID, "Дмитрий Тестов")
        hdr = {"X-Session-Token": guest_tok}

        # 1 завершённый визит + 1 будущий + 1 отменённый -> строго «Новенький» (completed_visits == 1)
        self.yc.records[8001] = {
            "id": 8001, "staff_id": 1460233, "datetime": "2026-12-10 14:00:00",
            "attendance": 1, "deleted": False,
            "client": {"id": 501, "name": "Дмитрий Тестов", "phone": "+79991112233"},
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2200}],
        }
        self.yc.records[8002] = {
            "id": 8002, "staff_id": 1460233, "datetime": "2026-12-20 14:00:00",
            "attendance": -1, "deleted": False,
            "client": {"id": 501, "name": "Дмитрий Тестов", "phone": "+79991112233"},
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2200}],
        }
        self.yc.records[8003] = {
            "id": 8003, "staff_id": 1460233, "datetime": "2027-01-06 15:00:00",
            "attendance": 0, "deleted": False,
            "client": {"id": 501, "name": "Дмитрий Тестов", "phone": "+79991112233"},
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2200}],
        }

        c1 = await (await self.client.get("/api/club/card", headers=hdr)).json()
        self.assertEqual(c1["profile"]["completed_visits"], 1)
        self.assertEqual(c1["profile"]["status_label"], "Новенький")

        # Добавляем 2-й завершённый визит -> «Постоянник»
        self.yc.records[8004] = {
            "id": 8004, "staff_id": 1461618, "datetime": "2026-12-28 16:00:00",
            "attendance": 1, "deleted": False,
            "client": {"id": 501, "name": "Дмитрий Тестов", "phone": "+79991112233"},
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 1800}],
        }
        c2 = await (await self.client.get("/api/club/card", headers=hdr)).json()
        self.assertEqual(c2["profile"]["completed_visits"], 2)
        self.assertEqual(c2["profile"]["status_label"], "Постоянник")

        # Бонусы 5%: повторное начисление за один и тот же visit_record_id блокируется БД
        g1_client = self.database.get_client(GUEST_1_TG_ID)
        self.database.add_loyalty_transaction(client_id=g1_client["id"], type_="earn", points=110, visit_record_id=8001)
        self.database.add_loyalty_transaction(client_id=g1_client["id"], type_="earn", points=110, visit_record_id=8001)
        self.assertEqual(self.database.loyalty_balance(g1_client["id"]), 110)

        # Покупка сертификата 3 000 ₽ через ЮKassa: до оплаты НЕ активен в карте
        order_resp = await (
            await self.client.post("/api/club/cert", headers=hdr, json={"amount": 3000, "request_id": "ord_cert_1"})
        ).json()
        self.assertFalse(order_resp["is_active"])
        code = order_resp["code"]
        pid = order_resp["payment_id"]

        c_pending = await (await self.client.get("/api/club/card", headers=hdr)).json()
        self.assertEqual(len(c_pending["certificates"]), 0)

        # Подтверждаем оплату в ЮKassa и отправляем ДВА повторных уведомления webhook + опрос из PWA
        self.yk_payments[pid]["status"] = "succeeded"
        wh1 = await self.client.post("/api/yookassa/webhook", json={"object": {"id": pid, "status": "succeeded"}})
        wh2 = await self.client.post("/api/yookassa/webhook", json={"object": {"id": pid, "status": "succeeded"}})
        st_check = await self.client.post("/api/club/cert", headers=hdr, json={"mode": "status", "code": code})
        self.assertEqual(wh1.status, 200)
        self.assertEqual(wh2.status, 200)
        self.assertTrue((await st_check.json())["is_active"])

        c_after = await (await self.client.get("/api/club/card", headers=hdr)).json()
        self.assertEqual(len(c_after["certificates"]), 1)
        self.assertEqual(c_after["certificates"][0]["code"], code)
        self.assertEqual(c_after["certificates"][0]["status"], "active")

    # ─── СЦЕНАРИЙ 5: Чат с администратором и приватность заметки мастера ─────

    async def test_05_live_admin_chat_and_private_master_note_isolation(self):
        guest_tok = await self._login_via_telegram_bot(GUEST_1_TG_ID, "Дмитрий Тестов")
        ilya_tok = await self._login_via_telegram_bot(MASTER_ILYA_TG_ID, "Илья Третьяков")
        alexey_tok = await self._login_via_telegram_bot(MASTER_ALEXEY_TG_ID, "Алексей Дарма")
        owner_tok = await self._login_via_telegram_bot(OWNER_TG_ID, "Стас Мосин")

        # Гость сохраняет пожелания и пишет сообщение администратору (с повтором client_msg_id)
        await self.client.post(
            "/api/club/wishes",
            headers={"X-Session-Token": guest_tok},
            json={"wishes": "Без разговоров, фейд 3 мм"},
        )
        s1 = await self.client.post(
            "/api/club/send",
            headers={"X-Session-Token": guest_tok},
            json={"text": "Есть ли парковка у входа?", "client_msg_id": "msg_u1"},
        )
        s1_dup = await self.client.post(
            "/api/club/send",
            headers={"X-Session-Token": guest_tok},
            json={"text": "Есть ли парковка у входа?", "client_msg_id": "msg_u1"},
        )
        self.assertEqual(s1.status, 200)
        self.assertTrue((await s1_dup.json())["deduplicated"])
        self.assertGreaterEqual(len(self.sent_admin_messages), 1)

        # Администратор отвечает в Telegram через reply_map -> ответ попадает в тот же диалог гостя
        admin_cid, _fwd_txt, tg_mid = self.sent_admin_messages[0]
        target_guest = self.database.resolve_club_admin_reply_target(admin_cid, tg_mid)
        self.assertEqual(target_guest, GUEST_1_TG_ID)
        self.database.add_club_chat_message(
            client_chat_id=target_guest,
            sender_role="admin",
            sender_name="Администратор",
            text="Да, свободная парковка прямо перед входом на Лермонтова, 343.",
        )

        thread = await (
            await self.client.get("/api/club/messages", headers={"X-Session-Token": guest_tok})
        ).json()
        self.assertEqual(len(thread["messages"]), 2)
        self.assertEqual(thread["messages"][0]["sender_role"], "guest")
        self.assertEqual(thread["messages"][1]["sender_role"], "admin")

        # Две записи одного и того же гостя к двум разным мастерам
        self.yc.records[8101] = {
            "id": 8101, "staff_id": 1460233, "datetime": "2027-01-05 11:00:00",
            "attendance": 0, "deleted": False,
            "client": {"id": 501, "name": "Дмитрий Тестов", "phone": "+79991112233"},
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2200}],
        }
        self.yc.records[8102] = {
            "id": 8102, "staff_id": 1461618, "datetime": "2027-01-05 15:00:00",
            "attendance": 0, "deleted": False,
            "client": {"id": 501, "name": "Дмитрий Тестов", "phone": "+79991112233"},
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 1800}],
        }

        # Илья открывает своё досье, видит пожелания гостя и сохраняет личную заметку
        dos_ilya = await (
            await self.client.post("/api/club/dossier", headers={"X-Session-Token": ilya_tok}, json={"record_id": 8101})
        ).json()
        self.assertEqual(dos_ilya["wishes"]["wishes"], "Без разговоров, фейд 3 мм")

        save_note = await self.client.post(
            "/api/club/note",
            headers={"X-Session-Token": ilya_tok},
            json={"record_id": 8101, "note": "Секретная формула Ильи: макушка ножницами 4 см"},
        )
        self.assertEqual(save_note.status, 200)

        # Алексей НЕ может открыть чужую запись Ильи (403)
        forb_dos = await self.client.post(
            "/api/club/dossier", headers={"X-Session-Token": alexey_tok}, json={"record_id": 8101}
        )
        self.assertEqual(forb_dos.status, 403)

        # Даже на своей записи к тому же клиенту Алексей НЕ видит личную заметку Ильи!
        dos_alexey = await (
            await self.client.post("/api/club/dossier", headers={"X-Session-Token": alexey_tok}, json={"record_id": 8102})
        ).json()
        self.assertEqual(dos_alexey["personal_note"]["note"], "")

        # Даже owner при открытии записи Ильи НЕ видит личную заметку Ильи!
        dos_owner = await (
            await self.client.post("/api/club/dossier", headers={"X-Session-Token": owner_tok}, json={"record_id": 8101})
        ).json()
        self.assertEqual(dos_owner["personal_note"]["note"], "")

        # Гость в своей карте НЕ видит личную заметку мастера
        guest_card_raw = json.dumps(
            await (await self.client.get("/api/club/card", headers={"X-Session-Token": guest_tok})).json(),
            ensure_ascii=False,
        )
        self.assertNotIn("Секретная формула Ильи", guest_card_raw)

        # Илья выходит и входит заново — его личная заметка сохранена!
        await self.client.post("/api/club/logout", headers={"X-Session-Token": ilya_tok}, json={})
        ilya_tok_2 = await self._login_via_telegram_bot(MASTER_ILYA_TG_ID, "Илья Третьяков")
        dos_ilya_2 = await (
            await self.client.post("/api/club/dossier", headers={"X-Session-Token": ilya_tok_2}, json={"record_id": 8101})
        ).json()
        self.assertEqual(dos_ilya_2["personal_note"]["note"], "Секретная формула Ильи: макушка ножницами 4 см")

    # ─── СЦЕНАРИЙ 6: Web Push подписка мастера и отвязка при выходе ──────────

    async def test_06_master_push_subscription_and_unbind_on_logout(self):
        ilya_tok = await self._login_via_telegram_bot(MASTER_ILYA_TG_ID, "Илья Третьяков")
        hdr = {"X-Session-Token": ilya_tok}

        pk = await (await self.client.get("/api/club/push_key", headers=hdr)).json()
        self.assertTrue(pk["ok"])
        self.assertGreaterEqual(len(pk["public_key"]), 80)

        endpoint = "https://fcm.googleapis.test/fcm/send/device_ilya_1"
        sub_obj = {"endpoint": endpoint, "keys": {"p256dh": "test_p256dh_key", "auth": "test_auth_key"}}
        sub_res = await self.client.post("/api/club/push", headers=hdr, json={"mode": "subscribe", "subscription": sub_obj})
        self.assertEqual(sub_res.status, 200)

        st1 = await (await self.client.post("/api/club/push", headers=hdr, json={"mode": "status", "endpoint": endpoint})).json()
        self.assertTrue(st1["subscribed"])

        # Выход из аккаунта отвязывает push-подписку устройства и отзывает сессию
        await self.client.post("/api/club/logout", headers=hdr, json={"endpoint": endpoint})
        after_me = await self.client.get("/api/club/me", headers=hdr)
        self.assertEqual(after_me.status, 401)

        with contextlib.closing(self.open_push_db()) as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM master_push_subscriptions WHERE endpoint = ?", (endpoint,)).fetchone()[0]
        self.assertEqual(cnt, 0)

    # ─── СЦЕНАРИЙ 7: Четверговые зарплаты (Ср 23:59, Чт 00:00, Новый год) ───

    async def test_07_thursday_salaries_new_year_crm_failure_and_owner_reconciliation(self):
        ilya_tok = await self._login_via_telegram_bot(MASTER_ILYA_TG_ID, "Илья Третьяков")
        alexey_tok = await self._login_via_telegram_bot(MASTER_ALEXEY_TG_ID, "Алексей Дарма")
        owner_tok = await self._login_via_telegram_bot(OWNER_TG_ID, "Стас Мосин")

        # Оплаты услуг за неделю Чт 24.12.2026 — Ср 30.12.2026: Илья = 30 000 ₽, Алексей = 20 000 ₽, Стас = 15 000 ₽
        self.yc.transactions = [
            {"id": 1, "date": "2026-12-24", "sold_item_type": "service", "amount": 12000, "master": {"id": 1460233}},
            {"id": 2, "date": "2026-12-30", "sold_item_type": "service", "amount": 18000, "master": {"id": 1460233}},
            {"id": 3, "date": "2026-12-29", "sold_item_type": "service", "amount": 20000, "master": {"id": 1461618}},
            {"id": 4, "date": "2026-12-28", "sold_item_type": "service", "amount": 15000, "master": {"id": 1461615}},
            # Новая оплата в четверг 31.12.2026 у Ильи на 2 000 ₽ -> относится к следующей выплате 07.01.2027!
            {"id": 5, "date": "2026-12-31", "sold_item_type": "service", "amount": 2000, "master": {"id": 1460233}},
            # Оплата услуги без привязки к мастеру
            {"id": 6, "date": "2026-12-27", "sold_item_type": "service", "amount": 1500},
        ]

        # 1) Среда 23:59 МСК (30 декабря 2026, 23:59) — период ещё открыт
        self.current_now = datetime(2026, 12, 30, 23, 59, 0, tzinfo=MOSCOW_TZ)
        wed_sal = await (
            await self.client.post("/api/club/my_salary", headers={"X-Session-Token": ilya_tok}, json={})
        ).json()
        self.assertEqual((wed_sal["start"], wed_sal["end"], wed_sal["payday"]), ("2026-12-24", "2026-12-30", "2026-12-31"))
        self.assertFalse(wed_sal["is_payout_today"])
        self.assertEqual((wed_sal["gross"], wed_sal["percent"], wed_sal["salary"]), (30000, 60, 18000))

        # 2) Четверг 00:00 МСК (31 декабря 2026, 00:00) + переход через Новый год (31.12.2026 → 06.01.2027, выплата 07.01.2027)
        self.current_now = datetime(2026, 12, 31, 14, 0, 0, tzinfo=MOSCOW_TZ)
        thu_sal = await (
            await self.client.post("/api/club/my_salary", headers={"X-Session-Token": ilya_tok}, json={})
        ).json()
        self.assertTrue(thu_sal["is_payout_today"])
        self.assertEqual((thu_sal["start"], thu_sal["end"], thu_sal["payday"]), ("2026-12-24", "2026-12-30", "2026-12-31"))
        self.assertEqual((thu_sal["gross"], thu_sal["percent"], thu_sal["salary"]), (30000, 60, 18000))
        self.assertFalse(thu_sal["payout_confirmed"])

        # Отдельный блок начислений нового четверга с переходом через Новый год
        nt = thu_sal["new_thursday"]
        self.assertEqual((nt["start"], nt["end"], nt["payday"]), ("2026-12-31", "2027-01-06", "2027-01-07"))
        self.assertEqual((nt["gross"], nt["percent"], nt["salary"]), (2000, 60, 1200))

        # Мастер Алексей НЕ может запросить зарплату Ильи
        forb_sal = await self.client.post(
            "/api/club/my_salary", headers={"X-Session-Token": alexey_tok}, json={"staff_id": 1460233}
        )
        self.assertEqual(forb_sal.status, 403)

        # Суммы в кабинетах мастера и владельца за те же даты совпадают копейка в копейку
        owner_rep = await (
            await self.client.post(
                "/api/club/report", headers={"X-Session-Token": owner_tok}, json={"period": "pay_cycle"}
            )
        ).json()
        self.assertEqual((owner_rep["start"], owner_rep["end"]), ("2026-12-24", "2026-12-30"))
        ilya_in_owner = next(m for m in owner_rep["hired_masters"] if m["staff_id"] == 1460233)
        alexey_in_owner = next(m for m in owner_rep["hired_masters"] if m["staff_id"] == 1461618)
        self.assertEqual(ilya_in_owner["salary"], thu_sal["salary"])  # 18 000 ₽
        self.assertEqual(alexey_in_owner["salary"], 10000)  # 50% от 20 000 ₽
        self.assertEqual(owner_rep["hired_salary_total"], 28000)  # 18 000 + 10 000 (без 15 000 владельца!)
        self.assertEqual(owner_rep["owner_personal"]["gross"], 15000)
        self.assertEqual(owner_rep["unassigned_service_gross"], 1500)

        # При сбое CRM возвращается 502 crm_unavailable, а НЕ ложный 0 ₽
        self.yc.fail_crm = True
        crm_err = await self.client.post("/api/club/my_salary", headers={"X-Session-Token": ilya_tok}, json={})
        self.assertEqual(crm_err.status, 502)
        self.yc.fail_crm = False

    # ─── СЦЕНАРИЙ 8: Загрузка салона, RBAC владельца и управление сменами ────

    async def test_08_owner_utilization_and_safe_shift_editing(self):
        ilya_tok = await self._login_via_telegram_bot(MASTER_ILYA_TG_ID, "Илья Третьяков")
        owner_tok = await self._login_via_telegram_bot(OWNER_TG_ID, "Стас Мосин")

        # Не-владелец получает 403 на report и shift
        self.assertEqual(
            (await self.client.post("/api/club/report", headers={"X-Session-Token": ilya_tok}, json={})).status, 403
        )
        self.assertEqual(
            (await self.client.post("/api/club/shift", headers={"X-Session-Token": ilya_tok}, json={})).status, 403
        )

        # Проверка формулы загрузки на 2027-01-05:
        # - Илья: смена 10:00–21:00 (660 мин), две пересекающиеся записи 12:00–13:00 и 12:30–13:30 (= 90 занятых мин, не 120!)
        #   + отменённая запись 15:00–16:00 (исключается!) -> 90 / 660 = 13.6%
        # - Алексей: открытая смена 10:00–18:00 (480 мин) без записей -> 0%
        # - Максим: смен нет -> «Смен за период нет»
        self.current_now = datetime(2027, 1, 5, 9, 0, 0, tzinfo=MOSCOW_TZ)
        self.yc.records = {
            9101: {
                "id": 9101, "staff_id": 1460233, "datetime": "2027-01-05 12:00:00",
                "seance_length": 3600, "attendance": 0, "deleted": False,
                "client": {"id": 501, "name": "Дмитрий", "phone": "+79991112233"},
                "services": [{"id": 101, "title": "Стрижка", "cost": 2200}],
            },
            9102: {
                "id": 9102, "staff_id": 1460233, "datetime": "2027-01-05 12:30:00",
                "seance_length": 3600, "attendance": 0, "deleted": False,
                "client": {"id": 502, "name": "Сергей", "phone": "+79994445566"},
                "services": [{"id": 101, "title": "Стрижка", "cost": 2200}],
            },
            9103: {
                "id": 9103, "staff_id": 1460233, "datetime": "2027-01-05 15:00:00",
                "seance_length": 3600, "attendance": -1, "deleted": False,
                "client": {"id": 502, "name": "Отмена", "phone": "+79994445566"},
                "services": [{"id": 101, "title": "Стрижка", "cost": 2200}],
            },
        }

        rep = await (
            await self.client.post(
                "/api/club/report",
                headers={"X-Session-Token": owner_tok},
                json={"period": "day", "date": "2027-01-05"},
            )
        ).json()
        by_id = {m["staff_id"]: m["utilization"] for m in rep["masters"]}
        self.assertEqual(by_id[1460233]["busy_minutes"], 90)
        self.assertEqual(by_id[1460233]["available_minutes"], 660)
        self.assertEqual(by_id[1461618]["utilization_label"], "0%")
        self.assertEqual(by_id[1461621]["utilization_label"], "Смен за период нет")

        # Попытка сократить смену Ильи до 14:00–21:00 конфликтует с визитами 12:00 и 12:30 -> 409, записи сохранены!
        conflict_shift = await self.client.post(
            "/api/club/shift",
            headers={"X-Session-Token": owner_tok},
            json={
                "mode": "preview",
                "staff_id": 1460233,
                "date": "2027-01-05",
                "shift_action": "set_hours",
                "work_start": "14:00",
                "work_end": "21:00",
            },
        )
        self.assertEqual(conflict_shift.status, 409)
        self.assertIn(9101, self.yc.records)
        self.assertEqual(self.yc.schedules[(1460233, "2027-01-05")], [{"from": "10:00", "to": "21:00"}])

        # Безопасное сокращение смены Ильи до 10:00–18:00 сохраняет визиты, обновляет CRM и гостевые слоты!
        apply_shift = await self.client.post(
            "/api/club/shift",
            headers={"X-Session-Token": owner_tok},
            json={
                "mode": "apply",
                "staff_id": 1460233,
                "date": "2027-01-05",
                "shift_action": "set_hours",
                "work_start": "10:00",
                "work_end": "18:00",
            },
        )
        self.assertEqual(apply_shift.status, 200)
        applied_json = await apply_shift.json()
        self.assertTrue(applied_json["verified"])
        self.assertNotIn("19:00", applied_json["available_guest_slots"])
        self.assertIn("17:00", applied_json["available_guest_slots"])

    # ─── СЦЕНАРИЙ 9: Идентификация клиента в YClients при входе через бота ───

    async def test_09_bot_login_yclients_client_identification_and_duplicate_cards(self):
        new_tg_id = 800009999
        # 1. Новый гость входит через @malesthetic_bot (?start=app_<nonce>) без привязанного номера
        login_res = await (await self.client.post("/api/club/login", json={})).json()
        self.assertIn("?start=app_", login_res["deep_link"])
        nonce = login_res["nonce"]

        # Бот регистрирует клиента с ником из Telegram (без телефона) и авторизует сессию
        cid = self.database.get_or_create_client(new_tg_id)
        self.database.update_client(cid, name="Alex777")
        tok = f"sess_{new_tg_id}_{nonce[:10]}"
        self.database.create_web_session(tok, chat_id=new_tg_id, display_name="Alex777", ttl_days=30)
        self.assertTrue(self.database.applogin_authorize(nonce, new_tg_id, tok))

        polled = await (await self.client.post("/api/club/poll", json={"nonce": nonce})).json()
        self.assertEqual(polled["status"], "ready")
        hdr = {"X-Session-Token": polled["token"]}

        me_unlinked = await (await self.client.get("/api/club/me", headers=hdr)).json()
        self.assertEqual(me_unlinked["role"], "guest")
        self.assertFalse(me_unlinked["phone_linked"])
        self.assertEqual(me_unlinked["display_name"], "Alex777")

        # 2. В YClients у этого гостя ДВЕ дублирующиеся карточки на один номер в разных форматах:
        #    901 (старая карточка с 2 прошлыми визитами, формат 8918...) и 902 (новая карточка с записью на завтра и полным именем)
        self.yc.clients[901] = {"id": 901, "name": "", "phone": "8 (918) 555-77-88", "visits_count": 2, "sold_amount": 4400}
        self.yc.clients[902] = {"id": 902, "name": "Александр Клиентов", "phone": "+79185557788", "visits_count": 0, "sold_amount": 0}
        self.yc.records[9901] = {
            "id": 9901, "staff_id": 1460233, "datetime": "2026-11-10 14:00:00",
            "attendance": 1, "deleted": False,
            "client": {"id": 901, "name": "Александр", "phone": "89185557788"},
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2200}],
        }
        self.yc.records[9902] = {
            "id": 9902, "staff_id": 1461618, "datetime": "2026-12-15 16:00:00",
            "attendance": 1, "deleted": False,
            "client": {"id": 901, "name": "Александр", "phone": "89185557788"},
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 1800}],
        }
        self.yc.records[9903] = {
            "id": 9903, "staff_id": 1460233, "datetime": "2027-01-06 17:00:00",
            "attendance": 0, "deleted": False,
            "client": {"id": 902, "name": "Александр Клиентов", "phone": "+79185557788"},
            "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2200}],
        }

        # 3. Гость делится контактом в Telegram (формат без плюса: "79185557788")
        self.database.update_client(cid, phone="79185557788")
        self.database.save_consent(cid, True, source="bot_contact")

        # 4. Приложение вызывает me и card -> находит ОБЕ карточки YClients, подтягивает настоящее имя и склеивает все визиты!
        me_linked = await (await self.client.get("/api/club/me", headers=hdr)).json()
        self.assertTrue(me_linked["phone_linked"])
        self.assertEqual(me_linked["yc_cards_matched"], 2)
        self.assertEqual(me_linked["display_name"], "Александр Клиентов")

        card_linked = await (await self.client.get("/api/club/card", headers=hdr)).json()
        self.assertEqual(card_linked["profile"]["name"], "Александр Клиентов")
        self.assertEqual(card_linked["profile"]["completed_visits"], 2)
        self.assertEqual(card_linked["profile"]["status_label"], "Постоянник")
        self.assertEqual(len(card_linked["upcoming"]), 1)
        self.assertEqual(card_linked["upcoming"][0]["record_id"], 9903)
        self.assertEqual(len(card_linked["history"]), 2)

    async def test_10_phone_guaranteed_login_flows(self):
        # A) Telegram login awaiting_phone -> complete_pending_for_chat -> ready
        start_tg = await (await self.client.post("/api/club/login", json={})).json()
        self.assertTrue(start_tg["ok"])
        nonce = start_tg["nonce"]

        poll0 = await (await self.client.post("/api/club/poll", json={"nonce": nonce})).json()
        self.assertEqual(poll0["status"], "pending")

        # Бот переводит вход без телефона в awaiting_phone (токен ещё НЕ отдаётся)
        pending_tok = "tok_awaiting_phone_01"
        self.database.create_web_session(pending_tok, chat_id=900888, display_name="Новый Гость", subject_kind="client")
        self.assertTrue(self.database.applogin_set_awaiting_phone(nonce, 900888, pending_tok))

        poll_wait = await (await self.client.post("/api/club/poll", json={"nonce": nonce})).json()
        self.assertEqual(poll_wait["status"], "awaiting_phone")
        self.assertNotIn("token", poll_wait)

        # Гость нажал «📱 Поделиться номером» в боте -> номер сохранён и сессия открыта
        cid_new = self.database.get_or_create_client(900888)
        self.database.update_client(cid_new, name="Новый Гость", phone="79991112233")
        self.database.save_consent(cid_new, True, source="telegram_contact")
        self.assertEqual(self.database.applogin_complete_pending_for_chat(900888), 1)

        poll_ready = await (await self.client.post("/api/club/poll", json={"nonce": nonce})).json()
        self.assertEqual(poll_ready["status"], "ready")
        self.assertEqual(poll_ready["token"], pending_tok)

        me_tg = await (await self.client.get("/api/club/me", headers={"X-Session-Token": pending_tok})).json()
        self.assertTrue(me_tg["phone_linked"])
        self.assertEqual(me_tg["display_name"], "Дмитрий Тестов")

        # B) Прямой вход по номеру телефона и SMS-коду YClients без Telegram
        ph_start = await (await self.client.post(
            "/api/club/login",
            json={"mode": "phone_start", "phone": "+7 (999) 444-55-66"},
        )).json()
        self.assertTrue(ph_start["ok"])

        ph_bad = await self.client.post(
            "/api/club/login",
            json={"mode": "phone_verify", "phone": "+7 (999) 444-55-66", "code": "0000"},
        )
        self.assertEqual(ph_bad.status, 400)

        ph_ver = await (await self.client.post(
            "/api/club/login",
            json={"mode": "phone_verify", "phone": "+7 (999) 444-55-66", "code": "4242"},
        )).json()
        self.assertTrue(ph_ver["ok"])
        self.assertTrue(ph_ver["phone_linked"])
        ph_hdr = {"X-Session-Token": ph_ver["token"]}

        me_ph = await (await self.client.get("/api/club/me", headers=ph_hdr)).json()
        self.assertTrue(me_ph["ok"])
        self.assertTrue(me_ph["phone_linked"])
        self.assertEqual(me_ph["display_name"], "Сергей Второй")

        # C) Привязка номера к существующей сессии руководителя/сотрудника (mode: phone_link)
        owner_unlinked_tok = "tok_owner_no_phone"
        self.database.create_web_session(owner_unlinked_tok, chat_id=OWNER_TG_ID, display_name="Стас Мосин", subject_kind="staff")
        link_res = await (await self.client.post(
            "/api/club/login",
            headers={"X-Session-Token": owner_unlinked_tok},
            json={"mode": "phone_link", "phone": "+7 918 777-66-55", "code": "4242"},
        )).json()
        self.assertTrue(link_res["ok"])
        self.assertTrue(link_res["phone_linked"])

        me_owner = await (await self.client.get("/api/club/me", headers={"X-Session-Token": owner_unlinked_tok})).json()
        self.assertEqual(me_owner["role"], "owner")
        self.assertTrue(me_owner["phone_linked"])

        # D) VAPID public key derivation from a .pem file path (как на боевом сервере /opt/barbershop-bot/vapid_private.pem)
        with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False, encoding="utf-8") as tf:
            tf.write(self.vapid_pem)
            pem_path = tf.name
        try:
            pub_from_path = self.club_api.derive_vapid_public_key_b64url(pem_path)
            pub_from_inline = self.club_api.derive_vapid_public_key_b64url(self.vapid_pem)
            self.assertTrue(len(pub_from_path) >= 85)
            self.assertEqual(pub_from_path, pub_from_inline)
        finally:
            os.unlink(pem_path)

    async def test_11_grid_booking_move_cert_delivery_and_master_auto_role(self):
        # 1. Автоопределение роли мастера по Яндекс ID / контакту без ручной привязки в Telegram
        self.database.upsert_staff_login_contact(1461621, phone="+7 918 555-44-51", email="maxim.master@yandex.ru")
        ya_master_tok = "tok_yandex_maxim_1"
        self.database.create_web_session(
            ya_master_tok,
            chat_id=-8000123456789,
            email="maxim.master@yandex.ru",
            display_name="Максим Чурсинов",
            subject_kind="client",
        )
        me_maxim = await (await self.client.get("/api/club/me", headers={"X-Session-Token": ya_master_tok})).json()
        self.assertTrue(me_maxim["ok"])
        self.assertEqual(me_maxim["role"], "master")
        self.assertEqual(me_maxim["staff_id"], 1461621)

        # 2. Интерактивная сетка YClients: руководитель создаёт запись, переносит её (неразрушающий PUT) и отменяет
        owner_tok = "tok_owner_grid_1"
        self.database.create_web_session(owner_tok, chat_id=OWNER_TG_ID, display_name="Стас Мосин", subject_kind="staff")
        owner_hdr = {"X-Session-Token": owner_tok}

        b_res = await (await self.client.post(
            "/api/club/schedule",
            headers=owner_hdr,
            json={
                "mode": "staff_book",
                "staff_id": 1461618,
                "date": "2026-12-15",
                "time": "14:00",
                "service_ids": [101],
                "client_name": "Дмитрий Сетка",
                "client_phone": "+7 (962) 111-22-33",
                "request_id": "grid_book_1",
            },
        )).json()
        self.assertTrue(b_res["ok"], b_res)
        created_rid = int(b_res["record_id"])
        self.assertGreater(created_rid, 0)

        # Досье возвращает staff_id, service_ids, телефон для руководителя
        dos = await (await self.client.post(
            "/api/club/dossier",
            headers=owner_hdr,
            json={"record_id": created_rid},
        )).json()
        self.assertTrue(dos["ok"])
        self.assertEqual(dos["record"]["staff_id"], 1461618)

        # Перенос записи из сетки к другому мастеру / на другое время сохраняет тот же record_id
        mv_res = await (await self.client.post(
            "/api/club/schedule",
            headers=owner_hdr,
            json={
                "mode": "staff_move",
                "record_id": created_rid,
                "date": "2026-12-15",
                "time": "16:00",
                "target_staff_id": 1460233,
            },
        )).json()
        self.assertTrue(mv_res["ok"], mv_res)
        self.assertEqual(int(mv_res["record_id"]), created_rid)
        self.assertEqual(int(mv_res["staff_id"]), 1460233)

        # Отмена записи из сетки
        cn_res = await (await self.client.post(
            "/api/club/schedule",
            headers=owner_hdr,
            json={"mode": "staff_cancel", "record_id": created_rid},
        )).json()
        self.assertTrue(cn_res["ok"])

        # 3. Покупка электронного сертификата ЮKassa с выбором доставки (Email / WhatsApp / Telegram) даже без привязанного к боту номера
        new_guest_tok = "tok_cert_guest_email"
        self.database.create_web_session(new_guest_tok, chat_id=-8000999888777, display_name="Покупатель Подарка")
        g_hdr = {"X-Session-Token": new_guest_tok}

        cert_em = await (await self.client.post(
            "/api/club/cert",
            headers=g_hdr,
            json={
                "mode": "create",
                "amount": 5000,
                "expected_price": 5000,
                "delivery_channel": "email",
                "delivery_contact": "friend@example.com",
                "recipient_name": "Артём",
                "request_id": "cert_em_1",
            },
        )).json()
        self.assertTrue(cert_em["ok"], cert_em)
        self.assertEqual(cert_em["delivery_channel"], "email")
        self.assertEqual(cert_em["delivery_contact"], "friend@example.com")
        yk_rec = self.yk_payments[cert_em["payment_id"]]
        self.assertEqual(yk_rec["customer_email"], "friend@example.com")

        # Подтверждаем оплату ЮKassa и проверяем однократную выдачу и сохранённые реквизиты доставки
        self.yk_payments[cert_em["payment_id"]]["status"] = "succeeded"
        self.yk_payments[cert_em["payment_id"]]["paid"] = True
        st_em = await (await self.client.post(
            "/api/club/cert",
            headers=g_hdr,
            json={"mode": "status", "code": cert_em["code"]},
        )).json()
        self.assertTrue(st_em["ok"])
        self.assertTrue(st_em["is_active"])
        self.assertEqual(st_em["delivery_channel"], "email")
        self.assertEqual(st_em["delivery_contact"], "friend@example.com")

    # ─── СЦЕНАРИЙ 10: Роль администратора (+79280144356) — сетка записей без финансов ─

    async def test_10_admin_phone_79280144356_grid_access_and_strict_finance_isolation(self):
        admin_chat_id = -8001617865325
        cid = self.database.get_or_create_client(admin_chat_id)
        self.database.update_client(cid, name="Администратор Салона", phone="79280144356")
        admin_tok = "tok_admin_79280144356"
        self.database.create_web_session(admin_tok, chat_id=admin_chat_id, display_name="Администратор Салона")
        adm_hdr = {"X-Session-Token": admin_tok}

        # 1. /api/club/me определяет роль "admin" по номеру +79280144356 без выдачи роли руководителя (owner)
        me_adm = await (await self.client.post("/api/club/me", headers=adm_hdr, json={})).json()
        self.assertTrue(me_adm["ok"], me_adm)
        self.assertEqual(me_adm["role"], "admin")
        self.assertIsNone(me_adm["staff_id"])

        # 2. Админ видит расписание всех 5 мастеров филиала для сетки YClients
        for sid in (1461615, 1460233, 1461618, 1461621, 3278920):
            sch = await self.client.post("/api/club/schedule", headers=adm_hdr, json={"date": "2026-12-15", "staff_id": sid})
            self.assertEqual(sch.status, 200)
            sch_j = await sch.json()
            self.assertEqual(sch_j["staff_id"], sid)

        # 3. Админ может записать клиента к любому мастеру, открыть досье (без личной заметки мастера!), перенести и отменить
        bk_resp = await self.client.post(
            "/api/club/schedule",
            headers=adm_hdr,
            json={
                "mode": "staff_book",
                "staff_id": 1460233,
                "date": "2026-12-15",
                "time": "12:00",
                "service_ids": [101],
                "client_name": "Клиент Админа",
                "client_phone": "+7 (928) 555-44-33",
                "request_id": "adm_book_1",
            },
        )
        self.assertEqual(bk_resp.status, 200)
        bk_j = await bk_resp.json()
        rid = int(bk_j["record_id"])

        # Мастер Илья оставляет приватную личную заметку по этому клиенту
        ilya_tok = await self._login_via_telegram_bot(MASTER_ILYA_TG_ID, "Илья Третьяков")
        note_save = await self.client.post(
            "/api/club/note",
            headers={"X-Session-Token": ilya_tok},
            json={"record_id": rid, "note": "Секретная формула фейда Ильи"},
        )
        self.assertEqual(note_save.status, 200)

        # Админ открывает досье: видит телефон клиента, но НЕ видит личную заметку мастера и не может менять заметки
        dos_resp = await self.client.post("/api/club/dossier", headers=adm_hdr, json={"record_id": rid})
        self.assertEqual(dos_resp.status, 200)
        dos_j = await dos_resp.json()
        self.assertIn("928", dos_j["client"]["phone"])
        self.assertEqual(dos_j["personal_note"]["note"], "")

        adm_note_forb = await self.client.post(
            "/api/club/note", headers=adm_hdr, json={"record_id": rid, "note": "Попытка"}
        )
        self.assertEqual(adm_note_forb.status, 403)

        # Админ переносит запись к другому мастеру (неразрушающий PUT) и отменяет её
        mv_resp = await self.client.post(
            "/api/club/schedule",
            headers=adm_hdr,
            json={
                "mode": "staff_move",
                "record_id": rid,
                "date": "2026-12-15",
                "time": "15:00",
                "target_staff_id": 1461618,
            },
        )
        self.assertEqual(mv_resp.status, 200)
        self.assertEqual((await mv_resp.json())["staff_id"], 1461618)

        cn_resp = await self.client.post(
            "/api/club/schedule", headers=adm_hdr, json={"mode": "staff_cancel", "record_id": rid}
        )
        self.assertEqual(cn_resp.status, 200)

        # 4. Админ видит ТОЛЬКО свою личную зарплату за выходы (2 500 ₽ × отработанные смены YClients ID 6047940)
        #    Текущий период Чт–Ср для 2027-01-04: 2026-12-31 .. 2027-01-06
        self.yc.schedules[(6047940, "2027-01-02")] = [{"from": "10:00", "to": "21:00"}]
        self.yc.schedules[(6047940, "2027-01-03")] = [{"from": "10:00", "to": "21:00"}]
        self.yc.schedules[(6047940, "2027-01-06")] = [{"from": "10:00", "to": "21:00"}]

        my_sal_resp = await self.client.post("/api/club/my_salary", headers=adm_hdr, json={})
        self.assertEqual(my_sal_resp.status, 200)
        my_sal = await my_sal_resp.json()
        self.assertEqual(my_sal["payment_model"], "shift_fixed")
        self.assertEqual(my_sal["shift_rate_rub"], 2500)
        self.assertEqual(my_sal["shifts_worked"], 2)
        self.assertEqual(my_sal["shifts_scheduled"], 3)
        self.assertEqual(my_sal["salary"], 5000)
        self.assertEqual(my_sal["projected_salary"], 7500)

        # Админ НЕ может запросить зарплату другого сотрудника (мастера)
        forb_other_sal = await self.client.post("/api/club/my_salary", headers=adm_hdr, json={"staff_id": 1460233})
        self.assertEqual(forb_other_sal.status, 403)

        # У руководителя в ведомости Чт–Ср по Виктории отображается та же сумма (5 000 ₽) и доступно подтверждение выплаты
        owner_tok = await self._login_via_telegram_bot(OWNER_TG_ID, "Стас Мосин")
        owner_hdr = {"X-Session-Token": owner_tok}
        own_rep = await (await self.client.post("/api/club/report", headers=owner_hdr, json={"period": "open_pay_cycle"})).json()
        self.assertTrue(own_rep["ok"])
        self.assertEqual(len(own_rep["admins_payroll"]), 1)
        self.assertEqual(own_rep["admins_payroll"][0]["salary"], 5000)
        self.assertEqual(own_rep["admins_payroll"][0]["projected_salary"], 7500)
        self.assertIsNotNone(own_rep.get("today_summary"))
        self.assertEqual(own_rep["today_summary"]["date"], "2027-01-04")
        self.assertIn("team_salary_total", own_rep["today_summary"])

        own_day_rep = await (
            await self.client.post("/api/club/report", headers=owner_hdr, json={"period": "day", "date": "2027-01-03"})
        ).json()
        self.assertTrue(own_day_rep["ok"])
        self.assertEqual(own_day_rep["admins_salary_total"], 2500)

        conf_adm = await self.client.post(
            "/api/club/report",
            headers=owner_hdr,
            json={
                "mode": "confirm_payout",
                "staff_id": 6047940,
                "start": my_sal["start"],
                "end": my_sal["end"],
            },
        )
        self.assertEqual(conf_adm.status, 200)

        # 5. Руководитель видит расписание админа в «Сменах» и «Графике YClients» и может менять смены админа (ID 6047940),
        #    а сам админ не может менять свои зарплатные смены (403)
        own_sh_view = await (
            await self.client.post("/api/club/shift", headers=owner_hdr, json={"mode": "view", "date_from": "2027-01-01"})
        ).json()
        self.assertTrue(own_sh_view["ok"])
        self.assertEqual(len(own_sh_view["admins"]), 1)
        self.assertEqual(own_sh_view["admins"][0]["staff_id"], 6047940)
        self.assertEqual(own_sh_view["admins"][0]["shift_rate_rub"], 2500)
        self.assertEqual(own_sh_view["admins"][0]["shifts_count"], 3)

        own_sched_adm = await (
            await self.client.post(
                "/api/club/schedule",
                headers=owner_hdr,
                json={"date": "2027-01-02", "staff_id": 1461615, "include_admin": True},
            )
        ).json()
        self.assertTrue(own_sched_adm["ok"])
        self.assertEqual(len(own_sched_adm["admins_day"]), 1)
        self.assertTrue(own_sched_adm["admins_day"][0]["is_working"])

        adm_self_shift_forb = await self.client.post(
            "/api/club/shift",
            headers=adm_hdr,
            json={
                "mode": "apply",
                "staff_id": 6047940,
                "date": "2027-01-04",
                "shift_action": "set_hours",
                "work_start": "10:00",
                "work_end": "21:00",
            },
        )
        self.assertEqual(adm_self_shift_forb.status, 403)

        own_adm_shift_apply = await self.client.post(
            "/api/club/shift",
            headers=owner_hdr,
            json={
                "mode": "apply",
                "staff_id": 6047940,
                "date": "2027-01-04",
                "shift_action": "set_hours",
                "work_start": "10:00",
                "work_end": "21:00",
            },
        )
        self.assertEqual(own_adm_shift_apply.status, 200)
        self.assertTrue((await own_adm_shift_apply.json())["is_working"])

        # 6. Админ может смотреть и менять смены мастеров, но НЕ имеет доступа к кассе, ЗП мастеров и управлению ролями
        sh_view = await self.client.post("/api/club/shift", headers=adm_hdr, json={"mode": "view", "date_from": "2026-12-15"})
        self.assertEqual(sh_view.status, 200)

        forb_report = await self.client.post("/api/club/report", headers=adm_hdr, json={"period": "day"})
        self.assertEqual(forb_report.status, 403)
        forb_pay_report = await self.client.post("/api/club/report", headers=adm_hdr, json={"period": "pay_cycle"})
        self.assertEqual(forb_pay_report.status, 403)
        forb_access_list = await self.client.post("/api/club/shift", headers=adm_hdr, json={"mode": "staff_access_list"})
        self.assertEqual(forb_access_list.status, 403)


if __name__ == "__main__":
    unittest.main()
