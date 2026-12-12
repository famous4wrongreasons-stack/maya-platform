"""
web_auth.py — вход в веб-приложение БЕЗ Telegram (и, значит, без VPN).

Два способа, оба сводятся к номеру телефона как ключу к YClients:
  • Телефон + код  — SMS.ru: сначала звонок-пароль (flash-call, код = последние
                     цифры входящего номера), при неудаче — обычная SMS.
  • VK ID          — Authorization Code Flow: фронт получает code, сервер меняет
                     его на токен по защищённому ключу, узнаёт пользователя.
  • Yandex ID      — Authorization Code Flow: фронт просит у сервера auth_url,
                     сервер меняет code на токен и узнаёт Yandex-профиль.

Сетевые вызовы (SMS.ru, VK, Yandex) идут НАПРЯМУЮ — это российские сервисы, доступные
с РФ-сервера без прокси (в отличие от Telegram и Claude).

В Claude/модель отсюда ничего не уходит — только телефон/VK/Yandex для идентификации.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import urllib.parse

import httpx

import config
import database
import pii_crypto

logger = logging.getLogger(__name__)

# ─── Параметры ──────────────────────────────────────────────────────────
CODE_TTL_MINUTES = 5          # код подтверждения живёт 5 минут
SESSION_TTL_DAYS = 30         # сессия в браузере — 30 дней
SMS_CODE_DIGITS = 4           # длина кода для SMS-фолбэка

_SMSRU_BASE = "https://sms.ru"
_YC_BASE = getattr(config, "YCLIENTS_BASE_URL", "https://api.yclients.com/api/v1")
def _yc_headers() -> dict:
    return {
        "Authorization": f"Bearer {config.YCLIENTS_PARTNER_TOKEN}, User {config.YCLIENTS_USER_TOKEN}",
        "Accept": "application/vnd.yclients.v2+json",
        "Content-Type": "application/json",
    }
# Классический VK OAuth (тип приложения «Веб-сайт», обмен по client_secret).
# Если VK потребует новый VK ID/PKCE — поменяем только эти два адреса.
# VK ID (OAuth 2.1 + PKCE) — id.vk.com. Старый oauth.vk.com VK отключает,
# и он не видит redirect, заданный в новом VK ID-кабинете. Поэтому id.vk.com.
_VKID_TOKEN_URL = "https://id.vk.com/oauth2/auth"
_VKID_USERINFO_URL = "https://id.vk.com/oauth2/user_info"
_YANDEX_AUTH_URL = "https://oauth.yandex.ru/authorize"
_YANDEX_TOKEN_URL = "https://oauth.yandex.ru/token"
_YANDEX_USERINFO_URL = "https://login.yandex.ru/info"


# ─── Утилиты ────────────────────────────────────────────────────────────
def _hash_code(phone_hash: str, code: str) -> str:
    """Детерминированный хеш кода, привязанный к телефону (phone_hash —
    уже секретный HMAC, поэтому его и используем как соль)."""
    return hashlib.sha256(f"{phone_hash}:{code}".encode()).hexdigest()


def _digits(phone: str) -> str:
    return "".join(c for c in str(phone or "") if c.isdigit())


def normalize_phone(phone: str) -> str | None:
    """Приводит телефон к формату 7XXXXXXXXXX (11 цифр). None — если мусор."""
    d = _digits(phone)
    if len(d) < 10:
        return None
    d = d[-10:]                       # последние 10 — национальный номер
    return "7" + d


def mask_phone(phone: str) -> str:
    d = _digits(phone)
    if len(d) < 4:
        return "•••"
    return f"+7 ••• ••• •• {d[-2:]}"


def _new_token() -> str:
    return secrets.token_urlsafe(32)


def _enabled_bool(name: str, default: bool = False) -> bool:
    value = getattr(config, name, default)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


# ─── Телефонный вход ────────────────────────────────────────────────────
async def start_phone_login(phone: str, client_ip: str = "-1") -> dict:
    """Отправляет SMS-код через YClients (book_code). Код генерит и шлёт сам
    YClients; проверка — в verify_phone_login через /user/auth. SMS.ru не нужен."""
    norm = normalize_phone(phone)
    if not norm:
        return {"ok": False, "error": "bad_phone"}
    cid = getattr(config, "YCLIENTS_COMPANY_ID", 0)
    try:
        async with httpx.AsyncClient(timeout=15.0) as cli:
            r = await cli.post(f"{_YC_BASE}/book_code/{cid}",
                               headers=_yc_headers(), json={"phone": norm})
        data = r.json()
        if data.get("success"):
            logger.info("web_auth: YClients SMS-код отправлен на %s", mask_phone(norm))
            return {"ok": True, "channel": "sms", "mask": mask_phone(norm)}
        logger.error("web_auth: YClients book_code отказ: %s", data)
        return {"ok": False, "error": "sms_send_failed"}
    except Exception as e:
        logger.error("web_auth: YClients book_code ошибка: %s", e)
        return {"ok": False, "error": "sms_send_failed"}


async def verify_phone_login(phone: str, code: str) -> dict:
    """Проверяет SMS-код через YClients (/user/auth). При успехе выдаёт сессию
    (привязка по телефону; если клиент уже есть в боте — и к его chat_id)."""
    norm = normalize_phone(phone)
    code = "".join(c for c in str(code or "") if c.isdigit())
    if not norm or not code:
        return {"ok": False, "error": "bad_input"}
    try:
        async with httpx.AsyncClient(timeout=15.0) as cli:
            r = await cli.post(f"{_YC_BASE}/user/auth",
                               headers=_yc_headers(), json={"phone": norm, "code": code})
        data = r.json()
    except Exception as e:
        logger.error("web_auth: YClients user/auth ошибка: %s", e)
        return {"ok": False, "error": "verify_failed"}
    if not data.get("success"):
        return {"ok": False, "error": "wrong_code"}
    name = ((data.get("data") or {}).get("name") or "").strip()
    return _issue_session(phone=norm, vk_user_id=None, yandex_user_id=None, name=name)


# ─── VK ID ──────────────────────────────────────────────────────────────
async def exchange_vk_code(code: str, redirect_uri: str | None = None,
                           code_verifier: str = "", device_id: str = "") -> dict:
    """
    VK ID (OAuth 2.1 + PKCE): меняет code на access_token и узнаёт пользователя.
    Нужны code_verifier (PKCE, вместо client_secret) и device_id (его VK ID
    возвращает на redirect вместе с code). Телефон приходит в user_info, только
    если выдан scope `phone` — тогда привяжем к YClients; иначе спросим отдельно.
    Возвращает {"ok": bool, "vk_user_id": int?, "name": str?, "phone": str?, "error": str?}.
    """
    if not code:
        return {"ok": False, "error": "no_code"}
    if not code_verifier or not device_id:
        return {"ok": False, "error": "vk_missing_pkce"}
    app_id = getattr(config, "VK_APP_ID", 0)
    redirect = redirect_uri or getattr(config, "VK_REDIRECT_URI", "") or ""
    if not app_id:
        return {"ok": False, "error": "vk_not_configured"}

    try:
        async with httpx.AsyncClient(timeout=15.0) as cli:
            r = await cli.post(_VKID_TOKEN_URL, data={
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": code_verifier,
                "client_id": str(app_id),
                "device_id": device_id,
                "redirect_uri": redirect,
            })
        tok = r.json()
        access_token = tok.get("access_token")
        # vk_user_id берём из ответа token-endpoint VK (server-to-server, привязан к
        # выданному токену) — он же уйдёт в staff-эскалацию _issue_session. Это
        # доверенный источник; присланный клиентом id здесь вообще не участвует.
        vk_user_id = tok.get("user_id")
        if not access_token or not vk_user_id:
            logger.error("web_auth: VK ID обмен кода не удался: %s", tok)
            return {"ok": False, "error": tok.get("error_description")
                    or tok.get("error") or "vk_exchange_failed"}

        # Профиль: имя + телефон (телефон — только при scope phone).
        name, phone = "", None
        try:
            async with httpx.AsyncClient(timeout=15.0) as cli:
                ur = await cli.post(_VKID_USERINFO_URL, data={
                    "client_id": str(app_id), "access_token": access_token,
                })
            u = (ur.json() or {}).get("user") or {}
            name = ((u.get("first_name") or "") + " " + (u.get("last_name") or "")).strip()
            phone = u.get("phone")
        except Exception as e:
            logger.warning("web_auth: VK ID user_info ошибка: %s", e)

        return {"ok": True, "vk_user_id": int(vk_user_id), "name": name,
                "phone": phone}
    except Exception as e:
        logger.error("web_auth: VK ID обмен ошибка: %s", e)
        return {"ok": False, "error": "vk_exchange_failed"}


def issue_vk_session(vk_user_id: int, name: str = "", phone: str | None = None) -> dict:
    """Выдаёт сессию для VK-пользователя. Если телефон известен — привязываем к
    YClients; если нет — сессия «без телефона», фронт попросит номер отдельно."""
    return _issue_session(phone=phone, vk_user_id=vk_user_id, yandex_user_id=None, name=name)


async def vk_session_from_token(access_token: str, vk_user_id, name: str = "") -> dict:
    """Сессия из готового access_token, полученного VK ID SDK (exchangeCode на клиенте,
    виджет OAuthList — «Войти через приложение ВК»). Узнаём имя/телефон через user_info
    и выдаём ту же веб-сессию, что и issue_vk_session.

    БЕЗОПАСНОСТЬ: личность (vk_user_id) берётся ТОЛЬКО из ответа VK user_info на этот
    токен — то есть криптографически привязана к access_token. Присланный клиентом
    user_id служит лишь для сверки; при расхождении запрос отклоняется. Иначе знание
    чужого числового VK-id позволило бы выписать staff-сессию через VK_STAFF_CHAT_MAP
    (см. _issue_session), не владея аккаунтом этого сотрудника."""
    # Заявленный клиентом id — недоверенный вход; держим отдельно от проверенного.
    try:
        claimed_id = int(vk_user_id)
    except (TypeError, ValueError):
        claimed_id = None

    app_id = getattr(config, "VK_APP_ID", 0)
    if not access_token or not app_id:
        # Без действительного токена доверять присланному user_id нельзя — отказ.
        return {"ok": False, "error": "vk_token_required"}

    # Единственный источник истины о личности — ответ VK на этот access_token.
    try:
        async with httpx.AsyncClient(timeout=15.0) as cli:
            ur = await cli.post(_VKID_USERINFO_URL, data={
                "client_id": str(app_id), "access_token": access_token,
            })
        u = (ur.json() or {}).get("user") or {}
    except Exception as e:
        logger.warning("web_auth: VK SDK user_info ошибка: %s", e)
        return {"ok": False, "error": "vk_userinfo_failed"}

    # VK ID отдаёт идентификатор в user.user_id (строкой); legacy-API — в user.id.
    try:
        verified_id = int(u.get("user_id") or u.get("id"))
    except (TypeError, ValueError):
        verified_id = None
    if not verified_id:
        logger.warning("web_auth: VK SDK user_info без user_id: %s", u)
        return {"ok": False, "error": "vk_userinfo_failed"}

    # Клиент не вправе подставлять чужой user_id: сверяем с тем, что вернул VK.
    if claimed_id is not None and claimed_id != verified_id:
        logger.warning("web_auth: VK SDK user_id mismatch — заявлен %s, токен принадлежит %s",
                       claimed_id, verified_id)
        return {"ok": False, "error": "vk_user_id_mismatch"}

    nm = (name or "") or ((u.get("first_name") or "") + " " + (u.get("last_name") or "")).strip()
    phone = u.get("phone")
    return issue_vk_session(verified_id, name=nm, phone=phone)


# ─── Yandex ID ─────────────────────────────────────────────────────────
_ALLOWED_STAFF_IDS = {1461615, 1460233, 1461618, 1461621, 3278920}
_YC_STAFF_CACHE: dict = {"rows": [], "ts": 0.0}


def _normalize_yandex_redirect_uri(redirect_uri: str | None) -> str:
    configured = str(getattr(config, "YANDEX_REDIRECT_URI", "") or "https://malesthetic.pro/app/").strip()
    raw = str(redirect_uri or "").strip()
    if not raw:
        return configured
    clean = raw.split("?", 1)[0].split("#", 1)[0]
    if clean in ("https://malesthetic.pro/app", "https://www.malesthetic.pro/app", "http://malesthetic.pro/app"):
        return "https://malesthetic.pro/app/"
    if clean == "https://malesthetic.pro/app/":
        return clean
    if clean.startswith(("http://localhost:", "http://127.0.0.1:")):
        return clean if clean.endswith("/") else (clean + "/")
    return configured


def build_yandex_auth_url(state: str, redirect_uri: str | None = None) -> dict:
    """Готовит URL для Yandex ID OAuth. Секреты остаются на сервере."""
    client_id = str(getattr(config, "YANDEX_CLIENT_ID", "") or "").strip()
    redirect = _normalize_yandex_redirect_uri(redirect_uri)
    if not _enabled_bool("YANDEX_LOGIN_ENABLED") or not client_id:
        return {
            "ok": False,
            "error": "yandex_not_configured",
            "message": "Вход через Яндекс ID временно не настроен на сервере.",
        }
    if not state:
        return {"ok": False, "error": "bad_state", "message": "Некорректный параметр сессии входа."}
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect,
        "state": state,
        "scope": "login:info login:email login:avatar login:default_phone",
    }
    return {"ok": True, "auth_url": _YANDEX_AUTH_URL + "?" + urllib.parse.urlencode(params)}


async def exchange_yandex_code(code: str, redirect_uri: str | None = None) -> dict:
    """Меняет code Yandex ID на профиль пользователя."""
    if not code:
        return {"ok": False, "error": "no_code", "message": "Код авторизации Яндекс ID не получен."}
    client_id = str(getattr(config, "YANDEX_CLIENT_ID", "") or "").strip()
    client_secret = str(getattr(config, "YANDEX_CLIENT_SECRET", "") or "").strip()
    if not _enabled_bool("YANDEX_LOGIN_ENABLED") or not client_id or not client_secret:
        return {"ok": False, "error": "yandex_not_configured", "message": "Яндекс ID не настроен на сервере."}

    try:
        token_payload = {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": _normalize_yandex_redirect_uri(redirect_uri),
        }
        async with httpx.AsyncClient(timeout=15.0) as cli:
            r = await cli.post(_YANDEX_TOKEN_URL, data=token_payload)
            tok = r.json()
            access_token = tok.get("access_token")
            if not access_token:
                err_code = str(tok.get("error") or "yandex_exchange_failed")
                err_desc = str(tok.get("error_description") or err_code)
                logger.error("web_auth: Yandex ID обмен кода не удался: %s", tok)
                if err_code in ("bad_verification_code", "invalid_grant"):
                    ru_msg = "Код подтверждения Яндекс ID истёк или уже был использован. Нажмите «Войти через Яндекс ID» ещё раз."
                elif err_code == "invalid_scope":
                    ru_msg = "Яндекс ID отклонил набор разрешений. Попробуйте снова или войдите через Telegram."
                else:
                    ru_msg = f"Не удалось завершить вход через Яндекс ID ({err_desc}). Повторите попытку."
                return {"ok": False, "error": err_code, "message": ru_msg}
            ur = await cli.get(
                _YANDEX_USERINFO_URL,
                params={"format": "json"},
                headers={"Authorization": f"OAuth {access_token}", "Accept": "application/json"},
            )
            user = ur.json() or {}
    except Exception as e:
        logger.error("web_auth: Yandex ID обмен ошибка: %s", e)
        return {
            "ok": False,
            "error": "yandex_exchange_failed",
            "message": "Временный сбой связи с Яндекс ID. Повторите попытку через пару секунд.",
        }

    yandex_user_id = str(user.get("id") or user.get("uid") or "").strip()
    if not yandex_user_id:
        logger.error("web_auth: Yandex ID user_info без id: %s", user)
        return {"ok": False, "error": "yandex_userinfo_failed"}

    email = (user.get("default_email") or user.get("email") or "").strip()
    if not email:
        emails = user.get("emails") or []
        if isinstance(emails, list) and emails:
            email = str(emails[0] or "").strip()
    name = (
        (user.get("real_name") or "").strip()
        or (user.get("display_name") or "").strip()
        or ((user.get("first_name") or "") + " " + (user.get("last_name") or "")).strip()
        or email
        or (user.get("login") or "").strip()
    )
    raw_phone = user.get("default_phone")
    if isinstance(raw_phone, dict):
        raw_phone = raw_phone.get("number")
    phone = normalize_phone(raw_phone or "")
    avatar = ""
    if user.get("default_avatar_id") and not user.get("is_avatar_empty"):
        avatar = f"https://avatars.yandex.net/get-yapic/{user.get('default_avatar_id')}/islands-200"
    return {
        "ok": True,
        "yandex_user_id": yandex_user_id,
        "name": name,
        "email": email,
        "phone": phone,
        "avatar_url": avatar,
    }


def issue_yandex_session(yandex_user_id: str, name: str = "",
                         phone: str | None = None, email: str = "",
                         avatar_url: str = "") -> dict:
    """Выдаёт сессию для Yandex ID. Staff можно сматчить по user_id или email."""
    return _issue_session(
        phone=phone,
        vk_user_id=None,
        yandex_user_id=str(yandex_user_id or ""),
        name=name,
        email=email,
        avatar_url=avatar_url,
    )


# ─── Сессии ─────────────────────────────────────────────────────────────
def _synthetic_web_chat_id(
    *,
    yandex_user_id: str | None = None,
    vk_user_id: int | None = None,
    phone_hash: str | None = None,
) -> int:
    """Детерминированный отрицательный chat_id для клиентов веб-входа без Telegram."""
    if yandex_user_id:
        ys = str(yandex_user_id).strip()
        if ys.isdigit():
            return -8_000_000_000_000 - (int(ys) % 900_000_000_000)
        h = int(hashlib.sha256(f"ya:{ys}".encode("utf-8")).hexdigest()[:12], 16)
        return -8_000_000_000_000 - (h % 900_000_000_000)
    if vk_user_id:
        return -7_000_000_000_000 - (abs(int(vk_user_id)) % 900_000_000_000)
    seed = str(phone_hash or secrets.token_hex(8))
    h = int(hashlib.sha256(f"ph:{seed}".encode("utf-8")).hexdigest()[:12], 16)
    return -6_000_000_000_000 - (h % 900_000_000_000)


def _fetch_yc_staff_cached() -> list[dict]:
    import time as _t
    now_ts = _t.time()
    cached = _YC_STAFF_CACHE.get("rows") or []
    if cached and (now_ts - float(_YC_STAFF_CACHE.get("ts") or 0.0)) < 120.0:
        return cached
    cid_branch = getattr(config, "YCLIENTS_COMPANY_ID", 503759) or 503759
    try:
        with httpx.Client(timeout=8.0) as cli:
            resp = cli.get(f"{_YC_BASE}/company/{cid_branch}/staff", headers=_yc_headers())
            data = resp.json() if resp.status_code == 200 else {}
        staff_rows = data.get("data", []) if isinstance(data, dict) else []
        if staff_rows:
            _YC_STAFF_CACHE["rows"] = staff_rows
            _YC_STAFF_CACHE["ts"] = now_ts
            return staff_rows
    except Exception as exc:
        logger.debug("web_auth: staff fetch skipped: %s", exc)
    return cached


def _resolve_staff_by_phone_or_email(norm_phone: str | None, email: str = "") -> tuple[int | None, int | None]:
    """Определяет (yclients_staff_id, telegram_chat_id) мастера/руководителя по телефону или email."""
    d = _digits(norm_phone or "")
    pkey = d[-10:] if len(d) >= 10 else ""
    em = str(email or "").strip().lower()
    if not pkey and not em:
        return None, None

    matched_sid: int | None = None
    matched_cid: int | None = None

    # 1. Проверяем уже привязанных сотрудников среди клиентов с положительным chat_id
    if norm_phone:
        try:
            ph = pii_crypto.hash_phone(norm_phone)
            if ph:
                with database._db() as conn:
                    rows = conn.execute(
                        "SELECT telegram_chat_id FROM clients WHERE phone_hash = ? AND telegram_chat_id > 0",
                        (ph,),
                    ).fetchall()
                    for r in rows:
                        cid = int(r["telegram_chat_id"])
                        mrow = database.get_master_by_chat_id(cid)
                        if mrow and mrow.get("yclients_staff_id"):
                            return int(mrow["yclients_staff_id"]), cid
                        founder_ids = {
                            int(x) for x in (getattr(config, "FOUNDER_IDS", None) or [948205934])
                            if str(x).lstrip("-").isdigit()
                        }
                        if cid in founder_ids:
                            return 1461615, cid
        except Exception:
            pass

    # 2. Локальный справочник контактов мастеров (заполняемый владельцем в приложении)
    if hasattr(database, "match_staff_id_by_local_contact"):
        try:
            matched_sid = database.match_staff_id_by_local_contact(phone=norm_phone or "", email=em)
        except Exception:
            matched_sid = None

    # 3. Сверяемся с карточками сотрудников филиала YClients 503759 (телефон ИЛИ email)
    if not matched_sid:
        for st in _fetch_yc_staff_cached():
            sid = int(st.get("id") or 0)
            if sid not in _ALLOWED_STAFF_IDS:
                continue
            u_obj = st.get("user") if isinstance(st.get("user"), dict) else {}
            cand_phones = [u_obj.get("phone"), st.get("phone")]
            cand_emails = [u_obj.get("email"), st.get("email")]
            if pkey:
                for cp in cand_phones:
                    cd = _digits(str(cp or ""))
                    if len(cd) >= 10 and cd[-10:] == pkey:
                        matched_sid = sid
                        break
            if not matched_sid and em:
                for ce in cand_emails:
                    if ce and str(ce).strip().lower() == em:
                        matched_sid = sid
                        break
            if matched_sid:
                break

    if not matched_sid:
        return None, None

    # Ищем привязанный Telegram chat_id для этого staff_id (или связываем с существующей карточкой клиента)
    try:
        with database._db() as conn:
            mr = conn.execute(
                "SELECT telegram_chat_id, full_name FROM masters_telegram "
                "WHERE yclients_staff_id = ? AND is_active = 1 LIMIT 1",
                (matched_sid,),
            ).fetchone()
            if mr and mr["telegram_chat_id"]:
                matched_cid = int(mr["telegram_chat_id"])
            elif norm_phone:
                ph = pii_crypto.hash_phone(norm_phone)
                if ph:
                    cr = conn.execute(
                        "SELECT telegram_chat_id FROM clients WHERE phone_hash = ? AND telegram_chat_id > 0 "
                        "ORDER BY id DESC LIMIT 1",
                        (ph,),
                    ).fetchone()
                    if cr and cr["telegram_chat_id"]:
                        matched_cid = int(cr["telegram_chat_id"])
                        if hasattr(database, "bind_master_telegram_auto"):
                            database.bind_master_telegram_auto(
                                matched_sid,
                                matched_cid,
                                full_name=(mr["full_name"] if mr else "") or "",
                            )
    except Exception as exc:
        logger.debug("web_auth: staff chat lookup warning: %s", exc)

    return matched_sid, matched_cid


def _match_staff_chat_by_phone(norm_phone: str | None) -> int | None:
    """Если подтверждённый телефон совпадает с мастером/руководителем салона — возвращает его Telegram chat_id."""
    _, cid = _resolve_staff_by_phone_or_email(norm_phone, "")
    return cid


def _issue_session(*, phone: str | None, vk_user_id: int | None,
                   yandex_user_id: str | None,
                   name: str, email: str = "", avatar_url: str = "") -> dict:
    """Общая выдача сессии. Если телефон или email сматчился с сотрудником или Telegram-клиентом —
    подставляем его staff_id и chat_id; для новых веб-клиентов без Telegram создаём стабильный профиль в clients."""
    norm_phone = normalize_phone(phone) if phone else None
    phone_hash = pii_crypto.hash_phone(norm_phone) if norm_phone else None
    chat_id: int | None = None
    matched_staff_id: int | None = None
    display = (name or "").strip()

    # 1. Приоритетно проверяем совпадение с сотрудником/руководителем по номеру ИЛИ email
    if norm_phone or email:
        matched_staff_id, staff_cid = _resolve_staff_by_phone_or_email(norm_phone, email)
        if staff_cid:
            chat_id = staff_cid

    # 2. Явная карта сотрудников по VK / Yandex ID / email
    if (not chat_id and vk_user_id
            and _enabled_bool("VK_LOGIN_ENABLED")):
        staff_map = getattr(config, "VK_STAFF_CHAT_MAP", {}) or {}
        mapped = staff_map.get(int(vk_user_id)) or staff_map.get(str(vk_user_id))
        if mapped:
            chat_id = int(mapped)

    if (not chat_id and yandex_user_id
            and _enabled_bool("YANDEX_LOGIN_ENABLED")):
        staff_map = getattr(config, "YANDEX_STAFF_CHAT_MAP", {}) or {}
        mapped = (staff_map.get(str(yandex_user_id))
                  or staff_map.get((email or "").strip().lower()))
        if mapped:
            chat_id = int(mapped)

    # 3. Существующий клиент по телефону
    if not chat_id and norm_phone:
        client = database.find_client_by_phone(norm_phone)
        if client:
            raw_cid = client.get("telegram_chat_id") or client.get("chat_id")
            if raw_cid:
                chat_id = int(raw_cid)
            display = display or (client.get("name") or "").strip()

    # 4. Повторный вход того же Yandex-пользователя (даже если телефон не передан)
    if not chat_id and yandex_user_id:
        try:
            with database._db() as conn:
                prev = conn.execute(
                    "SELECT chat_id, display_name FROM web_sessions "
                    "WHERE yandex_user_id = ? AND chat_id IS NOT NULL "
                    "ORDER BY created_at DESC LIMIT 1",
                    (str(yandex_user_id),),
                ).fetchone()
                if prev and prev["chat_id"]:
                    chat_id = int(prev["chat_id"])
                    display = display or str(prev["display_name"] or "").strip()
        except Exception:
            pass

    # 5. Новый клиент без Telegram — выделяем стабильный синтетический chat_id и сохраняем в clients
    if not chat_id:
        chat_id = _synthetic_web_chat_id(
            yandex_user_id=yandex_user_id,
            vk_user_id=vk_user_id,
            phone_hash=phone_hash,
        )

    try:
        db_cid = database.get_or_create_client(int(chat_id))
        existing_client = database.get_client(int(chat_id))
        existing_name = (existing_client.get("name") or "").strip() if existing_client else ""
        existing_phone = (existing_client.get("phone") or "").strip() if existing_client else ""
        upd_name = display if (display and not existing_name) else None
        upd_phone = norm_phone if (norm_phone and not existing_phone) else None
        if upd_name is not None or upd_phone is not None:
            database.update_client(db_cid, name=upd_name, phone=upd_phone)
        if existing_name and not display:
            display = existing_name
        if existing_phone and not norm_phone:
            norm_phone = normalize_phone(existing_phone) or existing_phone
            phone_hash = pii_crypto.hash_phone(norm_phone) or phone_hash
    except Exception as exc:
        logger.warning("web_auth: client upsert skipped: %s", exc)

    is_admin_contact = False
    if hasattr(database, "is_salon_admin_contact") and (norm_phone or email):
        try:
            is_admin_contact = bool(database.is_salon_admin_contact(phone=norm_phone or "", email=email or ""))
        except Exception:
            is_admin_contact = False

    subject_kind = "staff" if (matched_staff_id or is_admin_contact) else "client"
    if chat_id and not matched_staff_id:
        try:
            founder_ids = {
                int(x) for x in (
                    getattr(config, "FOUNDER_IDS", None)
                    or [948205934]
                ) if str(x).lstrip("-").isdigit()
            }
            mrow = database.get_master_by_chat_id(int(chat_id))
            if int(chat_id) in founder_ids:
                subject_kind = "staff"
                matched_staff_id = (
                    int(mrow["yclients_staff_id"])
                    if (mrow and mrow.get("yclients_staff_id"))
                    else 1461615
                )
            elif mrow and mrow.get("yclients_staff_id"):
                subject_kind = "staff"
                matched_staff_id = int(mrow["yclients_staff_id"])
            elif database.is_admin(int(chat_id)):
                subject_kind = "staff"
        except Exception:
            pass
    elif matched_staff_id and chat_id and int(chat_id) > 0:
        try:
            if hasattr(database, "bind_master_telegram_auto"):
                database.bind_master_telegram_auto(matched_staff_id, int(chat_id), full_name=display)
        except Exception:
            pass

    token = _new_token()
    database.create_web_session(
        token,
        phone_hash=phone_hash,
        chat_id=int(chat_id) if chat_id else None,
        staff_id=int(matched_staff_id) if matched_staff_id else None,
        email=email or "",
        vk_user_id=int(vk_user_id) if vk_user_id else None,
        yandex_user_id=str(yandex_user_id) if yandex_user_id else None,
        display_name=display,
        tg_photo_url=avatar_url or "",
        subject_kind=subject_kind,
        ttl_days=SESSION_TTL_DAYS,
    )
    return {
        "ok": True,
        "token": token,
        "chat_id": int(chat_id) if chat_id else None,
        "staff_id": int(matched_staff_id) if matched_staff_id else None,
        "identity": {
            "has_phone": bool(norm_phone),
            "known_client": bool(chat_id),
            "subject_kind": subject_kind,
            "is_staff": subject_kind == "staff",
            "staff_id": int(matched_staff_id) if matched_staff_id else None,
            "name": display,
            "email": email or "",
        },
    }


def resolve_session(token: str) -> dict | None:
    """По токену из браузера → личность для эндпоинтов кабинета/панели.
    Возвращает dict сессии (token, chat_id, phone_hash, vk_user_id, ...) или None."""
    return database.get_web_session(token)
