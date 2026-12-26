"""
club_api.py — Серверный модуль закрытого мобильного PWA «Мужская Эстетика» (/app/).

Единый филиал: YClients COMPANY_ID = 503759 (Ставрополь, ул. Лермонтова, 343).
Часовой пояс всех записей, расписаний, отчётов и четверговых выплат: Europe/Moscow.
Валюта: RUB (₽).

Все права доступа и роли определяются строго на сервере по сессии:
- guest  — гость салона (свои записи, карта, пожелания, покупки ЮKassa, чат с администратором);
- master — мастер филиала 503759 (своё расписание, связанные досье, личные заметки, push, своя ЗП);
- owner  — руководитель салона (обзор выручки и загрузки, сверка зарплат, управление сменами).
"""
from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import contextlib
from datetime import date, datetime, time as dtime, timedelta
from html import unescape
import json
import logging
import os
import re
import secrets
import sqlite3
from threading import Lock
import time
from typing import Any, Callable
from zoneinfo import ZoneInfo

try:
    from aiohttp import web  # type: ignore
except ImportError:  # pragma: no cover — fallback для локального стенда/тестов без aiohttp
    class _MiniRouter:
        def __init__(self):
            self.routes: dict[tuple[str, str], Callable] = {}

        def add_get(self, path: str, handler: Callable):
            self.routes[("GET", path)] = handler

        def add_post(self, path: str, handler: Callable):
            self.routes[("POST", path)] = handler

        def add_options(self, path: str, handler: Callable):
            self.routes[("OPTIONS", path)] = handler

    class _MiniApplication(dict):
        def __init__(self):
            super().__init__()
            self.router = _MiniRouter()

    class _MiniHeaders(dict):
        def get(self, key: str, default: Any = None) -> Any:
            low = key.lower()
            for k, v in self.items():
                if k.lower() == low:
                    return v
            return default

    class _MiniRequest:
        def __init__(self, method: str, path: str, *, query: dict | None = None,
                     headers: dict | None = None, json_body: Any = None, app: _MiniApplication | None = None):
            self.method = method.upper()
            self.path = path
            self.query = dict(query or {})
            self.headers = _MiniHeaders(headers or {})
            self._json_body = json_body
            self.app = app if app is not None else _MiniApplication()

        async def json(self):
            if self._json_body is None:
                raise ValueError("No JSON body")
            return self._json_body

    class _MiniResponse:
        def __init__(self, *, text: str = "", status: int = 200, content_type: str = "application/json",
                     headers: dict | None = None):
            self.text = text
            self.status = status
            self.content_type = content_type
            self.headers = dict(headers or {})

    class _MiniWebNamespace:
        Application = _MiniApplication
        Request = _MiniRequest
        Response = _MiniResponse

    web = _MiniWebNamespace()  # type: ignore

import business_rules
import client_record_actions
import club_insights as insights
import master_maya
from pathlib import Path
import config
import database
import loyalty
import pii_crypto
import subscriptions
import yukassa_api

logger = logging.getLogger("club_api")

MOSCOW_TZ = ZoneInfo("Europe/Moscow")
CLUB_COMPANY_ID = 503759
SALON_OPEN_TIME = "10:00"
SALON_CLOSE_TIME = "21:00"
SALON_ADDRESS = "Ставрополь, ул. Лермонтова, 343"
BOT_USERNAME = "malesthetic_bot"
CERT_NOMINALS = (2000, 3000, 5000)

# Канонический состав пяти мастеров филиала 503759
CLUB_MASTERS_CATALOG = [
    {
        "id": 1461615,
        "slug": "stas",
        "name": "Стас Мосин",
        "rank": "Мужской мастер",
        "tier": "top",
        "initials": "СМ",
        "photo": "https://malesthetic.pro/app/stas-photo.jpg",
        "is_owner": True,
    },
    {
        "id": 1461618,
        "slug": "alexey",
        "name": "Алексей Дарма",
        "rank": "Мужской мастер",
        "tier": "senior",
        "initials": "АД",
        "photo": "https://malesthetic.pro/app/alexey-photo.jpg",
        "is_owner": False,
    },
    {
        "id": 1460233,
        "slug": "ilya",
        "name": "Илья Третьяков",
        "rank": "Мужской мастер",
        "tier": "top",
        "initials": "ИТ",
        "photo": "https://malesthetic.pro/app/ilya-photo.jpg",
        "is_owner": False,
    },
    {
        "id": 1461621,
        "slug": "maxim",
        "name": "Максим Чурсинов",
        "rank": "Мужской мастер",
        "tier": "senior",
        "initials": "МЧ",
        "photo": "https://malesthetic.pro/app/max-photo.jpg",
        "is_owner": False,
    },
    {
        "id": 3278920,
        "slug": "alexander",
        "name": "Александр Киянский",
        "rank": "Мужской мастер",
        "tier": "senior",
        "initials": "АК",
        "photo": "https://malesthetic.pro/app/alexander-photo.jpg",
        "is_owner": False,
    },
]
CLUB_MASTER_BY_ID = {m["id"]: m for m in CLUB_MASTERS_CATALOG}
CLUB_MASTER_IDS = tuple(m["id"] for m in CLUB_MASTERS_CATALOG)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{12,80}$")

_USER_LOCKS: dict[str, asyncio.Lock] = {}
_ORDER_LOCKS: dict[str, asyncio.Lock] = {}


class CRMUnavailableError(Exception):
    """Сбой связи с YClients CRM (отличаем от подтверждённого пустого ответа)."""


def _get_lock(registry: dict[str, asyncio.Lock], key: str) -> asyncio.Lock:
    lock = registry.get(key)
    if lock is None:
        lock = asyncio.Lock()
        registry[key] = lock
    return lock


def now_moscow() -> datetime:
    return datetime.now(MOSCOW_TZ)


def _json_response(payload: dict, status: int = 200) -> web.Response:
    return web.Response(
        text=json.dumps(payload, ensure_ascii=False),
        status=status,
        content_type="application/json",
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": (
                "Content-Type, Authorization, Accept, X-Session-Token, X-Telegram-InitData"
            ),
            "Cache-Control": "no-store, no-cache, must-revalidate, private",
            "Pragma": "no-cache",
        },
    )


async def club_options_handler(_request: web.Request) -> web.Response:
    return _json_response({"ok": True}, status=200)


async def _read_payload(request: web.Request) -> dict:
    data: dict[str, Any] = {}
    for k, v in request.query.items():
        if k not in ("unlock", "unlock_device", "unlock_ui", "unlock_grant", "finance_grant"):
            data[k] = v
    if request.method in ("POST", "PUT", "PATCH"):
        try:
            body = await request.json()
            if isinstance(body, dict):
                data.update(body)
        except Exception:
            pass
    return data


def _extract_session_token(request: web.Request, body: dict) -> str:
    hdr = (request.headers.get("X-Session-Token") or "").strip()
    if hdr:
        return hdr
    auth = (request.headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        tok = auth[7:].strip()
        if tok:
            return tok
    return str(body.get("session_token") or "").strip()


def _mask_phone(phone: str) -> str:
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(digits) == 11 and digits[0] in ("7", "8"):
        return f"+7 ••• •••-{digits[7:9]}-{digits[9:11]}"
    if len(digits) >= 4:
        return f"•••-{digits[-4:-2]}-{digits[-2:]}"
    return ""


def _normalize_phone_digits(phone: str) -> str:
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    elif len(digits) == 10:
        digits = "7" + digits
    return digits


def _phone_key(phone: str) -> str:
    digits = _normalize_phone_digits(phone)
    return digits[-10:] if len(digits) >= 10 else ""


def _founder_ids() -> set[int]:
    raw = getattr(config, "FOUNDER_IDS", None) or [948205934]
    out = set()
    for x in raw:
        try:
            out.add(int(x))
        except Exception:
            pass
    return out or {948205934}


def _verify_branch(yc, payload: dict | None = None) -> web.Response | None:
    yc_cid = int(getattr(yc, "company_id", CLUB_COMPANY_ID) or CLUB_COMPANY_ID)
    if yc_cid != CLUB_COMPANY_ID:
        return _json_response(
            {"ok": False, "error": "wrong_branch", "message": "Неверный филиал YClients."},
            status=403,
        )
    if payload and payload.get("company_id") is not None and str(payload.get("company_id")).strip() != "":
        try:
            req_cid = int(payload["company_id"])
        except (TypeError, ValueError):
            req_cid = -1
        if req_cid != CLUB_COMPANY_ID:
            return _json_response(
                {"ok": False, "error": "wrong_branch", "message": "Доступ разрешён только к филиалу 503759."},
                status=403,
            )
    return None


def _synthetic_phone_chat_id(phone_hash: str) -> int:
    """Детерминированный отрицательный ID для клиентов, вошедших по номеру телефона без Telegram."""
    raw = str(phone_hash or "").strip()
    try:
        suffix = int(raw[:10], 16) if raw else 1
    except ValueError:
        suffix = 1
    return -(1_000_000_000_000 + suffix)


_PHONE_SEND_HITS: dict[str, list[float]] = {}
_PHONE_CHECK_HITS: dict[str, list[float]] = {}
_STAFF_PHONE_LOOKUPS: dict[str, list[float]] = {}


def _club_rate_ok(bucket: dict[str, list[float]], key: str, limit: int, window_sec: float = 600.0) -> bool:
    import time as _t
    now_ts = _t.time()
    arr = [ts for ts in bucket.get(key, []) if now_ts - ts < window_sec]
    if len(arr) >= limit:
        bucket[key] = arr
        return False
    arr.append(now_ts)
    bucket[key] = arr
    if len(bucket) > 2048:
        for k in [k for k, v in bucket.items() if not v or (now_ts - v[-1]) >= window_sec]:
            bucket.pop(k, None)
    return True


def _yc_send_phone_code_sync(yc, norm_phone: str) -> tuple[bool, str]:
    """Отправляет 4-значный код подтверждения через YClients book_code/503759."""
    if hasattr(yc, "send_phone_code"):
        ok = bool(yc.send_phone_code(norm_phone))
        return (ok, "" if ok else "Не удалось отправить код. Попробуйте через Telegram.")
    try:
        import requests as _req
        base_url = getattr(yc, "base_url", "https://api.yclients.com/api/v1")
        headers = getattr(yc, "headers", {})
        resp = _req.post(f"{base_url}/book_code/{CLUB_COMPANY_ID}", headers=headers, json={"phone": norm_phone}, timeout=12)
        data = resp.json() if resp.text else {}
        if data.get("success"):
            return True, ""
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        msg = str(meta.get("message") or "Не удалось отправить SMS-код. Войдите через Telegram.")
        return False, msg
    except Exception as exc:
        logger.warning("YClients book_code failed: %s", exc)
        return False, "Не удалось отправить код. Войдите в 1 касание через Telegram."


def _yc_verify_phone_code_sync(yc, norm_phone: str, code: str) -> tuple[bool, str, str]:
    """Проверяет SMS-код через YClients /user/auth. Возвращает (ok, yc_name, err_code)."""
    if hasattr(yc, "verify_phone_code"):
        ok, nm = yc.verify_phone_code(norm_phone, code)
        return (bool(ok), str(nm or ""), "" if ok else "wrong_code")
    try:
        import requests as _req
        base_url = getattr(yc, "base_url", "https://api.yclients.com/api/v1")
        headers = getattr(yc, "headers", {})
        resp = _req.post(f"{base_url}/user/auth", headers=headers, json={"phone": norm_phone, "code": code}, timeout=12)
        data = resp.json() if resp.text else {}
        if data.get("success"):
            nm = str(((data.get("data") or {}).get("name") or "")).strip()
            return True, nm, ""
        return False, "", "wrong_code"
    except Exception as exc:
        logger.warning("YClients user/auth failed: %s", exc)
        return False, "", "verify_failed"


def _autofill_staff_phone_from_yc_sync(yc, staff_id: int) -> str:
    """Если в карточке сотрудника YClients указан телефон — возвращает 7XXXXXXXXXX."""
    if not staff_id or not hasattr(yc, "_get"):
        return ""
    try:
        raw = yc._get(f"company/{CLUB_COMPANY_ID}/staff")
        rows = raw.get("data", []) if isinstance(raw, dict) else []
        for st in rows:
            if int(st.get("id") or 0) == int(staff_id):
                cand = (
                    ((st.get("user") or {}).get("phone") if isinstance(st.get("user"), dict) else "")
                    or st.get("phone")
                    or ""
                )
                digits = _normalize_phone_digits(str(cand))
                if len(digits) == 11 and digits.startswith("7"):
                    return digits
                break
    except Exception as exc:
        logger.debug("staff phone lookup skipped: %s", exc)
    return ""


_CLUB_YC_STAFF_CACHE: dict[str, Any] = {"rows": [], "ts": 0.0}


def _get_yc_staff_rows_cached_sync(yc) -> list[dict]:
    now_ts = time.monotonic()
    cached = _CLUB_YC_STAFF_CACHE.get("rows") or []
    if cached and (now_ts - float(_CLUB_YC_STAFF_CACHE.get("ts") or 0.0)) < 120.0:
        return cached
    if not yc or not hasattr(yc, "_get"):
        return cached
    try:
        raw = yc._get(f"company/{CLUB_COMPANY_ID}/staff")
        rows = raw.get("data", []) if isinstance(raw, dict) else []
        if isinstance(rows, list) and rows:
            _CLUB_YC_STAFF_CACHE["rows"] = rows
            _CLUB_YC_STAFF_CACHE["ts"] = now_ts
            return rows
    except Exception as exc:
        logger.debug("staff list cache skipped: %s", exc)
    return cached


def _match_staff_id_by_contact_sync(yc, phone: str = "", email: str = "") -> int | None:
    """Определяет staff_id сотрудника филиала 503759 по телефону или email."""
    pkey = _phone_key(phone)
    em = str(email or "").strip().lower()
    if not pkey and not em:
        return None
    if hasattr(database, "match_staff_id_by_local_contact"):
        try:
            local_sid = database.match_staff_id_by_local_contact(phone=phone, email=em)
            if local_sid in CLUB_MASTER_BY_ID:
                return int(local_sid)
        except Exception:
            pass
    for st in _get_yc_staff_rows_cached_sync(yc):
        sid = int(st.get("id") or 0)
        if sid not in CLUB_MASTER_BY_ID:
            continue
        u_obj = st.get("user") if isinstance(st.get("user"), dict) else {}
        if pkey:
            for cp in (u_obj.get("phone"), st.get("phone")):
                if cp and _phone_key(str(cp)) == pkey:
                    return sid
        if em:
            for ce in (u_obj.get("email"), st.get("email")):
                if ce and str(ce).strip().lower() == em:
                    return sid
    return None


def _match_bound_staff_chat_by_phone_sync(yc, norm_phone: str) -> int | None:
    """Если подтверждённый телефон совпадает с телефоном мастера в YClients — возвращает его chat_id."""
    sid = _match_staff_id_by_contact_sync(yc, phone=norm_phone)
    if not sid:
        return None
    try:
        with database._db() as conn:
            r = conn.execute(
                "SELECT telegram_chat_id FROM masters_telegram "
                "WHERE yclients_staff_id = ? AND is_active = 1 AND telegram_chat_id IS NOT NULL LIMIT 1",
                (sid,),
            ).fetchone()
            if r and r["telegram_chat_id"]:
                return int(r["telegram_chat_id"])
    except Exception:
        pass
    return None


def resolve_club_identity(
    request: web.Request,
    body: dict,
    *,
    verify_init_data_fn: Callable[[str], dict | None] | None = None,
    yc: Any = None,
    consent_reader=None,
    consent_only=False,
) -> dict | None:
    """Устанавливает личность и роль строго на сервере (guest | master | owner)."""
    token = _extract_session_token(request, body)
    chat_id: int | None = None
    sess_staff_id: int | None = None
    sess_email = ""
    display_name = ""
    username = ""

    if token:
        sess = database.get_web_session(token)
        if not sess:
            return None
        raw_cid = sess.get("chat_id")
        if raw_cid:
            chat_id = int(raw_cid)
        elif sess.get("phone_hash"):
            ph = str(sess["phone_hash"]).strip()
            with database._db() as conn:
                row = conn.execute(
                    "SELECT telegram_chat_id FROM clients WHERE phone_hash = ? "
                    "ORDER BY CASE WHEN telegram_chat_id > 0 THEN 0 ELSE 1 END, id DESC LIMIT 1",
                    (ph,),
                ).fetchone()
                if row and row["telegram_chat_id"]:
                    chat_id = int(row["telegram_chat_id"])
        if not chat_id:
            return None
        if sess.get("staff_id"):
            try:
                cand_sess_sid = int(sess["staff_id"])
                if cand_sess_sid in CLUB_MASTER_BY_ID:
                    sess_staff_id = cand_sess_sid
            except (TypeError, ValueError):
                pass
        if sess.get("email_enc"):
            with contextlib.suppress(Exception):
                sess_email = (pii_crypto.decrypt(sess["email_enc"]) or "").strip().lower()
        display_name = (
            sess.get("display_name")
            or sess.get("tg_first_name")
            or ""
        ).strip()
        username = (sess.get("tg_username") or "").strip()
    else:
        init_data = (request.headers.get("X-Telegram-InitData") or "").strip()
        if init_data and verify_init_data_fn:
            tg_user = verify_init_data_fn(init_data)
            if tg_user and tg_user.get("id"):
                chat_id = int(tg_user["id"])
                display_name = (
                    f"{tg_user.get('first_name') or ''} {tg_user.get('last_name') or ''}"
                ).strip()
                username = (tg_user.get("username") or "").strip()

    if not chat_id:
        return None

    client_row = database.get_client(chat_id)
    client_id = int(client_row["id"]) if client_row and client_row.get("id") else None
    # Resolve only the authenticated subject before exposing cabinet data or matching staff in CRM.
    consents = consent_reader(database, client_id) if consent_reader else None
    if consents and (consent_only or not consents["ready"]):
        return {"chat_id": chat_id, "client_id": client_id, "session_token": token,
                "consents": consents, "role": "pending"}
    phone = (client_row.get("phone") or "").strip() if client_row else ""
    phone_hash = (client_row.get("phone_hash") or "") if client_row else ""
    if phone and not phone_hash:
        phone_hash = pii_crypto.hash_phone(phone)

    is_owner = chat_id in _founder_ids()
    master_row = database.get_master_by_chat_id(chat_id)
    master_staff_id: int | None = None
    if master_row and master_row.get("yclients_staff_id") and int(master_row.get("is_active", 1) or 0) == 1:
        cand_sid = int(master_row["yclients_staff_id"])
        if cand_sid in CLUB_MASTER_BY_ID:
            master_staff_id = cand_sid

    if master_staff_id is None and sess_staff_id in CLUB_MASTER_BY_ID:
        master_staff_id = sess_staff_id

    # Автоматическая синхронизация роли мастера по подтверждённому телефону или email из карточки YClients
    if master_staff_id is None and (phone or sess_email):
        matched_sid = _match_staff_id_by_contact_sync(yc, phone=phone, email=sess_email)
        if matched_sid in CLUB_MASTER_BY_ID:
            master_staff_id = matched_sid
            if chat_id > 0 and hasattr(database, "bind_master_telegram_auto"):
                with contextlib.suppress(Exception):
                    database.bind_master_telegram_auto(
                        matched_sid,
                        chat_id,
                        full_name=CLUB_MASTER_BY_ID[matched_sid]["name"],
                    )
            if token and hasattr(database, "set_web_session_staff"):
                with contextlib.suppress(Exception):
                    database.set_web_session_staff(token, matched_sid)

    if master_staff_id == business_rules.OWNER_STAFF_ID:
        is_owner = True

    is_salon_admin = False
    admin_contact: dict | None = None
    if not is_owner and master_staff_id is None:
        if (phone or sess_email) and hasattr(database, "get_salon_admin_contact"):
            with contextlib.suppress(Exception):
                admin_contact = database.get_salon_admin_contact(phone=phone, email=sess_email)
                if admin_contact:
                    is_salon_admin = True
        if not is_salon_admin and chat_id > 0 and database.is_admin(chat_id):
            is_salon_admin = True

    admin_staff_id: int | None = None
    admin_shift_rate_rub: int = int(getattr(business_rules, "ADMIN_SHIFT_RATE_RUB", 2500))

    if is_owner:
        role = "owner"
        staff_id = business_rules.OWNER_STAFF_ID
    elif master_staff_id is not None:
        role = "master"
        staff_id = master_staff_id
    elif is_salon_admin:
        role = "admin"
        staff_id = None
        admin_staff_id = int(
            (admin_contact.get("yclients_staff_id") if admin_contact else None)
            or getattr(business_rules, "ADMIN_STAFF_ID", 6047940)
        )
        if admin_contact and admin_contact.get("shift_rate_rub") is not None:
            admin_shift_rate_rub = int(admin_contact["shift_rate_rub"])
    else:
        role = "guest"
        staff_id = None

    if client_row and (client_row.get("name") or "").strip():
        display_name = (client_row.get("name") or "").strip()
    elif role in ("master", "owner") and staff_id in CLUB_MASTER_BY_ID and not display_name:
        display_name = CLUB_MASTER_BY_ID[staff_id]["name"]

    if role == "admin":
        adm_lbl = str((admin_contact or {}).get("label") or "").strip()
        if (not display_name or display_name in ("Гость", "Клиент", "Администратор", "Администратор салона")) and adm_lbl:
            display_name = adm_lbl
        elif not display_name or display_name in ("Гость", "Клиент"):
            display_name = "Администратор"

    consent_given = bool(client_id and database.has_valid_consent(client_id))
    return {
        "chat_id": chat_id,
        "role": role,
        "staff_id": staff_id,
        "admin_staff_id": admin_staff_id,
        "shift_rate_rub": admin_shift_rate_rub if role == "admin" else None,
        "session_token": token,
        "client_id": client_id,
        "display_name": display_name or "Гость",
        "username": username,
        "phone": phone,
        "phone_hash": phone_hash,
        "phone_linked": bool(_phone_key(phone)),
        "phone_masked": _mask_phone(phone),
        "email": sess_email,
        "consent_given": consent_given,
        "consents": consents,
    }


# ═══════════════════════════════════════════════════════════════════════════════
#  Четверговые расчётные циклы и единая функция расчёта выручки/ЗП/загрузки
# ═══════════════════════════════════════════════════════════════════════════════

def resolve_thursday_pay_cycles(now_dt: datetime | None = None) -> dict:
    """Вычисляет расчётные периоды Чт 00:00 → Ср 23:59 по Europe/Moscow.

    - open_cycle: текущая открытая неделя накопления (начинается в четверг 00:00 MSK).
    - previous_cycle: предыдущая закрытая неделя (прошлый четверг → среда).
    - before_previous_cycle: позапрошлая закрытая неделя.
    - В четверг (weekday == 3) по умолчанию показывается закрытая неделя «К выплате сегодня»
      (previous_cycle, у которой payday == today), а начисления нового четверга (open_cycle)
      возвращаются отдельно с датой следующей выплаты.
    """
    cur = now_dt.astimezone(MOSCOW_TZ) if now_dt else now_moscow()
    today = cur.date()
    is_thursday = today.weekday() == 3
    days_since_thu = (today.weekday() - 3) % 7

    open_start = today - timedelta(days=days_since_thu)
    open_end = open_start + timedelta(days=6)
    open_payday = open_end + timedelta(days=1)

    prev_start = open_start - timedelta(days=7)
    prev_end = open_start - timedelta(days=1)
    prev_payday = open_start

    prev2_start = prev_start - timedelta(days=7)
    prev2_end = prev_start - timedelta(days=1)
    prev2_payday = prev_start

    open_info = {
        "key": "current",
        "start": open_start.isoformat(),
        "end": open_end.isoformat(),
        "payday": open_payday.isoformat(),
        "is_closed": False,
        "is_payout_today": False,
        "title": "Начисления нового периода" if is_thursday else "Текущий расчётный период",
    }
    prev_info = {
        "key": "payout_today" if is_thursday else "previous",
        "start": prev_start.isoformat(),
        "end": prev_end.isoformat(),
        "payday": prev_payday.isoformat(),
        "is_closed": True,
        "is_payout_today": is_thursday,
        "title": "К выплате сегодня" if is_thursday else "Предыдущий расчётный период",
    }
    prev2_info = {
        "key": "before_previous",
        "start": prev2_start.isoformat(),
        "end": prev2_end.isoformat(),
        "payday": prev2_payday.isoformat(),
        "is_closed": True,
        "is_payout_today": False,
        "title": "Прошлая выплата",
    }
    return {
        "today": today.isoformat(),
        "is_thursday": is_thursday,
        "default_key": "payout_today" if is_thursday else "current",
        "open_cycle": open_info,
        "previous_cycle": prev_info,
        "before_previous_cycle": prev2_info,
    }


def resolve_report_period(payload: dict, now_dt: datetime | None = None) -> dict:
    """Вычисляет точные границы периода для владельца (Europe/Moscow):
    day | week (Пн–Вс) | month | pay_cycle (Чт–Ср) | prev_pay_cycle | custom."""
    cur = now_dt.astimezone(MOSCOW_TZ) if now_dt else now_moscow()
    today = cur.date()
    period = str(payload.get("period") or "day").strip().lower()
    anchor_raw = str(payload.get("date") or "").strip()
    anchor = today
    if anchor_raw and _DATE_RE.fullmatch(anchor_raw):
        try:
            anchor = date.fromisoformat(anchor_raw)
        except ValueError:
            anchor = today

    cycles = resolve_thursday_pay_cycles(cur)

    if period == "day":
        start_d = end_d = anchor
        label = "День"
        payday = None
    elif period == "week":
        # Календарная неделя: строго с понедельника по воскресенье
        start_d = anchor - timedelta(days=anchor.weekday())
        end_d = start_d + timedelta(days=6)
        label = "Неделя (Пн–Вс)"
        payday = None
    elif period == "month":
        start_d = anchor.replace(day=1)
        nxt = date(anchor.year + 1, 1, 1) if anchor.month == 12 else date(anchor.year, anchor.month + 1, 1)
        end_d = nxt - timedelta(days=1)
        label = "Месяц"
        payday = None
    elif period in ("pay_cycle", "payout_today"):
        target = cycles["previous_cycle"] if (period == "payout_today" or cycles["is_thursday"]) else cycles["open_cycle"]
        start_d = date.fromisoformat(target["start"])
        end_d = date.fromisoformat(target["end"])
        label = "Расчётная неделя (Чт–Ср)"
        payday = target["payday"]
    elif period == "open_pay_cycle":
        target = cycles["open_cycle"]
        start_d = date.fromisoformat(target["start"])
        end_d = date.fromisoformat(target["end"])
        label = "Текущий цикл (Чт–Ср)"
        payday = target["payday"]
    elif period == "prev_pay_cycle":
        target = cycles["previous_cycle"]  # Последний закрытый цикл, включая день выплаты
        start_d = date.fromisoformat(target["start"])
        end_d = date.fromisoformat(target["end"])
        label = "Предыдущий цикл (Чт–Ср)"
        payday = target["payday"]
    elif period == "custom":
        s_raw = str(payload.get("start") or "").strip()
        e_raw = str(payload.get("end") or "").strip()
        if not (_DATE_RE.fullmatch(s_raw) and _DATE_RE.fullmatch(e_raw)):
            raise ValueError("Укажите корректные даты start и end (YYYY-MM-DD).")
        start_d = date.fromisoformat(s_raw)
        end_d = date.fromisoformat(e_raw)
        if start_d > end_d:
            raise ValueError("Дата начала периода должна быть не позже даты окончания.")
        label = "Выбранный период"
        payday = None
    else:
        raise ValueError("Неизвестный период отчёта.")

    return {
        "period": period,
        "label": label,
        "start": start_d.isoformat(),
        "end": end_d.isoformat(),
        "payday": payday,
        "today": today.isoformat(),
    }


def _is_gift_or_tech_record(rec: dict) -> bool:
    for s in (rec.get("services") or []):
        if isinstance(s, dict):
            title = str(s.get("title") or "").lower()
            if "сертификат" in title or "абонемент" in title:
                return True
    return False


def _parse_record_msk(rec: dict) -> datetime | None:
    raw = str(rec.get("datetime") or rec.get("date") or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=MOSCOW_TZ)
    return dt.astimezone(MOSCOW_TZ)


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    clean = [(s, e) for s, e in intervals if e > s]
    if not clean:
        return []
    clean.sort(key=lambda x: (x[0], x[1]))
    merged = [clean[0]]
    for s, e in clean[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def _time_to_min(hhmm: str) -> int:
    parts = str(hhmm or "").strip().split(":")
    if len(parts) < 2:
        return 0
    return int(parts[0]) * 60 + int(parts[1])


def calculate_utilization_for_period(
    yc,
    start_iso: str,
    end_iso: str,
    records: list[dict],
    staff_ids: tuple[int, ...] = CLUB_MASTER_IDS,
) -> dict:
    """Формула загрузки (раздел 7 ТЗ):
    занятые минуты в пределах рабочих интервалов / доступные рабочие минуты × 100%.
    Отменённые визиты исключены, пересекающиеся минуты одного мастера учитываются один раз.
    При отсутствии смен — 'Смен за период нет'. При открытой смене без записей — 0%."""
    busy_raw: dict[tuple[int, str], list[tuple[int, int]]] = {}
    for rec in records:
        if not isinstance(rec, dict) or _is_gift_or_tech_record(rec):
            continue
        if rec.get("deleted") or rec.get("attendance") == -1 or rec.get("visit_attendance") == -1:
            continue
        sid = rec.get("staff_id") or ((rec.get("staff") or {}).get("id") if isinstance(rec.get("staff"), dict) else None)
        if sid is None:
            continue
        try:
            sid_int = int(sid)
        except (TypeError, ValueError):
            continue
        dt_msk = _parse_record_msk(rec)
        if not dt_msk:
            continue
        day_iso = dt_msk.date().isoformat()
        if not (start_iso <= day_iso <= end_iso):
            continue
        try:
            dur_sec = int(rec.get("length") or rec.get("seance_length") or 0)
        except (TypeError, ValueError):
            dur_sec = 0
        if dur_sec <= 0:
            dur_sec = sum(
                int(s.get("seance_length") or s.get("duration") or 0)
                for s in (rec.get("services") or [])
                if isinstance(s, dict)
            ) or 3600
        start_m = dt_msk.hour * 60 + dt_msk.minute
        end_m = min(24 * 60, start_m + max(1, round(dur_sec / 60)))
        busy_raw.setdefault((sid_int, day_iso), []).append((start_m, end_m))

    per_master: dict[int, dict] = {}
    total_avail = 0
    total_busy = 0

    sched_by_sid: dict[int, list] = {}
    if len(staff_ids) > 1:
        def _fetch_sched(s_id: int):
            return s_id, yc.get_staff_schedule(int(s_id), start_iso, end_iso)
        with ThreadPoolExecutor(max_workers=min(6, len(staff_ids))) as pool:
            for s_id, rows in pool.map(_fetch_sched, staff_ids):
                sched_by_sid[int(s_id)] = rows
    else:
        for sid in staff_ids:
            sched_by_sid[int(sid)] = yc.get_staff_schedule(int(sid), start_iso, end_iso)

    for sid in staff_ids:
        rows = sched_by_sid.get(int(sid))
        if rows and isinstance(rows[0], dict) and rows[0].get("error"):
            raise CRMUnavailableError(str(rows[0]["error"]))
        avail_min = 0
        busy_min = 0
        shifts_count = 0
        for row in (rows or []):
            if not isinstance(row, dict):
                continue
            d_str = str(row.get("date") or "")[:10]
            if not (start_iso <= d_str <= end_iso):
                continue
            if not row.get("is_working"):
                continue
            raw_slots = row.get("slots") or []
            work_intervals = []
            for sl in raw_slots:
                if isinstance(sl, dict) and sl.get("from") and sl.get("to"):
                    s_m = _time_to_min(sl["from"])
                    e_m = _time_to_min(sl["to"])
                    if e_m > s_m:
                        work_intervals.append((s_m, e_m))
            work_intervals = _merge_intervals(work_intervals)
            if not work_intervals:
                continue
            shifts_count += 1
            day_avail = sum(e - s for s, e in work_intervals)
            avail_min += day_avail

            # Пересекающиеся записи мастера объединяем, затем обрезаем по рабочим интервалам смены
            merged_rec = _merge_intervals(busy_raw.get((int(sid), d_str), []))
            clipped: list[tuple[int, int]] = []
            for rs, re_m in merged_rec:
                for ws, we in work_intervals:
                    cs = max(rs, ws)
                    ce = min(re_m, we)
                    if ce > cs:
                        clipped.append((cs, ce))
            for cs, ce in _merge_intervals(clipped):
                busy_min += (ce - cs)

        total_avail += avail_min
        total_busy += busy_min
        if avail_min == 0:
            per_master[int(sid)] = {
                "available_minutes": 0,
                "busy_minutes": 0,
                "shifts_count": 0,
                "has_shifts": False,
                "utilization_pct": None,
                "utilization_label": "Смен за период нет",
            }
        else:
            pct = round((busy_min / avail_min) * 100.0, 1)
            pct_disp = int(pct) if pct == int(pct) else pct
            per_master[int(sid)] = {
                "available_minutes": avail_min,
                "busy_minutes": busy_min,
                "shifts_count": shifts_count,
                "has_shifts": True,
                "utilization_pct": pct,
                "utilization_label": f"{pct_disp}%",
            }

    if total_avail == 0:
        salon_util = {
            "available_minutes": 0,
            "busy_minutes": 0,
            "has_shifts": False,
            "utilization_pct": None,
            "utilization_label": "Смен за период нет",
        }
    else:
        s_pct = round((total_busy / total_avail) * 100.0, 1)
        s_disp = int(s_pct) if s_pct == int(s_pct) else s_pct
        salon_util = {
            "available_minutes": total_avail,
            "busy_minutes": total_busy,
            "has_shifts": True,
            "utilization_pct": s_pct,
            "utilization_label": f"{s_disp}%",
        }
    return {"salon": salon_util, "by_master": per_master}


def calculate_admin_period_salary(
    yc: Any,
    admin_staff_id: int,
    shift_rate_rub: int,
    start_date: str,
    end_date: str,
    *,
    name: str = "Виктория",
    now_dt: datetime | None = None,
) -> dict:
    """Единая функция расчёта личной зарплаты администратора за период по рабочим сменам в YClients.

    - Отработанные смены (`shifts_worked`): все рабочие дни (`is_working` и непустые `slots`)
      с начала первого интервала смены по Москве. За один день учитывается один выход.
    - Запланированные смены за весь период (`shifts_scheduled`): все рабочие дни в `[start_date, end_date]`.
    - Выплата за смену (`shift_rate_rub`): фиксированная ставка за выход (по умолчанию 2 500 ₽).
    """
    cur = now_dt.astimezone(MOSCOW_TZ) if now_dt else now_moscow()
    today_iso = cur.date().isoformat()
    sid = int(admin_staff_id or getattr(business_rules, "ADMIN_STAFF_ID", 6047940))
    rate = max(0, int(shift_rate_rub or getattr(business_rules, "ADMIN_SHIFT_RATE_RUB", 2500)))

    try:
        rows = yc.get_staff_schedule(sid, start_date, end_date)
    except Exception as exc:
        raise CRMUnavailableError(f"Ошибка загрузки смен администратора из YClients: {exc}") from exc

    if rows and isinstance(rows[0], dict) and rows[0].get("error"):
        raise CRMUnavailableError(str(rows[0]["error"]))

    shifts_worked = 0
    shifts_scheduled = 0
    shifts_breakdown: list[dict] = []

    if not isinstance(rows, list):
        raise CRMUnavailableError("График администратора недоступен.")
    days = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("error"):
            raise CRMUnavailableError("Неполный график администратора.")
        d_str = str(row.get("date") or "")[:10]
        if not (start_date <= d_str <= end_date) or not row.get("is_working"):
            continue
        for slot in row.get("slots") or []:
            try:
                start_min = datetime.strptime(str(slot["from"])[:5], "%H:%M").strftime("%H:%M")
                end_min = datetime.strptime(str(slot["to"])[:5], "%H:%M").strftime("%H:%M")
            except (KeyError, TypeError, ValueError) as exc:
                raise CRMUnavailableError("Не удалось проверить часы смены.") from exc
            days.setdefault(d_str, []).append((start_min, end_min))
    for d_str, times in sorted(days.items()):
        first = min(begin for begin, _ in times)
        last = max(end for _, end in times)
        hours_str = f"{first}–{last}"
        is_worked = d_str < today_iso or (d_str == today_iso and first <= cur.strftime("%H:%M"))
        shifts_scheduled += 1
        if is_worked:
            shifts_worked += 1
        shifts_breakdown.append({
            "date": d_str,
            "hours": hours_str,
            "worked": is_worked,
            "amount_rub": rate if is_worked else 0,
            "planned_rub": rate,
        })

    salary_rub = shifts_worked * rate
    projected_rub = shifts_scheduled * rate
    conf = database.get_salary_payout_confirmation(sid, start_date, end_date)

    return {
        "staff_id": sid,
        "name": (name or "Администратор").strip() or "Администратор",
        "role": "admin",
        "payment_model": "shift_fixed",
        "shift_rate_rub": rate,
        "shifts_worked": shifts_worked,
        "shifts_scheduled": shifts_scheduled,
        "salary": salary_rub,
        "projected_salary": projected_rub,
        "shifts_breakdown": shifts_breakdown,
        "payout_confirmed": bool(conf),
        "payout_confirmed_at": conf["confirmed_at"] if conf else None,
        "payout_confirmed_amount": conf["amount_rub"] if conf else None,
    }


_FINANCE_RAW_CACHE: dict[tuple[int, str, str], tuple[float, list[dict], list[dict]]] = {}
_FINANCE_CACHE_LOCK = Lock()
_FINANCE_CACHE_TTL = 45.0


def _clear_finance_raw_cache() -> None:
    with _FINANCE_CACHE_LOCK:
        _FINANCE_RAW_CACHE.clear()


def calculate_period_finance(
    yc,
    start_iso: str,
    end_iso: str,
    *,
    now_dt: datetime | None = None,
    prefetched_txs: list[dict] | None = None,
    prefetched_recs: list[dict] | None = None,
) -> dict:
    """ЕДИНАЯ серверная функция расчёта выручки по оплаченным услугам после скидок и зарплат.
    Используется одновременно в `my_salary` (кабинет мастера) и `report` (кабинет владельца),
    гарантируя 100% совпадение сумм за одни и те же даты.

    При сбое YClients выбрасывает CRMUnavailableError (никогда не подменяет ошибку нулём)."""
    cur = now_dt.astimezone(MOSCOW_TZ) if now_dt else now_moscow()
    today_iso = cur.date().isoformat()

    if start_iso > today_iso:
        txs: list[dict] = []
        recs: list[dict] = []
    elif prefetched_txs is not None and prefetched_recs is not None:
        txs = prefetched_txs
        recs = prefetched_recs
    else:
        query_end = min(end_iso, today_iso)
        cache_key = (id(yc), start_iso, query_end)
        now_ts = time.monotonic()
        hit = None
        with _FINANCE_CACHE_LOCK:
            entry = _FINANCE_RAW_CACHE.get(cache_key)
            if entry and (now_ts - entry[0]) < _FINANCE_CACHE_TTL:
                hit = (entry[1], entry[2])
        if hit is not None:
            txs, recs = hit
        else:
            try:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    f_txs = pool.submit(yc.get_company_transactions, start_iso, query_end, raise_on_error=True)
                    f_recs = pool.submit(yc.get_company_records, start_iso, query_end, raise_on_error=True)
                    txs = f_txs.result()
                    recs = f_recs.result()
            except Exception as exc:
                raise CRMUnavailableError(str(exc)) from exc
            with _FINANCE_CACHE_LOCK:
                if len(_FINANCE_RAW_CACHE) > 24:
                    _FINANCE_RAW_CACHE.clear()
                _FINANCE_RAW_CACHE[cache_key] = (time.monotonic(), txs, recs)

    rec_staff: dict[int, int] = {}
    for r in recs:
        if not isinstance(r, dict):
            continue
        rid = r.get("id")
        sid = r.get("staff_id") or ((r.get("staff") or {}).get("id") if isinstance(r.get("staff"), dict) else None)
        if rid is not None and sid is not None:
            try:
                rec_staff[int(rid)] = int(sid)
            except (TypeError, ValueError):
                pass

    service_gross_by_staff: dict[int, float] = {sid: 0.0 for sid in CLUB_MASTER_IDS}
    unassigned_service_gross = 0.0
    total_revenue = 0.0
    category_totals: dict[str, float] = {
        "service": 0.0,
        "goods_transaction": 0.0,
        "loyalty_abonement": 0.0,
        "loyalty_certificate": 0.0,
    }

    # Payroll remains based on positive sales. Avoid quoting an owner's total
    # when a refund or an uncertain payment needs reconciliation.
    service_issue = ""
    for tx in txs:
        if not isinstance(tx, dict):
            service_issue = "incomplete"
            continue
        tx_date = str(tx.get("date") or tx.get("datetime") or "")[:10]
        if tx_date and not (start_iso <= tx_date <= end_iso):
            continue
        item_type = str(tx.get("sold_item_type") or "").strip()
        if not item_type:
            continue
        try:
            amount = float(tx.get("amount") or 0.0)
        except (TypeError, ValueError):
            if item_type == "service":
                service_issue = "incomplete"
            continue
        if item_type == "service":
            if not tx_date or tx.get("amount") in (None, "") or not (-float("inf") < amount < float("inf")):
                service_issue = "incomplete"
                continue
            if amount < 0:
                service_issue = "refund"
        if amount <= 0:
            continue

        total_revenue += amount
        category_totals[item_type] = category_totals.get(item_type, 0.0) + amount

        if item_type == "service":
            sid_resolved: int | None = None
            m_obj = tx.get("master")
            if isinstance(m_obj, dict) and m_obj.get("id"):
                try:
                    sid_resolved = int(m_obj["id"])
                except (TypeError, ValueError):
                    sid_resolved = None
            if sid_resolved is None:
                direct_mid = tx.get("master_id") or tx.get("staff_id")
                if direct_mid is not None:
                    try:
                        sid_resolved = int(direct_mid)
                    except (TypeError, ValueError):
                        sid_resolved = None
            if sid_resolved is None and tx.get("record_id") is not None:
                try:
                    sid_resolved = rec_staff.get(int(tx["record_id"]))
                except (TypeError, ValueError):
                    sid_resolved = None

            if tx.get("record_id"):
                try:
                    record_master = rec_staff.get(int(tx["record_id"]))
                except (ValueError, TypeError):
                    record_master = None
                if record_master and sid_resolved and record_master != sid_resolved:
                    service_issue = "incomplete"
            if sid_resolved is not None and sid_resolved in CLUB_MASTER_BY_ID:
                service_gross_by_staff[sid_resolved] = service_gross_by_staff.get(sid_resolved, 0.0) + amount
            else:
                # Оплату услуги нельзя уверенно связать с мастером филиала — выносим в отдельную строку
                unassigned_service_gross += amount

    confirmations = database.list_salary_payout_confirmations(start_iso, end_iso)

    masters_rows = []
    hired_salary_total = 0
    hired_gross_total = 0
    owner_row = None

    for meta in CLUB_MASTERS_CATALOG:
        sid = meta["id"]
        gross_rub = round(service_gross_by_staff.get(sid, 0.0))
        pct_float = business_rules.salary_percent(sid)
        pct_int = int(round(pct_float * 100))
        salary_rub = round(gross_rub * pct_float)
        is_owner = (sid == business_rules.OWNER_STAFF_ID)
        conf = confirmations.get(sid)
        row = {
            "staff_id": sid,
            "name": meta["name"],
            "rank": meta["rank"],
            "is_owner": is_owner,
            "gross": gross_rub,
            "percent": pct_int,
            "salary": salary_rub,
            "payout_confirmed": bool(conf),
            "payout_confirmed_at": conf["confirmed_at"] if conf else None,
            "payout_confirmed_amount": conf["amount_rub"] if conf else None,
        }
        masters_rows.append(row)
        if is_owner:
            owner_row = row
        else:
            hired_gross_total += gross_rub
            hired_salary_total += salary_rub

    return {
        "start": start_iso,
        "end": end_iso,
        "total_revenue": round(total_revenue),
        "service_revenue": round(category_totals.get("service", 0.0)),
        "goods_revenue": round(category_totals.get("goods_transaction", 0.0)),
        "abonement_revenue": round(category_totals.get("loyalty_abonement", 0.0)),
        "certificate_revenue": round(category_totals.get("loyalty_certificate", 0.0)),
        "unassigned_service_gross": round(unassigned_service_gross),
        "masters": masters_rows,
        "by_staff_id": {r["staff_id"]: r for r in masters_rows},
        "owner_personal": owner_row,
        "hired_gross_total": hired_gross_total,
        "hired_salary_total": hired_salary_total,
        "records_in_window": recs,
        "txs_in_window": txs,
        "service_issue": service_issue,
    }


def owner_income(fin: dict, admins: list, today_iso: str) -> dict:
    """Owner-only breakdown of service payments after team accruals (RUB)."""
    through = min(today_iso, fin["end"])
    if through < fin["start"]:
        return {"status": "future"}
    issue = fin.get("service_issue")
    if issue:
        return {"status": issue}
    if fin["unassigned_service_gross"]:
        return {"status": "unassigned"}
    owner = fin.get("owner_personal")
    if (not owner or not owner.get("is_owner") or owner["staff_id"] != business_rules.OWNER_STAFF_ID
            or owner["percent"] != 100 or owner["salary"] != owner["gross"]):
        return {"status": "incomplete"}
    own = owner["gross"]
    team = fin["hired_gross_total"]
    if own + team != fin["service_revenue"]:
        return {"status": "incomplete"}
    if len({row["staff_id"] for row in admins}) != len(admins):
        return {"status": "admins"}
    # The owner's work is already in service_revenue. Payout confirmations
    # settle accruals and must not reduce earnings a second time.
    remainder = team - fin["hired_salary_total"] - sum(row["salary"] for row in admins)
    return {"status": "ok", "through": through, "own": own, "from_team": remainder,
            "total": own + remainder}


# ═══════════════════════════════════════════════════════════════════════════════
#  Вспомогательные функции истории клиента и VAPID
# ═══════════════════════════════════════════════════════════════════════════════

def derive_vapid_public_key_b64url(private_key_raw: str) -> str:
    """Извлекает публичный VAPID-ключ (uncompressed P-256, 65 байт, base64url без '=')
    напрямую из серверного приватного VAPID-ключа (путь к .pem-файлу, PEM-текст или raw base64url)."""
    import os as _os
    explicit = (getattr(config, "WEBPUSH_VAPID_PUBLIC_KEY", None) or "").strip()
    if explicit:
        return explicit
    raw = (private_key_raw or "").strip()
    if not raw:
        default_pem = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "vapid_private.pem")
        if _os.path.isfile(default_pem):
            raw = default_pem
    if not raw:
        return ""
    if "BEGIN" not in raw and ("\n" not in raw) and _os.path.isfile(raw):
        try:
            with open(raw, "r", encoding="utf-8") as vf:
                raw = vf.read().strip()
        except Exception as read_exc:
            logger.error("Failed reading VAPID PEM file %s: %s", raw, read_exc)
            return ""
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        if "BEGIN" in raw:
            priv = serialization.load_pem_private_key(raw.encode("utf-8"), password=None)
        else:
            pad = "=" * ((4 - len(raw) % 4) % 4)
            der_or_raw = base64.urlsafe_b64decode(raw + pad)
            if len(der_or_raw) == 32:
                priv_int = int.from_bytes(der_or_raw, "big")
                priv = ec.derive_private_key(priv_int, ec.SECP256R1())
            else:
                priv = serialization.load_der_private_key(der_or_raw, password=None)
        pub_bytes = priv.public_key().public_bytes(
            encoding=serialization.Encoding.X962,
            format=serialization.PublicFormat.UncompressedPoint,
        )
        return base64.urlsafe_b64encode(pub_bytes).rstrip(b"=").decode("ascii")
    except ImportError:
        try:
            import subprocess
            if "BEGIN" in raw:
                proc = subprocess.run(
                    ["/usr/bin/openssl", "pkey", "-pubout", "-outform", "DER"],
                    input=raw.encode("utf-8"),
                    capture_output=True,
                    timeout=3,
                    check=True,
                )
                der_pub = proc.stdout
                if len(der_pub) >= 65 and der_pub[-65] == 0x04:
                    return base64.urlsafe_b64encode(der_pub[-65:]).rstrip(b"=").decode("ascii")
        except Exception as sub_exc:
            logger.error("openssl vapid derive fallback failed: %s", sub_exc)
        return ""
    except Exception as exc:
        logger.error("derive_vapid_public_key_b64url failed: %s", exc)
        return ""


_VISIT_ATMOSPHERE_VALUES = ("normal", "quiet", "talk")
_VISIT_ATMOSPHERE_TAG_RE = re.compile(
    r"\s*\[Атмосфера:\s*(в тишине|открыт к беседе|по настроению)\]\s*",
    re.IGNORECASE,
)


def parse_visit_atmosphere_comment(comment: Any) -> str:
    m = _VISIT_ATMOSPHERE_TAG_RE.search(str(comment or ""))
    if not m:
        return ""
    raw = m.group(1).strip().lower()
    if raw == "в тишине":
        return "quiet"
    if raw == "открыт к беседе":
        return "talk"
    if raw == "по настроению":
        return "normal"
    return ""


def apply_visit_atmosphere_comment(comment: Any, atmosphere: str) -> str:
    stripped = _VISIT_ATMOSPHERE_TAG_RE.sub(" ", str(comment or ""))
    base = re.sub(r"[ \t]{2,}", " ", stripped).strip()
    mood = str(atmosphere or "").strip().lower()
    tag = ""
    if mood == "quiet":
        tag = "[Атмосфера: в тишине]"
    elif mood == "talk":
        tag = "[Атмосфера: открыт к беседе]"
    if tag and base:
        return f"{tag} {base}"
    return tag or base


def resolve_record_atmosphere(rec: dict, db_map: dict[int, str] | None = None) -> str:
    if not isinstance(rec, dict):
        return "normal"
    raw_id = rec.get("id") if rec.get("id") is not None else rec.get("record_id")
    try:
        rid = int(raw_id) if raw_id is not None else 0
    except (TypeError, ValueError):
        rid = 0
    if rid > 0:
        if db_map is not None:
            if rid in db_map and db_map[rid] in _VISIT_ATMOSPHERE_VALUES:
                return db_map[rid]
        elif hasattr(database, "get_visit_atmosphere"):
            with contextlib.suppress(Exception):
                stored = database.get_visit_atmosphere(rid, company_id=CLUB_COMPANY_ID)
                if stored in _VISIT_ATMOSPHERE_VALUES:
                    return stored
    parsed = parse_visit_atmosphere_comment(rec.get("comment") or "")
    return parsed if parsed in _VISIT_ATMOSPHERE_VALUES else "normal"


def summarize_client_records(records: list[dict], *, now_dt: datetime | None = None) -> dict:
    """Формирует предстоящие визиты, полную историю (от новых к старым) и счётчик
    завершённых визитов.
    Правило раздела 4 ТЗ:
    - Будущие и отменённые записи в счётчик завершённых визитов НЕ входят.
    - 0–1 завершённый визит → 'Новенький', начиная со 2-го → 'Постоянник'."""
    cur = now_dt.astimezone(MOSCOW_TZ) if now_dt else now_moscow()
    completed_count = 0
    upcoming: list[dict] = []
    history: list[dict] = []

    sorted_recs = sorted(
        [r for r in (records or []) if isinstance(r, dict) and not r.get("deleted") and not _is_gift_or_tech_record(r)],
        key=lambda r: str(r.get("datetime") or r.get("date") or ""),
        reverse=True,
    )
    db_atmo_map: dict[int, str] = {}
    if hasattr(database, "get_visit_atmospheres"):
        with contextlib.suppress(Exception):
            db_atmo_map = database.get_visit_atmospheres(
                [r.get("id") for r in sorted_recs if r.get("id") is not None],
                company_id=CLUB_COMPANY_ID,
            )
    db_addons_map: dict[int, set[int]] = {}
    if hasattr(database, "get_repeat_visit_addons_map"):
        with contextlib.suppress(Exception):
            db_addons_map = database.get_repeat_visit_addons_map(
                [r.get("id") for r in sorted_recs if r.get("id") is not None],
                company_id=CLUB_COMPANY_ID,
            )

    for rec in sorted_recs:
        dt_msk = _parse_record_msk(rec)
        if not dt_msk:
            continue
        att = rec.get("attendance")
        v_att = rec.get("visit_attendance")
        is_cancelled = (att == -1 or v_att == -1)
        is_attended = (att == 1 or v_att == 1) and not is_cancelled
        is_future = dt_msk > cur

        sid = rec.get("staff_id") or ((rec.get("staff") or {}).get("id") if isinstance(rec.get("staff"), dict) else None)
        try:
            sid_int = int(sid) if sid is not None else None
        except (TypeError, ValueError):
            sid_int = None
        master_meta = CLUB_MASTER_BY_ID.get(sid_int or -1)
        staff_obj = rec.get("staff") if isinstance(rec.get("staff"), dict) else {}
        master_name = (
            (master_meta["name"] if master_meta else "")
            or str(staff_obj.get("name") or "").strip()
            or "Мастер"
        )

        services_out = []
        service_ids = []
        total_cost = 0
        for s in (rec.get("services") or []):
            if not isinstance(s, dict):
                continue
            s_id = s.get("id")
            if s_id is not None:
                try:
                    service_ids.append(int(s_id))
                except (TypeError, ValueError):
                    pass
            try:
                c_val = round(float(s.get("cost") if s.get("cost") is not None else (s.get("price_min") or 0)))
            except (TypeError, ValueError):
                c_val = 0
            try:
                fc_val = round(float(s.get("first_cost") if s.get("first_cost") is not None else c_val))
            except (TypeError, ValueError):
                fc_val = c_val
            amt = int(s.get("amount") or 1)
            total_cost += c_val * max(1, amt)
            services_out.append({
                "id": s_id,
                "title": str(s.get("title") or "Услуга").strip(),
                "cost": c_val,
                "first_cost": fc_val,
                "discount": s.get("discount") or 0,
                "amount": amt,
            })

        try:
            dur_sec = int(rec.get("seance_length") or rec.get("length") or 3600)
        except (TypeError, ValueError):
            dur_sec = 3600

        try:
            rec_id_int = int(rec.get("id") or 0)
        except (TypeError, ValueError):
            rec_id_int = 0
        addon_set = db_addons_map.get(rec_id_int) or set()
        repeat_services_out = [
            s for s in services_out
            if s.get("id") is None or int(s["id"]) not in addon_set
        ]
        if not repeat_services_out:
            repeat_services_out = services_out
        repeat_service_ids = [
            int(s["id"]) for s in repeat_services_out if s.get("id") is not None
        ]

        item = {
            "record_id": rec.get("id"),
            "datetime": dt_msk.strftime("%Y-%m-%d %H:%M:%S"),
            "date": dt_msk.strftime("%Y-%m-%d"),
            "time": dt_msk.strftime("%H:%M"),
            "end_time": (dt_msk + timedelta(seconds=max(60, dur_sec))).strftime("%H:%M"),
            "duration_min": max(5, round(dur_sec / 60)),
            "staff_id": sid_int,
            "master_name": master_name,
            "master_rank": master_meta["rank"] if master_meta else str(staff_obj.get("specialization") or ""),
            "master_photo": master_meta["photo"] if master_meta else "",
            "master_initials": master_meta["initials"] if master_meta else master_name[:2].upper(),
            "services": services_out,
            "service_ids": service_ids,
            "repeat_services": repeat_services_out,
            "repeat_service_ids": repeat_service_ids,
            "one_time_addon_ids": sorted(addon_set),
            "total_cost": total_cost,
            "status": (
                "cancelled" if is_cancelled
                else ("upcoming" if is_future else ("completed" if is_attended else "past"))
            ),
            "atmosphere": resolve_record_atmosphere(rec, db_atmo_map),
            "can_repeat": bool(sid_int in CLUB_MASTER_BY_ID and repeat_service_ids),
        }

        if is_future and not is_cancelled:
            upcoming.append(item)
        else:
            if is_attended and not is_future:
                completed_count += 1
            history.append(item)

    upcoming.sort(key=lambda x: x["datetime"])
    status_code = "regular" if completed_count >= 2 else "new"
    status_label = "Постоянник" if completed_count >= 2 else "Новенький"
    return {
        "completed_visits": completed_count,
        "status_code": status_code,
        "status_label": status_label,
        "upcoming": upcoming,
        "history": history,
    }


def _booking_name_for_phone(yc, phone: str) -> str:
    """Return a single unambiguous name for a validated full number, never partial matches."""
    for query in (phone[1:], phone):
        data = yc._post(f"company/{CLUB_COMPANY_ID}/clients/search", {
            "fields": ["id", "name", "phone"],
            "filters": [{"type": "quick_search", "state": {"value": query}}],
            "page": 1, "page_size": 20,
        })
        if data.get("success") is False or not isinstance(data.get("data"), list):
            raise ValueError("Client search unavailable")
        matches = [row for row in data["data"] if isinstance(row, dict)
                   and _normalize_phone_digits(row.get("phone")) == phone]
        if not matches:
            continue
        if len(matches) != 1 or len(data["data"]) == 20:
            return ""
        card = matches[0]
        name = " ".join(str(card.get("name") or "").split())
        if len(name) < 2 or not card.get("id"):
            return ""
        return name[:80]
    return ""


_CLIENT_CARDS_CACHE: dict[tuple[int, str], tuple[float, int, dict, list[int]]] = {}
_CLIENT_CARDS_LOCK = Lock()
_CLIENT_CARDS_TTL = 300.0


def _resolve_yc_client_cards(yc, phone: str) -> tuple[int | None, dict | None, list[int]]:
    """Находит все карточки гостя в YClients филиала 503759 по последним 10 цифрам телефона
    (включая возможные дубли карточек с форматами 8... / +7...)."""
    pkey = _phone_key(phone)
    if not pkey:
        return None, None, []
    cache_key = (id(yc), pkey)
    now_ts = time.monotonic()
    with _CLIENT_CARDS_LOCK:
        hit = _CLIENT_CARDS_CACHE.get(cache_key)
        if hit and (now_ts - hit[0]) < _CLIENT_CARDS_TTL:
            return hit[1], hit[2], list(hit[3])
    cards: list[dict] = []
    if hasattr(yc, "find_all_clients_by_phone"):
        raw_cards = yc.find_all_clients_by_phone(phone) or []
        for c in raw_cards:
            if isinstance(c, dict) and c.get("id"):
                if _phone_key(c.get("phone") or phone) == pkey or not c.get("phone"):
                    cards.append(c)
    elif hasattr(yc, "find_client_by_phone"):
        found = yc.find_client_by_phone(phone)
        if isinstance(found, dict) and found.get("id"):
            if _phone_key(found.get("phone") or phone) == pkey or not found.get("phone"):
                cards.append(found)
    if not cards:
        return None, None, []

    primary = cards[0]
    for c in cards:
        if (c.get("name") or "").strip() and not (primary.get("name") or "").strip():
            primary = c
            break
    all_ids: list[int] = []
    for c in cards:
        cid = int(c["id"])
        if cid not in all_ids:
            all_ids.append(cid)
    with _CLIENT_CARDS_LOCK:
        if len(_CLIENT_CARDS_CACHE) > 512:
            _CLIENT_CARDS_CACHE.clear()
        _CLIENT_CARDS_CACHE[cache_key] = (time.monotonic(), int(primary["id"]), primary, list(all_ids))
    return int(primary["id"]), primary, all_ids


def _find_yc_client_id(yc, phone: str) -> tuple[int | None, dict | None]:
    primary_id, primary_card, _ = _resolve_yc_client_cards(yc, phone)
    return primary_id, primary_card


def _fetch_merged_client_records(
    yc,
    client_ids: list[int],
    *,
    max_pages: int = 50,
    raise_on_error: bool = True,
) -> list[dict]:
    """Собирает и дедуплицирует записи по всем карточкам одного телефона в YClients."""
    merged: list[dict] = []
    seen_rids: set[int] = set()
    if len(client_ids) > 1:
        def _load_one(cid_val: int):
            return yc.get_all_client_records(int(cid_val), max_pages, raise_on_error) or []
        with ThreadPoolExecutor(max_workers=min(4, len(client_ids))) as pool:
            batches = list(pool.map(_load_one, client_ids))
    else:
        batches = [yc.get_all_client_records(int(cid), max_pages, raise_on_error) or [] for cid in client_ids]
    for recs in batches:
        for r in recs:
            if not isinstance(r, dict):
                continue
            rid = r.get("id")
            if rid is not None:
                try:
                    rid_int = int(rid)
                except (TypeError, ValueError):
                    rid_int = None
                if rid_int is not None:
                    if rid_int in seen_rids:
                        continue
                    seen_rids.add(rid_int)
            merged.append(r)
    merged.sort(key=lambda r: str(r.get("datetime") or r.get("date") or ""), reverse=True)
    return merged


# ═══════════════════════════════════════════════════════════════════════════════
#  Фабрика и регистрация HTTP-обработчиков /api/club/*
# ═══════════════════════════════════════════════════════════════════════════════

def _club_rows(response: dict) -> list:
    if not response.get("success") or not isinstance(response.get("data"), list):
        raise CRMUnavailableError()
    return response["data"]


def _master_ratings(yc) -> dict:
    """Ориентируемся на рейтинг и видимость в форме онлайн-записи."""
    ratings = {}
    for row in _club_rows(yc._get(f"book_staff/{CLUB_COMPANY_ID}")):
        sid = int(row["id"])
        if (sid not in CLUB_MASTER_BY_ID or not int(row.get("show_rating") or 0)
                or int(row.get("hidden") or 0) or int(row.get("fired") or 0)):
            continue
        rating = float(row.get("rating") or 0)
        count = max(0, int(row.get("comments_count") or 0))
        ratings[sid] = {"rating": rating if 0 < rating <= 5 else None, "ratings_count": count}
    return ratings


def _master_reviews(yc, staff_id: int, count: int) -> list:
    """Только текстовые отзывы выбранного мастера. Не кэшируем исходные данные гостей."""
    reviews = []
    seen = set()
    batch = 100
    for start in range(0, count, batch):
        rows = _club_rows(yc._get(f"comments/{CLUB_COMPANY_ID}/", {
            "staff_id": staff_id, "page": start // batch + 1, "count": batch,
        }))
        for row in rows:
            if (str(row.get("salon_id")) != str(CLUB_COMPANY_ID)
                    or str(row.get("master_id")) != str(staff_id) or str(row.get("type")) != "1"
                    or any(str(row.get(k, 1)).lower() not in ("1", "true")
                           for k in ("is_public", "is_published", "is_visible"))
                    or str(row.get("is_deleted", 0)).lower() not in ("0", "false")):
                continue
            review_id = row.get("id")
            if not review_id or review_id in seen:
                continue
            seen.add(review_id)
            text = unescape(str(row.get("text") or "")).strip()
            if not text:
                continue
            text = re.sub(r"(?i)\b[\w.+-]+@[\w.-]+\.\w+\b|(?<!\w)@[\w.]+", "[контакт скрыт]", text)
            text = re.sub(r"\+?\d(?:[\s().-]*\d){9,}", "[телефон скрыт]", text)
            raw_date = str(row.get("date") or "")
            if raw_date.isdigit() and len(raw_date) <= 10:
                raw_date = datetime.fromtimestamp(int(raw_date), MOSCOW_TZ).date().isoformat()
            score = str(row.get("rating"))
            reviews.append({
                "date": raw_date[:10] if _DATE_RE.fullmatch(raw_date[:10]) else "",
                "rating": int(score) if score in ("1", "2", "3", "4", "5") else None,
                "text": text,
            })
        if len(rows) < batch:
            break
    return sorted(reviews, key=lambda item: item["date"], reverse=True)



# The website signs only verified YCLIENTS receipts. No contact details, ad
# platform credentials or guest session tokens are accepted on this route.
_SITE_VERIFY_KEY = bytes.fromhex("b47667f43391e71668e0ad1a4101bec7df93df6130bfb380a2636011a45d6d89")

def _site_receipt(data, now):
    if not isinstance(data,dict) or set(data)!={"receipt","signature"}:
        return None
    receipt,signature=data["receipt"],data["signature"]
    if not isinstance(receipt,str) or not isinstance(signature,str):
        return None
    if not re.fullmatch(r's1:503759:(vk|direct):[1-9][0-9]{0,18}:[1-9][0-9]{0,18}:[0-9]{4}-[0-9]{2}-[0-9]{2}:[0-9]{10}',receipt):
        return None
    if not re.fullmatch('[0-9a-f]{128}',signature):
        return None
    _,_,source,ad,record,day,stamp=receipt.split(':')
    if abs(now-int(stamp))>300:
        return None
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(_SITE_VERIFY_KEY).verify(bytes.fromhex(signature),receipt.encode('ascii'))
        date.fromisoformat(day)
    except Exception:
        return None
    return source,record,day,ad,'site'


async def _ad_receipt_handler(request):
    if request.content_length is None or request.content_length>512 or request.content_type!='application/json':
        return _json_response({'ok':False},status=400)
    try:
        data=await request.json()
    except Exception:
        return _json_response({'ok':False},status=400)
    proof=_site_receipt(data,time.time())
    if not proof:
        return _json_response({'ok':False},status=403)
    try:
        import ad_performance
        ok=await asyncio.to_thread(ad_performance.remember_source,*proof)
    except Exception:
        ok=False
    return _json_response({'ok':bool(ok)},status=200 if ok else 503)


def register_club_routes(
    web_app: web.Application,
    *,
    yc,
    verify_init_data_fn: Callable[[str], dict | None] | None = None,
    vapid_private_key: str = "",
    save_push_fn: Callable[..., bool] | None = None,
    delete_push_fn: Callable[[str], Any] | None = None,
    push_db_fn: Callable[[], sqlite3.Connection] | None = None,
    send_push_fn: Callable[..., Any] | None = None,
    send_admin_push_fn: Callable[..., Any] | None = None,
    client_push_fn: Callable[..., Any] | None = None,
    on_record_event_fn: Callable[..., Any] | None = None,
    get_payment_poller_fn: Callable[[], Any] | None = None,
    get_sub_poller_fn: Callable[[], Any] | None = None,
    now_fn: Callable[[], datetime] = now_moscow,
) -> None:
    """Монтирует все эндпоинты `/api/club/*` и `/api/yookassa/webhook` в `web_app`."""
    if hasattr(database, "ensure_club_masters_seeded"):
        with contextlib.suppress(Exception):
            database.ensure_club_masters_seeded(CLUB_MASTERS_CATALOG)
    if hasattr(database, "upsert_salon_admin_contact"):
        with contextlib.suppress(Exception):
            database.upsert_salon_admin_contact(
                phone="79280144356",
                label="Виктория",
                yclients_staff_id=int(getattr(business_rules, "ADMIN_STAFF_ID", 6047940)),
                shift_rate_rub=int(getattr(business_rules, "ADMIN_SHIFT_RATE_RUB", 2500)),
                seed_only=True,
            )

    import club_security as guard
    guard.install(database)
    import app_consent as consent
    consent.install(database)
    import haircut_reminders as haircuts
    haircuts.install(database)
    import app_unlock as unlock
    unlock.install(database)
    import gift_shop as gifts
    gifts.install()
    import owner_growth as growth
    growth.install()
    import maya_offers as offers
    web_app.router.add_post("/api/maya-answer",offers.hook)
    import max_login
    max_gate = max_login.MaxLogin(max_login.settings(), _json_response)
    max_starts = {}
    if max_gate.config:
        web_app.router.add_post("/api/maya-max-login", max_gate.hook)
    if hasattr(web_app, "cleanup_ctx"):
        web_app.cleanup_ctx.append(gifts.lifetime)
        if client_push_fn:
            web_app.cleanup_ctx.append(haircuts.lifetime(database, yc, push_db_fn, client_push_fn, now_fn))

    async def _owner_alert():
        if not send_push_fn or not push_db_fn:
            return
        try:
            sid = business_rules.OWNER_STAFF_ID
            endpoints = await asyncio.to_thread(master_maya._eligible, push_db_fn, sid)
            for endpoint in endpoints:
                await send_push_fn({"staff_id": sid}, title="Безопасность · Мужская Эстетика",
                    body="Новый вход сотрудника. Проверьте устройства в кабинете.",
                    tag="me-access", url="/app/?tab=security", data={"event":"security.login"},
                    only_endpoint=endpoint)
        except Exception:
            logger.warning("Security notification unavailable")

    def _resolve_ident(request: web.Request, body: dict, *, entry=False, push_ticket=False) -> dict | None:
        ident = resolve_club_identity(request, body, verify_init_data_fn=verify_init_data_fn,
                                      yc=yc, consent_reader=consent.status,
                                      consent_only=entry and ("decision" in body or body.get("only_consents") is True))
        if ident and ident["role"] == "pending" and not entry:
            raise consent.Pending
        if ident and ident.get("role") in guard.STAFF:
            status = guard.observe(database, ident, body.get("device_class") or request.headers.get("User-Agent", ""))
            if status == "blocked":
                return None
            if status == "login":
                asyncio.create_task(_owner_alert())
        if ident and not entry and not push_ticket:
            unlock.require(database, ident, body)
        return ident

    def _fire_record_event(kind: str, record_id: Any, snapshot: dict | None = None) -> None:
        if not on_record_event_fn or not record_id:
            return
        try:
            rid = int(record_id)
            if rid > 0:
                asyncio.create_task(on_record_event_fn(kind, rid, snapshot))
        except Exception as exc:
            logger.debug("_fire_record_event skipped: %s", exc)

    def _ensure_push_session_col():
        if not push_db_fn:
            return
        try:
            with contextlib.closing(push_db_fn()) as conn:
                try:
                    conn.execute("ALTER TABLE master_push_subscriptions ADD COLUMN session_token TEXT")
                    conn.commit()
                except sqlite3.OperationalError:
                    pass
        except Exception:
            pass

    def _unbind_push(endpoint: str = "", session_token: str = ""):
        if endpoint.startswith("fcm:"):
            endpoint = ""
        if endpoint and delete_push_fn:
            try:
                delete_push_fn(endpoint)
            except Exception as exc:
                logger.warning("delete_push_fn failed: %s", exc)
        if push_db_fn and (endpoint or session_token):
            _ensure_push_session_col()
            try:
                with contextlib.closing(push_db_fn()) as conn:
                    if endpoint and session_token:
                        conn.execute(
                            "DELETE FROM master_push_subscriptions WHERE endpoint = ? OR session_token = ?",
                            (endpoint, session_token),
                        )
                    elif endpoint:
                        conn.execute(
                            "DELETE FROM master_push_subscriptions WHERE endpoint = ?",
                            (endpoint,),
                        )
                    elif session_token:
                        conn.execute(
                            "DELETE FROM master_push_subscriptions WHERE session_token = ?",
                            (session_token,),
                        )
                    conn.commit()
            except Exception as exc:
                logger.warning("push unbind failed: %s", exc)

    # ─── 1. ВХОД (login, poll, me, logout) ──────────────────────────────────

    async def login_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err

        mode = str(body.get("mode") or "telegram").strip().lower()
        client_ip = (
            (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            or getattr(request, "remote", "")
            or "local"
        )

        if mode == "max_status":
            return _json_response({"ok": True, "max_enabled": bool(max_gate.config)})
        if mode == "max_start":
            if not _club_rate_ok(max_starts, client_ip, 30, 60):
                return _json_response({"ok": False, "error": "rate_limited"}, 429)
            return max_gate.start(body)

        # ── Прямой вход / подтверждение по номеру телефона и SMS-коду YClients ──
        if mode == "phone_start":
            norm = _normalize_phone_digits(str(body.get("phone") or ""))
            if len(norm) != 11 or not norm.startswith("7"):
                return _json_response(
                    {"ok": False, "error": "bad_phone", "message": "Введите корректный российский номер (+7 9XX XXX-XX-XX)."},
                    status=400,
                )
            if not _club_rate_ok(_PHONE_SEND_HITS, f"ip:{client_ip}", 8) or not _club_rate_ok(_PHONE_SEND_HITS, f"ph:{norm}", 4):
                return _json_response(
                    {"ok": False, "error": "rate_limited", "message": "Код уже отправлялся недавно. Подождите пару минут или войдите через Telegram."},
                    status=429,
                )
            sent_ok, err_msg = await asyncio.to_thread(_yc_send_phone_code_sync, yc, norm)
            if not sent_ok:
                return _json_response(
                    {"ok": False, "error": "sms_send_failed", "message": err_msg},
                    status=400,
                )
            return _json_response({
                "ok": True,
                "mode": "phone_start",
                "mask": _mask_phone(norm),
            })

        if mode in ("phone_verify", "phone_link"):
            norm = _normalize_phone_digits(str(body.get("phone") or ""))
            code = "".join(ch for ch in str(body.get("code") or "") if ch.isdigit())
            if len(norm) != 11 or not norm.startswith("7") or len(code) < 4:
                return _json_response(
                    {"ok": False, "error": "bad_input", "message": "Проверьте номер телефона и 4-значный код из сообщения."},
                    status=400,
                )
            if not _club_rate_ok(_PHONE_CHECK_HITS, f"chk:{norm}", 6):
                return _json_response(
                    {"ok": False, "error": "rate_limited", "message": "Слишком много попыток ввода кода. Подождите несколько минут."},
                    status=429,
                )
            ident_existing = None
            if mode == "phone_link":
                ident_existing = _resolve_ident(request, body)
                if not ident_existing:
                    return _json_response(
                        {"ok": False, "error": "unauthorized", "message": "Сессия истекла. Войдите заново."},
                        status=401,
                    )

            ver_ok, yc_auth_name, ver_err = await asyncio.to_thread(_yc_verify_phone_code_sync, yc, norm, code)
            if not ver_ok:
                msg = "Неверный код подтверждения. Проверьте цифры и попробуйте снова." if ver_err == "wrong_code" else "Не удалось проверить код. Повторите попытку."
                return _json_response({"ok": False, "error": ver_err or "wrong_code", "message": msg}, status=400)

            if mode == "phone_link" and ident_existing:
                try:
                    _, yc_card, _ = await asyncio.to_thread(_resolve_yc_client_cards, yc, norm)
                    yc_card_name = str((yc_card or {}).get("name") or "").strip()
                except Exception:
                    yc_card_name = ""
                target_chat_id = int(ident_existing["chat_id"])
                cid = ident_existing["client_id"] or database.get_or_create_client(target_chat_id)
                cur_client = database.get_client(target_chat_id) or {}
                final_name = cur_client.get("name") or yc_card_name or yc_auth_name or ident_existing["display_name"]
                database.update_client(cid, name=final_name or None, phone=norm)
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(loyalty.lazy_backfill_for_client, cid, norm)
                return _json_response({
                    "ok": True,
                    "mode": "phone_link",
                    "phone_linked": True,
                    "phone_masked": _mask_phone(norm),
                })

            # mode == "phone_verify": прямой вход в приложение по подтверждённому номеру
            ph_hash = pii_crypto.hash_phone(norm)
            matched_client = database.find_client_by_phone(norm)
            target_chat_id: int | None = None
            if matched_client and matched_client.get("telegram_chat_id"):
                target_chat_id = int(matched_client["telegram_chat_id"])
            if not target_chat_id:
                target_chat_id = await asyncio.to_thread(_match_bound_staff_chat_by_phone_sync, yc, norm)
            if not target_chat_id:
                target_chat_id = _synthetic_phone_chat_id(ph_hash)

            cid = database.get_or_create_client(target_chat_id)
            cur_client = database.get_client(target_chat_id) or {}
            # The profile and loyalty history are fetched on /me and /card after entry.
            final_name = cur_client.get("name") or yc_auth_name or "Гость"
            database.update_client(cid, name=final_name, phone=norm)

            is_staff = bool(
                target_chat_id in _founder_ids()
                or database.get_master_by_chat_id(target_chat_id)
            )
            new_token = secrets.token_urlsafe(32)
            database.create_web_session(
                new_token,
                phone_hash=ph_hash,
                chat_id=target_chat_id,
                display_name=final_name,
                subject_kind="staff" if is_staff else "client",
                ttl_days=30,
            )
            return _json_response({
                "ok": True,
                "mode": "phone_verify",
                "token": new_token,
                "phone_linked": True,
                "phone_masked": _mask_phone(norm),
            })

        if mode == "tg_oauth":
            # Веб-авторизация Telegram (oauth.telegram.org) без перехода в чат с ботом
            auth_data = body.get("auth_data")
            if not isinstance(auth_data, dict):
                return _json_response(
                    {"ok": False, "error": "invalid_auth_data", "message": "Некорректные данные авторизации Telegram."},
                    status=400,
                )
            bot_tok = str(
                getattr(config, "TELEGRAM_TOKEN", "")
                or getattr(config, "TELEGRAM_BOT_TOKEN", "")
                or getattr(config, "BOT_TOKEN", "")
            ).strip()
            if not bot_tok:
                return _json_response(
                    {"ok": False, "error": "bot_token_missing", "message": "Токен Telegram-бота не настроен на сервере."},
                    status=503,
                )
            import hashlib as _hl
            import hmac as _hm
            import time as _tm

            got_hash = str(auth_data.get("hash") or "").strip().lower()
            if not got_hash:
                return _json_response(
                    {"ok": False, "error": "missing_hash", "message": "Подпись Telegram отсутствует."},
                    status=401,
                )
            pairs = []
            for k in sorted(auth_data.keys()):
                if k == "hash":
                    continue
                v = auth_data.get(k)
                if v is None:
                    continue
                pairs.append(f"{k}={v}")
            data_check_str = "\n".join(pairs)
            secret_key = _hl.sha256(bot_tok.encode("utf-8")).digest()
            expected_hash = _hm.new(secret_key, data_check_str.encode("utf-8"), _hl.sha256).hexdigest().lower()
            if not _hm.compare_digest(got_hash, expected_hash):
                return _json_response(
                    {"ok": False, "error": "bad_signature", "message": "Подпись Telegram не прошла проверку."},
                    status=401,
                )
            try:
                auth_date = int(auth_data.get("auth_date") or 0)
            except (TypeError, ValueError):
                auth_date = 0
            if auth_date <= 0 or abs(int(_tm.time()) - auth_date) > 86400:
                return _json_response(
                    {"ok": False, "error": "auth_expired", "message": "Сеанс подтверждения Telegram устарел. Повторите вход."},
                    status=401,
                )
            try:
                tg_uid = int(auth_data.get("id") or 0)
            except (TypeError, ValueError):
                tg_uid = 0
            if tg_uid <= 0:
                return _json_response(
                    {"ok": False, "error": "bad_user_id", "message": "Не удалось определить пользователя Telegram."},
                    status=400,
                )

            first_name = str(auth_data.get("first_name") or "").strip()
            last_name = str(auth_data.get("last_name") or "").strip()
            username = str(auth_data.get("username") or "").strip()
            photo_url = str(auth_data.get("photo_url") or "").strip()
            full_name = f"{first_name} {last_name}".strip() or username or "Гость"

            cid = database.get_or_create_client(tg_uid)
            cur_client = database.get_client(tg_uid) or {}
            cur_phone = (cur_client.get("phone") or "").strip()
            cur_name = (cur_client.get("name") or "").strip()

            # Для руководителя и мастеров автоматически подтягиваем телефон из YClients
            is_owner_tg = tg_uid in _founder_ids()
            master_row_tg = database.get_master_by_chat_id(tg_uid)
            staff_sid_tg: int | None = None
            if master_row_tg and master_row_tg.get("yclients_staff_id") and int(master_row_tg.get("is_active", 1) or 0) == 1:
                cand_s = int(master_row_tg["yclients_staff_id"])
                if cand_s in CLUB_MASTER_BY_ID:
                    staff_sid_tg = cand_s
            if is_owner_tg and not staff_sid_tg:
                staff_sid_tg = business_rules.OWNER_STAFF_ID
            if not cur_phone and staff_sid_tg:
                st_ph = await asyncio.to_thread(_autofill_staff_phone_from_yc_sync, yc, int(staff_sid_tg))
                if st_ph:
                    cur_phone = st_ph
                    database.update_client(cid, name=(cur_name or full_name), phone=cur_phone)
            elif not cur_name and full_name:
                database.update_client(cid, name=full_name)

            ph_hash = pii_crypto.hash_phone(cur_phone) if cur_phone else None
            is_staff_tg = bool(is_owner_tg or staff_sid_tg is not None)
            new_token = secrets.token_urlsafe(32)
            database.create_web_session(
                new_token,
                phone_hash=ph_hash,
                chat_id=tg_uid,
                display_name=cur_name or full_name,
                subject_kind="staff" if is_staff_tg else "client",
                tg_first_name=first_name,
                tg_last_name=last_name,
                tg_username=username,
                tg_photo_url=photo_url,
                ttl_days=30,
            )
            opt_nonce = str(body.get("nonce") or "").strip()
            if opt_nonce and _NONCE_RE.fullmatch(opt_nonce):
                with contextlib.suppress(Exception):
                    database.applogin_authorize(opt_nonce, tg_uid, new_token)
            return _json_response({
                "ok": True,
                "mode": "tg_oauth",
                "token": new_token,
                "phone_linked": bool(_phone_key(cur_phone)),
                "phone_masked": _mask_phone(cur_phone),
            })

        raw_nonce = str(body.get("nonce") or "").strip()
        if raw_nonce:
            if not _NONCE_RE.fullmatch(raw_nonce):
                return _json_response(
                    {"ok": False, "error": "bad_nonce", "message": "Некорректный токен входа."},
                    status=400,
                )
            nonce = raw_nonce
        else:
            nonce = secrets.token_urlsafe(24)
        database.applogin_create(nonce)
        import urllib.parse as _up
        bot_tok_raw = str(
            getattr(config, "TELEGRAM_TOKEN", "")
            or getattr(config, "TELEGRAM_BOT_TOKEN", "")
            or getattr(config, "BOT_TOKEN", "")
        ).strip()
        bot_id_str = bot_tok_raw.split(":", 1)[0] if ":" in bot_tok_raw else ""
        tg_oauth_url = ""
        if bot_id_str.isdigit():
            ret_url = f"https://malesthetic.pro/app/?tg_nonce={nonce}"
            tg_oauth_url = (
                f"https://oauth.telegram.org/auth?bot_id={bot_id_str}"
                f"&origin={_up.quote('https://malesthetic.pro', safe='')}"
                f"&embed=0&request_access=write"
                f"&return_to={_up.quote(ret_url, safe='')}"
            )
        yandex_ready = bool(
            getattr(config, "YANDEX_LOGIN_ENABLED", False)
            and str(getattr(config, "YANDEX_CLIENT_ID", "") or "").strip()
            and str(getattr(config, "YANDEX_CLIENT_SECRET", "") or "").strip()
        )
        return _json_response({
            "ok": True,
            "nonce": nonce,
            "bot_username": BOT_USERNAME,
            "bot_id": bot_id_str,
            "tg_oauth_url": tg_oauth_url,
            "yandex_enabled": yandex_ready,
            "deep_link": f"https://t.me/{BOT_USERNAME}?start=app_{nonce}",
            "tg_link": f"tg://resolve?domain={BOT_USERNAME}&start=app_{nonce}",
            "expires_in": 600,
        })

    async def poll_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        nonce = str(body.get("nonce") or "").strip()
        if not _NONCE_RE.fullmatch(nonce):
            return _json_response({"ok": False, "status": "expired", "error": "bad_nonce"}, status=400)
        if nonce.startswith("mx_"):
            return await max_gate.poll(nonce, body)
        res = database.applogin_poll(nonce)
        if res.get("status") == "ready":
            return _json_response({
                "ok": True,
                "status": "ready",
                "token": res["token"],
            })
        return _json_response({
            "ok": True,
            "status": res.get("status") or "expired",
        })

    async def me_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body, entry=True)
        if not ident:
            return _json_response(
                {"ok": False, "error": "unauthorized", "message": "Сессия истекла. Войдите снова."},
                status=401,
            )
        if "accept_pdn" in body or "accept_marketing" in body:
            return _json_response({"ok": False, "error": "app_update_required",
                "message": "Обновите страницу приложения для выбора согласий."}, status=428)
        if "unlock" in body:
            if (request.method != "POST" or "unlock" in request.query or "decision" in body or
                    "only_consents" in body or not ident["consents"]["ready"]):
                return _json_response({"ok": False, "error": "invalid_operation"}, status=400)
            try:
                out = unlock.operate(database, ident, body)
            except unlock.Invalid:
                return _json_response({"ok": False, "error": "unlock_invalid",
                    "message": "Подтверждение недействительно. Повторите попытку."}, status=409)
            return _json_response({"ok": True, **out})
        if "decision" in body:
            if ident["consents"]["ready"]:
                unlock.require(database, ident, body)
            if request.method != "POST" or "decision" in request.query:
                return _json_response({"ok": False, "error": "method"}, status=405)
            try:
                revoked_sessions = []
                result = consent.decide(database, ident, body["decision"], revoked_sessions=revoked_sessions, entry=body.get("consent_entry","profile"))
            except consent.Invalid:
                return _json_response({"ok": False, "error": "invalid_consent",
                    "message": "Решение или условия изменились. Проверьте их ещё раз."}, status=409)
            for revoked in revoked_sessions:
                _cancel_android_tickets(revoked)
                _unbind_push(session_token=revoked)
            return _json_response({"ok": True, "consents": result})
        if not ident["consents"]["ready"]:
            if body.get("consent_ui") != 1:
                return _json_response({"ok": False, "error": "consent_required",
                    "message": "Закройте и откройте приложение, чтобы выбрать согласия."}, status=428)
            return _json_response({"ok": True, "consents": ident["consents"]})
        if body.get("only_consents") is True:
            return _json_response({"ok": True, "consents": ident["consents"]})

        lock = unlock.inspect(database, ident, body)
        if lock["locked"]:
            if body.get("unlock_ui") != 1:
                return _json_response({"ok": False, "error": "unlock_required",
                    "message": "Закройте и заново откройте приложение для защищённого входа."}, status=423)
            return _json_response({"ok": True, "consents": ident["consents"], "device_lock":lock})

        # Для мастеров и руководителя автоматически подтягиваем номер из карточки сотрудника YClients, если в БД его ещё нет
        if ident["role"] in ("master", "owner") and not ident["phone_linked"] and ident["staff_id"]:
            st_phone = await asyncio.to_thread(_autofill_staff_phone_from_yc_sync, yc, int(ident["staff_id"]))
            if st_phone:
                cid = ident["client_id"] or database.get_or_create_client(ident["chat_id"])
                database.update_client(cid, name=ident["display_name"] or None, phone=st_phone)
                ident["client_id"] = cid
                ident["phone"] = st_phone
                ident["phone_linked"] = True
                ident["phone_masked"] = _mask_phone(st_phone)

        yc_client_id: int | None = None
        yc_client_ids: list[int] = []
        if ident["phone_linked"]:
            try:
                _me_timeout = 1.5 if ident["role"] in ("owner", "master", "admin") else 3.0
                yc_client_id, yc_card, yc_client_ids = await asyncio.wait_for(
                    asyncio.to_thread(_resolve_yc_client_cards, yc, ident["phone"]),
                    timeout=_me_timeout,
                )
                yc_name = str((yc_card or {}).get("name") or "").strip()
                if yc_name and ident["role"] == "guest":
                    ident["display_name"] = yc_name
                    if ident["client_id"]:
                        try:
                            database.update_client(ident["client_id"], name=yc_name)
                        except Exception:
                            pass
            except Exception as exc:
                logger.warning("me_handler YClients sync skipped: %s", exc)

        master_meta = CLUB_MASTER_BY_ID.get(ident["staff_id"] or -1)
        return _json_response({
            "ok": True,
            "role": ident["role"],
            "staff_id": ident["staff_id"],
            "display_name": ident["display_name"],
            "rank": master_meta["rank"] if master_meta else None,
            "phone_linked": ident["phone_linked"],
            "phone_masked": ident["phone_masked"],
            "yc_client_id": yc_client_id,
            "yc_cards_matched": len(yc_client_ids),
            "consent_given": ident["consent_given"],
            "consents": ident["consents"],
            "device_lock": lock,
            "visit_offer": offers.pass_info(ident,now_fn().astimezone(MOSCOW_TZ)) if ident["role"]=="guest" else None,
            "haircutReminder": haircuts.profile(database, ident["client_id"], now_fn().astimezone(MOSCOW_TZ))
                               if ident["role"] == "guest" else None,
            "invitation": growth.inbox(ident,now_fn().astimezone(MOSCOW_TZ)) if ident["role"]=="guest" else None,
            "released": growth.overview() if ident["role"]=="owner" and master_maya.is_stas(ident["chat_id"]) else 0,
            "maya_work": ident["role"] == "owner" and master_maya.is_stas(ident["chat_id"]),
            "security_access": bool(ident["role"] == "owner" and ident["session_token"] and master_maya.is_stas(ident["chat_id"])),
            "link_phone_url": f"https://t.me/{BOT_USERNAME}?start=linkphone",
            "link_phone_tg": f"tg://resolve?domain={BOT_USERNAME}&start=linkphone",
            "salon": {
                "company_id": CLUB_COMPANY_ID,
                "name": "Мужская Эстетика",
                "address": SALON_ADDRESS,
                "hours": f"{SALON_OPEN_TIME}–{SALON_CLOSE_TIME}",
                "timezone": "Europe/Moscow",
                "currency": "RUB",
                "bot": f"@{BOT_USERNAME}",
                "today": now_fn().astimezone(MOSCOW_TZ).date().isoformat(),
            },
        })

    async def logout_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        token = _extract_session_token(request, body)
        endpoint = str(body.get("endpoint") or "").strip()
        if token:
            _cancel_android_tickets(token)
            database.revoke_web_session(token)
            _unbind_push(session_token=token)
        return _json_response({"ok": True, "logged_out": True})

    # ─── 2. ЗАПИСЬ ГОСТЯ (masters, services, dates, slots, book, move, cancel) ─

    # Один снимок рейтингов и по одному списку на мастера. Только в памяти этого филиала.
    review_cache = {}
    review_locks = {k: asyncio.Lock() for k in (0, *CLUB_MASTER_IDS)}

    async def cached_reviews(key, fetch, *args):
        async with review_locks[key]:
            expires, params, value = review_cache.get(key, (0, (), None))
            if expires <= time.monotonic() or params != args:
                value = await asyncio.to_thread(fetch, yc, *args)
                review_cache[key] = (time.monotonic() + 300, args, value)
            return value

    async def masters_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err is not None:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        with_reviews = "reviews_staff_id" in body
        if with_reviews:
            try:
                sid = int(str(body["reviews_staff_id"]))
                page = int(str(body.get("page", 1)))
            except ValueError:
                sid = page = 0
            if sid not in CLUB_MASTER_BY_ID or page < 1 or page > 10000:
                return _json_response({"ok": False, "error": "invalid_reviews_request"}, status=400)

        try:
            # Не задерживаем каталог на весь сетевой таймаут при сбое YCLIENTS.
            ratings = await asyncio.wait_for(cached_reviews(0, _master_ratings), timeout=2.5)
            if with_reviews:
                if sid not in ratings:
                    return _json_response({"ok": False, "error": "reviews_hidden"}, status=404)
                profile = ratings[sid]
                items = await cached_reviews(sid, _master_reviews, sid, profile["ratings_count"])
                size = 10
                start = (page - 1) * size
                return _json_response({
                    "ok": True, "staff_id": sid, **profile, "total": len(items),
                    "reviews": items[start:start + size], "has_more": start + size < len(items),
                })
        except Exception as exc:
            logger.warning("YClients master reviews unavailable: %s", type(exc).__name__)
            if with_reviews:
                return _json_response({"ok": False, "error": "reviews_unavailable"}, status=502)
            ratings = None  # Каталог и запись работают независимо от отзывов.

        masters_out = []
        for m in CLUB_MASTERS_CATALOG:
            masters_out.append({
                "id": m["id"],
                "slug": m["slug"],
                "name": m["name"],
                "rank": m["rank"],
                "tier": m["tier"],
                "initials": m["initials"],
                "photo": m["photo"],
                "reviews_enabled": ratings is None or m["id"] in ratings,
                **((ratings or {}).get(m["id"], {})),
            })
        return _json_response({"ok": True, "company_id": CLUB_COMPANY_ID, "masters": masters_out})

    def _parse_service_ids(raw: Any) -> list[int]:
        if isinstance(raw, (list, tuple)):
            items = raw
        elif raw is None:
            items = []
        else:
            items = str(raw).split(",")
        out = []
        for x in items:
            s = str(x).strip()
            if s.isdigit() and int(s) > 0 and int(s) not in out:
                out.append(int(s))
        return out

    async def services_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        try:
            staff_id = int(body.get("staff_id") or 0)
        except (TypeError, ValueError):
            staff_id = 0
        if staff_id not in CLUB_MASTER_BY_ID:
            return _json_response(
                {"ok": False, "error": "bad_staff", "message": "Выберите мастера филиала."},
                status=400,
            )
        rows = await asyncio.to_thread(yc.get_services, staff_id)
        if rows and isinstance(rows[0], dict) and rows[0].get("error"):
            return _json_response(
                {"ok": False, "error": "crm_unavailable", "message": "Не удалось загрузить услуги из YClients."},
                status=502,
            )
        services_out = []
        for s in (rows or []):
            if not isinstance(s, dict) or not s.get("id"):
                continue
            title = str(s.get("title") or "").strip()
            if not title or "сертификат" in title.lower() or "абонемент" in title.lower():
                continue
            p_min = round(float(s.get("price_min") or s.get("price_max") or 0))
            p_max = round(float(s.get("price_max") or p_min))
            dur_sec = int(s.get("duration") or s.get("seance_length") or 3600)
            services_out.append({
                "id": int(s["id"]),
                "title": title,
                "price_min": p_min,
                "price_max": p_max,
                "duration_sec": dur_sec,
                "duration_min": max(5, round(dur_sec / 60)),
                "comment": str(s.get("comment") or "").strip(),
            })
        return _json_response({"ok": True, "staff_id": staff_id, "services": services_out})

    def _fetch_available_dates_sync(staff_id: int, service_ids: list[int], today_d: date) -> tuple[list[str], list[str]]:
        date_from = today_d.isoformat()
        date_to = (today_d + timedelta(days=30)).isoformat()

        def _get_book_dates():
            try:
                params: list[tuple[str, Any]] = [
                    ("staff_id", staff_id),
                    ("date_from", date_from),
                    ("date_to", date_to),
                    ("with_seances", 1),
                ]
                for sid in service_ids:
                    params.append(("service_ids[]", sid))
                return yc._get(f"book_dates/{yc.company_id}", params)
            except Exception:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_sched = pool.submit(yc.get_staff_schedule, staff_id, date_from, date_to)
            f_bd = pool.submit(_get_book_dates)
            sched_rows = f_sched.result()
            resp = f_bd.result()

        if sched_rows and isinstance(sched_rows[0], dict) and sched_rows[0].get("error"):
            raise CRMUnavailableError(str(sched_rows[0]["error"]))
        working_dates = {
            str(r.get("date") or "")[:10]
            for r in (sched_rows or [])
            if isinstance(r, dict) and r.get("is_working") and (r.get("slots") or [])
        }
        # Дополнительно учитываем book_dates YClients с длительностью выбранных услуг
        book_dates: list[str] = []
        raw_bd = ((resp or {}).get("data") or {}).get("booking_dates") or []
        for d in raw_bd:
            ds = str(d)[:10]
            if _DATE_RE.fullmatch(ds) and ds >= date_from:
                if not working_dates or ds in working_dates:
                    book_dates.append(ds)

        candidates = sorted(set(book_dates) if book_dates else (d for d in working_dates if d >= date_from))
        # Убеждаемся, что первая открываемая дата реально имеет свободные слоты, и возвращаем их сразу (без повторного запроса)
        verified: list[str] = []
        first_slots: list[str] = []
        checked_first = False
        for ds in candidates:
            if not checked_first:
                slots = _filter_future_slots_sync(
                    yc.get_available_slots(staff_id, ds, service_ids or None),
                    ds,
                    now_fn(),
                )
                if not slots:
                    continue
                checked_first = True
                first_slots = slots
            verified.append(ds)
        return verified, first_slots

    def _filter_future_slots_sync(raw_slots: list[dict], date_str: str, cur_dt: datetime) -> list[str]:
        cur_msk = cur_dt.astimezone(MOSCOW_TZ)
        today_s = cur_msk.date().isoformat()
        now_hhmm = cur_msk.strftime("%H:%M")
        out = []
        for item in (raw_slots or []):
            if isinstance(item, dict) and item.get("error"):
                raise CRMUnavailableError(str(item["error"]))
            t = item if isinstance(item, str) else (item.get("time") or item.get("datetime") or "")
            t = str(t).strip()
            if len(t) > 5 and "T" in t:
                t = t.split("T", 1)[1][:5]
            elif len(t) > 5 and " " in t:
                t = t.split(" ", 1)[1][:5]
            else:
                t = t[:5]
            if not _TIME_RE.fullmatch(t):
                continue
            if date_str == today_s and t <= now_hhmm:
                continue
            if t not in out:
                out.append(t)
        out.sort()
        return out

    async def dates_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        try:
            staff_id = int(body.get("staff_id") or 0)
        except (TypeError, ValueError):
            staff_id = 0
        if staff_id not in CLUB_MASTER_BY_ID:
            return _json_response({"ok": False, "error": "bad_staff", "message": "Выберите мастера."}, status=400)
        service_ids = _parse_service_ids(body.get("service_ids") or body.get("service_id"))
        today_d = now_fn().astimezone(MOSCOW_TZ).date()
        try:
            dates, first_slots = await asyncio.to_thread(_fetch_available_dates_sync, staff_id, service_ids, today_d)
        except CRMUnavailableError:
            return _json_response(
                {"ok": False, "error": "crm_unavailable", "message": "Не удалось загрузить график мастера."},
                status=502,
            )
        first_date = dates[0] if dates else None
        return _json_response({
            "ok": True,
            "staff_id": staff_id,
            "dates": dates,
            "first_available_date": first_date,
            "first_date_slots": first_slots,
        })

    async def slots_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        try:
            staff_id = int(body.get("staff_id") or 0)
        except (TypeError, ValueError):
            staff_id = 0
        date_str = str(body.get("date") or "").strip()
        if staff_id not in CLUB_MASTER_BY_ID:
            return _json_response({"ok": False, "error": "bad_staff", "message": "Выберите мастера."}, status=400)
        if not _DATE_RE.fullmatch(date_str):
            return _json_response({"ok": False, "error": "bad_date", "message": "Выберите корректную дату."}, status=400)
        service_ids = _parse_service_ids(body.get("service_ids") or body.get("service_id"))
        try:
            raw_sl = await asyncio.to_thread(yc.get_available_slots, staff_id, date_str, service_ids or None)
            slots = _filter_future_slots_sync(raw_sl, date_str, now_fn())
        except CRMUnavailableError:
            return _json_response(
                {"ok": False, "error": "crm_unavailable", "message": "Не удалось получить свободное время."},
                status=502,
            )
        return _json_response({"ok": True, "staff_id": staff_id, "date": date_str, "slots": slots})

    async def book_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        if not ident["phone_linked"]:
            return _json_response({
                "ok": False,
                "error": "phone_required",
                "message": "Подтвердите номер телефона в @malesthetic_bot для привязки карты гостя.",
                "link_phone_url": f"https://t.me/{BOT_USERNAME}?start=linkphone",
            }, status=409)

        try:
            staff_id = int(body.get("staff_id") or 0)
        except (TypeError, ValueError):
            staff_id = 0
        if staff_id not in CLUB_MASTER_BY_ID:
            return _json_response({"ok": False, "error": "bad_staff", "message": "Выберите мастера филиала."}, status=400)
        service_ids = _parse_service_ids(body.get("service_ids") or body.get("service_id"))
        if not service_ids:
            return _json_response({"ok": False, "error": "bad_service", "message": "Выберите хотя бы одну услугу."}, status=400)
        raw_one_time_addons = _parse_service_ids(body.get("one_time_addon_ids"))
        svc_set = set(service_ids)
        one_time_addon_ids = [aid for aid in raw_one_time_addons if aid in svc_set]
        if len(one_time_addon_ids) >= len(svc_set):
            one_time_addon_ids = []

        try:
            dt_local = client_record_actions.parse_new_datetime(body, now=now_fn())
        except client_record_actions.ClientRecordError as err:
            return _json_response({"ok": False, "error": err.code, "message": err.message}, status=err.status)

        date_str = dt_local[:10]
        time_str = dt_local[11:16]
        iso_dt = f"{date_str}T{time_str}:00"
        req_id = str(body.get("request_id") or "").strip()[:120]
        actor_key = str(ident["chat_id"])

        async with _get_lock(_USER_LOCKS, f"book:{actor_key}"):
            if req_id:
                cached = database.club_idempotency_get("book", actor_key, req_id)
                if cached:
                    st_code, payload_cached = cached
                    return _json_response(payload_cached, status=st_code)

            # Перечитываем состояние в YClients на случай повтора после обрыва связи
            try:
                day_recs = await asyncio.to_thread(yc._records_for_schedule_change, staff_id, date_str)
                my_pkey = _phone_key(ident["phone"])
                for existing in (day_recs or []):
                    if not isinstance(existing, dict) or existing.get("deleted") or existing.get("attendance") == -1:
                        continue
                    ex_pkey = _phone_key((existing.get("client") or {}).get("phone") or "")
                    ex_dt = _parse_record_msk(existing)
                    if ex_pkey == my_pkey and ex_dt and ex_dt.strftime("%Y-%m-%d %H:%M") == f"{date_str} {time_str}":
                        ok_payload = {
                            "ok": True,
                            "deduplicated": True,
                            "record_id": existing.get("id"),
                            "company_id": CLUB_COMPANY_ID,
                            "staff_id": staff_id,
                            "master_name": CLUB_MASTER_BY_ID[staff_id]["name"],
                            "date": date_str,
                            "time": time_str,
                            "datetime": dt_local,
                            "service_ids": service_ids,
                            "atmosphere": resolve_record_atmosphere(existing),
                        }
                        if req_id:
                            database.club_idempotency_set("book", actor_key, req_id, 200, ok_payload)
                        return _json_response(ok_payload, status=200)
            except Exception:
                pass

            raw_atmo = str(body.get("atmosphere") or "normal").strip().lower()
            requested_atmo = raw_atmo if raw_atmo in _VISIT_ATMOSPHERE_VALUES else "normal"
            wishes_info = database.get_client_wishes(
                client_id=ident["client_id"],
                chat_id=ident["chat_id"],
                phone_hash=ident["phone_hash"],
            )
            comment = wishes_info.get("wishes") or ""
            if requested_atmo in ("quiet", "talk"):
                comment = apply_visit_atmosphere_comment(comment, requested_atmo)
            client_name = ident["display_name"] or "Гость"

            res = await asyncio.to_thread(
                yc.create_booking,
                staff_id,
                service_ids,
                iso_dt,
                client_name,
                ident["phone"],
                comment,
            )
            if res.get("success"):
                if one_time_addon_ids and res.get("record_id") and hasattr(database, "set_repeat_visit_addons"):
                    with contextlib.suppress(Exception):
                        database.set_repeat_visit_addons(
                            int(res["record_id"]),
                            one_time_addon_ids,
                            company_id=CLUB_COMPANY_ID,
                            created_at=now_fn().astimezone(MOSCOW_TZ).isoformat(timespec="seconds"),
                        )
                if requested_atmo in ("quiet", "talk") and res.get("record_id") and hasattr(database, "set_visit_atmosphere"):
                    with contextlib.suppress(Exception):
                        database.set_visit_atmosphere(
                            int(res["record_id"]),
                            requested_atmo,
                            company_id=CLUB_COMPANY_ID,
                            updated_at=now_fn().astimezone(MOSCOW_TZ).isoformat(timespec="seconds"),
                        )
                yc._clear_staff_day_caches(staff_id, date_str)
                _fire_record_event("create", res.get("record_id"))
                growth.booking(ident,body.get("invitation"),res.get("record_id"),staff_id,iso_dt,now_fn().astimezone(MOSCOW_TZ))
                if body.get("ad_ref") and ident.get("role")=="guest" and not body.get("invitation"):
                    try:
                        import ad_performance
                        await asyncio.to_thread(ad_performance.remember,body["ad_ref"],res.get("record_id"),date_str)
                    except Exception:
                        pass  # Tracking must never turn a successful booking into a retry.
                ok_payload = {
                    "ok": True,
                    "record_id": res.get("record_id"),
                    "company_id": CLUB_COMPANY_ID,
                    "staff_id": staff_id,
                    "master_name": CLUB_MASTER_BY_ID[staff_id]["name"],
                    "date": date_str,
                    "time": time_str,
                    "datetime": dt_local,
                    "service_ids": service_ids,
                    "atmosphere": requested_atmo,
                }
                if req_id:
                    database.club_idempotency_set("book", actor_key, req_id, 200, ok_payload)
                return _json_response(ok_payload, status=200)

            code = res.get("code") or "booking_failed"
            if code == "slot_taken":
                yc._clear_staff_day_caches(staff_id, date_str)
                fresh_slots: list[str] = []
                try:
                    raw_sl = await asyncio.to_thread(yc.get_available_slots, staff_id, date_str, service_ids)
                    fresh_slots = _filter_future_slots_sync(raw_sl, date_str, now_fn())
                except Exception:
                    fresh_slots = []
                return _json_response({
                    "ok": False,
                    "error": "slot_taken",
                    "message": "Этот слот только что заняли. Выберите свободное время из обновлённого списка.",
                    "available_slots": fresh_slots,
                }, status=409)

            status_code = 502 if code == "yclients_unavailable" else 400
            return _json_response({
                "ok": False,
                "error": code,
                "message": res.get("error") or "Не удалось оформить запись. Попробуйте ещё раз.",
            }, status=status_code)

    async def move_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        if not ident["phone_linked"]:
            return _json_response({"ok": False, "error": "phone_required", "message": "Подтвердите номер в боте."}, status=409)
        try:
            record_id = int(body.get("record_id") or 0)
        except (TypeError, ValueError):
            record_id = 0
        if record_id <= 0:
            return _json_response({"ok": False, "error": "bad_record_id", "message": "Не указан ID записи."}, status=400)

        req_id = str(body.get("request_id") or "").strip()[:120]
        actor_key = str(ident["chat_id"])

        async with _get_lock(_USER_LOCKS, f"move:{actor_key}:{record_id}"):
            if req_id:
                cached = database.club_idempotency_get("move", actor_key, req_id)
                if cached:
                    return _json_response(cached[1], status=cached[0])

            # Перечитываем исходную запись на сервере: если предыдущий запрос перед обрывом связи уже перенёс её — возвращаем успех
            target_dt = None
            try:
                target_dt = client_record_actions.parse_new_datetime(body, now=now_fn())
                live_rec = await asyncio.to_thread(yc.get_record, record_id)
                if isinstance(live_rec, dict) and live_rec:
                    rec_pk = _phone_key((live_rec.get("client") or {}).get("phone") or "")
                    if rec_pk and rec_pk == _phone_key(ident["phone"]):
                        cur_rec_dt = _parse_record_msk(live_rec)
                        if cur_rec_dt and cur_rec_dt.strftime("%Y-%m-%d %H:%M:%S") == target_dt:
                            ok_payload = {
                                "ok": True,
                                "deduplicated": True,
                                "record_id": record_id,
                                "datetime": target_dt,
                                "date": target_dt[:10],
                                "time": target_dt[11:16],
                            }
                            if req_id:
                                database.club_idempotency_set("move", actor_key, req_id, 200, ok_payload)
                            return _json_response(ok_payload, status=200)
            except client_record_actions.ClientRecordError as err:
                return _json_response({"ok": False, "error": err.code, "message": err.message}, status=err.status)
            except Exception:
                live_rec = None

            try:
                res = await asyncio.to_thread(
                    client_record_actions.reschedule_for_client,
                    yc,
                    record_id,
                    ident["phone"],
                    body,
                    now=now_fn(),
                    before_write=lambda rid: database.mark_reschedule_actor(rid, "client"),
                )
            except client_record_actions.ClientRecordError as err:
                fresh_slots: list[str] = []
                if err.status == 409 and target_dt and isinstance(live_rec, dict):
                    sid = live_rec.get("staff_id") or ((live_rec.get("staff") or {}).get("id") if isinstance(live_rec.get("staff"), dict) else None)
                    svc_ids = [int(s["id"]) for s in (live_rec.get("services") or []) if isinstance(s, dict) and s.get("id")]
                    if sid:
                        yc._clear_staff_day_caches(int(sid), target_dt[:10])
                        try:
                            raw_sl = await asyncio.to_thread(yc.get_available_slots, int(sid), target_dt[:10], svc_ids or None)
                            fresh_slots = _filter_future_slots_sync(raw_sl, target_dt[:10], now_fn())
                        except Exception:
                            fresh_slots = []
                return _json_response({
                    "ok": False,
                    "error": err.code,
                    "message": err.message,
                    "available_slots": fresh_slots,
                }, status=err.status)

            new_dt = res["datetime"]
            _fire_record_event("update", res.get("record_id"))
            ok_payload = {
                "ok": True,
                "record_id": int(res["record_id"]),
                "datetime": new_dt,
                "date": new_dt[:10],
                "time": new_dt[11:16],
            }
            if req_id:
                database.club_idempotency_set("move", actor_key, req_id, 200, ok_payload)
            return _json_response(ok_payload, status=200)

    async def cancel_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        if not ident["phone_linked"]:
            return _json_response({"ok": False, "error": "phone_required", "message": "Подтвердите номер в боте."}, status=409)
        try:
            record_id = int(body.get("record_id") or 0)
        except (TypeError, ValueError):
            record_id = 0
        if record_id <= 0:
            return _json_response({"ok": False, "error": "bad_record_id", "message": "Не указан ID записи."}, status=400)

        req_id = str(body.get("request_id") or "").strip()[:120]
        actor_key = str(ident["chat_id"])

        async with _get_lock(_USER_LOCKS, f"cancel:{actor_key}:{record_id}"):
            if req_id:
                cached = database.club_idempotency_get("cancel", actor_key, req_id)
                if cached:
                    return _json_response(cached[1], status=cached[0])

            try:
                res = await asyncio.to_thread(
                    client_record_actions.cancel_for_client,
                    yc,
                    record_id,
                    ident["phone"],
                    now=now_fn(),
                    before_write=lambda rid: database.mark_cancel_actor(rid, "client"),
                )
            except client_record_actions.ClientRecordError as err:
                return _json_response({"ok": False, "error": err.code, "message": err.message}, status=err.status)

            try:
                loyalty.refund_for_cancelled_record(record_id)
            except Exception as exc:
                logger.warning("loyalty refund on cancel warning: %s", exc)

            _fire_record_event("delete", record_id)
            ok_payload = {"ok": True, "record_id": int(res["record_id"]), "cancelled": True}
            if req_id:
                database.club_idempotency_set("cancel", actor_key, req_id, 200, ok_payload)
            return _json_response(ok_payload, status=200)

    # ─── 3. МОЯ КАРТА, ПОЖЕЛАНИЯ И ЧАТ (card, wishes, messages, send) ────────

    def _build_subscription_catalog() -> list[dict]:
        out = []
        raw_plans = subscriptions.PLANS.values() if isinstance(subscriptions.PLANS, dict) else subscriptions.PLANS
        for plan in raw_plans:
            code = plan["code"]
            prices = plan.get("prices") or {}
            for tier_key in ("senior", "top"):
                if tier_key not in prices:
                    continue
                out.append({
                    "plan": code,
                    "tier": tier_key,
                    "title": plan["title"],
                    "tier_label": subscriptions.TIER_LABELS.get(tier_key, tier_key),
                    "price_rub": int(prices[tier_key]),
                    "visits_total": int(plan.get("visits_per_month") or 2),
                    "duration_days": int(subscriptions.SUBSCRIPTION_DURATION_DAYS),
                    "services_included": list(plan.get("services_included") or []),
                })
        return out

    async def card_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)

        cur_dt = now_fn().astimezone(MOSCOW_TZ)
        if body.get("mode")=="maya_messages":
            if request.method!="POST":
                return _json_response({"ok":False,"error":"method"},status=405)
            if body.get("surface")=="staff":
                unlock.require(database,ident,body,finance=True)
            import owner_dialogue
            try:
                owner_dialogue.manage(ident,body)
                return _json_response({"ok":True,"history_updated":True})
            except growth.Stop as exc:
                return _json_response({"ok":False,"message":str(exc)},status=exc.status)
            except Exception as exc:
                logger.warning("MAYA history unavailable (%s)",type(exc).__name__)
                return _json_response({"ok":False,"message":"Не удалось обновить историю. Открой чат заново."},status=503)
        if body.get("mode")=="visit_offer":
            if request.method!="POST":return _json_response({"ok":False},status=405)
            try:
                if "channel" in body:offers.request_link(ident,body,cur_dt)
                return _json_response({"ok":True,"visit_offer":offers.pass_info(ident,cur_dt)})
            except growth.Stop as exc:
                return _json_response({"ok":False,"message":str(exc)},status=exc.status)
        if body.get("mode")=="invitation":
            if request.method!="POST":
                return _json_response({"ok":False,"error":"method"},status=405)
            try:
                growth.respond(ident,body,cur_dt)
                return _json_response({"ok":True})
            except growth.Stop as exc:
                return _json_response({"ok":False,"message":str(exc)},status=exc.status)
        today_iso = cur_dt.date().isoformat()
        yc_client_id: int | None = None
        raw_records: list[dict] = []

        if ident["phone_linked"]:
            try:
                yc_client_id, yc_card, yc_client_ids = await asyncio.to_thread(
                    _resolve_yc_client_cards, yc, ident["phone"]
                )
                yc_name = str((yc_card or {}).get("name") or "").strip()
                if yc_name:
                    ident["display_name"] = yc_name
                    if ident["client_id"]:
                        try:
                            database.update_client(ident["client_id"], name=yc_name)
                        except Exception:
                            pass
                if yc_client_ids:
                    raw_records = await asyncio.to_thread(
                        _fetch_merged_client_records,
                        yc,
                        yc_client_ids,
                        max_pages=50,
                        raise_on_error=True,
                    )
            except Exception as exc:
                logger.error("card CRM load failed: %s", exc)
                return _json_response({
                    "ok": False,
                    "error": "crm_unavailable",
                    "message": "Не удалось загрузить историю посещений из YClients. Повторите загрузку.",
                }, status=502)

            # Синхронизация бонусного баланса 1-в-1 с картой лояльности YClients (с кэшем 2 мин)
            if ident["client_id"]:
                try:
                    synced = await asyncio.to_thread(
                        loyalty.sync_yclients_loyalty_balance,
                        ident["client_id"],
                        ident["phone"],
                        yc_client_id=yc_client_id,
                    )
                    if synced is None and not database.client_has_loyalty_yclients_import(ident["client_id"]):
                        await asyncio.to_thread(loyalty.lazy_backfill_for_client, ident["client_id"], ident["phone"])
                except Exception as exc:
                    logger.debug("card loyalty sync skipped: %s", exc)

        visits_summary = summarize_client_records(raw_records, now_dt=cur_dt)

        client_id = ident["client_id"]
        bonus_balance = database.loyalty_balance(client_id) if client_id else 0
        wishes_data = database.get_client_wishes(
            client_id=client_id,
            chat_id=ident["chat_id"],
            yc_client_id=yc_client_id,
            phone_hash=ident["phone_hash"],
        )

        # Сертификаты — только подтверждённо оплаченные
        certs_raw = database.list_client_gift_certificates(
            buyer_chat_id=ident["chat_id"],
            phone_hash=ident["phone_hash"],
        )
        certs_out = []
        for c in certs_raw:
            exp = str(c.get("expires_at") or "")[:10]
            if c.get("used_at") or c.get("redeemed_at"):
                c_status = "redeemed"
                c_status_label = "Погашен"
            elif exp and exp < today_iso:
                c_status = "expired"
                c_status_label = "Истёк"
            else:
                c_status = "active"
                c_status_label = "Активен"
            certs_out.append({
                "code": c.get("code"),
                "amount": int(c.get("amount") or 0),
                "expires_at": exp,
                "issued_at": str(c.get("issued_at") or "")[:10],
                "status": c_status,
                "status_label": c_status_label,
                "recipient_name": c.get("recipient_name") or "",
                "delivery_channel": c.get("delivery_channel") or "",
                "delivery_contact": c.get("delivery_contact") or "",
            })

        # Абонементы — только active / expired (pending_payment не показываем как активный продукт!)
        subs_raw = database.list_subscriptions_for_client_ever(client_id) if client_id else []
        subs_out = []
        for s in subs_raw:
            plan_info = subscriptions.get_plan(s.get("plan_code") or "") or {}
            tier_k = (s.get("tier") or "top").lower()
            total_v = int(s.get("visits_included") or plan_info.get("visits_per_month") or 2)
            used_v = min(total_v, max(0, int(s.get("visits_used") or 0)))
            rem_v = max(0, total_v - used_v)
            exp = str(s.get("expires_at") or "")[:10]
            raw_st = str(s.get("status") or "expired")
            if raw_st == "active" and exp and exp < today_iso:
                raw_st = "expired"
            subs_out.append({
                "id": int(s["id"]),
                "plan": s.get("plan_code"),
                "title": plan_info.get("title") or s.get("plan_code") or "Абонемент",
                "tier": tier_k,
                "tier_label": subscriptions.TIER_LABELS.get(tier_k, ""),
                "price_rub": int(s.get("price_rub") or 0),
                "expires_at": exp,
                "status": raw_st,
                "status_label": "Активен" if raw_st == "active" else "Завершён",
                "visits_total": total_v,
                "visits_used": used_v,
                "visits_remaining": rem_v,
            })

        # Реферальная программа «Приведи друга» (−15% обоим после первого визита друга)
        ref_cid = client_id or database.get_or_create_client(ident["chat_id"])
        ref_code = ""
        ref_link = ""
        ref_stats = {"granted": 0, "pending": 0}
        try:
            import referral as _ref
            ref_code = _ref.get_or_create_ref_code(ref_cid)
            ref_link = _ref.build_ref_link(ref_code, BOT_USERNAME)
            ref_stats = database.referral_stats_for_client(ref_cid) or {"granted": 0, "pending": 0}
        except Exception as exc:
            logger.warning("card_handler referral lookup failed: %s", exc)

        try:
            care_list = [
                {"title": str(c.get("title") or "").strip(), "price": int(c.get("price") or 0)}
                for c in (loyalty.current_care_services() or loyalty.CARE_SERVICES)
                if isinstance(c, dict) and c.get("title") and int(c.get("price") or 0) > 0
            ]
        except Exception:
            care_list = [
                {"title": c["title"], "price": int(c["price"])}
                for c in loyalty.CARE_SERVICES
            ]
        return _json_response({
            "ok": True,
            "profile": {
                "name": ident["display_name"],
                "phone_linked": ident["phone_linked"],
                "phone_masked": ident["phone_masked"],
                "completed_visits": visits_summary["completed_visits"],
                "status_code": visits_summary["status_code"],
                "status_label": visits_summary["status_label"],
                "link_phone_url": f"https://t.me/{BOT_USERNAME}?start=linkphone",
            },
            "upcoming": visits_summary["upcoming"],
            "history": visits_summary["history"],
            "loyalty": {
                "balance": int(bonus_balance),
                "rate_pct": int(loyalty.CASHBACK_PCT),
                "care_services": care_list,
            },
            "referral": {
                "code": ref_code,
                "link": ref_link,
                "discount_percent": 15,
                "code_ttl_days": 30,
                "granted": int(ref_stats.get("granted") or 0),
                "pending": int(ref_stats.get("pending") or 0),
            },
            "wishes": wishes_data,
            "certificates": certs_out,
            "subscriptions": subs_out,
            "catalog": {
                "certificates": [{"amount": a, "currency": "RUB", "duration_days": 365} for a in CERT_NOMINALS],
                "subscriptions": _build_subscription_catalog(),
            },
        })

    async def wishes_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)

        if str(body.get("mode") or "").strip().lower() == "visit_atmosphere":
            if request.method != "POST":
                return _json_response({"ok": False, "error": "method"}, status=405)
            if not ident["phone_linked"]:
                return _json_response(
                    {"ok": False, "error": "phone_required", "message": "Подтвердите номер в боте."},
                    status=409,
                )
            try:
                record_id = int(body.get("record_id") or 0)
            except (TypeError, ValueError):
                record_id = 0
            if record_id <= 0:
                return _json_response(
                    {"ok": False, "error": "bad_record_id", "message": "Не указан ID записи."},
                    status=400,
                )
            mood = str(body.get("atmosphere") or body.get("mood") or "").strip().lower()
            if mood not in _VISIT_ATMOSPHERE_VALUES:
                return _json_response(
                    {"ok": False, "error": "bad_atmosphere", "message": "Выберите формат атмосферы визита."},
                    status=400,
                )
            req_id = str(body.get("request_id") or "").strip()[:120]
            actor_key = str(ident["chat_id"])

            async with _get_lock(_USER_LOCKS, f"atmo:{actor_key}:{record_id}"):
                if req_id:
                    cached = database.club_idempotency_get("atmo", actor_key, req_id)
                    if cached:
                        return _json_response(cached[1], status=cached[0])
                try:
                    owned_rec = await asyncio.to_thread(
                        client_record_actions._owned_upcoming_record,
                        yc,
                        record_id,
                        ident["phone"],
                        action="atmosphere",
                        now=now_fn(),
                    )
                except client_record_actions.ClientRecordError as err:
                    return _json_response(
                        {"ok": False, "error": err.code, "message": err.message},
                        status=err.status,
                    )

                yc_synced = False
                if hasattr(yc, "set_record_atmosphere"):
                    try:
                        yc_res = await asyncio.to_thread(yc.set_record_atmosphere, record_id, mood)
                        yc_synced = bool((yc_res or {}).get("success"))
                    except Exception as exc:
                        logger.warning("set_record_atmosphere warning record=%s: %s", record_id, exc)
                elif isinstance(owned_rec, dict):
                    owned_rec["comment"] = apply_visit_atmosphere_comment(owned_rec.get("comment") or "", mood)
                    yc_synced = True

                saved = database.set_visit_atmosphere(
                    record_id,
                    mood,
                    company_id=CLUB_COMPANY_ID,
                    updated_at=now_fn().astimezone(MOSCOW_TZ).isoformat(timespec="seconds"),
                )
                ok_payload = {
                    "ok": True,
                    "record_id": record_id,
                    "atmosphere": saved["atmosphere"],
                    "updated_at": saved["updated_at"],
                    "yc_synced": yc_synced,
                }
                if req_id:
                    database.club_idempotency_set("atmo", actor_key, req_id, 200, ok_payload)
                return _json_response(ok_payload, status=200)

        text = str(body.get("wishes") if body.get("wishes") is not None else (body.get("text") or ""))
        if len(text.strip()) > 1000:
            return _json_response(
                {"ok": False, "error": "too_long", "message": "Пожелания должны быть не длиннее 1000 символов."},
                status=400,
            )
        cid = ident["client_id"] or database.get_or_create_client(ident["chat_id"])
        yc_cid = None
        if ident["phone_linked"]:
            try:
                yc_cid, _ = await asyncio.to_thread(_find_yc_client_id, yc, ident["phone"])
            except Exception:
                yc_cid = None
        saved = database.save_client_wishes(
            text,
            client_id=cid,
            chat_id=ident["chat_id"],
            yc_client_id=yc_cid,
            phone_hash=ident["phone_hash"],
            updated_at=now_fn().astimezone(MOSCOW_TZ).isoformat(timespec="seconds"),
        )
        return _json_response({"ok": True, **saved})

    async def messages_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        try:
            since_id = int(body.get("since_id") or 0)
        except (TypeError, ValueError):
            since_id = 0
        msgs = database.list_club_chat_messages(ident["chat_id"], since_id=since_id, limit=200)
        return _json_response({"ok": True, "messages": msgs})

    async def send_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        text = str(body.get("text") or body.get("message") or "").strip()
        if not text:
            return _json_response({"ok": False, "error": "empty_message", "message": "Введите текст сообщения."}, status=400)
        if len(text) > 2000:
            return _json_response({"ok": False, "error": "too_long", "message": "Сообщение слишком длинное (макс. 2000 символов)."}, status=400)

        client_msg_id = str(body.get("client_msg_id") or body.get("request_id") or "").strip()[:120]
        msg_row, created_new = database.add_club_chat_message(
            client_chat_id=ident["chat_id"],
            client_id=ident["client_id"],
            sender_role="guest",
            sender_name=ident["display_name"],
            text=text,
            client_msg_id=client_msg_id or None,
            created_at=now_fn().astimezone(MOSCOW_TZ).isoformat(timespec="seconds"),
        )

        delivered_to_admins = 0
        if created_new:
            bot_app = request.app.get("bot_app")
            bot = getattr(bot_app, "bot", None) if bot_app else None
            if bot:
                support_chat = getattr(config, "ADMIN_SUPPORT_CHAT_ID", None)
                targets: list[int] = []
                if support_chat:
                    try:
                        targets = [int(support_chat)]
                    except (TypeError, ValueError):
                        targets = []
                if not targets:
                    try:
                        targets = [int(a["chat_id"] if isinstance(a, dict) else a) for a in (database.list_admins() or [])]
                    except Exception:
                        targets = list(_founder_ids())
                    for fid in _founder_ids():
                        if fid not in targets:
                            targets.append(fid)
                header = (
                    f"💬 Мужская Эстетика · сообщение от гостя {ident['display_name']}"
                    + (f" ({ident['phone_masked']})" if ident["phone_masked"] else "")
                    + f"\nДиалог #{ident['chat_id']} (ответьте Reply на это сообщение):\n\n{text}"
                )
                for admin_cid in targets:
                    try:
                        sent_tg = await bot.send_message(chat_id=int(admin_cid), text=header)
                        if sent_tg and getattr(sent_tg, "message_id", None):
                            database.save_club_admin_reply_map(
                                int(admin_cid), int(sent_tg.message_id), ident["chat_id"]
                            )
                            delivered_to_admins += 1
                    except Exception as exc:
                        logger.warning("club chat forward to admin %s failed: %s", admin_cid, exc)

        return _json_response({
            "ok": True,
            "deduplicated": not created_new,
            "message": msg_row,
            "forwarded": delivered_to_admins > 0 or not created_new,
        })

    # ─── 4. ПОКУПКИ ЮKASSA (cert, subscription + webhook) ────────────────────

    def _safe_club_return_url(raw_url: str, params_qs: str) -> str:
        base = "https://malesthetic.pro/app/"
        if raw_url:
            raw_clean = raw_url.strip()
            if raw_clean.startswith((
                "https://malesthetic.pro/app",
                "https://malesthetic.pro/club",
                "http://localhost:",
                "http://127.0.0.1:",
            )):
                base = raw_clean.split("?", 1)[0].split("#", 1)[0]
                if not base.endswith("/"):
                    base += "/"
        return f"{base}?{params_qs}"

    _EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
    _TG_USER_RE = re.compile(r"^@?[A-Za-z][A-Za-z0-9_]{3,31}$")
    _DELIVERY_LABELS = {
        "telegram": "Telegram",
        "whatsapp": "WhatsApp",
        "email": "Почта (E-mail)",
    }

    async def _deliver_paid_certificate(bot_app: Any, code: str) -> None:
        """Отправляет электронный сертификат покупателю/получателю и уведомляет владельца (1 раз)."""
        if not hasattr(database, "mark_cert_delivery_notified"):
            return
        cert = database.get_gift_certificate(code)
        if not cert or (cert.get("payment_status") != "paid"):
            return
        if not database.mark_cert_delivery_notified(code):
            return

        amount = int(cert.get("amount") or 0)
        exp = str(cert.get("expires_at") or "")[:10]
        rec_name = (cert.get("recipient_name") or "Гость").strip()
        channel = (cert.get("delivery_channel") or "").strip().lower()
        contact = (cert.get("delivery_contact") or cert.get("recipient_phone") or "").strip()
        buyer_cid = int(cert.get("buyer_chat_id") or 0)
        ch_label = _DELIVERY_LABELS.get(channel, "Профиль приложения")

        cert_card_text = (
            f"🎁 Электронный подарочный сертификат «Мужская Эстетика»\n\n"
            f"Номинал: {amount:,} ₽\n".replace(",", " ")
            + f"Код сертификата: {code}\n"
            + f"Получатель: {rec_name}\n"
            + f"Действует до: {exp}\n"
            + f"Салон: Ставрополь, ул. Лермонтова, 343 (+7 962 447-67-47)\n\n"
            + "Назовите или покажите этот код при визите в салон."
        )

        bot = getattr(bot_app, "bot", None) if bot_app else None
        auto_sent_to = []

        if bot and buyer_cid > 0:
            try:
                await bot.send_message(chat_id=buyer_cid, text=cert_card_text)
                auto_sent_to.append(f"покупателю в Telegram ({buyer_cid})")
            except Exception as exc:
                logger.warning("cert buyer tg send skipped: %s", exc)

        if bot and channel == "telegram" and contact:
            target_tg_cid: int | None = None
            try:
                if contact.startswith("@") or _TG_USER_RE.fullmatch(contact):
                    uname = contact.lstrip("@").lower()
                    with database._db() as conn:
                        r = conn.execute(
                            "SELECT telegram_chat_id FROM clients WHERE LOWER(username) = ? AND telegram_chat_id > 0 LIMIT 1",
                            (uname,),
                        ).fetchone()
                        if r and r["telegram_chat_id"]:
                            target_tg_cid = int(r["telegram_chat_id"])
                else:
                    found_c = database.find_client_by_phone(contact)
                    if found_c and found_c.get("telegram_chat_id") and int(found_c["telegram_chat_id"]) > 0:
                        target_tg_cid = int(found_c["telegram_chat_id"])
                if target_tg_cid and target_tg_cid != buyer_cid:
                    await bot.send_message(chat_id=target_tg_cid, text=cert_card_text)
                    auto_sent_to.append(f"получателю в Telegram ({contact})")
            except Exception as exc:
                logger.warning("cert recipient tg send skipped: %s", exc)

        if channel == "email" and contact and _EMAIL_RE.fullmatch(contact):
            smtp_host = str(getattr(config, "SMTP_HOST", "") or os.environ.get("SMTP_HOST", "")).strip()
            smtp_user = str(getattr(config, "SMTP_USER", "") or os.environ.get("SMTP_USER", "")).strip()
            smtp_pass = str(getattr(config, "SMTP_PASSWORD", "") or os.environ.get("SMTP_PASSWORD", "")).strip()
            if smtp_host and smtp_user and smtp_pass:
                def _send_smtp():
                    import smtplib
                    from email.message import EmailMessage
                    smtp_port = int(getattr(config, "SMTP_PORT", 465) or 465)
                    msg = EmailMessage()
                    msg["Subject"] = f"Подарочный сертификат «Мужская Эстетика» на {amount} ₽"
                    msg["From"] = smtp_user
                    msg["To"] = contact
                    msg.set_content(cert_card_text)
                    if smtp_port == 465:
                        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=12) as srv:
                            srv.login(smtp_user, smtp_pass)
                            srv.send_message(msg)
                    else:
                        with smtplib.SMTP(smtp_host, smtp_port, timeout=12) as srv:
                            srv.starttls()
                            srv.login(smtp_user, smtp_pass)
                            srv.send_message(msg)
                try:
                    await asyncio.to_thread(_send_smtp)
                    auto_sent_to.append(f"на почту {contact}")
                except Exception as exc:
                    logger.warning("cert smtp send failed: %s", exc)

        if bot:
            import urllib.parse as _up
            quick_link = ""
            if channel == "whatsapp" and contact:
                wa_digits = "".join(ch for ch in contact if ch.isdigit())
                if wa_digits.startswith("8") and len(wa_digits) == 11:
                    wa_digits = "7" + wa_digits[1:]
                if wa_digits:
                    quick_link = f"https://wa.me/{wa_digits}?text={_up.quote(cert_card_text)}"
            elif channel == "telegram" and contact:
                if contact.startswith("@") or _TG_USER_RE.fullmatch(contact):
                    quick_link = f"https://t.me/{contact.lstrip('@')}?text={_up.quote(cert_card_text)}"
                else:
                    tg_digits = "".join(ch for ch in contact if ch.isdigit())
                    if tg_digits.startswith("8") and len(tg_digits) == 11:
                        tg_digits = "7" + tg_digits[1:]
                    if tg_digits:
                        quick_link = f"https://t.me/+{tg_digits}"
            elif channel == "email" and contact:
                quick_link = (
                    f"mailto:{contact}?subject={_up.quote(f'Подарочный сертификат Мужская Эстетика {amount} ₽')}"
                    f"&body={_up.quote(cert_card_text)}"
                )

            admin_msg = (
                f"💳 Оплачен подарочный сертификат ЮKassa!\n\n"
                f"• Сумма: {amount} ₽\n"
                f"• Код: {code} (до {exp})\n"
                f"• Получатель: {rec_name}\n"
                f"• Куда отправить: {ch_label}" + (f" → {contact}" if contact else "") + "\n"
                + (f"• Автодоставка: {', '.join(auto_sent_to)}\n" if auto_sent_to else "")
                + (f"\nОтправить сертификат в 1 нажатие:\n{quick_link}" if quick_link else "")
            )
            targets = list(_founder_ids())
            for admin_cid in targets:
                try:
                    await bot.send_message(chat_id=int(admin_cid), text=admin_msg, disable_web_page_preview=True)
                except Exception as exc:
                    logger.warning("cert admin notify skipped (%s): %s", admin_cid, exc)

    async def _reconcile_cert_order(code: str, *, live_status: str | None = None, bot_app: Any = None) -> dict | None:
        just_paid = False
        async with _get_lock(_ORDER_LOCKS, f"cert:{code}"):
            cert = database.get_gift_certificate(code)
            if not cert:
                return None
            pay_st = cert.get("payment_status") or "pending"
            pay_id = cert.get("yukassa_payment_id") or ""
            if pay_st == "pending" and pay_id:
                yk_status = live_status
                if not yk_status:
                    yk_data = await yukassa_api.get_payment_status(pay_id)
                    yk_status = str((yk_data or {}).get("status") or "")
                if yk_status == "succeeded":
                    transitioned = database.mark_cert_paid(code, yukassa_payment_id=pay_id)
                    pay_st = "paid"
                    just_paid = True
                    logger.info("cert %s payment succeeded (first_activation=%s)", code, transitioned)
                elif yk_status == "canceled":
                    if hasattr(database, "mark_cert_canceled"):
                        database.mark_cert_canceled(code)
                    pay_st = "canceled"
            elif pay_st == "paid" and not cert.get("delivery_notified_at"):
                just_paid = True
            cert_fresh = database.get_gift_certificate(code) or cert
            final_st = cert_fresh.get("payment_status") or pay_st
        if just_paid or final_st == "paid":
            with contextlib.suppress(Exception):
                await _deliver_paid_certificate(bot_app or web_app.get("bot_app"), code)
        return {
            "order_type": "cert",
            "code": code,
            "amount": int(cert_fresh.get("amount") or 0),
            "status": "active" if final_st == "paid" else final_st,
            "is_active": final_st == "paid",
            "expires_at": str(cert_fresh.get("expires_at") or "")[:10],
            "recipient_name": cert_fresh.get("recipient_name") or "",
            "delivery_channel": cert_fresh.get("delivery_channel") or "",
            "delivery_contact": cert_fresh.get("delivery_contact") or "",
            "buyer_chat_id": cert_fresh.get("buyer_chat_id"),
        }

    async def _watch_club_cert_payment(bot_app: Any, code: str, payment_id: str) -> None:
        delays = [4, 5, 6, 8, 10, 12, 15, 20, 25, 30] + [30] * 25
        for delay in delays:
            await asyncio.sleep(delay)
            try:
                cert = database.get_gift_certificate(code)
                if not cert:
                    return
                if cert.get("payment_status") in ("paid", "canceled"):
                    if cert.get("payment_status") == "paid":
                        await _deliver_paid_certificate(bot_app, code)
                    return
                st = await _reconcile_cert_order(code, bot_app=bot_app)
                if st and st.get("status") in ("active", "paid", "canceled"):
                    return
            except Exception as exc:
                logger.debug("_watch_club_cert_payment(%s): %s", code, exc)

    async def _reconcile_sub_order(sub_id: int, *, live_status: str | None = None) -> dict | None:
        async with _get_lock(_ORDER_LOCKS, f"sub:{sub_id}"):
            sub = database.get_subscription(sub_id)
            if not sub:
                return None
            st = str(sub.get("status") or "pending_payment")
            pay_id = sub.get("yukassa_payment_id") or ""
            if st == "pending_payment" and pay_id:
                yk_status = live_status
                if not yk_status:
                    yk_data = await yukassa_api.get_payment_status(pay_id)
                    yk_status = str((yk_data or {}).get("status") or "")
                if yk_status == "succeeded":
                    transitioned = database.activate_subscription(sub_id)
                    st = "active"
                    logger.info("subscription %s payment succeeded (first_activation=%s)", sub_id, transitioned)
                elif yk_status in ("canceled", "expired"):
                    database.update_subscription_status(sub_id, "refunded")
                    st = "canceled"
            sub_fresh = database.get_subscription(sub_id) or sub
            final_st = str(sub_fresh.get("status") or st)
            plan_info = subscriptions.get_plan(sub_fresh.get("plan_code") or "") or {}
            total_v = int(sub_fresh.get("visits_included") or 2)
            used_v = int(sub_fresh.get("visits_used") or 0)
            return {
                "order_type": "subscription",
                "subscription_id": int(sub_id),
                "plan": sub_fresh.get("plan_code"),
                "title": plan_info.get("title") or sub_fresh.get("plan_code"),
                "tier": sub_fresh.get("tier"),
                "price_rub": int(sub_fresh.get("price_rub") or 0),
                "status": final_st,
                "is_active": final_st == "active",
                "expires_at": str(sub_fresh.get("expires_at") or "")[:10],
                "visits_used": used_v,
                "visits_remaining": max(0, total_v - used_v),
                "client_id": sub_fresh.get("client_id"),
            }

    async def cert_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        op = str(body.get("mode") or "")
        if op in ("gift_offer_lookup","gift_offer_confirm"):
            if request.method!="POST":return _json_response({"ok":False},status=405)
            ident=_resolve_ident(request,body)
            if not ident:return _json_response({"ok":False},status=401)
            if ident["role"]=="owner":unlock.require(database,ident,body,finance=True)
            try:
                data=await asyncio.to_thread(offers.scan,yc,ident,body,now_fn().astimezone(MOSCOW_TZ))
                guard.record(database,ident,"growth",op)
                return _json_response({"ok":True,"offer_pass":data})
            except growth.Stop as exc:
                return _json_response({"ok":False,"message":str(exc)},status=exc.status)
            except Exception:
                return _json_response({"ok":False,"message":"Невозможно проверить визит. Повторите проверку."},status=503)
        if op in gifts.PUBLIC | gifts.STAFF | gifts.BUYER:
            if op == "gift_owner_issue" and request.method != "POST":
                return _json_response({"ok":False}, status=405)
            current = None
            if op not in gifts.PUBLIC:
                current = _resolve_ident(request, body)
                if not current:
                    return _json_response({"ok":False, "error":"unauthorized"}, status=401)
                if op in gifts.STAFF and current["role"] == "owner":
                    unlock.require(database, current, body, finance=True)
            try:
                result = await gifts.handle(op, body, current, yc, getattr(web_app.get("bot_app"), "bot", None))
                return _json_response({"ok":True, **result})
            except gifts.Error as exc:
                return _json_response({"ok":False, "error":"gift_error", "message":str(exc)}, status=exc.status)
            except Exception as exc:
                logger.warning("Gift operation unavailable: %s", type(exc).__name__)
                return _json_response({"ok":False, "error":"gift_unavailable",
                       "message":"Сервис временно недоступен. Проверьте статус перед повтором."}, status=503)
        if op and op not in ("create", "status"):
            return _json_response({"ok":False, "error":"bad_action"}, status=400)

        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)

        mode = str(body.get("mode") or ("status" if body.get("code") else "create")).strip().lower()
        if mode == "status":
            code = str(body.get("code") or body.get("order_id") or "").strip().upper()
            if not code:
                return _json_response({"ok": False, "error": "missing_code", "message": "Укажите код заказа."}, status=400)
            raw_cert = database.get_gift_certificate(code)
            if not raw_cert or int(raw_cert.get("buyer_chat_id") or 0) != ident["chat_id"]:
                return _json_response({"ok": False, "error": "not_found", "message": "Заказ не найден."}, status=404)
            try:
                state = await _reconcile_cert_order(code)
            except Exception as exc:
                logger.error("cert status check error: %s", exc)
                return _json_response({"ok": False, "error": "payment_check_failed", "message": "Не удалось проверить статус оплаты в ЮKassa."}, status=502)
            # Код активного сертификата показываем только после подтверждения оплаты
            out_state = dict(state or {})
            out_state.pop("buyer_chat_id", None)
            if not out_state.get("is_active"):
                out_state["certificate_issued"] = False
            else:
                out_state["certificate_issued"] = True
            return _json_response({"ok": True, **out_state})

        try:
            amount = int(body.get("amount") or 0)
        except (TypeError, ValueError):
            amount = 0
        if amount not in CERT_NOMINALS:
            return _json_response({
                "ok": False,
                "error": "invalid_amount",
                "message": "Доступные номиналы сертификатов: 2 000, 3 000 и 5 000 ₽.",
            }, status=400)
        if body.get("expected_price") is not None and int(body.get("expected_price") or 0) != amount:
            return _json_response({"ok": False, "error": "price_mismatch", "message": "Сумма заказа не совпадает с каталогом салона."}, status=400)

        raw_channel = body.get("delivery_channel")
        delivery_channel = str(raw_channel or "").strip().lower()
        delivery_contact = str(body.get("delivery_contact") or "").strip()[:160]
        receipt_contact = str(body.get("receipt_contact") or "").strip()[:160]

        if raw_channel is not None:
            if delivery_channel not in ("telegram", "whatsapp", "email"):
                return _json_response({
                    "ok": False,
                    "error": "invalid_delivery_channel",
                    "message": "Выберите, куда отправить сертификат: Telegram, WhatsApp или Почта.",
                }, status=400)
            if not delivery_contact:
                return _json_response({
                    "ok": False,
                    "error": "missing_delivery_contact",
                    "message": "Укажите контакт, куда отправить электронный сертификат.",
                }, status=400)
            if delivery_channel == "email":
                if not _EMAIL_RE.fullmatch(delivery_contact):
                    return _json_response({
                        "ok": False,
                        "error": "bad_email",
                        "message": "Введите корректный адрес электронной почты (например, name@mail.ru).",
                    }, status=400)
            elif delivery_channel == "whatsapp":
                wa_norm = _normalize_phone_digits(delivery_contact)
                if len(wa_norm) != 11 or not wa_norm.startswith("7"):
                    return _json_response({
                        "ok": False,
                        "error": "bad_whatsapp_phone",
                        "message": "Введите корректный номер WhatsApp (+7 9XX XXX-XX-XX).",
                    }, status=400)
                delivery_contact = "+" + wa_norm
            elif delivery_channel == "telegram":
                tg_norm_ph = _normalize_phone_digits(delivery_contact)
                if len(tg_norm_ph) == 11 and tg_norm_ph.startswith("7"):
                    delivery_contact = "+" + tg_norm_ph
                elif _TG_USER_RE.fullmatch(delivery_contact):
                    delivery_contact = "@" + delivery_contact.lstrip("@")
                else:
                    return _json_response({
                        "ok": False,
                        "error": "bad_telegram_contact",
                        "message": "Укажите @username в Telegram или номер телефона (+7 9XX XXX-XX-XX).",
                    }, status=400)
        else:
            if not ident["phone_linked"] and not ident.get("email"):
                return _json_response({
                    "ok": False,
                    "error": "phone_required",
                    "message": "Укажите телефон или почту для отправки чека 54-ФЗ и электронного сертификата.",
                    "link_phone_url": f"https://t.me/{BOT_USERNAME}?start=linkphone",
                }, status=409)
            delivery_channel = "telegram"
            delivery_contact = ("+" + _normalize_phone_digits(ident["phone"])) if ident["phone_linked"] else (ident.get("email") or "")

        receipt_phone = ""
        receipt_email = ""
        if ident["phone_linked"]:
            receipt_phone = ident["phone"]
        if ident.get("email") and _EMAIL_RE.fullmatch(ident["email"]):
            receipt_email = ident["email"]

        if delivery_channel == "email" and _EMAIL_RE.fullmatch(delivery_contact):
            receipt_email = receipt_email or delivery_contact
        elif delivery_channel in ("whatsapp", "telegram") and delivery_contact.startswith("+7"):
            receipt_phone = receipt_phone or delivery_contact

        if receipt_contact:
            rc_ph = _normalize_phone_digits(receipt_contact)
            if len(rc_ph) == 11 and rc_ph.startswith("7"):
                receipt_phone = receipt_phone or ("+" + rc_ph)
            elif _EMAIL_RE.fullmatch(receipt_contact):
                receipt_email = receipt_email or receipt_contact

        if not receipt_phone and not receipt_email:
            return _json_response({
                "ok": False,
                "error": "receipt_contact_required",
                "message": "Укажите телефон (+7...) или e-mail для отправки электронного чека ЮKassa (54-ФЗ).",
            }, status=400)

        if not yukassa_api.is_configured():
            return _json_response({"ok": False, "error": "payments_unavailable", "message": "Оплата временно недоступна."}, status=503)

        req_id = str(body.get("request_id") or "").strip()[:120]
        actor_key = str(ident["chat_id"])

        async with _get_lock(_USER_LOCKS, f"cert_create:{actor_key}"):
            if req_id:
                cached = database.club_idempotency_get("cert", actor_key, req_id)
                if cached:
                    return _json_response(cached[1], status=cached[0])

            rec_name = str(body.get("recipient_name") or ident["display_name"] or "Гость").strip()[:80]
            cand_rec_phone = (
                delivery_contact if delivery_contact.startswith("+7")
                else str(body.get("recipient_phone") or receipt_phone or ident["phone"] or "")
            )
            rec_phone = _normalize_phone_digits(cand_rec_phone)
            stored_rec_phone = ("+" + rec_phone) if (len(rec_phone) == 11 and rec_phone.startswith("7")) else ""

            code = ""
            for _ in range(5):
                cand = database.new_cert_code(amount)
                if not database.get_gift_certificate(cand):
                    code = cand
                    break
            if not code:
                return _json_response({"ok": False, "error": "code_gen_failed"}, status=500)

            cur_msk = now_fn().astimezone(MOSCOW_TZ)
            expires_at = (cur_msk + timedelta(days=365)).strftime("%Y-%m-%d")
            database.save_gift_certificate(
                code=code,
                amount=amount,
                recipient_phone=stored_rec_phone,
                recipient_name=rec_name,
                expires_at=expires_at,
                buyer_chat_id=ident["chat_id"],
                payment_status="pending",
                delivery_channel=delivery_channel,
                delivery_contact=delivery_contact,
                buyer_email=receipt_email,
            )
            return_url = _safe_club_return_url(
                str(body.get("return_url") or ""),
                f"order_type=cert&order_id={code}",
            )
            try:
                pay_kwargs: dict[str, Any] = {
                    "amount_rub": amount,
                    "description": f"Подарочный сертификат «Мужская Эстетика» на {amount} ₽ ({code})",
                    "return_url": return_url,
                    "customer_phone": receipt_phone or "",
                    "metadata": {
                        "cert_code": code,
                        "buyer_chat_id": str(ident["chat_id"]),
                        "delivery_channel": delivery_channel,
                        "source": "club_pwa",
                    },
                    "idempotence_key": f"cert-{code}",
                }
                if receipt_email:
                    pay_kwargs["customer_email"] = receipt_email
                try:
                    payment = await yukassa_api.create_payment(**pay_kwargs)
                except TypeError:
                    pay_kwargs.pop("customer_email", None)
                    payment = await yukassa_api.create_payment(**pay_kwargs)
            except Exception as exc:
                logger.error("yukassa cert create failed: %s", exc)
                if hasattr(database, "mark_cert_canceled"):
                    database.mark_cert_canceled(code)
                exc_s = str(exc)
                err_msg = (
                    "Секретный ключ API ЮKassa устарел и требует перевыпуска в личном кабинете ЮKassa (Интеграция → Ключи API)."
                    if "401" in exc_s
                    else "Не удалось создать счёт в ЮKassa. Попробуйте через минуту."
                )
                return _json_response({"ok": False, "error": "payment_init_failed", "message": err_msg}, status=502)

            payment_id = str(payment.get("id") or payment.get("payment_id") or "")
            database.set_cert_payment_id(code, payment_id)
            poller = get_payment_poller_fn() if get_payment_poller_fn else None
            bot_app = request.app.get("bot_app")
            if poller and bot_app and ident["chat_id"] > 0:
                asyncio.create_task(poller(bot_app, code, payment_id))
            asyncio.create_task(_watch_club_cert_payment(bot_app, code, payment_id))

            ok_payload = {
                "ok": True,
                "order_type": "cert",
                "order_id": code,
                "code": code,
                "amount": amount,
                "status": "pending",
                "is_active": False,
                "delivery_channel": delivery_channel,
                "delivery_contact": delivery_contact,
                "recipient_name": rec_name,
                "payment_id": payment_id,
                "confirmation_url": payment["confirmation_url"],
            }
            if req_id:
                database.club_idempotency_set("cert", actor_key, req_id, 200, ok_payload)
            return _json_response(ok_payload, status=200)

    async def subscription_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)

        mode = str(body.get("mode") or ("status" if (body.get("subscription_id") or body.get("order_id")) else "create")).strip().lower()
        if mode == "status":
            try:
                sub_id = int(body.get("subscription_id") or body.get("order_id") or 0)
            except (TypeError, ValueError):
                sub_id = 0
            raw_sub = database.get_subscription(sub_id) if sub_id > 0 else None
            if not raw_sub or not ident["client_id"] or int(raw_sub.get("client_id") or 0) != ident["client_id"]:
                return _json_response({"ok": False, "error": "not_found", "message": "Заказ абонемента не найден."}, status=404)
            try:
                state = await _reconcile_sub_order(sub_id)
            except Exception as exc:
                logger.error("sub status check error: %s", exc)
                return _json_response({"ok": False, "error": "payment_check_failed", "message": "Не удалось проверить статус оплаты в ЮKassa."}, status=502)
            out_state = dict(state or {})
            out_state.pop("client_id", None)
            return _json_response({"ok": True, **out_state})

        if not ident["phone_linked"]:
            return _json_response({
                "ok": False,
                "error": "phone_required",
                "message": "Подтвердите номер телефона в @malesthetic_bot для оформления абонемента.",
                "link_phone_url": f"https://t.me/{BOT_USERNAME}?start=linkphone",
            }, status=409)

        plan_code = str(body.get("plan") or "").strip().lower()
        tier = str(body.get("tier") or "").strip().lower()
        plan = subscriptions.get_plan(plan_code)
        price = subscriptions.get_plan_price(plan, tier) if (plan and tier in ("senior", "top")) else None
        if not plan or price is None:
            return _json_response({"ok": False, "error": "invalid_plan", "message": "Выбранный абонемент отсутствует в каталоге салона."}, status=400)
        if body.get("expected_price") is not None and int(body.get("expected_price") or 0) != int(price):
            return _json_response({"ok": False, "error": "price_mismatch", "message": "Стоимость абонемента не совпадает с каталогом салона."}, status=400)

        if not yukassa_api.is_configured():
            return _json_response({"ok": False, "error": "payments_unavailable", "message": "Оплата временно недоступна."}, status=503)

        client_id = ident["client_id"] or database.get_or_create_client(ident["chat_id"])
        req_id = str(body.get("request_id") or "").strip()[:120]
        actor_key = str(ident["chat_id"])

        async with _get_lock(_USER_LOCKS, f"sub_create:{actor_key}"):
            if req_id:
                cached = database.club_idempotency_get("subscription", actor_key, req_id)
                if cached:
                    return _json_response(cached[1], status=cached[0])

            existing = database.get_active_subscription_for_client(client_id)
            cur_msk = now_fn().astimezone(MOSCOW_TZ)
            if existing:
                try:
                    exp_dt = datetime.fromisoformat(existing["expires_at"])
                    if exp_dt.tzinfo is None:
                        exp_dt = exp_dt.replace(tzinfo=MOSCOW_TZ)
                    days_left = (exp_dt - cur_msk).days
                except Exception:
                    days_left = 30
                if days_left > subscriptions.RENEW_PUSH_DAYS_BEFORE:
                    return _json_response({
                        "ok": False,
                        "error": "already_active",
                        "message": f"У вас уже действует абонемент до {str(existing['expires_at'])[:10]}.",
                    }, status=409)
                start_dt = max(cur_msk, exp_dt)
            else:
                start_dt = cur_msk

            expires_dt = start_dt + timedelta(days=subscriptions.SUBSCRIPTION_DURATION_DAYS)
            sub_id = database.create_subscription(
                client_id=client_id,
                plan_code=plan_code,
                tier=tier,
                price_rub=int(price),
                visits_included=int(plan["visits_per_month"]),
                started_at=start_dt.replace(tzinfo=None).isoformat(timespec="seconds"),
                expires_at=expires_dt.replace(tzinfo=None).isoformat(timespec="seconds"),
            )
            return_url = _safe_club_return_url(
                str(body.get("return_url") or ""),
                f"order_type=subscription&order_id={sub_id}",
            )
            tier_label = subscriptions.TIER_LABELS.get(tier, tier)
            try:
                payment = await yukassa_api.create_payment(
                    amount_rub=int(price),
                    description=f"Абонемент «{plan['title']}» ({tier_label}) — Мужская Эстетика",
                    return_url=return_url,
                    customer_phone=ident["phone"],
                    metadata={
                        "kind": "subscription",
                        "subscription_id": str(sub_id),
                        "plan_code": plan_code,
                        "tier": tier,
                        "client_id": str(client_id),
                        "source": "club_pwa",
                    },
                    idempotence_key=f"sub-{sub_id}",
                )
            except Exception as exc:
                logger.error("yukassa sub create failed: %s", exc)
                database.update_subscription_status(sub_id, "refunded")
                return _json_response({"ok": False, "error": "payment_init_failed", "message": "Не удалось создать счёт в ЮKassa."}, status=502)

            payment_id = str(payment.get("id") or payment.get("payment_id") or "")
            database.set_subscription_payment_id(sub_id, payment_id)
            poller = get_sub_poller_fn() if get_sub_poller_fn else None
            bot_app = request.app.get("bot_app")
            if poller and bot_app:
                asyncio.create_task(poller(bot_app, sub_id, payment_id))

            ok_payload = {
                "ok": True,
                "order_type": "subscription",
                "order_id": sub_id,
                "subscription_id": sub_id,
                "plan": plan_code,
                "tier": tier,
                "title": plan["title"],
                "tier_label": tier_label,
                "price_rub": int(price),
                "status": "pending_payment",
                "is_active": False,
                "payment_id": payment_id,
                "confirmation_url": payment["confirmation_url"],
            }
            if req_id:
                database.club_idempotency_set("subscription", actor_key, req_id, 200, ok_payload)
            return _json_response(ok_payload, status=200)

    async def yookassa_webhook_handler(request: web.Request) -> web.Response:
        """Идемпотентный приёмник HTTP-уведомлений ЮKassa.
        Не доверяет слепо телу уведомления — перепроверяет платёж через yukassa_api.get_payment_status
        и атомарно активирует продукт максимум один раз."""
        body = await _read_payload(request)
        obj = body.get("object") if isinstance(body.get("object"), dict) else {}
        payment_id = str((obj.get("payment_id") if body.get("event")=="refund.succeeded" else obj.get("id"))
                         or body.get("payment_id") or "").strip()
        if payment_id and not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", payment_id):
            return _json_response({"ok":False, "error":"bad_payment_id"}, status=400)
        if not payment_id:
            return _json_response({"ok": False, "error": "missing_payment_id"}, status=400)
        try:
            live = await yukassa_api.get_payment_status(payment_id)
        except Exception as exc:
            logger.error("yookassa webhook verify failed for %s: %s", payment_id, exc)
            return _json_response({"ok": False, "error": "verify_failed"}, status=502)

        yk_status = str((live or {}).get("status") or "")
        try:
            if await gifts.reconcile(payment_id, live, getattr(web_app.get("bot_app"), "bot", None)):
                return _json_response({"ok":True, "kind":"gift"})
        except gifts.Error:
            return _json_response({"ok":False, "error":"verification_failed"}, status=409)
        cert = database.get_gift_certificate_by_payment_id(payment_id)
        if cert:
            state = await _reconcile_cert_order(cert["code"], live_status=yk_status)
            return _json_response({"ok": True, "kind": "cert", "status": (state or {}).get("status")})

        sub = database.get_subscription_by_payment_id(payment_id)
        if sub:
            state = await _reconcile_sub_order(int(sub["id"]), live_status=yk_status)
            return _json_response({"ok": True, "kind": "subscription", "status": (state or {}).get("status")})

        return _json_response({"ok": True, "kind": "unknown_ignored"})

    # ─── 5. КАБИНЕТ МАСТЕРА (schedule, dossier, note, push_key, push, my_salary) ─

    def _require_master_or_owner(ident: dict | None, body: dict) -> tuple[int | None, web.Response | None]:
        if not ident:
            return None, _json_response({"ok": False, "error": "unauthorized"}, status=401)
        if ident["role"] not in ("master", "owner", "admin"):
            return None, _json_response(
                {"ok": False, "error": "forbidden", "message": "Раздел доступен только сотрудникам салона."},
                status=403,
            )
        if ident["role"] == "master" and not ident["staff_id"]:
            return None, _json_response(
                {"ok": False, "error": "forbidden", "message": "Раздел доступен только мастерам салона."},
                status=403,
            )
        session_sid = int(ident["staff_id"]) if ident.get("staff_id") else int(CLUB_MASTERS_CATALOG[0]["id"])
        # Если мастер пытается передать чужой staff_id — жёстко блокируем (403)
        req_sid = body.get("staff_id")
        if req_sid is not None and str(req_sid).strip() != "":
            try:
                req_sid_int = int(req_sid)
            except (TypeError, ValueError):
                return None, _json_response({"ok": False, "error": "bad_staff"}, status=400)
            if ident["role"] == "master" and req_sid_int != session_sid:
                return None, _json_response(
                    {"ok": False, "error": "forbidden", "message": "Доступ к данным другого мастера запрещён."},
                    status=403,
                )
            if ident["role"] in ("owner", "admin"):
                if req_sid_int not in CLUB_MASTER_BY_ID:
                    return None, _json_response({"ok": False, "error": "bad_staff"}, status=400)
                return req_sid_int, None
        return session_sid, None

    async def schedule_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err is not None:
            return b_err
        ident = _resolve_ident(request, body)
        mode = str(body.get("mode") or "view").strip().lower()

        if mode == "staff_client_lookup":
            staff_id, err_resp = _require_master_or_owner(ident, body)
            if err_resp is not None:
                return err_resp
            if ident["role"] not in ("owner", "admin"):
                return _json_response({"ok": False, "error": "forbidden"}, status=403)
            raw = str(body.get("client_phone") or "").strip()
            digits = re.sub(r"\D", "", raw)
            incomplete = len(digits) == 10 and (raw.startswith("+") or digits.startswith(("7", "8")))
            phone = _normalize_phone_digits(raw)
            if incomplete or not re.fullmatch(r"\+?[0-9\s().-]+", raw) or not re.fullmatch(r"7[0-9]{10}", phone):
                return _json_response({"ok": False, "error": "bad_client_phone"}, status=400)
            actor = f"{ident['role']}:{ident['chat_id']}"
            if not _club_rate_ok(_STAFF_PHONE_LOOKUPS, actor, 30, 60):
                return _json_response({"ok": False, "error": "rate_limited"}, status=429)
            try:
                name = await asyncio.to_thread(_booking_name_for_phone, yc, phone)
            except Exception:
                return _json_response({"ok": False, "error": "lookup_unavailable"}, status=502)
            guard.record(database, ident, "lookup")
            return _json_response({"ok": True, "client_name": name})

        if mode == "staff_book":
            paid_sources = ("vk", "direct")
            manual_sources = ("2gis", "yandex_maps", "sarafan", "instagram")
            if "ad_source" in body or "ad_id" in body:
                if not ident or ident["role"] not in ("master", "owner", "admin"):
                    return _json_response({"ok":False,"error":"forbidden"},status=403)
                src,ad=body.get("ad_source"),body.get("ad_id","")
                if (src not in (*paid_sources, *manual_sources) or not isinstance(ad,str)
                        or (ad and not re.fullmatch("[1-9][0-9]{0,18}",ad))
                        or (src in manual_sources and ad)):
                    return _json_response({"ok":False,"error":"bad_ad","message":"Проверьте источник и номер объявления."},status=400)
            staff_id, err_resp = _require_master_or_owner(ident, body)
            if err_resp is not None:
                return err_resp
            assert ident is not None and staff_id is not None

            date_str = str(body.get("date") or "").strip()
            time_str = str(body.get("time") or "").strip()
            if not (_DATE_RE.fullmatch(date_str) and _TIME_RE.fullmatch(time_str)):
                return _json_response(
                    {"ok": False, "error": "bad_datetime", "message": "Выберите корректные дату и время записи."},
                    status=400,
                )
            service_ids = _parse_service_ids(body.get("service_ids") or body.get("services"))
            if not service_ids:
                return _json_response(
                    {"ok": False, "error": "missing_services", "message": "Выберите хотя бы одну услугу для записи."},
                    status=400,
                )
            client_name = str(body.get("client_name") or "").strip()[:80]
            if len(client_name) < 2:
                return _json_response(
                    {"ok": False, "error": "bad_client_name", "message": "Введите имя клиента (минимум 2 символа)."},
                    status=400,
                )
            raw_phone = str(body.get("client_phone") or "").strip()
            norm_phone = _normalize_phone_digits(raw_phone)
            if len(norm_phone) != 11 or not norm_phone.startswith("7"):
                return _json_response(
                    {"ok": False, "error": "bad_client_phone", "message": "Введите корректный телефон клиента (+7 9XX XXX-XX-XX)."},
                    status=400,
                )
            comment = str(body.get("comment") or "").strip()[:500]
            iso_dt = f"{date_str}T{time_str}:00"
            req_id = str(body.get("request_id") or "").strip()[:120]
            actor_key = f"staff:{ident['chat_id']}"

            async with _get_lock(_USER_LOCKS, f"staff_book:{staff_id}:{date_str}"):
                if req_id:
                    cached = database.club_idempotency_get("staff_book", actor_key, req_id)
                    if cached:
                        return _json_response(cached[1], status=cached[0])

                res = await asyncio.to_thread(
                    yc.create_booking,
                    staff_id,
                    service_ids,
                    iso_dt,
                    client_name,
                    "+" + norm_phone,
                    comment,
                )
                if not res.get("success"):
                    code = res.get("code") or "booking_failed"
                    st_http = 409 if code == "slot_taken" else (502 if code == "yclients_unavailable" else 400)
                    return _json_response({
                        "ok": False,
                        "error": code,
                        "message": res.get("error") or "Не удалось создать запись в YClients. Проверьте свободное время.",
                    }, status=st_http)

                yc._clear_staff_day_caches(staff_id, date_str)
                _fire_record_event("create", res.get("record_id"))
                guard.record(database, ident, "create", f"{staff_id} {date_str} {time_str}")
                ok_payload = {
                    "ok": True,
                    "record_id": res.get("record_id"),
                    "staff_id": staff_id,
                    "master_name": CLUB_MASTER_BY_ID[staff_id]["name"],
                    "date": date_str,
                    "time": time_str,
                    "client_name": client_name,
                    "service_ids": service_ids,
                }
                if "ad_source" in body:
                    try:
                        import ad_performance
                        ok_payload["ad_saved"]=bool(await asyncio.to_thread(
                            ad_performance.remember_source,src,
                            res.get("record_id"),date_str,ad,"manual"))
                    except Exception:
                        ok_payload["ad_saved"]=False
                if req_id:
                    database.club_idempotency_set("staff_book", actor_key, req_id, 200, ok_payload)
                return _json_response(ok_payload, status=200)

        if mode in ("staff_move", "staff_cancel"):
            if not ident or ident["role"] not in ("master", "owner", "admin") or (ident["role"] == "master" and not ident["staff_id"]):
                return _json_response({"ok": False, "error": "forbidden", "message": "Доступно только сотрудникам салона."}, status=403)
            try:
                record_id = int(body.get("record_id") or 0)
            except (TypeError, ValueError):
                record_id = 0
            if record_id <= 0:
                return _json_response({"ok": False, "error": "bad_record_id", "message": "Не указан ID записи."}, status=400)

            rec, author_staff_id, err_resp = await _load_verified_master_record(ident, record_id)
            if err_resp is not None:
                return err_resp
            assert rec is not None and author_staff_id is not None

            old_dt = _parse_record_msk(rec)
            old_date_str = old_dt.strftime("%Y-%m-%d") if old_dt else ""
            old_sid_raw = rec.get("staff_id") or ((rec.get("staff") or {}).get("id") if isinstance(rec.get("staff"), dict) else None)
            old_sid = int(old_sid_raw) if old_sid_raw else author_staff_id

            if mode == "staff_cancel":
                with contextlib.suppress(Exception):
                    database.mark_cancel_actor(record_id, "staff")
                res = await asyncio.to_thread(yc.cancel_booking, record_id)
                if not (res or {}).get("success"):
                    return _json_response({
                        "ok": False,
                        "error": "cancel_failed",
                        "message": (res or {}).get("error") or "YClients отклонил отмену записи.",
                    }, status=409)
                if old_date_str:
                    yc._clear_staff_day_caches(old_sid, old_date_str)
                with contextlib.suppress(Exception):
                    loyalty.refund_for_cancelled_record(record_id)
                _fire_record_event("delete", record_id, rec)
                guard.record(database, ident, "cancel", f"{old_sid} {old_date_str or ''}")
                return _json_response({"ok": True, "record_id": record_id, "cancelled": True})

            new_date = str(body.get("date") or "").strip()
            new_time = str(body.get("time") or "").strip()
            if not (_DATE_RE.fullmatch(new_date) and _TIME_RE.fullmatch(new_time)):
                return _json_response(
                    {"ok": False, "error": "bad_datetime", "message": "Укажите новые дату и время записи."},
                    status=400,
                )
            target_sid = old_sid
            if body.get("target_staff_id") is not None and str(body.get("target_staff_id")).strip() != "":
                try:
                    cand_target = int(body["target_staff_id"])
                except (TypeError, ValueError):
                    return _json_response({"ok": False, "error": "bad_staff"}, status=400)
                if ident["role"] == "master" and cand_target != author_staff_id:
                    return _json_response(
                        {"ok": False, "error": "forbidden", "message": "Передача записи другому мастеру доступна руководителю."},
                        status=403,
                    )
                if cand_target not in CLUB_MASTER_BY_ID:
                    return _json_response({"ok": False, "error": "bad_staff"}, status=400)
                target_sid = cand_target

            new_dt_str = f"{new_date} {new_time}:00"
            with contextlib.suppress(Exception):
                database.mark_reschedule_actor(record_id, "staff")
            res = await asyncio.to_thread(
                yc.reschedule_booking,
                record_id,
                new_dt_str,
                None,
                target_sid if target_sid != old_sid else None,
            )
            if not (res or {}).get("success"):
                return _json_response({
                    "ok": False,
                    "error": "reschedule_failed",
                    "message": (res or {}).get("error") or "Новое время недоступно в YClients. Исходная запись сохранена.",
                }, status=409)

            if old_date_str:
                yc._clear_staff_day_caches(old_sid, old_date_str)
            yc._clear_staff_day_caches(target_sid, new_date)
            _fire_record_event("update", record_id)
            guard.record(database, ident, "move", f"{target_sid} {new_date} {new_time}")
            return _json_response({
                "ok": True,
                "record_id": int(res.get("record_id") or record_id),
                "date": new_date,
                "time": new_time,
                "staff_id": target_sid,
                "master_name": CLUB_MASTER_BY_ID[target_sid]["name"],
            })

        staff_id, err_resp = _require_master_or_owner(ident, body)
        if err_resp is not None:
            return err_resp
        assert staff_id is not None

        if mode == "request_window_fill":
            if request.method != "POST":
                return _json_response({"ok": False, "error": "method"}, status=405)
            if (not ident or ident["role"] != "master" or staff_id != ident["staff_id"]
                    or staff_id not in CLUB_MASTER_IDS or staff_id == business_rules.OWNER_STAFF_ID):
                return _json_response({"ok": False, "error": "forbidden"}, status=403)
            if not ident["consent_given"]:
                return _json_response({"ok": False, "error": "needs_consent"}, status=403)
            cur_msk = now_fn().astimezone(MOSCOW_TZ)
            today_iso = cur_msk.date().isoformat()
            tomorrow_iso = (cur_msk.date() + timedelta(days=1)).isoformat()
            slot_date = str(body.get("date") or today_iso).strip()
            slot_win = str(body.get("window") or "").strip()[:32]
            if slot_date not in (today_iso, tomorrow_iso) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d[–-](?:[01]\d|2[0-3]):[0-5]\d", slot_win):
                return _json_response({"ok": False, "error": "bad_window", "message": "Проверьте дату и интервал окна."}, status=400)
            try:
                sched_chk = await asyncio.to_thread(yc.get_staff_schedule, staff_id, slot_date, slot_date)
                recs_chk = await asyncio.to_thread(yc._records_for_schedule_change, staff_id, slot_date)
            except Exception:
                return _json_response({"ok": False, "error": "crm_unavailable", "message": "Не удалось сверить окно с YCLIENTS."}, status=502)
            shifts_chk = insights.working(sched_chk, slot_date)
            busy_chk = []
            for r in (recs_chk or []):
                if not isinstance(r, dict) or not master_maya._scoped(r, staff_id):
                    continue
                dt_r, len_r = insights.stamp(r), insights.duration(r)
                if dt_r and dt_r.date().isoformat() == slot_date and len_r:
                    st_m = dt_r.hour * 60 + dt_r.minute
                    busy_chk.append((st_m, st_m + len_r))
            cur_min = cur_msk.hour * 60 + cur_msk.minute if slot_date == today_iso else 0
            free_gaps = [(max(a, cur_min), b) for a, b in insights.gaps(shifts_chk, busy_chk) if b - max(a, cur_min) >= 45]
            if not free_gaps:
                return _json_response({"ok": False, "error": "window_closed", "message": "Это окно уже занято в YCLIENTS."}, status=409)
            cand_cnt = max(0, min(500, int(body.get("candidates") or 0)))
            pot_rub = max(0, min(100000, int(body.get("potential_earn_rub") or 0)))
            m_name = CLUB_MASTER_BY_ID[staff_id]["name"]
            saved_req = database.create_window_fill_request(
                staff_id, m_name, slot_date, slot_win, cand_cnt, pot_rub, company_id=CLUB_COMPANY_ID,
            )
            if send_push_fn:
                day_word = "сегодня" if slot_date == today_iso else "завтра"
                cand_tail = f" · своих постоянников к возврату: {cand_cnt}" if cand_cnt > 0 else ""
                for target_sid in (int(business_rules.OWNER_STAFF_ID), int(getattr(business_rules, "ADMIN_STAFF_ID", 6047940))):
                    with contextlib.suppress(Exception):
                        await send_push_fn(
                            {"staff_id": target_sid},
                            title=f"Окно у мастера · {m_name.split()[0]}",
                            body=f"Просит заполнить окно {day_word} {slot_win}{cand_tail}.",
                            url="/app/?tab=schedule",
                            tag=f"winfill-{staff_id}-{slot_date}-{slot_win}",
                            data={"event": "schedule.window_fill", "staff_id": staff_id, "date": slot_date},
                        )
            return _json_response({
                "ok": True,
                "request": saved_req,
                "message": f"Заявка на окно {slot_win} передана администратору.",
            })

        if mode == "resolve_window_fill":
            if request.method != "POST":
                return _json_response({"ok": False, "error": "method"}, status=405)
            if not ident or ident["role"] not in ("owner", "admin"):
                return _json_response({"ok": False, "error": "forbidden"}, status=403)
            try:
                req_id = int(body.get("request_id") or 0)
            except (TypeError, ValueError):
                req_id = 0
            if req_id <= 0:
                return _json_response({"ok": False, "error": "bad_request"}, status=400)
            resolved = database.resolve_window_fill_request(req_id, company_id=CLUB_COMPANY_ID)
            return _json_response({"ok": True, "resolved": resolved})

        if mode == "master_chat":
            if request.method != "POST":
                return _json_response({"ok": False, "error": "method"}, status=405)
            if (not ident or ident["role"] != "master" or staff_id != ident["staff_id"]
                    or staff_id not in CLUB_MASTER_IDS or staff_id == business_rules.OWNER_STAFF_ID
                    or any(k in body for k in ("client_id", "target_staff_id", "yc_client_id", "chat_id"))):
                return _json_response({"ok": False, "error": "forbidden"}, status=403)
            if not ident["consent_given"]:
                return _json_response({"ok": False, "error": "needs_consent"}, status=403)
            try:
                if body.get("automatic") is True:
                    answer = await asyncio.to_thread(
                        master_maya.automatic_reply, yc, staff_id, now_fn().astimezone(MOSCOW_TZ),
                        body.get("seen"),
                    )
                else:
                    answer = await asyncio.to_thread(
                        master_maya.answer, yc, staff_id, now_fn().astimezone(MOSCOW_TZ), body,
                    )
            except master_maya.InvalidRequest:
                return _json_response({"ok": False, "error": "bad_request",
                                       "message": "Откройте смену на сегодня или завтра."}, status=400)
            except Exception as exc:
                logger.warning("master_chat lookup failed (%s)", type(exc).__name__)
                return _json_response({"ok": False, "error": "crm_unavailable",
                                       "message": "Не удалось сверить смену с YCLIENTS. Попробуйте ещё раз."}, status=502)
            return _json_response({"ok": True, **answer})

        cur_msk = now_fn().astimezone(MOSCOW_TZ)
        date_str = str(body.get("date") or "").strip() or cur_msk.date().isoformat()
        if not _DATE_RE.fullmatch(date_str):
            return _json_response({"ok": False, "error": "bad_date", "message": "Укажите дату YYYY-MM-DD."}, status=400)

        # Fast in-memory badge lookup from local salon_insights snapshot (0 YCLIENTS HTTP calls!)
        _snap_dir = getattr(salon_insights, "directory", None) if "salon_insights" in locals() else None
        _cid_visits_map: dict[int, int] = {}
        if _snap_dir is not None and getattr(_snap_dir, "people", None):
            for _g in _snap_dir.people.values():
                _cnt = len(_g.get("past") or ())
                for _c in (_g.get("cids") or ()):
                    _cid_visits_map[int(_c)] = _cnt

        def _fast_badge(cid_int: int) -> tuple[str, str, int]:
            cnt = _cid_visits_map.get(cid_int, 0)
            if cnt >= 2:
                return ("regular", "Постоянник", cnt)
            if cnt == 1:
                return ("repeat", "Повторный", 1)
            return ("new", "Новенький", 0)

        _sched_cache = getattr(register_club_routes, "_staff_sched_cache", None)
        if _sched_cache is None:
            _sched_cache = {}
            register_club_routes._staff_sched_cache = _sched_cache

        async def _cached_staff_schedule(sid_i: int, d_iso: str):
            ck = (sid_i, d_iso)
            hit = _sched_cache.get(ck)
            now_m = time.monotonic()
            if hit and (now_m - hit[0]) < 90.0:
                return hit[1]
            rows = await asyncio.to_thread(yc.get_staff_schedule, sid_i, d_iso, d_iso)
            if rows and isinstance(rows[0], dict) and rows[0].get("error"):
                raise CRMUnavailableError(str(rows[0]["error"]))
            _sched_cache[ck] = (now_m, rows)
            if len(_sched_cache) > 250:
                cutoff = now_m - 120.0
                for k_old in [k for k, v in _sched_cache.items() if v[0] < cutoff]:
                    _sched_cache.pop(k_old, None)
            return rows

        if mode == "day_grid":
            if not ident or ident["role"] not in ("owner", "admin"):
                return _json_response({"ok": False, "error": "forbidden"}, status=403)
            adm_contacts = database.list_salon_admin_contacts() if hasattr(database, "list_salon_admin_contacts") else []
            adm_sids = [
                int(adm_c.get("yclients_staff_id") or getattr(business_rules, "ADMIN_STAFF_ID", 6047940))
                for adm_c in adm_contacts
            ]
            master_ids = [int(m["id"]) for m in CLUB_MASTERS_CATALOG]

            async def _safe_sched(sid_i: int):
                try:
                    return await _cached_staff_schedule(sid_i, date_str)
                except Exception:
                    return []

            try:
                all_recs_task = asyncio.to_thread(yc.get_company_records, date_str, date_str, 5, True)
                sched_tasks = [_safe_sched(sid_i) for sid_i in (*master_ids, *adm_sids)]
                gathered = await asyncio.gather(all_recs_task, *sched_tasks)
                all_day_recs = gathered[0] or []
                sched_by_sid = dict(zip((*master_ids, *adm_sids), gathered[1:]))
            except Exception as exc:
                logger.error("day_grid load failed date=%s: %s", date_str, exc)
                return _json_response(
                    {"ok": False, "error": "crm_unavailable", "message": "Не удалось загрузить график из YClients."},
                    status=502,
                )

            recs_by_sid: dict[int, list[tuple[datetime, dict]]] = {sid_i: [] for sid_i in master_ids}
            all_rec_ids = []
            _day_rec_cache = getattr(register_club_routes, "_day_rec_cache", None)
            if _day_rec_cache is None:
                _day_rec_cache = {}
                register_club_routes._day_rec_cache = _day_rec_cache
            _now_rc = time.monotonic()
            for rec in all_day_recs:
                if not isinstance(rec, dict) or rec.get("deleted") or _is_gift_or_tech_record(rec):
                    continue
                if rec.get("id") is not None:
                    try:
                        _day_rec_cache[int(rec["id"])] = (_now_rc, rec)
                    except (TypeError, ValueError):
                        pass
                if rec.get("attendance") == -1 or rec.get("visit_attendance") == -1:
                    continue
                sid_r = rec.get("staff_id") or ((rec.get("staff") or {}).get("id") if isinstance(rec.get("staff"), dict) else None)
                try:
                    sid_int = int(sid_r) if sid_r is not None else 0
                except (TypeError, ValueError):
                    sid_int = 0
                if sid_int not in recs_by_sid:
                    continue
                dt_msk = _parse_record_msk(rec)
                if not dt_msk or dt_msk.date().isoformat() != date_str:
                    continue
                recs_by_sid[sid_int].append((dt_msk, rec))
                if rec.get("id") is not None:
                    all_rec_ids.append(rec.get("id"))

            atmo_map: dict[int, str] = {}
            if all_rec_ids and hasattr(database, "get_visit_atmospheres"):
                with contextlib.suppress(Exception):
                    atmo_map = database.get_visit_atmospheres(all_rec_ids, company_id=CLUB_COMPANY_ID)

            columns_out = []
            for m in CLUB_MASTERS_CATALOG:
                m_sid = int(m["id"])
                m_sched_rows = sched_by_sid.get(m_sid) or []
                shift_row = next(
                    (r for r in m_sched_rows if isinstance(r, dict) and str(r.get("date") or "")[:10] == date_str),
                    {},
                )
                shift_slots = shift_row.get("slots") or []
                is_working = bool(shift_row.get("is_working") and shift_slots)
                m_recs = sorted(recs_by_sid.get(m_sid) or [], key=lambda pair: pair[0])
                items_col = []
                for dt_msk, rec in m_recs:
                    c_obj = rec.get("client") if isinstance(rec.get("client"), dict) else {}
                    c_id = int(c_obj["id"]) if c_obj.get("id") and str(c_obj["id"]).isdigit() else None
                    st_code, st_label, comp_cnt = _fast_badge(c_id) if c_id else ("new", "Новенький", 0)
                    svcs = [str(s.get("title") or "Услуга").strip() for s in (rec.get("services") or []) if isinstance(s, dict)]
                    total_cost = sum(
                        round(float(s.get("cost") if s.get("cost") is not None else (s.get("price_min") or 0))) * max(1, int(s.get("amount") or 1))
                        for s in (rec.get("services") or [])
                        if isinstance(s, dict)
                    )
                    dur_sec = int(rec.get("seance_length") or rec.get("length") or 3600)
                    items_col.append({
                        "record_id": rec.get("id"),
                        "time": dt_msk.strftime("%H:%M"),
                        "end_time": (dt_msk + timedelta(seconds=max(60, dur_sec))).strftime("%H:%M"),
                        "client_name": (c_obj.get("name") or "Гость").strip() or "Гость",
                        "services": svcs,
                        "services_label": ", ".join(svcs) if svcs else "Услуга",
                        "total_cost": total_cost,
                        "guest_status_code": st_code,
                        "guest_status_label": st_label,
                        "completed_visits": comp_cnt,
                        "atmosphere": resolve_record_atmosphere(rec, atmo_map),
                        "advice": None,
                        "attendance": rec.get("attendance", 0),
                    })
                columns_out.append({
                    "staff_id": m_sid,
                    "master_name": m["name"],
                    "is_working": is_working,
                    "shift_slots": shift_slots,
                    "records": items_col,
                })

            admins_day_out = []
            for adm_c, adm_sid in zip(adm_contacts, adm_sids):
                adm_rows = sched_by_sid.get(adm_sid) or []
                adm_row = next(
                    (r for r in adm_rows if isinstance(r, dict) and str(r.get("date") or "")[:10] == date_str),
                    {},
                )
                adm_slots = adm_row.get("slots") or []
                admins_day_out.append({
                    "staff_id": adm_sid,
                    "name": str(adm_c.get("label") or "Виктория"),
                    "shift_rate_rub": int(adm_c.get("shift_rate_rub") or getattr(business_rules, "ADMIN_SHIFT_RATE_RUB", 2500)),
                    "is_working": bool(adm_row.get("is_working") and adm_slots),
                    "shift_slots": adm_slots,
                })

            window_fill_requests_out = []
            if hasattr(database, "list_open_window_fill_requests"):
                with contextlib.suppress(Exception):
                    window_fill_requests_out = database.list_open_window_fill_requests(
                        cur_msk.date().isoformat(), company_id=CLUB_COMPANY_ID,
                    )

            return _json_response({
                "ok": True,
                "date": date_str,
                "today": cur_msk.date().isoformat(),
                "columns": columns_out,
                "admins_day": admins_day_out,
                "window_fill_requests": window_fill_requests_out,
            })

        try:
            sched_rows, day_recs = await asyncio.gather(
                _cached_staff_schedule(staff_id, date_str),
                asyncio.to_thread(yc._records_for_schedule_change, staff_id, date_str),
            )
        except Exception as exc:
            logger.error("master schedule load failed staff=%s date=%s: %s", staff_id, date_str, exc)
            return _json_response(
                {"ok": False, "error": "crm_unavailable", "message": "Не удалось загрузить расписание из YClients."},
                status=502,
            )

        shift_row = next(
            (r for r in (sched_rows or []) if isinstance(r, dict) and str(r.get("date") or "")[:10] == date_str),
            {},
        )
        shift_slots = shift_row.get("slots") or []
        is_working = bool(shift_row.get("is_working") and shift_slots)

        active_recs = []
        client_ids_to_check: set[int] = set()
        for rec in (day_recs or []):
            if not isinstance(rec, dict) or rec.get("deleted") or _is_gift_or_tech_record(rec):
                continue
            if rec.get("attendance") == -1 or rec.get("visit_attendance") == -1:
                continue
            dt_msk = _parse_record_msk(rec)
            if not dt_msk or dt_msk.date().isoformat() != date_str:
                continue
            active_recs.append((dt_msk, rec))
            cid = (rec.get("client") or {}).get("id") if isinstance(rec.get("client"), dict) else None
            if cid:
                try:
                    client_ids_to_check.add(int(cid))
                except (TypeError, ValueError):
                    pass

        active_recs.sort(key=lambda pair: pair[0])

        atmo_by_record: dict[int, str] = {}
        if hasattr(database, "get_visit_atmospheres"):
            with contextlib.suppress(Exception):
                atmo_by_record = database.get_visit_atmospheres(
                    [r.get("id") for _, r in active_recs if r.get("id") is not None],
                    company_id=CLUB_COMPANY_ID,
                )

        # Подсчитываем реальные завершённые визиты каждого гостя для индикатора Новенький / Постоянник
        # Мгновенно из локального среза (без десятков последовательных запросов в YCLIENTS API!)
        badge_by_cid: dict[int, tuple[str, str, int]] = {}
        advice_by_record = {}
        if _cid_visits_map:
            for cid in client_ids_to_check:
                badge_by_cid[cid] = _fast_badge(cid)
        else:
            for cid in client_ids_to_check:
                badge_by_cid[cid] = ("new", "Новенький", 0)

        items_out = []
        for dt_msk, rec in active_recs:
            c_obj = rec.get("client") if isinstance(rec.get("client"), dict) else {}
            c_id = int(c_obj["id"]) if c_obj.get("id") and str(c_obj["id"]).isdigit() else None
            st_code, st_label, comp_cnt = badge_by_cid.get(c_id or -1, ("new", "Новенький", 0))
            svcs = [
                str(s.get("title") or "Услуга").strip()
                for s in (rec.get("services") or [])
                if isinstance(s, dict)
            ]
            total_cost = sum(
                round(float(s.get("cost") if s.get("cost") is not None else (s.get("price_min") or 0))) * max(1, int(s.get("amount") or 1))
                for s in (rec.get("services") or [])
                if isinstance(s, dict)
            )
            dur_sec = int(rec.get("seance_length") or rec.get("length") or 3600)
            items_out.append({
                "record_id": rec.get("id"),
                "time": dt_msk.strftime("%H:%M"),
                "end_time": (dt_msk + timedelta(seconds=max(60, dur_sec))).strftime("%H:%M"),
                "client_name": (c_obj.get("name") or "Гость").strip() or "Гость",
                "services": svcs,
                "services_label": ", ".join(svcs) if svcs else "Услуга",
                "total_cost": total_cost,
                "guest_status_code": st_code,
                "guest_status_label": st_label,
                "completed_visits": comp_cnt,
                "atmosphere": resolve_record_atmosphere(rec, atmo_by_record),
                "advice": advice_by_record.get(rec.get("id")),
                "attendance": rec.get("attendance", 0),
            })

        master_meta = CLUB_MASTER_BY_ID[staff_id]
        admins_day_out: list[dict] = []
        if ident and ident["role"] in ("owner", "admin") and body.get("include_admin"):
            adm_contacts = database.list_salon_admin_contacts() if hasattr(database, "list_salon_admin_contacts") else []
            for adm_c in adm_contacts:
                adm_sid = int(adm_c.get("yclients_staff_id") or getattr(business_rules, "ADMIN_STAFF_ID", 6047940))
                try:
                    adm_rows = await asyncio.to_thread(yc.get_staff_schedule, adm_sid, date_str, date_str)
                    adm_row = next(
                        (r for r in (adm_rows or []) if isinstance(r, dict) and str(r.get("date") or "")[:10] == date_str),
                        {},
                    )
                    adm_slots = adm_row.get("slots") or []
                    admins_day_out.append({
                        "staff_id": adm_sid,
                        "name": str(adm_c.get("label") or "Виктория"),
                        "shift_rate_rub": int(adm_c.get("shift_rate_rub") or getattr(business_rules, "ADMIN_SHIFT_RATE_RUB", 2500)),
                        "is_working": bool(adm_row.get("is_working") and adm_slots),
                        "shift_slots": adm_slots,
                    })
                except Exception as exc:
                    logger.warning("admin schedule day load skipped staff=%s: %s", adm_sid, exc)

        window_fill_requests_out: list[dict] = []
        if ident and ident["role"] in ("owner", "admin") and body.get("include_admin"):
            if hasattr(database, "list_open_window_fill_requests"):
                with contextlib.suppress(Exception):
                    window_fill_requests_out = database.list_open_window_fill_requests(
                        cur_msk.date().isoformat(), company_id=CLUB_COMPANY_ID,
                    )

        return _json_response({
            "ok": True,
            "date": date_str,
            "today": cur_msk.date().isoformat(),
            "staff_id": staff_id,
            "master_name": master_meta["name"],
            "is_working": is_working,
            "shift_slots": shift_slots,
            "records": items_out,
            **({"admins_day": admins_day_out} if admins_day_out else {}),
            **({"window_fill_requests": window_fill_requests_out} if window_fill_requests_out else {}),
        })

    async def _load_verified_master_record(ident: dict, record_id: int) -> tuple[dict | None, int | None, web.Response | None]:
        """Проверяет связь сотрудника с записью филиала 503759 перед открытием досье или заметки."""
        if ident["role"] not in ("master", "owner", "admin"):
            return None, None, _json_response({"ok": False, "error": "forbidden"}, status=403)
        if ident["role"] in ("master", "owner") and not ident["staff_id"]:
            return None, None, _json_response({"ok": False, "error": "forbidden"}, status=403)
        author_staff_id = int(ident["staff_id"]) if ident.get("staff_id") else 0
        rec = None
        _day_rec_cache = getattr(register_club_routes, "_day_rec_cache", None) or {}
        _rc_hit = _day_rec_cache.get(record_id)
        if _rc_hit and (time.monotonic() - _rc_hit[0]) < 90.0:
            rec = _rc_hit[1]
        if not isinstance(rec, dict) or not rec:
            rec = await asyncio.to_thread(yc.get_record, record_id)
        if not isinstance(rec, dict) or not rec:
            return None, None, _json_response({"ok": False, "error": "not_found", "message": "Запись не найдена."}, status=404)
        rec_sid = rec.get("staff_id") or ((rec.get("staff") or {}).get("id") if isinstance(rec.get("staff"), dict) else None)
        try:
            rec_sid_int = int(rec_sid) if rec_sid is not None else -1
        except (TypeError, ValueError):
            rec_sid_int = -1
        if ident["role"] == "master" and rec_sid_int != author_staff_id:
            return None, None, _json_response(
                {"ok": False, "error": "forbidden", "message": "Досье доступно только мастеру этой записи."},
                status=403,
            )
        return rec, author_staff_id, None

    async def dossier_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err is not None:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        try:
            record_id = int(body.get("record_id") or 0)
        except (TypeError, ValueError):
            record_id = 0
        if record_id <= 0:
            return _json_response({"ok": False, "error": "bad_record_id"}, status=400)

        rec, author_staff_id, err_resp = await _load_verified_master_record(ident, record_id)
        if err_resp is not None:
            return err_resp
        assert rec is not None and author_staff_id is not None

        c_obj = rec.get("client") if isinstance(rec.get("client"), dict) else {}
        yc_cid = int(c_obj["id"]) if c_obj.get("id") and str(c_obj["id"]).isdigit() else None
        c_phone = str(c_obj.get("phone") or "").strip()
        c_phone_hash = pii_crypto.hash_phone(c_phone) if c_phone else ""
        c_name = (c_obj.get("name") or "Гость").strip() or "Гость"

        client_records: list[dict] = []
        dossier_cids: list[int] = [yc_cid] if yc_cid else []
        # 1) Fast RAM lookup of duplicate client cards from local salon_insights snapshot (0 YCLIENTS HTTP calls!)
        _snap_dir = getattr(salon_insights, "directory", None) if "salon_insights" in locals() else None
        _found_in_snap = False
        if _snap_dir is not None and getattr(_snap_dir, "people", None) and (yc_cid or c_phone_hash):
            for _g in _snap_dir.people.values():
                _g_cids = _g.get("cids") or ()
                _g_ph = str((_g.get("card") or ("", "", ""))[1] or "")
                if (yc_cid and yc_cid in _g_cids) or (c_phone_hash and _g_ph == c_phone_hash):
                    _found_in_snap = True
                    for _ec in _g_cids:
                        if int(_ec) not in dossier_cids:
                            dossier_cids.append(int(_ec))
                    break
        if c_phone and not _found_in_snap:
            try:
                _, _, extra_cids = await asyncio.to_thread(_resolve_yc_client_cards, yc, c_phone)
                for ec in extra_cids:
                    if ec not in dossier_cids:
                        dossier_cids.append(ec)
            except Exception:
                pass
        if dossier_cids:
            try:
                client_records = await asyncio.to_thread(
                    _fetch_merged_client_records, yc, dossier_cids, max_pages=2, raise_on_error=True
                )
            except Exception as exc:
                logger.error("dossier history load failed: %s", exc)
                return _json_response(
                    {"ok": False, "error": "crm_unavailable", "message": "Не удалось загрузить историю клиента из YClients."},
                    status=502,
                )

        cur_msk = now_fn().astimezone(MOSCOW_TZ)
        summ = summarize_client_records(client_records, now_dt=cur_msk)
        attended_history = [h for h in summ["history"] if h["status"] == "completed"]
        prev_masters = []
        for h in attended_history:
            mn = h.get("master_name") or ""
            if mn and mn not in prev_masters:
                prev_masters.append(mn)

        guest_wishes = database.get_client_wishes(
            yc_client_id=yc_cid,
            phone_hash=c_phone_hash,
        )
        # Личная заметка читается СТРОГО для текущего автора author_staff_id (ни owner, ни admin не видят чужих заметок)
        personal_note = (
            database.get_master_client_note(
                author_staff_id,
                yc_client_id=yc_cid,
                phone_hash=c_phone_hash,
                fallback_key=f"rec:{record_id}",
            )
            if author_staff_id > 0
            else {"note": "", "updated_at": None}
        )

        rec_dt = _parse_record_msk(rec)
        rec_sid_raw = rec.get("staff_id") or ((rec.get("staff") or {}).get("id") if isinstance(rec.get("staff"), dict) else None)
        try:
            rec_sid_val = int(rec_sid_raw) if rec_sid_raw is not None else author_staff_id
        except (TypeError, ValueError):
            rec_sid_val = author_staff_id
        rec_svcs = [
            str(s.get("title") or "Услуга").strip()
            for s in (rec.get("services") or [])
            if isinstance(s, dict)
        ]
        rec_svc_ids = [
            int(s["id"])
            for s in (rec.get("services") or [])
            if isinstance(s, dict) and str(s.get("id") or "").isdigit()
        ]
        rec_total_cost = sum(
            round(float(s.get("cost") if s.get("cost") is not None else (s.get("price_min") or 0))) * max(1, int(s.get("amount") or 1))
            for s in (rec.get("services") or [])
            if isinstance(s, dict)
        )
        rec_dur_min = max(15, round(int(rec.get("seance_length") or rec.get("length") or 3600) / 60))
        rec_atmo = resolve_record_atmosphere(rec)
        advice = None
        if ident["role"] in ("master", "owner") and rec_sid_val in CLUB_MASTER_BY_ID and rec_dt and rec_dt >= cur_msk - timedelta(hours=1):
            with contextlib.suppress(Exception):
                advice = await asyncio.wait_for(
                    asyncio.to_thread(
                        insights.for_record,
                        yc,
                        dict(rec, atmosphere=rec_atmo),
                        client_records,
                        cur_msk,
                        (guest_wishes or {}).get("wishes", ""),
                    ),
                    timeout=1.5,
                )

        return _json_response({
            "ok": True,
            "advice": advice,
            "record": {
                "record_id": record_id,
                "staff_id": rec_sid_val,
                "master_name": CLUB_MASTER_BY_ID.get(rec_sid_val, {}).get("name") or "Мастер",
                "date": rec_dt.strftime("%Y-%m-%d") if rec_dt else "",
                "time": rec_dt.strftime("%H:%M") if rec_dt else "",
                "duration_min": rec_dur_min,
                "total_cost": rec_total_cost,
                "services": rec_svcs,
                "service_ids": rec_svc_ids,
                "atmosphere": rec_atmo,
            },
            "client": {
                "name": c_name,
                "phone": c_phone if ident["role"] in ("owner", "admin") else _mask_phone(c_phone),
                "completed_visits": summ["completed_visits"],
                "status_code": summ["status_code"],
                "status_label": summ["status_label"],
                "previous_masters": prev_masters,
            },
            "wishes": guest_wishes,
            "personal_note": personal_note,
            "history": [
                {
                    "record_id": h["record_id"],
                    "date": h["date"],
                    "time": h["time"],
                    "master_name": h["master_name"],
                    "services": [s["title"] for s in h["services"]],
                    "total_cost": h["total_cost"],
                }
                for h in attended_history
            ],
        })

    async def note_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        if ident["role"] not in ("master", "owner") or not ident["staff_id"]:
            return _json_response({"ok": False, "error": "forbidden", "message": "Личные заметки доступны только мастерам."}, status=403)
        try:
            record_id = int(body.get("record_id") or 0)
        except (TypeError, ValueError):
            record_id = 0
        if record_id <= 0:
            return _json_response({"ok": False, "error": "bad_record_id"}, status=400)

        rec, author_staff_id, err_resp = await _load_verified_master_record(ident, record_id)
        if err_resp:
            return err_resp
        assert rec is not None and author_staff_id is not None

        note_text = str(body.get("note") if body.get("note") is not None else (body.get("text") or ""))
        if len(note_text.strip()) > 2000:
            return _json_response({"ok": False, "error": "too_long", "message": "Заметка до 2000 символов."}, status=400)

        c_obj = rec.get("client") if isinstance(rec.get("client"), dict) else {}
        yc_cid = int(c_obj["id"]) if c_obj.get("id") and str(c_obj["id"]).isdigit() else None
        c_phone = str(c_obj.get("phone") or "").strip()
        c_phone_hash = pii_crypto.hash_phone(c_phone) if c_phone else ""

        saved = database.save_master_client_note(
            author_staff_id,
            note_text,
            yc_client_id=yc_cid,
            phone_hash=c_phone_hash,
            fallback_key=f"rec:{record_id}",
            updated_at=now_fn().astimezone(MOSCOW_TZ).isoformat(timespec="seconds"),
        )
        return _json_response({"ok": True, **saved})

    # Chrome and the Android WebView do not share storage. A random handoff
    # grants only one registration and never exposes the app session to Chrome.
    android_tickets: dict[str, tuple[float, str, int]] = {}

    def _cancel_android_tickets(session: str):
        for ticket, (_, owner, _) in list(android_tickets.items()):
            if owner == session:
                android_tickets.pop(ticket, None)

    async def push_key_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        pub_key = derive_vapid_public_key_b64url(vapid_private_key)
        if not pub_key:
            return _json_response(
                {"ok": False, "error": "vapid_not_configured", "message": "Серверный VAPID-ключ Web Push не найден."},
                status=503,
            )
        return _json_response({"ok": True, "public_key": pub_key})

    async def push_handler(request: web.Request) -> web.Response:
        import admin_push
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        mode = str(body.get("mode") or "subscribe").strip().lower()
        if mode in ("android_key", "android_bind"):
            ticket = str(body.get("ticket", ""))
            grant = android_tickets.get(ticket)
            if (request.method != "POST" or "ticket" in request.query or
                    _extract_session_token(request, body) or not grant or grant[0] <= time.monotonic()):
                return _json_response({"ok": False, "error": "expired_ticket",
                                       "message": "Начните подключение заново в приложении."}, status=403)
            ident = _resolve_ident(request, {"session_token": grant[1]}, push_ticket=True)
            if not ident or ident["session_token"] != grant[1] or admin_push.binding_id(ident) != grant[2]:
                android_tickets.pop(ticket, None)
                return _json_response({"ok": False, "error": "expired_ticket"}, status=403)
        else:
            ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        if mode == "inbox":
            import notification_inbox
            data = await asyncio.to_thread(notification_inbox.list_for_ident, ident, 50)
            return _json_response({"ok": True, **data})
        if mode == "inbox_read":
            import notification_inbox
            await asyncio.to_thread(notification_inbox.mark_all_read, ident)
            return _json_response({"ok": True, "unread_count": 0})
        if mode == "haircut_reminder":
            return await haircuts.handle(request, body, ident, database, yc, push_db_fn, _json_response, now_fn)
        if ident["role"] == "guest":
            import guest_push
            _ensure_push_session_col()
            return await guest_push.handle(request,body,ident,mode,database,push_db_fn,client_push_fn,_json_response)
        if body.get("audience") == "guest":
            return _json_response({"ok":False,"error":"forbidden"},status=403)
        key = admin_push.binding_id(ident)
        if ident["role"] not in ("master", "owner", "admin") or not key:
            return _json_response({"ok": False, "error": "forbidden"}, status=403)
        if ident["role"] == "admin":
            if request.method != "POST" or not ident["session_token"] or not push_db_fn:
                return _json_response({"ok": False, "error": "session_required"}, status=403)
            _ensure_push_session_col()

        sub = body.get("subscription") if isinstance(body.get("subscription"), dict) else {}
        endpoint = str(body.get("endpoint") or sub.get("endpoint") or "").strip()
        session = ident["session_token"]
        if mode == "native_bind":
            if request.method != "POST" or not session or not push_db_fn:
                return _json_response({"ok": False, "error": "session_required"}, status=403)
            import native_fcm
            try:
                sub = native_fcm.subscription(body.get("fcm_token"), body.get("binding"), key)
            except ValueError:
                return _json_response({"ok": False, "error": "invalid_subscription"}, status=400)
            endpoint = sub["endpoint"]
            _cancel_android_tickets(session)
        elif endpoint.startswith("fcm:"):
            # Native devices may only be addressed through the authenticated session.
            return _json_response({"ok": False, "error": "invalid_subscription"}, status=400)
        if mode == "android_start":
            if request.method != "POST" or not session or not push_db_fn:
                return _json_response({"ok": False, "error": "session_required"}, status=403)
            _cancel_android_tickets(session)
            ticket = secrets.token_urlsafe(32)
            android_tickets[ticket] = (time.monotonic() + 300, session, key)
            asyncio.get_running_loop().call_later(300, android_tickets.pop, ticket, None)
            return _json_response({"ok": True, "ticket": ticket})
        if mode == "android_key":
            key = derive_vapid_public_key_b64url(vapid_private_key)
            if not key:
                return _json_response({"ok": False, "error": "vapid_not_configured"}, status=503)
            return _json_response({"ok": True, "public_key": key})
        if mode == "android_bind":
            keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
            if (not re.fullmatch(r"https://fcm[.]googleapis[.]com/(?:fcm/send|wp)/[A-Za-z0-9_:.=-]{8,4096}", endpoint)
                    or not re.fullmatch(r"[a-zA-Z0-9_-]{87}", str(keys.get("p256dh")))
                    or not re.fullmatch(r"[a-zA-Z0-9_-]{22}", str(keys.get("auth")))):
                return _json_response({"ok": False, "error": "invalid_subscription",
                                       "message": "Попробуйте подключить заново в Chrome."}, status=400)
            android_tickets.pop(ticket, None)
            sub = {"endpoint": endpoint, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]}}

        if ident["role"] == "admin":
            if mode in ("unsubscribe", "subscribe"):
                _cancel_android_tickets(session)
            return await admin_push.handle(body, ident, mode, sub, endpoint, database,
                                           push_db_fn, send_admin_push_fn, _json_response)

        # An Android wrapper can check/test only its own session. Never infer
        # this phone's status from an account-level device count.
        android = body.get("android") is True
        if android and mode in ("status", "test", "unsubscribe"):
            if not session or not push_db_fn:
                return _json_response({"ok": False, "error": "session_required"}, status=403)
            _ensure_push_session_col()
            with contextlib.closing(push_db_fn()) as conn:
                row = conn.execute(
                    "SELECT endpoint FROM master_push_subscriptions WHERE session_token=? AND staff_id=? LIMIT 1",
                    (session, int(ident["staff_id"])),
                ).fetchone()
                endpoint = row["endpoint"] if row else ""

        if mode == "unsubscribe":
            _cancel_android_tickets(session)
            _unbind_push(session_token=ident["session_token"])
            return _json_response({"ok": True, "subscribed": False})

        if mode == "status":
            bound = False
            devices_count = 0
            if push_db_fn:
                try:
                    from club_security import live_push
                    _ensure_push_session_col()
                    with contextlib.closing(push_db_fn()) as conn:
                        if endpoint and session:
                            row = conn.execute(
                                "SELECT id, staff_id, session_token FROM master_push_subscriptions WHERE endpoint = ? LIMIT 1",
                                (endpoint,),
                            ).fetchone()
                            if row and int(row["staff_id"] or 0) == int(ident["staff_id"]):
                                if row["session_token"] != session:
                                    # Auto-heal stale session_token on the same authenticated device!
                                    conn.execute(
                                        "UPDATE master_push_subscriptions SET session_token=?, updated_at=? WHERE id=?",
                                        (session, now_fn().astimezone(MOSCOW_TZ).strftime("%Y-%m-%dT%H:%M:%S"), int(row["id"])),
                                    )
                                    conn.commit()
                                bound = True
                        all_rows = conn.execute(
                            "SELECT staff_id, session_token FROM master_push_subscriptions WHERE staff_id = ?",
                            (int(ident["staff_id"]),),
                        ).fetchall()
                        devices_count = sum(
                            1 for r in all_rows
                            if live_push(database, r["session_token"], int(ident["staff_id"]))
                        )
                except Exception:
                    bound = False
            return _json_response({"ok": True, "subscribed": bound, "devices_count": devices_count,
                                   "native": bool(bound and android and endpoint.startswith("fcm:"))})

        if mode == "test":
            if (android or body.get("this_device") is True) and not endpoint:
                return _json_response({"ok": False, "error": "no_active_devices",
                                       "message": "Сначала подключите этот телефон."}, status=409)
            if not send_push_fn:
                return _json_response({"ok": False, "error": "push_sender_unavailable", "message": "Сервис отправки Web Push не подключён."}, status=503)
            if endpoint and session and push_db_fn:
                try:
                    _ensure_push_session_col()
                    with contextlib.closing(push_db_fn()) as conn:
                        conn.execute(
                            "UPDATE master_push_subscriptions SET session_token=?, updated_at=? WHERE endpoint=? AND staff_id=?",
                            (session, now_fn().astimezone(MOSCOW_TZ).strftime("%Y-%m-%dT%H:%M:%S"), endpoint, int(ident["staff_id"])),
                        )
                        conn.commit()
                except Exception:
                    pass
            master_obj = database.get_master_by_staff_id(int(ident["staff_id"])) or {
                "yclients_staff_id": int(ident["staff_id"]),
                "staff_id": int(ident["staff_id"]),
                "telegram_chat_id": int(ident["chat_id"]),
                "full_name": ident["display_name"],
            }
            sent_cnt = await send_push_fn(
                master_obj,
                title="Мужская Эстетика · Проверка Push",
                body="Уведомления о записях подключены на этом устройстве.",
                url="/app/?tab=schedule",
                tag=f"test-push-{ident['staff_id']}-{int(time.time())}",
                data={"event": "push.test"},
                only_endpoint=endpoint,
            )
            if not sent_cnt:
                return _json_response({
                    "ok": False,
                    "error": "no_active_devices",
                    "message": "Не удалось отправить уведомление. Проверьте разрешения и подключите устройство заново.",
                }, status=409)
            return _json_response({"ok": True, "sent": int(sent_cnt)})

        if mode not in ("subscribe", "android_bind", "native_bind"):
            return _json_response({"ok": False, "error": "invalid_mode"}, status=400)
        keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
        if mode != "native_bind" and (not endpoint.startswith("https://") or endpoint != sub.get("endpoint")
                                     or not keys.get("p256dh") or not keys.get("auth")):
            return _json_response({"ok": False, "error": "invalid_subscription", "message": "Некорректные данные Web Push подписки."}, status=400)

        saved = False
        ua = request.headers.get("User-Agent", "")
        if save_push_fn and mode == "subscribe":
            saved = bool(save_push_fn(int(ident["staff_id"]), int(ident["chat_id"]), sub, ua))
        if push_db_fn:
            _ensure_push_session_col()
            try:
                with contextlib.closing(push_db_fn()) as conn:
                    if not saved:
                        now_s = now_fn().astimezone(MOSCOW_TZ).isoformat(timespec="seconds")
                        conn.execute(
                            """
                            INSERT INTO master_push_subscriptions
                                (staff_id, telegram_chat_id, endpoint, subscription_json, user_agent, created_at, updated_at, session_token)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(endpoint) DO UPDATE SET
                                staff_id=excluded.staff_id,
                                telegram_chat_id=excluded.telegram_chat_id,
                                subscription_json=excluded.subscription_json,
                                user_agent=excluded.user_agent,
                                updated_at=excluded.updated_at,
                                session_token=excluded.session_token
                            """,
                            (
                                int(ident["staff_id"]),
                                int(ident["chat_id"]),
                                endpoint,
                                json.dumps(sub, ensure_ascii=False),
                                ua,
                                now_s,
                                now_s,
                                ident["session_token"] or None,
                            ),
                        )
                        saved = True
                    else:
                        conn.execute(
                            "UPDATE master_push_subscriptions SET session_token = ? WHERE endpoint = ?",
                            (ident["session_token"] or None, endpoint),
                        )
                    if mode in ("android_bind", "native_bind"):
                        conn.execute(
                            "DELETE FROM master_push_subscriptions WHERE session_token=? AND endpoint<>?",
                            (session, endpoint),
                        )
                    conn.commit()
            except Exception as exc:
                saved = False
                logger.error("push save sqlite error: %s", exc)

        if not saved:
            return _json_response({"ok": False, "error": "push_save_failed"}, status=500)
        if mode == "android_bind":
            return _json_response({"ok": True, "subscribed": True})
        return _json_response({"ok": True, "subscribed": True, "staff_id": int(ident["staff_id"])})

    async def my_salary_handler(request: web.Request) -> web.Response:
        """Действие `my_salary` (раздел 6 ТЗ):
        Сервер сам устанавливает личность сотрудника из сессии (чужую зарплату запросить невозможно).
        - Для мастера / владельца: выручка по услугам × процент (60% / 50% / 100%).
        - Для администратора (Виктория, ID 6047940): отработанные смены из графика YClients × фиксированная ставка за выход (2 500 ₽)."""
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if ident and ident.get("role") == "owner":
            unlock.require(database, ident, body, finance=True)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        is_admin_role = ident["role"] == "admin"
        if not is_admin_role and (ident["role"] not in ("master", "owner") or not ident["staff_id"]):
            return _json_response({"ok": False, "error": "forbidden", "message": "Раздел зарплаты доступен только сотрудникам салона."}, status=403)

        # В my_salary НИКТО не может подменить staff_id через параметры запроса: всегда строго своя сессия
        req_sid = body.get("staff_id")
        session_sid = int(ident["admin_staff_id"] or getattr(business_rules, "ADMIN_STAFF_ID", 6047940)) if is_admin_role else int(ident["staff_id"])
        if req_sid is not None and str(req_sid).strip() != "":
            try:
                if int(req_sid) != session_sid:
                    return _json_response(
                        {"ok": False, "error": "forbidden", "message": "Нельзя запрашивать зарплату другого сотрудника."},
                        status=403,
                    )
            except (TypeError, ValueError):
                return _json_response({"ok": False, "error": "bad_staff"}, status=400)

        cur_msk = now_fn().astimezone(MOSCOW_TZ)
        cycles = resolve_thursday_pay_cycles(cur_msk)
        sal_mode = str(body.get("mode") or "view").strip().lower()
        if sal_mode == "set_goal":
            if request.method != "POST":
                return _json_response({"ok": False, "error": "method"}, status=405)
            raw_target = body.get("target_rub")
            try:
                target_val = int(raw_target)
            except (TypeError, ValueError):
                return _json_response({"ok": False, "error": "bad_goal", "message": "Укажите сумму цели в рублях."}, status=400)
            if target_val != 0 and not (5000 <= target_val <= 500000):
                return _json_response({"ok": False, "error": "bad_goal", "message": "Цель должна быть от 5 000 до 500 000 ₽."}, status=400)
            database.set_master_weekly_goal(session_sid, target_val, company_id=CLUB_COMPANY_ID)

        requested_cycle = str(body.get("cycle") or "default").strip().lower()

        if requested_cycle in ("", "default"):
            selected = cycles["previous_cycle"] if cycles["is_thursday"] else cycles["open_cycle"]
        elif requested_cycle == "payout_today":
            selected = cycles["previous_cycle"]
        elif requested_cycle == "current":
            selected = cycles["open_cycle"]
        elif requested_cycle == "previous":
            selected = cycles["before_previous_cycle"] if cycles["is_thursday"] else cycles["previous_cycle"]
        elif requested_cycle == "before_previous":
            selected = cycles["before_previous_cycle"]
        else:
            return _json_response({"ok": False, "error": "bad_cycle", "message": "Неизвестный расчётный период."}, status=400)

        avail_cycles_list = (
            [
                {"key": "payout_today", "label": "К выплате сегодня", "start": cycles["previous_cycle"]["start"], "end": cycles["previous_cycle"]["end"]},
                {"key": "current", "label": "Новый период (с чт)", "start": cycles["open_cycle"]["start"], "end": cycles["open_cycle"]["end"]},
                {"key": "previous", "label": "Прошлая неделя", "start": cycles["before_previous_cycle"]["start"], "end": cycles["before_previous_cycle"]["end"]},
            ]
            if cycles["is_thursday"]
            else [
                {"key": "current", "label": "Текущий период", "start": cycles["open_cycle"]["start"], "end": cycles["open_cycle"]["end"]},
                {"key": "previous", "label": "Предыдущий период", "start": cycles["previous_cycle"]["start"], "end": cycles["previous_cycle"]["end"]},
            ]
        )

        if is_admin_role:
            adm_rate = int(ident.get("shift_rate_rub") or getattr(business_rules, "ADMIN_SHIFT_RATE_RUB", 2500))
            adm_name = ident.get("display_name") or "Виктория"
            try:
                adm_fin = await asyncio.to_thread(
                    calculate_admin_period_salary,
                    yc,
                    session_sid,
                    adm_rate,
                    selected["start"],
                    selected["end"],
                    name=adm_name,
                    now_dt=cur_msk,
                )
                new_thu_adm = None
                if cycles["is_thursday"]:
                    open_c = cycles["open_cycle"]
                    open_adm = (
                        adm_fin
                        if selected["start"] == open_c["start"]
                        else await asyncio.to_thread(
                            calculate_admin_period_salary,
                            yc,
                            session_sid,
                            adm_rate,
                            open_c["start"],
                            open_c["end"],
                            name=adm_name,
                            now_dt=cur_msk,
                        )
                    )
                    new_thu_adm = {
                        "cycle": "current",
                        "title": "Начисления нового четверга",
                        "start": open_c["start"],
                        "end": open_c["end"],
                        "payday": open_c["payday"],
                        "payment_model": "shift_fixed",
                        "shift_rate_rub": adm_rate,
                        "shifts_worked": open_adm["shifts_worked"],
                        "shifts_scheduled": open_adm["shifts_scheduled"],
                        "salary": open_adm["salary"],
                        "projected_salary": open_adm["projected_salary"],
                    }
            except CRMUnavailableError:
                return _json_response({
                    "ok": False,
                    "error": "crm_unavailable",
                    "message": "Не удалось получить график смен из YClients. Проверьте связь и повторите загрузку.",
                }, status=502)

            payout_status_label = (
                "Выплата подтверждена"
                if adm_fin["payout_confirmed"]
                else ("К выплате сегодня" if selected["is_payout_today"] else ("Рассчитано за период" if selected["is_closed"] else "Накоплено за период"))
            )
            return _json_response({
                "ok": True,
                "staff_id": session_sid,
                "name": adm_fin["name"],
                "role": "admin",
                "is_owner": False,
                "payment_model": "shift_fixed",
                "shift_rate_rub": adm_fin["shift_rate_rub"],
                "shifts_worked": adm_fin["shifts_worked"],
                "shifts_scheduled": adm_fin["shifts_scheduled"],
                "projected_salary": adm_fin["projected_salary"],
                "shifts_breakdown": adm_fin["shifts_breakdown"],
                "start": selected["start"],
                "end": selected["end"],
                "payday": selected["payday"],
                "gross": 0,
                "percent": 0,
                "salary": adm_fin["salary"],
                "cycle": selected["key"],
                "cycle_title": selected["title"],
                "is_closed": selected["is_closed"],
                "is_payout_today": selected["is_payout_today"],
                "is_thursday": cycles["is_thursday"],
                "payout_confirmed": adm_fin["payout_confirmed"],
                "payout_confirmed_at": adm_fin["payout_confirmed_at"],
                "payout_status_label": payout_status_label,
                "new_thursday": new_thu_adm,
                "available_cycles": avail_cycles_list,
            })

        goal_row = database.get_master_weekly_goal(session_sid, company_id=CLUB_COMPANY_ID) if hasattr(database, "get_master_weekly_goal") else None
        open_c = cycles["open_cycle"]
        need_separate_open = (selected["start"] != open_c["start"]) and (cycles["is_thursday"] or bool(goal_row))
        try:
            if need_separate_open:
                fin, open_fin_extra = await asyncio.gather(
                    asyncio.to_thread(calculate_period_finance, yc, selected["start"], selected["end"], now_dt=cur_msk),
                    asyncio.to_thread(calculate_period_finance, yc, open_c["start"], open_c["end"], now_dt=cur_msk),
                )
            else:
                fin = await asyncio.to_thread(
                    calculate_period_finance,
                    yc,
                    selected["start"],
                    selected["end"],
                    now_dt=cur_msk,
                )
                open_fin_extra = fin if selected["start"] == open_c["start"] else None
            new_thu_payload = None
            if cycles["is_thursday"]:
                open_fin = fin if selected["start"] == open_c["start"] else open_fin_extra
                open_row = open_fin["by_staff_id"][session_sid]
                new_thu_payload = {
                    "cycle": "current",
                    "title": "Начисления нового четверга",
                    "start": open_c["start"],
                    "end": open_c["end"],
                    "payday": open_c["payday"],
                    "gross": open_row["gross"],
                    "percent": open_row["percent"],
                    "salary": open_row["salary"],
                }
        except CRMUnavailableError:
            return _json_response({
                "ok": False,
                "error": "crm_unavailable",
                "message": "Не удалось получить данные об оплатах из YClients. Проверьте связь и повторите загрузку.",
            }, status=502)

        my_row = fin["by_staff_id"][session_sid]
        payout_status_label = (
            "Выплата подтверждена"
            if my_row["payout_confirmed"]
            else ("К выплате сегодня" if selected["is_payout_today"] else ("Рассчитано за период" if selected["is_closed"] else "Накоплено за период"))
        )

        open_cycle_salary = None
        if selected["start"] == open_c["start"]:
            open_cycle_salary = int(my_row["salary"])
        elif new_thu_payload is not None:
            open_cycle_salary = int(new_thu_payload["salary"])
        elif goal_row and open_fin_extra is not None:
            open_cycle_salary = int(open_fin_extra["by_staff_id"][session_sid]["salary"])
        if open_cycle_salary is None:
            open_cycle_salary = int(my_row["salary"]) if not selected["is_closed"] else 0

        target_goal_rub = int(goal_row["target_rub"]) if goal_row else 0
        weekly_goal_payload = {
            "target_rub": target_goal_rub,
            "open_cycle_start": open_c["start"],
            "open_cycle_end": open_c["end"],
            "open_cycle_payday": open_c["payday"],
            "open_cycle_salary": open_cycle_salary,
            "remaining_rub": max(0, target_goal_rub - open_cycle_salary) if target_goal_rub > 0 else 0,
            "progress_pct": min(100, round((open_cycle_salary / target_goal_rub) * 100)) if target_goal_rub > 0 else 0,
        }

        return _json_response({
            "ok": True,
            "staff_id": session_sid,
            "name": my_row["name"],
            "is_owner": my_row["is_owner"],
            "start": selected["start"],
            "end": selected["end"],
            "payday": selected["payday"],
            "gross": my_row["gross"],
            "percent": my_row["percent"],
            "salary": my_row["salary"],
            "cycle": selected["key"],
            "cycle_title": selected["title"],
            "is_closed": selected["is_closed"],
            "is_payout_today": selected["is_payout_today"],
            "is_thursday": cycles["is_thursday"],
            "payout_confirmed": my_row["payout_confirmed"],
            "payout_confirmed_at": my_row["payout_confirmed_at"],
            "payout_status_label": payout_status_label,
            "new_thursday": new_thu_payload,
            "weekly_goal": weekly_goal_payload,
            "available_cycles": avail_cycles_list,
        })

    # ─── 6. КАБИНЕТ РУКОВОДИТЕЛЯ (report, shift) — СТРОГО role == 'owner' ────

    def _require_owner(ident: dict | None) -> web.Response | None:
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)
        if ident["role"] != "owner":
            return _json_response(
                {"ok": False, "error": "forbidden", "message": "Доступ разрешён только руководителю салона."},
                status=403,
            )
        return None

    salon_insights = insights.Insights(
        yc, Path(database.DB_PATH).with_name(".club-insights-503759.enc"), CLUB_MASTER_BY_ID
    )

    if hasattr(web_app, "cleanup_ctx"):
        import maya_strategy
        web_app.cleanup_ctx.append(maya_strategy.monitor(salon_insights))
        import ad_performance
        web_app.cleanup_ctx.append(ad_performance.monitor(salon_insights,client_push_fn))

    async def owner_insights(body, cur, show_growth=False, full_phones=False):
        mode = body.get("mode")
        review = None
        if "return_group" in body:
            if not show_growth:
                return _json_response({"ok": False, "error": "forbidden"}, status=403)
            if mode != "clients" and not (mode == "maya_clients" and body.get("inline") is True):
                return _json_response({"ok": False, "error": "invalid_group"}, status=400)
            def review(phones):
                return insights.return_permissions(database, phones)
        key = "club_return_limit_503759"
        limit = insights.number(database.get_setting(key)) or insights.DEFAULT_LIMIT
        if mode == "client_limit":
            limit = insights.number(body.get("days"))
            if limit not in (60, 90, 120):
                return _json_response({"ok": False, "error": "bad_limit"}, status=400)
            database.set_setting(key, str(limit))
            return _json_response({"ok": True, "limit": limit})
        try:
            directory = await salon_insights.get(cur)
            want_export_all = bool(full_phones and body.get("export_all") is True and "return_group" not in body)
            if mode == "today_brief":
                result = await salon_insights.brief(directory, limit)
                if show_growth:
                    result['signal'] = await asyncio.to_thread(growth.signal, directory)
                    result['released'] = growth.overview()
            elif mode == "clients":
                result = await asyncio.to_thread(
                    directory.customers, body, limit,
                    review=review, include_cids=bool(full_phones), export_all=want_export_all,
                )
                if full_phones:
                    await asyncio.to_thread(insights.enrich_owner_phones, yc, database, result)
            else:
                result = await asyncio.to_thread(
                    insights.maya_answer, directory, body, limit,
                    review=review, include_cids=bool(full_phones), export_all=want_export_all,
                )
                if full_phones:
                    await asyncio.to_thread(insights.enrich_owner_phones, yc, database, result)
            return _json_response({"ok": True, **result})
        except insights.InvalidGroup:
            return _json_response({"ok": False, "error": "invalid_group",
                                   "message": "Обновите список и выберите группу заново."}, status=400)
        except Exception as exc:
            logger.warning("Club insights: %s", type(exc).__name__)
            return _json_response({"ok": False, "error": "insights_unavailable",
                                   "message": "Не удалось сверить базу с YCLIENTS. Повторите позже."}, status=503)

    async def report_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err is not None:
            return b_err
        ident = _resolve_ident(request, body)
        o_err = _require_owner(ident)
        if o_err is not None:
            return o_err
        assert ident is not None

        if body.get("mode") not in ("security","clients","maya_clients","client_limit"):
            unlock.require(database, ident, body, finance=True)
        cur_msk = now_fn().astimezone(MOSCOW_TZ)
        if body.get("mode") == "growth":
            if request.method!="POST":
                return _json_response({"ok":False,"error":"method"},status=405)
            try:
                result=await growth.handle(body,ident,yc,salon_insights,lambda:now_fn().astimezone(MOSCOW_TZ),client_push_fn)
                return _json_response({"ok":True,**result})
            except growth.Stop as exc:
                return _json_response({"ok":False,"message":str(exc)},status=exc.status)
            except Exception as exc:
                logger.warning("MAYA growth unavailable (%s)",type(exc).__name__)
                return _json_response({"ok":False,"message":"Не удалось сверить данные. Обновите план."},status=503)
        if body.get("mode") == "security":
            if not master_maya.is_stas(ident["chat_id"]) or not ident.get("session_token"):
                return _json_response({"ok": False, "error": "forbidden"}, status=403)
            if request.method != "POST":
                return _json_response({"ok": False, "error": "method"}, status=405)
            operation = body.get("operation", "view")
            if operation != "view":
                if body.get("confirm") is not True:
                    return _json_response({"ok": False, "error": "confirmation_required"}, status=400)
                try:
                    tokens = guard.change(database, ident, business_rules.OWNER_STAFF_ID,
                                          operation, str(body.get("target") or ""))
                except ValueError:
                    return _json_response({"ok": False, "error": "invalid_target",
                        "message": "Проверьте устройство и обновите список."}, status=409)
                for session in tokens:
                    _cancel_android_tickets(session)
                    _unbind_push(session_token=session)
            return _json_response(guard.summary(database, ident, business_rules.OWNER_STAFF_ID))
        if body.get("mode") == "maya_clients" and not master_maya.is_stas(ident["chat_id"]):
            return _json_response({"ok": False, "error": "forbidden"}, status=403)
        if body.get("mode") in ("clients", "today_brief", "maya_clients", "client_limit"):
            if body.get("mode") == "client_limit" and request.method != "POST":
                return _json_response({"ok": False, "error": "method"}, status=405)
            is_owner_stas = bool(
                ident.get("session_token")
                and ident.get("role") == "owner"
                and master_maya.is_stas(ident.get("chat_id"))
            )
            owner_unlocked_finance = bool(
                is_owner_stas
                and not unlock.inspect(database, ident, body, finance=True).get("locked", True)
            )
            return await owner_insights(body, cur_msk, is_owner_stas, full_phones=owner_unlocked_finance)
        admin_contacts_all = database.list_salon_admin_contacts() if hasattr(database, "list_salon_admin_contacts") else []
        admin_by_sid = {
            int(a["yclients_staff_id"]): a
            for a in admin_contacts_all
            if a.get("yclients_staff_id")
        }

        if str(body.get("mode") or "").strip().lower() == "confirm_payout":
            try:
                target_sid = int(body.get("staff_id") or 0)
            except (TypeError, ValueError):
                target_sid = 0
            p_start = str(body.get("start") or "").strip()
            p_end = str(body.get("end") or "").strip()
            if (target_sid not in CLUB_MASTER_BY_ID and target_sid not in admin_by_sid) or not (_DATE_RE.fullmatch(p_start) and _DATE_RE.fullmatch(p_end)):
                return _json_response({"ok": False, "error": "bad_params"}, status=400)
            try:
                if target_sid in CLUB_MASTER_BY_ID:
                    fin_chk = await asyncio.to_thread(calculate_period_finance, yc, p_start, p_end, now_dt=cur_msk)
                    calc_salary = fin_chk["by_staff_id"][target_sid]["salary"]
                else:
                    adm_c = admin_by_sid[target_sid]
                    adm_chk = await asyncio.to_thread(
                        calculate_admin_period_salary,
                        yc,
                        target_sid,
                        int(adm_c.get("shift_rate_rub") or 2500),
                        p_start,
                        p_end,
                        name=str(adm_c.get("label") or "Виктория"),
                        now_dt=cur_msk,
                    )
                    calc_salary = adm_chk["salary"]
            except CRMUnavailableError:
                return _json_response({"ok": False, "error": "crm_unavailable", "message": "YClients недоступен."}, status=502)
            conf = database.confirm_salary_payout(
                staff_id=target_sid,
                period_start=p_start,
                period_end=p_end,
                amount_rub=calc_salary,
                confirmed_by=ident["chat_id"],
                note=str(body.get("note") or ""),
                confirmed_at=cur_msk.isoformat(timespec="seconds"),
            )
            return _json_response({"ok": True, "confirmation": conf})

        try:
            bounds = resolve_report_period(body, now_dt=cur_msk)
        except ValueError as exc:
            return _json_response({"ok": False, "error": "bad_period", "message": str(exc)}, status=400)

        today_iso = cur_msk.date().isoformat()
        admin_specs: list[tuple[int, int, str]] = []
        admin_complete = bool(admin_contacts_all)
        seen_admins = {}
        for adm_c in admin_contacts_all:
            adm_sid = int(adm_c.get("yclients_staff_id") or getattr(business_rules, "ADMIN_STAFF_ID", 6047940))
            adm_rate = int(adm_c.get("shift_rate_rub") or getattr(business_rules, "ADMIN_SHIFT_RATE_RUB", 2500))
            if not adm_c.get("yclients_staff_id") or adm_c.get("shift_rate_rub") == 0:
                admin_complete = False
            if adm_sid in seen_admins:
                if seen_admins[adm_sid] != adm_rate:
                    admin_complete = False
                continue
            seen_admins[adm_sid] = adm_rate
            admin_specs.append((adm_sid, adm_rate, str(adm_c.get("label") or "Виктория")))

        need_future_recs = bounds["end"] > today_iso
        need_separate_today_fin = not (bounds["start"] <= today_iso <= bounds["end"])

        async def _safe_admin_sal(a_sid: int, a_rate: int, a_name: str, d_s: str, d_e: str):
            try:
                return await asyncio.to_thread(
                    calculate_admin_period_salary, yc, a_sid, a_rate, d_s, d_e, name=a_name, now_dt=cur_msk,
                )
            except Exception as exc:
                logger.warning("Admin payroll unavailable (%s)", type(exc).__name__)
                return None

        async def _safe_today_fin():
            try:
                return await asyncio.to_thread(calculate_period_finance, yc, today_iso, today_iso, now_dt=cur_msk)
            except Exception as exc:
                logger.warning("today_summary skip: %s", exc)
                return None

        try:
            fin_task = asyncio.to_thread(
                calculate_period_finance, yc, bounds["start"], bounds["end"], now_dt=cur_msk
            )
            future_recs_task = (
                asyncio.to_thread(yc.get_company_records, bounds["start"], bounds["end"], 25, True)
                if need_future_recs else None
            )
            admin_tasks = [
                _safe_admin_sal(a_sid, a_rate, a_name, bounds["start"], bounds["end"])
                for a_sid, a_rate, a_name in admin_specs
            ]
            today_fin_task = _safe_today_fin() if need_separate_today_fin else None
            today_adm_tasks = (
                [_safe_admin_sal(a_sid, a_rate, a_name, today_iso, today_iso) for a_sid, a_rate, a_name in admin_specs]
                if need_separate_today_fin else []
            )

            # Запускаем финансы, будущие записи (если нужно), графики админов и сводку за сегодня ПАРАЛЛЕЛЬНО
            gather_list: list[Any] = [fin_task]
            if future_recs_task is not None:
                gather_list.append(future_recs_task)
            gather_list.extend(admin_tasks)
            if today_fin_task is not None:
                gather_list.append(today_fin_task)
            gather_list.extend(today_adm_tasks)

            results = await asyncio.gather(*gather_list)
            idx = 0
            fin = results[idx]; idx += 1
            if future_recs_task is not None:
                all_period_recs = results[idx]; idx += 1
            else:
                all_period_recs = fin["records_in_window"]
            admin_res = results[idx:idx + len(admin_tasks)]; idx += len(admin_tasks)
            day_fin_ext = results[idx] if today_fin_task is not None else None
            if today_fin_task is not None:
                idx += 1
            day_adm_ext = results[idx:idx + len(today_adm_tasks)]

            util = await asyncio.to_thread(
                calculate_utilization_for_period, yc, bounds["start"], bounds["end"], all_period_recs
            )
        except CRMUnavailableError:
            return _json_response({
                "ok": False,
                "error": "crm_unavailable",
                "message": "Не удалось загрузить отчёт из YClients. Повторите попытку.",
            }, status=502)

        masters_report = []
        for row in fin["masters"]:
            u = util["by_master"].get(row["staff_id"]) or {}
            masters_report.append({
                **row,
                "utilization": u,
            })

        hired_masters = [r for r in masters_report if not r["is_owner"]]
        owner_master = next((r for r in masters_report if r["is_owner"]), None)
        cycles = resolve_thursday_pay_cycles(cur_msk)

        admins_payroll = []
        for adm_row in admin_res:
            if adm_row is None:
                admin_complete = False
            else:
                admins_payroll.append(adm_row)

        admins_salary_total = sum(int(a.get("salary") or 0) for a in admins_payroll)

        # Сводка «Заработано за сегодня» (Europe/Moscow) для экрана «Зарплаты команды»
        today_summary = None
        try:
            if bounds["start"] == today_iso and bounds["end"] == today_iso:
                day_fin = fin
                day_admins = admins_payroll
            elif bounds["start"] <= today_iso <= bounds["end"]:
                # Сегодня уже внутри загруженного периода — считаем в RAM за 0 запросов к YClients!
                day_fin = calculate_period_finance(
                    yc, today_iso, today_iso, now_dt=cur_msk,
                    prefetched_txs=fin.get("txs_in_window") or [],
                    prefetched_recs=fin.get("records_in_window") or [],
                )
                day_admins = []
                for adm in admins_payroll:
                    worked = int(any(day["date"] == today_iso and day["worked"]
                                     for day in adm["shifts_breakdown"]))
                    day_admins.append({**adm, "shifts_worked": worked,
                                       "salary": worked * adm["shift_rate_rub"]})
            else:
                day_fin = day_fin_ext
                day_admins = [a for a in day_adm_ext if a is not None]

            if day_fin is not None:
                day_admins_sal = sum(int(a.get("salary") or 0) for a in day_admins)
                day_owner = next((r for r in day_fin["masters"] if r["is_owner"]), None)
                today_summary = {
                    "date": today_iso,
                    "total_revenue": day_fin["total_revenue"],
                    "service_revenue": day_fin["service_revenue"],
                    "hired_gross_total": day_fin["hired_gross_total"],
                    "hired_salary_total": day_fin["hired_salary_total"],
                    "admins_salary_total": day_admins_sal,
                    "team_salary_total": day_fin["hired_salary_total"] + day_admins_sal,
                    "owner_personal_gross": int(day_owner["gross"]) if day_owner else 0,
                    "unassigned_service_gross": day_fin["unassigned_service_gross"],
                    "by_staff_id": {
                        str(m["staff_id"]): {
                            "gross": m["gross"],
                            "salary": m["salary"],
                            "is_owner": m["is_owner"],
                        }
                        for m in day_fin["masters"]
                    },
                    "admins_by_staff_id": {
                        str(a["staff_id"]): {
                            "salary": a["salary"],
                            "shifts_worked": a["shifts_worked"],
                            "shift_rate_rub": a["shift_rate_rub"],
                        }
                        for a in day_admins
                    },
                }
        except Exception as exc:
            logger.warning("today_summary skip: %s", exc)

        return _json_response({
            "ok": True,
            "period": bounds["period"],
            "period_label": bounds["label"],
            "start": bounds["start"],
            "end": bounds["end"],
            "payday": bounds["payday"],
            "timezone": "Europe/Moscow",
            "currency": "RUB",
            "total_revenue": fin["total_revenue"],
            "service_revenue": fin["service_revenue"],
            "other_revenue": {
                "goods": fin["goods_revenue"],
                "abonements": fin["abonement_revenue"],
                "certificates": fin["certificate_revenue"],
            },
            "unassigned_service_gross": fin["unassigned_service_gross"],
            "utilization": util["salon"],
            "masters": masters_report,
            "hired_masters": hired_masters,
            "hired_gross_total": fin["hired_gross_total"],
            "hired_salary_total": fin["hired_salary_total"],
            "admins_payroll": admins_payroll,
            "admins_salary_total": admins_salary_total,
            "owner_personal": owner_master,
            "owner_income": owner_income(fin, admins_payroll, today_iso) if admin_complete else {"status": "admins"},
            "today_summary": today_summary if admin_complete else None,
            "pay_cycles": {
                "is_thursday": cycles["is_thursday"],
                "default_pay_cycle": cycles["previous_cycle"] if cycles["is_thursday"] else cycles["open_cycle"],
                "open_cycle": cycles["open_cycle"],
                "previous_cycle": cycles["previous_cycle"],
            },
        })

    async def shift_handler(request: web.Request) -> web.Response:
        body = await _read_payload(request)
        b_err = _verify_branch(yc, body)
        if b_err:
            return b_err
        ident = _resolve_ident(request, body)
        if not ident:
            return _json_response({"ok": False, "error": "unauthorized"}, status=401)

        cur_msk = now_fn().astimezone(MOSCOW_TZ)
        mode = str(body.get("mode") or "view").strip().lower()

        if mode in ("staff_access_list", "staff_access_save", "admin_access_save", "admin_access_delete"):
            o_err = _require_owner(ident)
            if o_err:
                return o_err
        elif ident["role"] not in ("owner", "admin"):
            return _json_response(
                {"ok": False, "error": "forbidden", "message": "Управление графиком доступно руководителю и администратору."},
                status=403,
            )

        if mode == "view":
            d_from = str(body.get("date_from") or body.get("date") or cur_msk.date().isoformat()).strip()
            if not _DATE_RE.fullmatch(d_from):
                return _json_response({"ok": False, "error": "bad_date"}, status=400)
            d_to = str(body.get("date_to") or "").strip()
            if not d_to:
                d_to = (date.fromisoformat(d_from) + timedelta(days=6)).isoformat()
            if not _DATE_RE.fullmatch(d_to) or d_from > d_to:
                return _json_response({"ok": False, "error": "bad_date_range"}, status=400)

            adm_contacts = database.list_salon_admin_contacts() if hasattr(database, "list_salon_admin_contacts") else []
            adm_sids = [
                int(adm_c.get("yclients_staff_id") or getattr(business_rules, "ADMIN_STAFF_ID", 6047940))
                for adm_c in adm_contacts
            ]
            try:
                all_shift_res = await asyncio.gather(
                    asyncio.to_thread(yc.get_company_records, d_from, d_to, 25, True),
                    *(asyncio.to_thread(yc.get_staff_schedule, m["id"], d_from, d_to) for m in CLUB_MASTERS_CATALOG),
                    *(asyncio.to_thread(yc.get_staff_schedule, a_sid, d_from, d_to) for a_sid in adm_sids),
                )
            except Exception:
                return _json_response(
                    {"ok": False, "error": "crm_unavailable", "message": "Не удалось загрузить записи из YClients."},
                    status=502,
                )
            period_recs = all_shift_res[0]
            master_sched_rows_list = all_shift_res[1:1 + len(CLUB_MASTERS_CATALOG)]
            admin_sched_rows_list = all_shift_res[1 + len(CLUB_MASTERS_CATALOG):]

            bookings_by_staff_day: dict[tuple[int, str], list[dict]] = {}
            for r in (period_recs or []):
                if not isinstance(r, dict) or r.get("deleted") or r.get("attendance") == -1 or _is_gift_or_tech_record(r):
                    continue
                sid = r.get("staff_id") or ((r.get("staff") or {}).get("id") if isinstance(r.get("staff"), dict) else None)
                dt_m = _parse_record_msk(r)
                if sid and dt_m:
                    dur_s = max(60, int(r.get("seance_length") or r.get("length") or 3600))
                    bookings_by_staff_day.setdefault((int(sid), dt_m.date().isoformat()), []).append({
                        "record_id": r.get("id"),
                        "time": dt_m.strftime("%H:%M"),
                        "end_time": (dt_m + timedelta(seconds=dur_s)).strftime("%H:%M"),
                        "client_name": ((r.get("client") or {}).get("name") or "Гость").strip(),
                    })

            masters_shifts = []
            for m, rows in zip(CLUB_MASTERS_CATALOG, master_sched_rows_list):
                sid = m["id"]
                if rows and isinstance(rows[0], dict) and rows[0].get("error"):
                    return _json_response(
                        {"ok": False, "error": "crm_unavailable", "message": "Не удалось загрузить график из YClients."},
                        status=502,
                    )
                by_day = {
                    str(r.get("date") or "")[:10]: r
                    for r in (rows or [])
                    if isinstance(r, dict) and r.get("date")
                }
                days_list = []
                cursor = date.fromisoformat(d_from)
                end_dt_d = date.fromisoformat(d_to)
                while cursor <= end_dt_d:
                    ds = cursor.isoformat()
                    r_day = by_day.get(ds) or {}
                    slots = r_day.get("slots") or []
                    bks = sorted(bookings_by_staff_day.get((sid, ds), []), key=lambda x: x["time"])
                    days_list.append({
                        "date": ds,
                        "is_working": bool(r_day.get("is_working") and slots),
                        "slots": slots,
                        "bookings_count": len(bks),
                        "bookings": bks,
                    })
                    cursor += timedelta(days=1)
                masters_shifts.append({
                    "staff_id": sid,
                    "name": m["name"],
                    "rank": m["rank"],
                    "days": days_list,
                })

            admins_shifts = []
            for adm_c, adm_sid, adm_rows in zip(adm_contacts, adm_sids, admin_sched_rows_list):
                adm_rate = int(adm_c.get("shift_rate_rub") or getattr(business_rules, "ADMIN_SHIFT_RATE_RUB", 2500))
                if adm_rows and isinstance(adm_rows[0], dict) and adm_rows[0].get("error"):
                    adm_rows = []
                adm_by_day = {
                    str(r.get("date") or "")[:10]: r
                    for r in (adm_rows or [])
                    if isinstance(r, dict) and r.get("date")
                }
                adm_days = []
                cursor = date.fromisoformat(d_from)
                end_dt_d = date.fromisoformat(d_to)
                worked_in_window = 0
                while cursor <= end_dt_d:
                    ds = cursor.isoformat()
                    r_day = adm_by_day.get(ds) or {}
                    slots = r_day.get("slots") or []
                    is_w = bool(r_day.get("is_working") and slots)
                    if is_w:
                        worked_in_window += 1
                    adm_days.append({
                        "date": ds,
                        "is_working": is_w,
                        "slots": slots,
                        "bookings_count": 0,
                        "bookings": [],
                    })
                    cursor += timedelta(days=1)
                admins_shifts.append({
                    "staff_id": adm_sid,
                    "name": str(adm_c.get("label") or "Виктория"),
                    "rank": "Администратор",
                    "role": "admin",
                    "shift_rate_rub": adm_rate,
                    "shifts_count": worked_in_window,
                    "days": adm_days,
                })

            return _json_response({
                "ok": True,
                "date_from": d_from,
                "date_to": d_to,
                "salon_hours": {"open": SALON_OPEN_TIME, "close": SALON_CLOSE_TIME},
                "masters": masters_shifts,
                "admins": admins_shifts,
            })

        if mode == "staff_access_list":
            local_map = database.list_staff_login_contacts() if hasattr(database, "list_staff_login_contacts") else {}
            yc_rows = await asyncio.to_thread(_get_yc_staff_rows_cached_sync, yc)
            yc_by_sid = {int(r["id"]): r for r in (yc_rows or []) if isinstance(r, dict) and r.get("id")}
            db_masters = {
                int(m["yclients_staff_id"]): m
                for m in (database.list_masters() or [])
                if m.get("yclients_staff_id")
            }
            items = []
            for cat in CLUB_MASTERS_CATALOG:
                sid = cat["id"]
                st = yc_by_sid.get(sid) or {}
                u_obj = st.get("user") if isinstance(st.get("user"), dict) else {}
                yc_ph = _normalize_phone_digits(str(u_obj.get("phone") or st.get("phone") or ""))
                yc_em = str(u_obj.get("email") or st.get("email") or "").strip().lower()
                loc = local_map.get(sid) or {}
                db_m = db_masters.get(sid) or {}
                eff_ph = loc.get("phone") or (("+" + yc_ph) if yc_ph else "")
                eff_em = loc.get("email") or yc_em
                items.append({
                    "staff_id": sid,
                    "name": cat["name"],
                    "is_owner": sid == business_rules.OWNER_STAFF_ID,
                    "phone": eff_ph,
                    "phone_masked": _mask_phone(eff_ph),
                    "email": eff_em,
                    "yc_has_phone": bool(yc_ph),
                    "telegram_bound": bool(db_m.get("telegram_chat_id") and int(db_m["telegram_chat_id"]) > 0),
                })
            admins_list = database.list_salon_admin_contacts() if hasattr(database, "list_salon_admin_contacts") else []
            return _json_response({"ok": True, "masters": items, "admins": admins_list})

        if mode == "admin_access_save":
            raw_ph = str(body.get("phone") or "").strip()
            raw_em = str(body.get("email") or "").strip().lower()
            label = str(body.get("label") or "Администратор").strip()[:80] or "Администратор"
            norm_ph = _normalize_phone_digits(raw_ph) if raw_ph else ""
            if raw_ph and (len(norm_ph) != 11 or not norm_ph.startswith("7")):
                return _json_response({"ok": False, "error": "bad_phone", "message": "Введите номер телефона администратора в формате +7 9XX XXX-XX-XX."}, status=400)
            if raw_em and not _EMAIL_RE.fullmatch(raw_em):
                return _json_response({"ok": False, "error": "bad_email", "message": "Введите корректный e-mail администратора."}, status=400)
            if not norm_ph and not raw_em:
                return _json_response({"ok": False, "error": "empty_contact", "message": "Укажите телефон или e-mail администратора."}, status=400)
            shift_rate_in: int | None = None
            if body.get("shift_rate_rub") is not None and str(body.get("shift_rate_rub")).strip() != "":
                try:
                    shift_rate_in = max(0, int(body["shift_rate_rub"]))
                except (TypeError, ValueError):
                    return _json_response({"ok": False, "error": "bad_rate", "message": "Укажите ставку за смену в рублях."}, status=400)
            yc_sid_in: int | None = None
            if body.get("yclients_staff_id") is not None and str(body.get("yclients_staff_id")).strip() != "":
                with contextlib.suppress(TypeError, ValueError):
                    yc_sid_in = int(body["yclients_staff_id"])
            if not yc_sid_in:
                yc_rows_adm = await asyncio.to_thread(_get_yc_staff_rows_cached_sync, yc)
                target_pkey = norm_ph[-10:] if len(norm_ph) >= 10 else ""
                for st_r in (yc_rows_adm or []):
                    if not isinstance(st_r, dict) or not st_r.get("id") or int(st_r.get("fired") or 0) == 1:
                        continue
                    u_r = st_r.get("user") if isinstance(st_r.get("user"), dict) else {}
                    st_ph = _normalize_phone_digits(str(u_r.get("phone") or st_r.get("phone") or ""))
                    st_em = str(u_r.get("email") or st_r.get("email") or "").strip().lower()
                    if (target_pkey and st_ph.endswith(target_pkey)) or (raw_em and st_em == raw_em):
                        yc_sid_in = int(st_r["id"])
                        if label in ("Администратор", "Администратор салона") and st_r.get("name"):
                            label = str(st_r["name"]).strip()[:80]
                        break
            saved = database.upsert_salon_admin_contact(
                phone=norm_ph,
                email=raw_em,
                label=label,
                yclients_staff_id=yc_sid_in,
                shift_rate_rub=shift_rate_in,
            )
            return _json_response({"ok": True, "saved": saved})

        if mode == "admin_access_delete":
            try:
                cid_del = int(body.get("id") or 0)
            except (TypeError, ValueError):
                cid_del = 0
            if cid_del <= 0:
                return _json_response({"ok": False, "error": "bad_id"}, status=400)
            deleted = database.remove_salon_admin_contact(cid_del)
            return _json_response({"ok": True, "deleted": deleted})

        if mode == "staff_access_save":
            try:
                target_sid = int(body.get("staff_id") or 0)
            except (TypeError, ValueError):
                target_sid = 0
            if target_sid not in CLUB_MASTER_BY_ID:
                return _json_response({"ok": False, "error": "bad_staff", "message": "Выберите мастера филиала."}, status=400)
            raw_ph = str(body.get("phone") or "").strip()
            raw_em = str(body.get("email") or "").strip().lower()
            norm_ph = _normalize_phone_digits(raw_ph) if raw_ph else ""
            if raw_ph and (len(norm_ph) != 11 or not norm_ph.startswith("7")):
                return _json_response({"ok": False, "error": "bad_phone", "message": "Введите телефон мастера в формате +7 9XX XXX-XX-XX."}, status=400)
            if raw_em and not _EMAIL_RE.fullmatch(raw_em):
                return _json_response({"ok": False, "error": "bad_email", "message": "Введите корректный e-mail мастера (Яндекс ID)."}, status=400)
            if not norm_ph and not raw_em:
                return _json_response({"ok": False, "error": "empty_contact", "message": "Укажите телефон или e-mail мастера для входа."}, status=400)
            saved = database.upsert_staff_login_contact(target_sid, phone=norm_ph, email=raw_em)
            if norm_ph:
                found_c = database.find_client_by_phone(norm_ph)
                if found_c and found_c.get("telegram_chat_id") and int(found_c["telegram_chat_id"]) > 0:
                    database.bind_master_telegram_auto(
                        target_sid,
                        int(found_c["telegram_chat_id"]),
                        full_name=CLUB_MASTER_BY_ID[target_sid]["name"],
                    )
            return _json_response({"ok": True, "saved": saved, "master_name": CLUB_MASTER_BY_ID[target_sid]["name"]})

        if mode not in ("preview", "apply"):
            return _json_response({"ok": False, "error": "bad_mode"}, status=400)

        try:
            staff_id = int(body.get("staff_id") or 0)
        except (TypeError, ValueError):
            staff_id = 0
        adm_contacts_map = {
            int(a.get("yclients_staff_id") or getattr(business_rules, "ADMIN_STAFF_ID", 6047940)): a
            for a in (database.list_salon_admin_contacts() if hasattr(database, "list_salon_admin_contacts") else [])
        }
        is_master_sid = staff_id in CLUB_MASTER_BY_ID
        is_admin_sid = staff_id in adm_contacts_map
        if not is_master_sid and not is_admin_sid:
            return _json_response({"ok": False, "error": "bad_staff", "message": "Выберите сотрудника филиала."}, status=400)
        if is_admin_sid and ident["role"] != "owner":
            return _json_response(
                {"ok": False, "error": "forbidden", "message": "Изменение смен администратора доступно только руководителю."},
                status=403,
            )
        staff_display_name = (
            CLUB_MASTER_BY_ID[staff_id]["name"]
            if is_master_sid
            else str(adm_contacts_map[staff_id].get("label") or "Администратор")
        )
        date_str = str(body.get("date") or "").strip()
        shift_action = str(body.get("shift_action") or ("close_day" if body.get("day_off") else "set_hours")).strip().lower()
        work_start = str(body.get("work_start") or body.get("from") or "").strip() or None
        work_end = str(body.get("work_end") or body.get("to") or "").strip() or None
        break_start = str(body.get("break_start") or "").strip() or None
        break_end = str(body.get("break_end") or "").strip() or None

        res = await asyncio.to_thread(
            yc.change_staff_day_schedule,
            staff_id,
            date_str,
            shift_action,
            work_start,
            work_end,
            break_start,
            break_end,
            mode == "apply",
        )
        if not res.get("success"):
            err_code = res.get("error") or "shift_error"
            if err_code == "existing_records_conflict":
                conflicts_desc = ", ".join(
                    f"{c['time']}–{c['end_time']} ({c['client_name']})" if c.get("end_time") else f"{c['time']} ({c['client_name']})"
                    for c in (res.get("conflict_records") or [])
                ) or ", ".join(res.get("conflict_times") or [])
                return _json_response({
                    "ok": False,
                    **res,
                    "master_name": staff_display_name,
                    "message": (
                        f"Изменение смены затрагивает существующие записи: {conflicts_desc}. "
                        f"Клиентские визиты сохранены без изменений."
                    ),
                }, status=409)
            st_http = 502 if err_code in ("schedule_unavailable", "record_check_failed", "schedule_update_failed") else 400
            return _json_response({"ok": False, **res}, status=st_http)

        if mode == "apply":
            _sc = getattr(register_club_routes, "_staff_sched_cache", None)
            if isinstance(_sc, dict):
                _sc.pop((int(staff_id), date_str), None)
            hours = ", ".join(f"{p['from']}–{p['to']}" for p in res.get("slots") or []) or "выходной"
            guard.record(database, ident, "shift", f"{staff_id} {date_str} {hours}")
        # После успешного изменения смены мастера перечитываем актуальные гостевые слоты
        guest_slots: list[str] = []
        if is_master_sid and mode == "apply" and res.get("is_working"):
            try:
                raw_sl = await asyncio.to_thread(yc.get_available_slots, staff_id, date_str, None)
                guest_slots = _filter_future_slots_sync(raw_sl, date_str, cur_msk)
            except Exception:
                guest_slots = []

        return _json_response({
            "ok": True,
            "master_name": staff_display_name,
            "available_guest_slots": guest_slots,
            **res,
        })

    # ─── Регистрация роутов ───────────────────────────────────────────────────

    routes = [
        ("login", login_handler),
        ("poll", poll_handler),
        ("me", me_handler),
        ("logout", logout_handler),
        ("masters", masters_handler),
        ("services", services_handler),
        ("dates", dates_handler),
        ("slots", slots_handler),
        ("book", book_handler),
        ("move", move_handler),
        ("cancel", cancel_handler),
        ("card", card_handler),
        ("wishes", wishes_handler),
        ("messages", messages_handler),
        ("send", send_handler),
        ("cert", cert_handler),
        ("subscription", subscription_handler),
        ("schedule", schedule_handler),
        ("dossier", dossier_handler),
        ("note", note_handler),
        ("push_key", push_key_handler),
        ("push", push_handler),
        ("my_salary", my_salary_handler),
        ("report", report_handler),
        ("shift", shift_handler),
    ]
    def with_consent_check(handler):
        async def checked(request):
            try:
                return await handler(request)
            except unlock.Locked as reason:
                return _json_response({"ok":False, "error":"unlock_required", "scope":str(reason),
                    "message":"Подтвердите доступ на устройстве."}, status=423)
            except consent.Pending:
                return _json_response({"ok": False, "error": "consent_required",
                    "message": "Сначала выберите согласия при входе в приложение."}, status=428)
        return checked

    web_app.router.add_post("/api/club/ad-receipt", _ad_receipt_handler)
    for name, handler in routes:
        handler = with_consent_check(handler)
        path = f"/api/club/{name}"
        web_app.router.add_get(path, handler)
        web_app.router.add_post(path, handler)
        web_app.router.add_options(path, club_options_handler)

    web_app.router.add_post("/api/yookassa/webhook", yookassa_webhook_handler)
    web_app.router.add_options("/api/yookassa/webhook", club_options_handler)
