#!/usr/bin/env python3
"""
club_preview_server.py — Локальный стенд предпросмотра сайта и закрытого PWA /club/
барбершопа «Мужская Эстетика» (филиал YClients 503759).

Запускает HTTP-сервер на 127.0.0.1:8765 (без модификации боевой БД и без создания
тестовых записей в живом YClients клиентов):
  • http://127.0.0.1:8765/          — главный сайт (сайт и приложение/index.html)
  • http://127.0.0.1:8765/club/     — закрытый экран установки PWA в обычном браузере
  • http://127.0.0.1:8765/preview/  — стенд предпросмотра установленного PWA (standalone)
                                      для проверки входа @malesthetic_bot и трёх серверных
                                      ролей (Гость, Мастер Илья 60%, Мастер Алексей 50%,
                                      Руководитель Стас) без добавления переключателя ролей
                                      в сам бандл /club/.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import types
from urllib.parse import parse_qs, urlencode, urlsplit
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
AI_DIR = REPO_ROOT / "ai администратор"
SITE_DIR = REPO_ROOT / "сайт и приложение"
CLUB_DIR = SITE_DIR / "app"

if str(AI_DIR) not in sys.path:
    sys.path.insert(0, str(AI_DIR))

MOSCOW_TZ = ZoneInfo("Europe/Moscow")

OWNER_TG_ID = 948205934
MASTER_ILYA_TG_ID = 7001460233
MASTER_ALEXEY_TG_ID = 7001461618
GUEST_TG_ID = 800000001


def _install_urllib_requests_shim():
    """Лёгкая stdlib-реализация requests поверх urllib.request для работы с живым
    YClients REST API на локальном Mac без установки внешних pip-колёс."""
    class _Resp:
        def __init__(self, status_code: int, body_bytes: bytes, headers: dict):
            self.status_code = status_code
            self._bytes = body_bytes
            self.headers = headers
            self.text = body_bytes.decode("utf-8", errors="replace")

        def json(self):
            return json.loads(self.text) if self.text else {}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise fake_req.HTTPError(f"HTTP {self.status_code}: {self.text[:300]}", response=self)

    def _call(method: str, url: str, *, params=None, json_payload=None, data=None, headers=None, timeout=20, **_kw):
        full_url = url
        if params:
            qs = urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
            if qs:
                full_url += ("&" if "?" in full_url else "?") + qs
        req_headers = dict(headers or {})
        body_bytes = None
        if json_payload is not None:
            body_bytes = json.dumps(json_payload, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        elif isinstance(data, (bytes, bytearray)):
            body_bytes = bytes(data)
        elif isinstance(data, str):
            body_bytes = data.encode("utf-8")
        req = urllib.request.Request(full_url, data=body_bytes, headers=req_headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return _Resp(resp.status, resp.read(), dict(resp.headers))
        except urllib.error.HTTPError as e:
            raw = e.read() if hasattr(e, "read") else b""
            return _Resp(e.code, raw, dict(getattr(e, "headers", {}) or {}))
        except Exception as e:
            raise fake_req.RequestException(str(e)) from e

    fake_req = types.ModuleType("requests")

    class _ReqExc(Exception):
        def __init__(self, msg="", response=None):
            super().__init__(msg)
            self.response = response

    fake_req.RequestException = _ReqExc
    fake_req.Timeout = _ReqExc
    fake_req.HTTPError = _ReqExc
    fake_req.get = lambda url, **kw: _call("GET", url, json_payload=kw.pop("json", None), **kw)
    fake_req.post = lambda url, **kw: _call("POST", url, json_payload=kw.pop("json", None), **kw)
    fake_req.put = lambda url, **kw: _call("PUT", url, json_payload=kw.pop("json", None), **kw)
    fake_req.delete = lambda url, **kw: _call("DELETE", url, json_payload=kw.pop("json", None), **kw)
    sys.modules["requests"] = fake_req


def _load_dotenv_if_present(env_file: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not env_file.is_file():
        return out
    for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _bootstrap_runtime(db_path: str) -> bool:
    try:
        import requests  # noqa: F401
    except ImportError:
        _install_urllib_requests_shim()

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
                b"preview-pepper",
                "".join(c for c in str(val or "") if c.isdigit())[-10:].encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if val and len("".join(c for c in str(val or "") if c.isdigit())) >= 10
            else ""
        )
        sys.modules["pii_crypto"] = fake_crypto

    dotenv_vals = _load_dotenv_if_present(AI_DIR / ".env")
    partner_tok = (os.environ.get("YCLIENTS_PARTNER_TOKEN") or dotenv_vals.get("YCLIENTS_PARTNER_TOKEN") or "").strip()
    user_tok = (os.environ.get("YCLIENTS_USER_TOKEN") or dotenv_vals.get("YCLIENTS_USER_TOKEN") or "").strip()
    real_cfg_path = AI_DIR / "config.py"

    if real_cfg_path.is_file() and not (partner_tok and user_tok):
        import importlib.util
        spec = importlib.util.spec_from_file_location("_real_salon_cfg", str(real_cfg_path))
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
                partner_tok = str(getattr(mod, "YCLIENTS_PARTNER_TOKEN", "") or "").strip()
                user_tok = str(getattr(mod, "YCLIENTS_USER_TOKEN", "") or "").strip()
            except Exception:
                pass

    is_live_yc = bool(partner_tok and user_tok)
    cfg = types.ModuleType("config")
    cfg.YCLIENTS_BASE_URL = "https://api.yclients.com/api/v1" if is_live_yc else "https://api.yclients.preview/api/v1"
    cfg.YCLIENTS_PARTNER_TOKEN = partner_tok or "preview_partner"
    cfg.YCLIENTS_USER_TOKEN = user_tok or "preview_user"
    cfg.YCLIENTS_COMPANY_ID = 503759
    cfg.YCLIENTS_CASH_ACCOUNT_ID = 1016537
    cfg.YCLIENTS_CASHLESS_ACCOUNT_ID = 1016538
    cfg.ACTIVE_MASTER_IDS = [1461615, 1461618, 1460233, 1461621, 3278920]
    cfg.FOUNDER_IDS = [OWNER_TG_ID]
    cfg.INITIAL_ADMIN_IDS = [OWNER_TG_ID, 339683535]
    cfg.PII_ENCRYPTION_KEY = fernet_key
    cfg.PII_RETENTION_MONTHS = 18
    cfg.CONSENT_VERSION = "v1"
    cfg.DATABASE_PATH = db_path
    cfg.YUKASSA_SHOP_ID = "preview_shop"
    cfg.YUKASSA_SECRET_KEY = "preview_secret"
    cfg.TELEGRAM_TOKEN = "000000:PREVIEW_TOKEN"
    sys.modules["config"] = cfg
    return is_live_yc


def build_preview_state():
    tmp_dir = Path(tempfile.gettempdir()) / "malesthetic_club_preview"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    db_path = str(tmp_dir / "club_preview.db")
    push_db_path = str(tmp_dir / "club_preview_push.db")
    for p in (db_path, push_db_path):
        if os.path.exists(p):
            os.remove(p)

    is_live_yc = _bootstrap_runtime(db_path)

    import database
    database.DB_PATH = db_path
    database.init_db()

    import club_api
    import test_club_acceptance as tca
    import yclients as real_yclients
    import yukassa_api

    with database._db() as conn:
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
    database.add_admin(339683535)

    guest_cid = database.get_or_create_client(GUEST_TG_ID)
    database.update_client(guest_cid, name="Дмитрий Волков", phone="+79991112233")
    database.save_consent(guest_cid, True, source="preview")

    # Если переданы боевые токены YClients (config.py / .env / env), подключаем живой филиал 503759!
    if is_live_yc:
        preview_now = datetime.now(MOSCOW_TZ)
        yc = real_yclients.YClientsAPI()
    else:
        # Четверг по Москве — демонстрирует режим «К выплате сегодня» + отдельное начисление нового четверга
        preview_now = datetime(2026, 12, 10, 13, 30, 0, tzinfo=MOSCOW_TZ)
        yc = tca.FakeYClients()

    if not is_live_yc:
        # Смены мастеров вокруг текущей недели декабря 2026
        for sid in (1461615, 1461618, 1460233, 1461621, 3278920):
            for day_num in range(3, 22):
                d_str = f"2026-12-{day_num:02d}"
                yc.schedules[(sid, d_str)] = [{"from": "10:00", "to": "21:00"}]

        # История и ближайшие записи тестовых гостей (включая клиента с 2 дубль-карточками 901 + 902!)
        yc.clients = {
            501: {"id": 501, "name": "Дмитрий Волков", "phone": "+79991112233", "visits_count": 3, "sold_amount": 6920},
            502: {"id": 502, "name": "Артём Соколов", "phone": "+79997778899", "visits_count": 1, "sold_amount": 2000},
            503: {"id": 503, "name": "Максим Орлов", "phone": "+79995554433", "visits_count": 1, "sold_amount": 2500},
            901: {"id": 901, "name": "", "phone": "8 (918) 555-77-88", "visits_count": 2, "sold_amount": 4000},
            902: {"id": 902, "name": "Александр Клиентов", "phone": "+79185557788", "visits_count": 0, "sold_amount": 0},
        }
        yc.records = {
            7101: {
                "id": 7101,
                "company_id": 503759,
                "staff_id": 1460233,
                "datetime": "2026-11-12 18:00:00",
                "seance_length": 3600,
                "attendance": 1,
                "deleted": False,
                "client": {"id": 501, "name": "Дмитрий Волков", "phone": "+79991112233"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2200, "first_cost": 2200, "discount": 0, "amount": 1}],
            },
            7102: {
                "id": 7102,
                "company_id": 503759,
                "staff_id": 1461618,
                "datetime": "2026-11-26 17:00:00",
                "seance_length": 2700,
                "attendance": 1,
                "deleted": False,
                "client": {"id": 501, "name": "Дмитрий Волков", "phone": "+79991112233"},
                "services": [{"id": 102, "title": "Моделирование бороды", "cost": 1300, "first_cost": 1300, "discount": 0, "amount": 1}],
            },
            7103: {
                "id": 7103,
                "company_id": 503759,
                "staff_id": 1460233,
                "datetime": "2026-12-03 19:00:00",
                "seance_length": 6300,
                "attendance": 1,
                "deleted": False,
                "client": {"id": 501, "name": "Дмитрий Волков", "phone": "+79991112233"},
                "services": [
                    {"id": 101, "title": "Мужская стрижка", "cost": 1980, "first_cost": 2200, "discount": 10, "amount": 1},
                    {"id": 102, "title": "Моделирование бороды", "cost": 1440, "first_cost": 1600, "discount": 10, "amount": 1},
                ],
            },
            7201: {
                "id": 7201,
                "company_id": 503759,
                "staff_id": 1460233,
                "datetime": "2026-12-10 16:00:00",
                "seance_length": 6300,
                "attendance": 0,
                "deleted": False,
                "comment": "Тестовая запись предпросмотра со скидкой 10%",
                "client": {"id": 501, "name": "Дмитрий Волков", "phone": "+79991112233"},
                "services": [
                    {"id": 101, "title": "Мужская стрижка", "cost": 1980, "first_cost": 2200, "discount": 10, "amount": 1},
                    {"id": 102, "title": "Моделирование бороды", "cost": 1440, "first_cost": 1600, "discount": 10, "amount": 1},
                ],
            },
            7202: {
                "id": 7202,
                "company_id": 503759,
                "staff_id": 1460233,
                "datetime": "2026-12-10 12:00:00",
                "seance_length": 3600,
                "attendance": 1,
                "deleted": False,
                "client": {"id": 502, "name": "Артём Соколов", "phone": "+79997778899"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2000, "first_cost": 2000, "discount": 0, "amount": 1}],
            },
            7203: {
                "id": 7203,
                "company_id": 503759,
                "staff_id": 1461618,
                "datetime": "2026-12-10 15:00:00",
                "seance_length": 3600,
                "attendance": 0,
                "deleted": False,
                "client": {"id": 501, "name": "Дмитрий Волков", "phone": "+79991112233"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 1800, "first_cost": 1800, "discount": 0, "amount": 1}],
            },
            7204: {
                "id": 7204,
                "company_id": 503759,
                "staff_id": 1461615,
                "datetime": "2026-12-10 11:00:00",
                "seance_length": 3600,
                "attendance": 1,
                "deleted": False,
                "client": {"id": 503, "name": "Максим Орлов", "phone": "+79995554433"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2500, "first_cost": 2500, "discount": 0, "amount": 1}],
            },
            7301: {
                "id": 7301,
                "company_id": 503759,
                "staff_id": 1460233,
                "datetime": "2026-10-14 15:00:00",
                "seance_length": 3600,
                "attendance": 1,
                "deleted": False,
                "client": {"id": 901, "name": "Александр", "phone": "89185557788"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2200, "first_cost": 2200, "discount": 0, "amount": 1}],
            },
            7302: {
                "id": 7302,
                "company_id": 503759,
                "staff_id": 1461618,
                "datetime": "2026-11-19 16:00:00",
                "seance_length": 3600,
                "attendance": 1,
                "deleted": False,
                "client": {"id": 901, "name": "Александр", "phone": "89185557788"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 1800, "first_cost": 1800, "discount": 0, "amount": 1}],
            },
            7303: {
                "id": 7303,
                "company_id": 503759,
                "staff_id": 1460233,
                "datetime": "2026-12-12 17:00:00",
                "seance_length": 3600,
                "attendance": 0,
                "deleted": False,
                "client": {"id": 902, "name": "Александр Клиентов", "phone": "+79185557788"},
                "services": [{"id": 101, "title": "Мужская стрижка", "cost": 2200, "first_cost": 2200, "discount": 0, "amount": 1}],
            },
        }

        yc.transactions = [
            {"id": 1, "date": "2026-12-04 14:00:00", "amount": 15000, "expense": {"type": "income"}, "record_id": 7103, "master_id": 1460233, "sold_item_type": "service"},
            {"id": 2, "date": "2026-12-08 18:00:00", "amount": 15000, "expense": {"type": "income"}, "record_id": 7103, "master_id": 1460233, "sold_item_type": "service"},
            {"id": 3, "date": "2026-12-06 16:00:00", "amount": 22000, "expense": {"type": "income"}, "record_id": 7102, "master_id": 1461618, "sold_item_type": "service"},
            {"id": 4, "date": "2026-12-07 15:00:00", "amount": 35000, "expense": {"type": "income"}, "record_id": 7204, "master_id": 1461615, "sold_item_type": "service"},
            {"id": 5, "date": "2026-12-10 12:55:00", "amount": 2000, "expense": {"type": "income"}, "record_id": 7202, "master_id": 1460233, "sold_item_type": "service"},
            {"id": 6, "date": "2026-12-10 11:55:00", "amount": 2500, "expense": {"type": "income"}, "record_id": 7204, "master_id": 1461615, "sold_item_type": "service"},
            {"id": 7, "date": "2026-12-10 13:10:00", "amount": 1900, "expense": {"type": "income"}, "sold_item_type": "goods_transaction"},
        ]

    # Бонусы 5%, пожелания гостя, заметка мастера и живой диалог с администратором
    database.add_loyalty_transaction(client_id=guest_cid, type_="earn", points=110, visit_record_id=7101)
    database.add_loyalty_transaction(client_id=guest_cid, type_="earn", points=65, visit_record_id=7102)
    database.add_loyalty_transaction(client_id=guest_cid, type_="earn", points=171, visit_record_id=7103)

    database.save_client_wishes(
        client_id=guest_cid,
        chat_id=GUEST_TG_ID,
        yc_client_id=501,
        phone_hash=database.get_client(GUEST_TG_ID).get("phone_hash") or "",
        wishes="Фейд с 0.5 мм, виски прямые, укладка матовой глиной без блеска.",
    )
    database.save_master_client_note(
        staff_id=1460233,
        note="Макушку не укорачивать короче 4 см, пробор слева.",
        yc_client_id=501,
        phone="+79991112233",
    )
    database.add_club_chat_message(
        client_chat_id=GUEST_TG_ID,
        client_id=guest_cid,
        sender_role="guest",
        sender_name="Дмитрий Волков",
        text="Добрый день! Можно сегодня перед стрижкой помыть голову с тонизирующим уходом?",
        client_msg_id="seed_1",
        created_at="2026-12-10T12:15:00+03:00",
    )
    database.add_club_chat_message(
        client_chat_id=GUEST_TG_ID,
        client_id=guest_cid,
        sender_role="admin",
        sender_name="Администратор",
        text="Дмитрий, добрый день! Конечно, передали Илье к вашему визиту в 16:00.",
        created_at="2026-12-10T12:17:00+03:00",
    )
    database.save_gift_certificate(
        code="MEC-3000-PRVW01",
        amount=3000,
        recipient_phone="+79991112233",
        recipient_name="Дмитрий Волков",
        expires_at="2027-11-20",
        buyer_chat_id=GUEST_TG_ID,
        yukassa_payment_id="yk_seed_1",
        payment_status="paid",
    )

    proc = subprocess.run(
        ["/usr/bin/openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout"],
        capture_output=True,
        check=True,
        timeout=3,
    )
    vapid_pem = proc.stdout.decode("utf-8")

    def _open_push_db():
        conn = sqlite3.connect(push_db_path)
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

    yk_payments: dict[str, dict] = {}

    async def _preview_create_payment(*, amount_rub, description, return_url, customer_phone=None, metadata=None, idempotence_key=None):
        pid = f"yk_preview_{len(yk_payments) + 1}"
        yk_payments[pid] = {
            "id": pid,
            "status": "succeeded",
            "paid": True,
            "amount_rub": amount_rub,
            "metadata": metadata or {},
        }
        return {
            "id": pid,
            "confirmation_url": return_url,
            "status": "pending",
        }

    async def _preview_get_status(payment_id: str):
        return dict(yk_payments.get(payment_id, {"id": payment_id, "status": "pending"}))

    yukassa_api.is_configured = lambda: True
    yukassa_api.create_payment = _preview_create_payment
    yukassa_api.get_payment_status = _preview_get_status

    class PreviewBot:
        async def send_message(self, chat_id: int, text: str, **_kw):
            return types.SimpleNamespace(message_id=900)

    app = club_api.web.Application()
    app["bot_app"] = types.SimpleNamespace(bot=PreviewBot())
    club_api.register_club_routes(
        app,
        yc=yc,
        verify_init_data_fn=lambda _raw: None,
        vapid_private_key=vapid_pem,
        push_db_fn=_open_push_db,
        now_fn=lambda: preview_now,
    )

    # Локальные маршруты /api/chat/history и /api/chat для стенда предпросмотра
    preview_ai_threads: dict[str, list[dict]] = {}

    async def _preview_chat_history(request):
        body = await club_api._read_payload(request)
        ident = club_api.resolve_club_identity(request, body)
        if not ident:
            return club_api._json_response({"error": "unauthorized"}, status=401)
        mode = "staff" if (body.get("mode") == "staff" and ident["role"] in ("master", "owner")) else "client"
        tkey = f"{ident['chat_id']}:{mode}"
        return club_api._json_response({"messages": list(preview_ai_threads.get(tkey) or [])})

    async def _preview_chat_send(request):
        body = await club_api._read_payload(request)
        ident = club_api.resolve_club_identity(request, body)
        if not ident:
            return club_api._json_response({"error": "unauthorized"}, status=401)
        msg = str(body.get("message") or "").strip()
        if not msg:
            return club_api._json_response({"error": "empty_message"}, status=400)
        mode = "staff" if (body.get("mode") == "staff" and ident["role"] in ("master", "owner")) else "client"
        tkey = f"{ident['chat_id']}:{mode}"
        hist = preview_ai_threads.setdefault(tkey, [])
        uid = f"u_{len(hist) + 1}"
        bid = f"b_{len(hist) + 2}"
        hist.append({"id": uid, "role": "user", "text": msg})
        low = msg.lower()
        action = None
        widget = ""
        if "запис" in low or "окн" in low or "свобод" in low:
            reply = "Проверила расписание филиала на Лермонтова, 343: сегодня свободно в 14:00 и 17:30 у Стаса Мосина и Ильи Третьякова. Мужская стрижка — 2 000 ₽. На какое время вас записать?"
            action = {"type": "open_booking", "label": "Выбрать время →"}
            widget = "book"
        elif "цен" in low or "стоит" in low or "услуг" in low:
            reply = "Мужская стрижка — 1 700–2 000 ₽ (60 мин), моделирование бороды — 1 000–1 200 ₽, комплекс «Стрижка + борода» — 2 500–3 000 ₽. К какому мастеру подобрать окно?"
        else:
            reply = "На связи AI-ассистент «Мужская Эстетика» (DeepSeek). Подскажу по услугам и свободному графику всех 5 мастеров и сразу оформлю запись в YClients."
        bot_item = {"id": bid, "role": "bot", "text": reply}
        if action:
            bot_item["action"] = action
        if widget:
            bot_item["widget"] = widget
        hist.append(bot_item)
        out = {
            "reply": reply,
            "id": bid,
            "message_id": bid,
            "user_message_id": uid,
            "contact_request": False,
        }
        if action:
            out["action"] = action
        if widget:
            out["widget"] = widget
        return club_api._json_response(out)

    app.router.add_post("/api/chat/history", _preview_chat_history)
    app.router.add_post("/api/chat", _preview_chat_send)

    # Выпускаем серверные сессии для четырёх профилей стенда
    import secrets
    tokens: dict[str, str] = {}
    for key, tg_id, name in [
        ("guest", GUEST_TG_ID, "Дмитрий Волков"),
        ("ilya", MASTER_ILYA_TG_ID, "Илья Третьяков"),
        ("alexey", MASTER_ALEXEY_TG_ID, "Алексей Дарма"),
        ("owner", OWNER_TG_ID, "Стас Мосин"),
    ]:
        tok = f"preview_{key}_{secrets.token_urlsafe(18)}"
        database.create_web_session(tok, chat_id=tg_id, display_name=name, ttl_days=30)
        tokens[key] = tok

    return {
        "app": app,
        "club_api": club_api,
        "database": database,
        "yc": yc,
        "is_live_yc": is_live_yc,
        "tokens": tokens,
    }


PREVIEW_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Мужская Эстетика · Предпросмотр приложения</title>
  <link rel="stylesheet" href="/fonts.css">
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background: #0B0B0B;
      color: #F4F0EB;
      font-family: 'Montserrat', -apple-system, BlinkMacSystemFont, sans-serif;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 20px 16px 32px;
      gap: 16px;
    }
    .bench-bar {
      width: 100%;
      max-width: 960px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 14px 16px;
      background: #151515;
      border: 1px solid rgba(244, 240, 235, 0.12);
    }
    .bench-title {
      font-size: 12px;
      letter-spacing: 0.14em;
      text-transform: uppercase;
      color: rgba(244, 240, 235, 0.72);
    }
    .bench-links {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }
    .bench-btn {
      appearance: none;
      background: #000;
      color: #F4F0EB;
      border: 1px solid rgba(244, 240, 235, 0.18);
      padding: 8px 12px;
      font-family: inherit;
      font-size: 11px;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      text-decoration: none;
      cursor: pointer;
    }
    .bench-btn.is-active {
      background: #F4F0EB;
      color: #000;
      border-color: #F4F0EB;
      font-weight: 600;
    }
    .phone-frame {
      width: 390px;
      max-width: 100%;
      height: 820px;
      border: 1px solid rgba(244, 240, 235, 0.18);
      background: #000;
      overflow: hidden;
      box-shadow: 0 24px 80px rgba(0, 0, 0, 0.75);
    }
    .phone-frame iframe {
      width: 100%;
      height: 100%;
      border: 0;
      display: block;
      background: #000;
    }
    .bench-note {
      max-width: 960px;
      font-size: 12px;
      line-height: 1.5;
      color: rgba(244, 240, 235, 0.56);
      text-align: center;
    }
  </style>
</head>
<body>
  <div class="bench-bar">
    <div class="bench-title">Мужская Эстетика · Стенд предпросмотра (__YC_MODE_LABEL__ · филиал 503759)</div>
    <div class="bench-links">
      <a class="bench-btn" data-p="browser" href="/preview/?as=browser">Браузер (установка)</a>
      <a class="bench-btn" data-p="login" href="/preview/?as=login">Вход Telegram</a>
      <a class="bench-btn" data-p="guest" href="/preview/?as=guest">Гость</a>
      <a class="bench-btn" data-p="ilya" href="/preview/?as=ilya">Мастер · Илья 60%</a>
      <a class="bench-btn" data-p="alexey" href="/preview/?as=alexey">Мастер · Алексей 50%</a>
      <a class="bench-btn" data-p="owner" href="/preview/?as=owner">Руководитель · Стас</a>
      <select id="size-preset" style="background:#000;color:#F4F0EB;border:1px solid rgba(244,240,235,0.22);padding:7px 9px;font-family:inherit;font-size:11px;">
        <option value="440x956">iPhone 17 Pro Max (440×956)</option>
        <option value="393x852">iPhone 16 / 17 (393×852)</option>
        <option value="412x915">Android Ultra (412×915)</option>
        <option value="375x812">iPhone mini (375×812)</option>
        <option value="320x568">iPhone SE (320×568)</option>
      </select>
      <a class="bench-btn" href="https://malesthetic.pro/" target="_blank" rel="noopener noreferrer">Главный сайт ↗</a>
    </div>
  </div>
  <div id="bot-sim-bar" class="bench-bar" style="display:none;flex-direction:column;align-items:stretch;gap:10px;">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
      <div class="bench-title" style="color:#E6FC48;">Тест входа через @malesthetic_bot (?start=app_&lt;nonce&gt;) → идентификация в YClients</div>
      <div style="font-size:11px;color:rgba(244,240,235,0.6);">1) Нажмите «Войти через @malesthetic_bot» на экране телефона · 2) Выберите телефон/роль ниже</div>
    </div>
    <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
      <select id="sim-preset" style="background:#000;color:#F4F0EB;border:1px solid rgba(244,240,235,0.22);padding:8px 10px;font-family:inherit;font-size:12px;">
        <option value="guest:+79991112233:Dima_TG">Гость в YClients (Постоянник · +7 999 111-22-33 → Дмитрий Волков, 3 визита)</option>
        <option value="guest:89185557788:Alex777">Гость с 2 дубль-картами в YClients (8 918 555-77-88 → склейка 2 карт → Постоянник)</option>
        <option value="guest:+79997778899:Artem">Гость в YClients (Новенький · +7 999 777-88-99 → Артём Соколов, 1 визит)</option>
        <option value="guest::NewGuest_TG">Новый гость из Telegram БЕЗ номера (покажет баннер привязки номера)</option>
        <option value="ilya::Илья">Сотрудник · Мастер Илья Третьяков (60%)</option>
        <option value="owner::Стас">Сотрудник · Руководитель Стас Мосин (owner)</option>
      </select>
      <input id="sim-phone" type="text" value="+79991112233" placeholder="Любой телефон (+7...)" style="background:#000;color:#F4F0EB;border:1px solid rgba(244,240,235,0.22);padding:8px 10px;font-family:inherit;font-size:12px;width:170px;">
      <button id="sim-run-btn" type="button" class="bench-btn is-active">Подтвердить /start app_ в боте</button>
    </div>
    <div id="sim-result" style="font-size:12px;color:rgba(244,240,235,0.82);font-family:monospace;display:none;"></div>
  </div>
  <div class="phone-frame">
    <iframe id="pwa-frame" title="PWA Предпросмотр"></iframe>
  </div>
  <div class="bench-note">
    В самом приложении /app/ нет переключателя ролей: эта внешняя рамка лишь открывает немодифицированный /app/ в режиме standalone (390×820) с реальной серверной сессией выбранного тестового аккаунта.
  </div>
  <script>
    const params = new URLSearchParams(location.search);
    const asRole = params.get('as') || 'guest';
    document.querySelectorAll('[data-p]').forEach((el) => {
      if (el.getAttribute('data-p') === asRole) el.classList.add('is-active');
    });
    const frame = document.getElementById('pwa-frame');
    const phoneBox = document.querySelector('.phone-frame');
    const sizeSelect = document.getElementById('size-preset');
    function applyPhoneSize(val) {
      const [w, h] = String(val || '440x956').split('x').map(Number);
      if (phoneBox && w && h) {
        phoneBox.style.width = w + 'px';
        phoneBox.style.height = Math.min(h, Math.max(560, window.innerHeight - 150)) + 'px';
      }
    }
    if (sizeSelect) {
      applyPhoneSize(sizeSelect.value);
      sizeSelect.addEventListener('change', () => applyPhoneSize(sizeSelect.value));
    }
    frame.src = asRole === 'browser' ? '/app/' : ('/app/?__preview_standalone=' + encodeURIComponent(asRole));

    if (asRole === 'login') {
      const simBar = document.getElementById('bot-sim-bar');
      const presetEl = document.getElementById('sim-preset');
      const phoneEl = document.getElementById('sim-phone');
      const runBtn = document.getElementById('sim-run-btn');
      const resEl = document.getElementById('sim-result');
      simBar.style.display = 'flex';
      presetEl.addEventListener('change', () => {
        const parts = presetEl.value.split(':');
        phoneEl.value = parts[1] || '';
        phoneEl.disabled = (parts[0] !== 'guest');
      });
      runBtn.addEventListener('click', async () => {
        const parts = presetEl.value.split(':');
        const kind = parts[0];
        const tgName = parts[2] || 'Гость';
        const phone = kind === 'guest' ? phoneEl.value.trim() : '';
        resEl.style.display = 'block';
        resEl.textContent = 'Отправляем подтверждение /start app_<nonce>…';
        try {
          const r = await fetch('/preview/simulate-bot', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ kind, phone, tg_name: tgName }),
          });
          const data = await r.json();
          if (!data.ok) {
            resEl.style.color = '#FF6B6B';
            resEl.textContent = '⚠ ' + (data.message || data.error || 'Сначала нажмите «Войти через @malesthetic_bot» на экране телефона.');
          } else {
            resEl.style.color = '#E6FC48';
            resEl.textContent = '✓ Бот подтвердил вход: роль=' + data.role + ', имя=' + data.resolved_name + ', карточек YClients найдено=' + data.yc_cards_matched + ' — приложение внутри телефона сейчас откроет кабинет!';
          }
        } catch (err) {
          resEl.style.color = '#FF6B6B';
          resEl.textContent = 'Ошибка: ' + err.message;
        }
      });
    }
  </script>
</body>
</html>
"""


ACTION_ROUTE_MAP: dict[str, tuple[str | None, str]] = {
    "login": (None, "/api/club/login"),
    "poll": (None, "/api/club/poll"),
    "me": (None, "/api/club/me"),
    "logout": (None, "/api/club/logout"),
    "masters": (None, "/api/club/masters"),
    "services": (None, "/api/club/services"),
    "dates": (None, "/api/club/dates"),
    "slots": (None, "/api/club/slots"),
    "book": (None, "/api/club/book"),
    "move": (None, "/api/club/move"),
    "cancel": (None, "/api/club/cancel"),
    "card": (None, "/api/club/card"),
    "wishes": (None, "/api/club/wishes"),
    "messages": (None, "/api/club/messages"),
    "send": (None, "/api/club/send"),
    "cert": (None, "/api/club/cert"),
    "subscription": (None, "/api/club/subscription"),
    "schedule": (None, "/api/club/schedule"),
    "dossier": (None, "/api/club/dossier"),
    "note": (None, "/api/club/note"),
    "push_key": (None, "/api/club/push_key"),
    "push": (None, "/api/club/push"),
    "my_salary": (None, "/api/club/my_salary"),
    "report": (None, "/api/club/report"),
    "shift": (None, "/api/club/shift"),
    "chat_history": ("POST", "/api/chat/history"),
    "chat": ("POST", "/api/chat"),
    "yookassa_webhook": ("POST", "/api/yookassa/webhook"),
}


def main():
    host = os.environ.get("CLUB_PREVIEW_HOST", "127.0.0.1")
    port = int(os.environ.get("CLUB_PREVIEW_PORT", "8765"))
    state = build_preview_state()
    app = state["app"]
    club_api = state["club_api"]
    database = state["database"]
    yc = state["yc"]
    is_live_yc = state["is_live_yc"]
    tokens = state["tokens"]
    sim_counter = {"n": 0}

    loop = asyncio.new_event_loop()
    loop_thread = threading.Thread(target=loop.run_forever, daemon=True)
    loop_thread.start()

    def dispatch_api(http_method: str, query_params: dict[str, str], headers: dict[str, str], raw_body: bytes):
        action = query_params.get("action", "")
        if action not in ACTION_ROUTE_MAP:
            return 400, {"Content-Type": "application/json; charset=utf-8"}, json.dumps(
                {"ok": False, "error": f"Unknown action: {action}"}, ensure_ascii=False
            ).encode("utf-8")

        forced_method, route_path = ACTION_ROUTE_MAP[action]
        target_method = forced_method or http_method.upper()
        fwd_query = {k: v for k, v in query_params.items() if k != "action"}
        json_body = None
        if raw_body:
            try:
                json_body = json.loads(raw_body.decode("utf-8"))
            except Exception:
                json_body = {}
        elif target_method == "POST":
            json_body = dict(fwd_query)

        handler = app.router.routes.get((target_method, route_path))
        if handler is None:
            return 404, {"Content-Type": "application/json; charset=utf-8"}, b'{"ok":false,"error":"route_not_found"}'

        req = club_api.web.Request(
            target_method,
            route_path,
            query=fwd_query,
            headers=headers,
            json_body=json_body,
            app=app,
        )
        fut = asyncio.run_coroutine_threadsafe(handler(req), loop)
        resp = fut.result(timeout=15)
        out_headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store, no-cache, must-revalidate, private",
            "X-Robots-Tag": "noindex, nofollow",
        }
        return resp.status, out_headers, resp.text.encode("utf-8")

    class PreviewHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            sys.stdout.write(f"[preview] {fmt % args}\n")
            sys.stdout.flush()

        def _send(self, status: int, headers: dict[str, str], body: bytes):
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self._send(
                204,
                {
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type, Authorization, X-Session-Token, X-Telegram-InitData",
                },
                b"",
            )

        def do_POST(self):
            parsed = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(parsed.query, keep_blank_values=True).items()}
            length = int(self.headers.get("Content-Length") or 0)
            raw_body = self.rfile.read(length) if length > 0 else b""
            if parsed.path in ("/api-proxy.php", "/app/api-proxy.php"):
                hdrs = {k: v for k, v in self.headers.items()}
                st, out_h, payload = dispatch_api("POST", q, hdrs, raw_body)
                self._send(st, out_h, payload)
                return
            if parsed.path == "/preview/simulate-bot":
                import secrets
                try:
                    body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
                except Exception:
                    body = {}
                with database._db() as conn:
                    row = conn.execute(
                        "SELECT nonce FROM applogin_nonces WHERE consumed = 0 AND token IS NULL ORDER BY created_at DESC LIMIT 1"
                    ).fetchone()
                if not row:
                    self._send(
                        409,
                        {"Content-Type": "application/json; charset=utf-8"},
                        json.dumps({
                            "ok": False,
                            "error": "no_pending_nonce",
                            "message": "Сначала нажмите «Войти через @malesthetic_bot» на экране телефона (чтобы приложение создало ссылку входа).",
                        }, ensure_ascii=False).encode("utf-8"),
                    )
                    return
                nonce = row["nonce"]
                kind = str(body.get("kind") or "guest")
                phone = str(body.get("phone") or "").strip()
                tg_name = str(body.get("tg_name") or "Гость").strip() or "Гость"

                if kind == "owner":
                    tg_id = OWNER_TG_ID
                    role_out = "owner"
                    resolved_name = "Стас Мосин"
                    cards_cnt = 0
                elif kind == "ilya":
                    tg_id = MASTER_ILYA_TG_ID
                    role_out = "master"
                    resolved_name = "Илья Третьяков"
                    cards_cnt = 0
                else:
                    sim_counter["n"] += 1
                    digits10 = "".join(c for c in phone if c.isdigit())[-10:]
                    tg_id = int("81" + digits10[-8:]) if len(digits10) == 10 else (820000000 + sim_counter["n"])
                    cid = database.get_or_create_client(tg_id)
                    yc_id, yc_card, yc_ids = club_api._resolve_yc_client_cards(yc, phone) if phone else (None, None, [])
                    cards_cnt = len(yc_ids)
                    yc_real_name = str((yc_card or {}).get("name") or "").strip()
                    resolved_name = yc_real_name or tg_name
                    database.update_client(cid, name=resolved_name, phone=(phone or None))
                    if phone:
                        database.save_consent(cid, True, source="preview_bot")
                    role_out = "guest"

                tok = f"sim_{kind}_{secrets.token_urlsafe(16)}"
                database.create_web_session(tok, chat_id=tg_id, display_name=resolved_name, ttl_days=30)
                database.applogin_authorize(nonce, tg_id, tok)
                self._send(
                    200,
                    {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"},
                    json.dumps({
                        "ok": True,
                        "nonce": nonce,
                        "role": role_out,
                        "resolved_name": resolved_name,
                        "yc_cards_matched": cards_cnt,
                    }, ensure_ascii=False).encode("utf-8"),
                )
                return
            self._send(404, {"Content-Type": "text/plain; charset=utf-8"}, b"Not found")

        def do_GET(self):
            parsed = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(parsed.query, keep_blank_values=True).items()}

            if parsed.path in ("/api-proxy.php", "/app/api-proxy.php"):
                hdrs = {k: v for k, v in self.headers.items()}
                st, out_h, payload = dispatch_api("GET", q, hdrs, b"")
                self._send(st, out_h, payload)
                return

            if parsed.path in ("/preview", "/preview/"):
                mode_lbl = "YClients LIVE" if is_live_yc else "Тестовые данные YClients"
                html_out = PREVIEW_HTML.replace("__YC_MODE_LABEL__", mode_lbl)
                self._send(
                    200,
                    {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
                    html_out.encode("utf-8"),
                )
                return

            # Если стенд /preview/ открывает /club/?__preview_standalone=<role>,
            # эмулируем запуск с домашнего экрана (navigator.standalone = true)
            # без какого-либо изменения исходников /club/ в репозитории.
            if parsed.path in ("/app", "/app/", "/app/index.html", "/club", "/club/", "/club/index.html") and "__preview_standalone" in q:
                role_key = q["__preview_standalone"]
                raw_html = (CLUB_DIR / "index.html").read_text(encoding="utf-8")
                tok_js = (
                    f"localStorage.removeItem('me_club_session_token_v1');"
                    if role_key == "login"
                    else f"localStorage.setItem('me_club_session_token_v1', {json.dumps(tokens.get(role_key, tokens['guest']))});"
                )
                shim = (
                    "<script>"
                    "try{Object.defineProperty(window.navigator,'standalone',{get:function(){return true;}});}catch(_e){}"
                    f"{tok_js}"
                    "if(location.search.indexOf('__preview_standalone')!==-1){"
                    "history.replaceState(null,'','/app/');"
                    "}"
                    "</script>"
                )
                injected = raw_html.replace("<head>", "<head>" + shim, 1)
                self._send(
                    200,
                    {
                        "Content-Type": "text/html; charset=utf-8",
                        "Cache-Control": "no-store",
                        "X-Robots-Tag": "noindex, nofollow, noarchive",
                    },
                    injected.encode("utf-8"),
                )
                return

            rel = parsed.path.lstrip("/")
            if parsed.path == "/":
                self._send(
                    302,
                    {"Location": "https://malesthetic.pro/", "Cache-Control": "no-store"},
                    b"",
                )
                return
            elif parsed.path in ("/app", "/app/", "/club", "/club/"):
                file_path = CLUB_DIR / "index.html"
            else:
                file_path = (SITE_DIR / rel).resolve()

            try:
                file_path.relative_to(SITE_DIR.resolve())
            except ValueError:
                self._send(403, {"Content-Type": "text/plain; charset=utf-8"}, b"Forbidden")
                return

            if file_path.is_dir():
                file_path = file_path / "index.html"
            if not file_path.is_file():
                self._send(404, {"Content-Type": "text/plain; charset=utf-8"}, b"Not found")
                return

            ctype, _ = mimetypes.guess_type(str(file_path))
            if file_path.name == "manifest.json":
                ctype = "application/manifest+json; charset=utf-8"
            elif not ctype:
                ctype = "application/octet-stream"
            elif ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype = f"{ctype}; charset=utf-8"

            headers = {"Content-Type": ctype}
            if parsed.path.startswith(("/app", "/club")):
                headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
            if file_path.name == "service-worker.js":
                headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
                headers["Service-Worker-Allowed"] = "/app/"

            self._send(200, headers, file_path.read_bytes())

        def do_HEAD(self):
            self._send(
                200,
                {
                    "Content-Type": "text/html; charset=utf-8",
                    "Cache-Control": "no-store",
                    "ETag": '"preview-v4"',
                },
                b"",
            )

    server = ThreadingHTTPServer((host, port), PreviewHandler)
    print(f"Club Preview Server listening on http://{host}:{port}/preview/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
