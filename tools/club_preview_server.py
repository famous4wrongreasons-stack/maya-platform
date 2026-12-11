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
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
AI_DIR = REPO_ROOT / "ai администратор"
SITE_DIR = REPO_ROOT / "сайт и приложение"
CLUB_DIR = SITE_DIR / "club"

if str(AI_DIR) not in sys.path:
    sys.path.insert(0, str(AI_DIR))

MOSCOW_TZ = ZoneInfo("Europe/Moscow")

OWNER_TG_ID = 948205934
MASTER_ILYA_TG_ID = 7001460233
MASTER_ALEXEY_TG_ID = 7001461618
GUEST_TG_ID = 800000001


def _bootstrap_runtime(db_path: str):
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
                b"preview-pepper",
                "".join(c for c in str(val or "") if c.isdigit())[-10:].encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if val and len("".join(c for c in str(val or "") if c.isdigit())) >= 10
            else ""
        )
        sys.modules["pii_crypto"] = fake_crypto

    cfg = types.ModuleType("config")
    cfg.YCLIENTS_BASE_URL = "https://api.yclients.preview/api/v1"
    cfg.YCLIENTS_PARTNER_TOKEN = "preview_partner"
    cfg.YCLIENTS_USER_TOKEN = "preview_user"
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


def build_preview_state():
    tmp_dir = Path(tempfile.gettempdir()) / "malesthetic_club_preview"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    db_path = str(tmp_dir / "club_preview.db")
    push_db_path = str(tmp_dir / "club_preview_push.db")
    for p in (db_path, push_db_path):
        if os.path.exists(p):
            os.remove(p)

    _bootstrap_runtime(db_path)

    import database
    database.DB_PATH = db_path
    database.init_db()

    import club_api
    import test_club_acceptance as tca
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

    # Четверг по Москве — демонстрирует режим «К выплате сегодня» + отдельное начисление нового четверга
    preview_now = datetime(2026, 12, 10, 13, 30, 0, tzinfo=MOSCOW_TZ)
    yc = tca.FakeYClients()

    # Смены мастеров вокруг текущей недели декабря 2026
    for sid in (1461615, 1461618, 1460233, 1461621, 3278920):
        for day_num in range(3, 22):
            d_str = f"2026-12-{day_num:02d}"
            yc.schedules[(sid, d_str)] = [{"from": "10:00", "to": "21:00"}]

    # История и ближайшие записи тестового гостя (Дмитрий Волков — статус «Постоянник», 3 завершённых визита)
    yc.clients = {
        501: {"id": 501, "name": "Дмитрий Волков", "phone": "+79991112233"},
        502: {"id": 502, "name": "Артём Соколов", "phone": "+79997778899"},
        503: {"id": 503, "name": "Максим Орлов", "phone": "+79995554433"},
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
        # Ближайшие записи на сегодня (10 декабря 2026 — четверг)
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
    }

    # Финансовые транзакции:
    # Закрытый период Чт 2026-12-03 .. Ср 2026-12-09:
    #   Илья (60%) — 30 000 ₽ оплаченных услуг → 18 000 ₽ к выплате сегодня (четверг 10 дек)
    #   Алексей (50%) — 22 000 ₽ → 11 000 ₽
    #   Стас (владелец, 100% отдельно от ФОТ) — 35 000 ₽
    # Новый четверг 2026-12-10:
    #   Илья (60%) — ещё 2 000 ₽ → 1 200 ₽ к следующей выплате (17 дек)
    #   Стас (владелец) — 2 500 ₽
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
    <div class="bench-title">Мужская Эстетика · Стенд предпросмотра (Чт 10 дек · филиал 503759)</div>
    <div class="bench-links">
      <a class="bench-btn" data-p="browser" href="/preview/?as=browser">Браузер (установка)</a>
      <a class="bench-btn" data-p="login" href="/preview/?as=login">Вход Telegram</a>
      <a class="bench-btn" data-p="guest" href="/preview/?as=guest">Гость</a>
      <a class="bench-btn" data-p="ilya" href="/preview/?as=ilya">Мастер · Илья 60%</a>
      <a class="bench-btn" data-p="alexey" href="/preview/?as=alexey">Мастер · Алексей 50%</a>
      <a class="bench-btn" data-p="owner" href="/preview/?as=owner">Руководитель · Стас</a>
      <a class="bench-btn" href="https://malesthetic.pro/" target="_blank" rel="noopener noreferrer">Главный сайт ↗</a>
    </div>
  </div>
  <div class="phone-frame">
    <iframe id="pwa-frame" title="PWA Предпросмотр"></iframe>
  </div>
  <div class="bench-note">
    В самом приложении /club/ нет переключателя ролей: эта внешняя рамка лишь открывает немодифицированный /club/ в режиме standalone (390×820) с реальной серверной сессией выбранного тестового аккаунта.
  </div>
  <script>
    const params = new URLSearchParams(location.search);
    const asRole = params.get('as') || 'guest';
    document.querySelectorAll('[data-p]').forEach((el) => {
      if (el.getAttribute('data-p') === asRole) el.classList.add('is-active');
    });
    const frame = document.getElementById('pwa-frame');
    frame.src = asRole === 'browser' ? '/club/' : ('/club/?__preview_standalone=' + encodeURIComponent(asRole));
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
    "yookassa_webhook": ("POST", "/api/yookassa/webhook"),
}


def main():
    host = os.environ.get("CLUB_PREVIEW_HOST", "127.0.0.1")
    port = int(os.environ.get("CLUB_PREVIEW_PORT", "8765"))
    state = build_preview_state()
    app = state["app"]
    club_api = state["club_api"]
    tokens = state["tokens"]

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
            if parsed.path == "/api-proxy.php":
                hdrs = {k: v for k, v in self.headers.items()}
                st, out_h, payload = dispatch_api("POST", q, hdrs, raw_body)
                self._send(st, out_h, payload)
                return
            self._send(404, {"Content-Type": "text/plain; charset=utf-8"}, b"Not found")

        def do_GET(self):
            parsed = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(parsed.query, keep_blank_values=True).items()}

            if parsed.path == "/api-proxy.php":
                hdrs = {k: v for k, v in self.headers.items()}
                st, out_h, payload = dispatch_api("GET", q, hdrs, b"")
                self._send(st, out_h, payload)
                return

            if parsed.path in ("/preview", "/preview/"):
                self._send(
                    200,
                    {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
                    PREVIEW_HTML.encode("utf-8"),
                )
                return

            # Если стенд /preview/ открывает /club/?__preview_standalone=<role>,
            # эмулируем запуск с домашнего экрана (navigator.standalone = true)
            # без какого-либо изменения исходников /club/ в репозитории.
            if parsed.path in ("/club", "/club/", "/club/index.html") and "__preview_standalone" in q:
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
                    "history.replaceState(null,'','/club/');"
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
            elif parsed.path in ("/club", "/club/"):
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
            if parsed.path.startswith("/club"):
                headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
            if file_path.name == "service-worker.js":
                headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
                headers["Service-Worker-Allowed"] = "/club/"

            self._send(200, headers, file_path.read_bytes())

    server = ThreadingHTTPServer((host, port), PreviewHandler)
    print(f"Club Preview Server listening on http://{host}:{port}/preview/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
