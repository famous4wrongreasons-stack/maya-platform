"""Single-process MAX login and public menu. No persisted MAX contacts."""
from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
import hashlib
import hmac
import os
import re
import secrets
import time

TTL = 300
MAX_PENDING = 512
API = "https://platform-api2.max.ru"


def settings():
    # Enable only after the bot, its webhook and production TLS have been checked.
    if os.getenv("MAYA_MAX_LOGIN_ENABLED") != "1":
        return None
    if os.getenv("MAYA_MAX_SOURCE") == "vault":
        try:
            import max_connector
            name, token, secret = max_connector.read()
            max_connector.tls()
        except Exception:
            return None
    else:
        name = os.getenv("MAYA_MAX_BOT_NAME", "")
        token = os.getenv("MAYA_MAX_BOT_TOKEN", "")
        secret = os.getenv("MAYA_MAX_HOOK_SECRET", "")
    if (re.fullmatch(r"[A-Za-z0-9_]{2,60}bot", name)
            and re.fullmatch(r"[\x21-\x7e]{20,1024}", token)
            and re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", secret)
            and token != secret):
        return name, token, secret
    return None


def verified_phone(payload, uid, token):
    """Accept a single MAX-signed cell number. Never trust arbitrary vCards."""
    if not isinstance(payload, dict):
        return None
    card, signature = payload.get("vcf_info"), payload.get("hash")
    if not isinstance(card, str) or not isinstance(signature, str) or len(card) > 8192:
        return None
    info = payload.get("max_info")
    if info is not None and (not isinstance(info, dict) or str(info.get("user_id")) != str(uid)):
        return None
    card = card.replace(r"\r\n", "\r\n")
    mac = hmac.digest(token.encode(), card.encode(), "sha256")
    if not signature.isascii() or not (
        hmac.compare_digest(mac.hex(), signature.lower())
        or hmac.compare_digest(base64.b64encode(mac).decode(), signature)
    ):
        return None
    lines = card.splitlines()
    if not lines or lines[0] != "BEGIN:VCARD" or lines[-1] != "END:VCARD":
        return None
    tels = [s for s in lines if re.match(r"^TEL[:;]", s, re.I)]
    if len(tels) != 1:
        return None
    match = re.fullmatch(r"TEL(?:;TYPE=cell)?:\+?(7[0-9]{10})", tels[0], re.I)
    return match[1] if match else None


@dataclass(repr=False)
class Attempt:
    device: str
    key: str = field(default_factory=lambda: "mx_" + secrets.token_urlsafe(32))
    link: str = field(default_factory=lambda: "login_" + secrets.token_urlsafe(24))
    pair: str = field(default_factory=lambda: str(1000 + secrets.randbelow(9000)))
    expires: float = field(default_factory=lambda: time.monotonic() + TTL)
    uid: int = 0
    chat: int = 0
    challenge: str = ""
    phone: str = ""
    state: str = "pending"
    since: int = field(default_factory=lambda: int(time.time()*1000))
    last_attempt: float = -100
    cleanup: object = None


async def send(token, path, params, body):
    import aiohttp
    import max_connector
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as client:
        async with client.post(API + path, headers={"Authorization": token}, params=params,
                               json=body, allow_redirects=False, ssl=max_connector.tls()) as response:
            if response.status != 200:
                raise RuntimeError("MAX unavailable")
            result = await response.json()
            if not isinstance(result, dict) or result.get("success") is False:
                raise RuntimeError("MAX refused message")


def issue_session(phone):
    # Same account resolution as other verified phone sign-ins. No role or ID from MAX.
    import web_auth
    return web_auth._issue_session(phone=phone, name="", vk_user_id=None, yandex_user_id=None)


def keyboard(text, rows):
    return {"text": text, "attachments": [{"type": "inline_keyboard", "payload": {"buttons": rows}}]}


# These are the static output/max-bot cards. The deployed bot needs no local
# template files and never interpolates user messages, contacts or login links.
def menu_card(action):
    if action == "start":
        return keyboard(
            "Привет! Это «Мужская Эстетика».\n\n"
            "На сайте malesthetic.pro можно познакомиться с мастерами, записаться и установить "
            "приложение на iPhone или Android.\n\nСтаврополь, ул. Лермонтова, 343\nЕжедневно с 10:00 до 21:00",
            [[{"type": "link", "text": "Записаться",
               "url": "https://n532637.yclients.com/company/503759/personal/select-services"}],
             [{"type": "link", "text": "Мои записи", "url": "https://malesthetic.pro/app/?tab=records"}],
             [{"type": "link", "text": "Спросить MAYA", "url": "https://malesthetic.pro/app/?tab=chat"}],
             [{"type": "link", "text": "Как добраться", "url": "https://yandex.ru/maps/org/20695024342/"}],
             [{"type": "link", "text": "Сайт барбершопа", "url": "https://malesthetic.pro/"}],
             [{"type": "callback", "text": "Установка на iPhone", "payload": "install-ios"}],
             [{"type": "callback", "text": "Установка на Android", "payload": "install-android"}]])
    if action == "install-ios":
        text = (
            "Как установить приложение на iPhone (iOS)\n\n"
            "1. Откройте malesthetic.pro/app/ в Safari на iPhone.\n\n"
            "2. Нажмите «Поделиться» и выберите «На экран „Домой“». Если кнопки «Поделиться» не видно, "
            "откройте меню страницы.\n\n"
            "3. Если есть переключатель «Открыть как веб-приложение», включите его. Нажмите «Добавить».\n\n"
            "4. Откройте «Мужскую Эстетику» со значка на экране «Домой».\n\n"
            "Если страница открылась внутри MAX, скопируйте ссылку и вставьте её в адресную строку Safari.")
        label, url = "Открыть приложение", "https://malesthetic.pro/app/"
    elif action == "install-android":
        text = (
            "Как установить приложение на Android\n\n"
            "1. Откройте malesthetic.pro/#app в Chrome. В разделе «Приложение» нажмите «Скачать APK · Android».\n\n"
            "2. Откройте Malesthetic.apk в загрузках браузера. Убедитесь, что скачали файл с malesthetic.pro.\n\n"
            "3. Если Android запросит разрешение на установку из этого источника, дайте его браузеру "
            "только на время установки.\n\n"
            "4. Нажмите «Установить», затем «Открыть». Если меняли разрешение, отключите его в настройках.\n\n"
            "Если страница открылась внутри MAX, скопируйте ссылку и вставьте её в адресную строку Chrome.")
        label, url = "Перейти к загрузке", "https://malesthetic.pro/#app"
    else:
        raise ValueError("Unknown menu card")
    return keyboard(text, [[{"type": "link", "text": label, "url": url}],
                           [{"type": "clipboard", "text": "Скопировать ссылку", "payload": url}]])


class MaxLogin:
    def __init__(self, config, respond, deliver=send, issue=issue_session):
        self.config, self.respond, self.deliver, self.issue = config, respond, deliver, issue
        self.pending = {}
        self.locks = {}
        self.limit = asyncio.Semaphore(8)
        self.menu_seen = {}

    def forget(self, a):
        self.pending.pop(a.key, None)
        self.locks.pop(a.key, None)
        if a.cleanup:
            a.cleanup.cancel()
        a.phone, a.uid, a.chat, a.challenge = "", 0, 0, ""
        a.state = "expired"

    def current(self, a):
        return self.pending.get(a.key) is a and a.expires > time.monotonic()

    def start(self, body):
        device = body.get("unlock_device")
        if not self.config or not isinstance(device, str) or not re.fullmatch(r"[a-f0-9]{32}", device):
            return self.respond({"ok": False, "error": "max_unavailable"}, 503)
        for old in tuple(self.pending.values()):
            if old.device == device or not self.current(old):
                self.forget(old)
        if len(self.pending) >= MAX_PENDING:
            return self.respond({"ok": False, "error": "rate_limited"}, 429)
        a = Attempt(device)
        self.pending[a.key] = a
        self.locks[a.key] = asyncio.Lock()
        a.cleanup = asyncio.get_running_loop().call_later(TTL, self.forget, a)
        # A deep link never carries the secret used by the original browser to collect the session.
        return self.respond({"ok": True, "provider": "max", "nonce": a.key, "pair": a.pair,
                             "deep_link": f"https://max.ru/{self.config[0]}?start={a.link}",
                             "expires_in": TTL})

    async def poll(self, nonce, body):
        a = self.pending.get(nonce)
        expired = {"ok": True, "status": "expired"}
        if not a or not self.current(a) or a.device != body.get("unlock_device"):
            return self.respond(expired)
        if body.get("cancel") is True:
            self.forget(a)
            return self.respond(expired)
        if a.state != "approved":
            return self.respond({"ok": True, "status": a.state})
        # Take exactly once on the event loop before handing off blocking database work.
        phone = a.phone
        self.forget(a)
        try:
            result = await asyncio.to_thread(self.issue, phone)
            if result.get("ok") and result.get("token"):
                return self.respond({"ok": True, "status": "ready", "token": result["token"]})
        except Exception:
            pass
        return self.respond({"ok": True, "status": "failed"})

    async def hook(self, request):
        from aiohttp import web
        secret = request.headers.get("X-Max-Bot-Api-Secret", "")
        if not self.config or not secret.isascii() or not hmac.compare_digest(secret, self.config[2]):
            return web.Response(status=404)
        if request.content_type != "application/json":
            return web.Response(status=415)
        if request.content_length is None or request.content_length > 65536:
            return web.Response(status=413)
        try:
            event = await request.json()
        except (ValueError, UnicodeError, RecursionError):
            return web.Response(status=400)
        try:
            await self.handle(event)
        except Exception:
            # No upstream exceptions, bodies, phone numbers or credentials in logs.
            return web.Response(status=503)
        return web.Response(status=200)

    async def handle(self, event):
        if not self.config or not isinstance(event, dict):
            return
        kind, stamp = event.get("update_type"), event.get("timestamp")
        if type(stamp) is not int or not 0 < stamp <= int(time.time()*1000)+30000:
            return
        msg = event.get("message") or {}
        cb = event.get("callback") or {}
        if not isinstance(msg, dict) or not isinstance(cb, dict):
            return
        dst = msg.get("recipient") or {}
        if not isinstance(dst, dict):
            return
        if kind == "bot_started":
            user, chat = event.get("user"), event.get("chat_id")
        elif kind in ("message_created", "message_callback") and dst.get("chat_type") == "dialog":
            user = msg.get("sender") if kind == "message_created" else cb.get("user")
            chat = dst.get("chat_id")
        else:
            return
        uid = user.get("user_id") if isinstance(user, dict) else None
        if type(uid) is not int or uid <= 0 or user.get("is_bot") or type(chat) is not int or not chat:
            return
        if kind == "bot_started" and event.get("payload") in (None, ""):
            # MAX bot_started normally has no chat_type. Never post to chat_id.
            if (event.get("chat_type", "dialog") == dst.get("chat_type", "dialog") == "dialog"
                    and not any(x.uid == uid and self.current(x) for x in self.pending.values())):
                await self.show_menu(uid, stamp, "start")
            return
        if kind == "message_created" and not msg.get("link"):
            body = msg.get("body")
            if isinstance(body, dict) and not body.get("attachments"):
                text = body.get("text")
                if isinstance(text, str) and text.strip().casefold() in ("/start", "/menu", "меню", "/меню"):
                    await self.show_menu(uid, stamp, "start", mid=body.get("mid"))
                    return
        if kind == "message_callback" and cb.get("payload") in ("install-ios", "install-android"):
            cid = cb.get("callback_id")
            if isinstance(cid, str) and 0 < len(cid) <= 256 and cid.strip() and cid.isprintable():
                await self.show_menu(uid, stamp, cb["payload"], cid=cid)
            return
        if kind == "bot_started":
            a = next((x for x in self.pending.values() if event.get("payload") == x.link), None)
        else:
            a = next((x for x in self.pending.values() if (x.uid, x.chat) == (uid, chat)), None)
        if not a or not self.current(a) or stamp < a.since - 3000:
            return
        async with self.locks[a.key]:
            if not self.current(a) or (a.uid and (a.uid, a.chat) != (uid, chat)):
                return
            async with self.limit:
                if not self.current(a):
                    return
                await self.step(a, kind, uid, chat, msg, cb)

    async def show_menu(self, uid, stamp, action, *, mid=None, cid=None):
        # Suppress simultaneous webhook retries without retaining contact data.
        if stamp < int(time.time() * 1000) - 300000:
            return
        ident = cid or (mid if isinstance(mid, str) and 0 < len(mid) <= 256 else stamp)
        key = hash((uid, action, ident))
        if key in self.menu_seen:
            return
        if len(self.menu_seen) >= 2048:
            self.menu_seen.pop(next(iter(self.menu_seen)))
        self.menu_seen[key] = True
        try:
            async with self.limit:
                token = self.config[1]
                if cid:
                    try:
                        await self.deliver(token, "/answers", {"callback_id": cid},
                                           {"notification": "Открываю инструкцию"})
                    except Exception:
                        # The transient acknowledgement may expire before a retry.
                        pass
                await self.deliver(token, "/messages", {"user_id": uid}, menu_card(action))
        except (Exception, asyncio.CancelledError):
            self.menu_seen.pop(key, None)
            raise

    async def step(self, a, kind, uid, chat, msg, cb):
        token = self.config[1]
        if kind == "bot_started" and a.state == "pending":
            # At most one phone request per account. A forwarded link cannot replace one in progress.
            if any(x is not a and x.uid == uid and self.current(x) for x in self.pending.values()):
                self.forget(a)
                return
            a.uid, a.chat = uid, chat
            await self.deliver(token, "/messages", {"user_id": uid}, keyboard(
                "Мужская Эстетика · Вход в кабинет\n\nПоделитесь своим номером, чтобы найти ваши записи. "
                "Если вы не начинали вход, не отправляйте контакт.",
                [[{"type": "request_contact", "text": "Поделиться номером"}]]))
            if self.current(a):
                a.state = "awaiting_phone"
            return
        if kind == "message_created" and a.state == "awaiting_phone":
            body = msg.get("body")
            if msg.get("link") or not isinstance(body, dict):
                return
            items = body.get("attachments")
            if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict) or items[0].get("type") != "contact":
                return
            phone = verified_phone(items[0].get("payload"), uid, token)
            if not phone:
                if time.monotonic() - a.last_attempt > 10:
                    await self.deliver(token, "/messages", {"user_id": uid}, keyboard(
                        "Номер не подтверждён. Нажмите кнопку ниже, чтобы поделиться своим номером MAX.",
                        [[{"type": "request_contact", "text": "Поделиться номером"}]]))
                    a.last_attempt = time.monotonic()
                return
            challenge = secrets.token_urlsafe(24)
            await self.deliver(token, "/messages", {"user_id": uid}, keyboard(
                f"Мужская Эстетика · Вход № {a.pair}\n\nСверьте номер запроса в приложении. "
                "Подтвердите вход только на своём устройстве и только если номера совпадают.",
                [[{"type": "callback", "text": "Подтвердить вход", "payload": "yes_" + challenge}],
                 [{"type": "callback", "text": "Отменить", "payload": "no_" + challenge}]]))
            if self.current(a):
                a.phone, a.challenge, a.state = phone, challenge, "confirm"
            return
        if kind == "message_callback" and a.state == "confirm":
            choice, cid = cb.get("payload"), cb.get("callback_id")
            if not isinstance(cid, str) or not cid or len(cid) > 256 or choice not in ("yes_"+a.challenge, "no_"+a.challenge):
                return
            if choice.startswith("yes_"):
                a.state = "approved"
                text = "Вход подтверждён. Вернитесь в приложение «Мужская Эстетика»."
            else:
                self.forget(a)
                text = "Вход отменён."
            try:
                await self.deliver(token, "/answers", {"callback_id": cid}, {"notification": text})
            except Exception:
                # The decision is already final, even if the transient notification failed.
                pass

