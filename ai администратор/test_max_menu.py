"""Synthetic private MAX events. No network, real credentials or customer data."""
import asyncio
import time
import unittest
from unittest.mock import AsyncMock, Mock, call

import max_login as ml


CONFIG = ("test_bot", "z" * 32, "q" * 48)
UID, CHAT = 123, 456


def started(**kwargs):
    return {"update_type": "bot_started", "timestamp": int(time.time() * 1000),
            "user": {"user_id": UID}, "chat_id": CHAT, **kwargs}


def message(text, *, mid="msg1", kind="dialog"):
    return {"update_type": "message_created", "timestamp": int(time.time() * 1000),
            "message": {"sender": {"user_id": UID},
                        "recipient": {"chat_id": CHAT, "chat_type": kind},
                        "body": {"text": text, "mid": mid, "attachments": []}}}


def click(payload, cid="clickA", kind="dialog"):
    event = message("", kind=kind)
    event["message"]["sender"] = {"user_id": 99, "is_bot": True}
    event["update_type"] = "message_callback"
    event["callback"] = {"user": {"user_id": UID}, "callback_id": cid, "payload": payload}
    return event


class MenuTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.send, self.issue = AsyncMock(), Mock()
        self.mx = ml.MaxLogin(CONFIG, lambda obj: obj, self.send, self.issue)

    def tearDown(self):
        self.issue.assert_not_called()
        for attempt in list(self.mx.pending.values()):
            self.mx.forget(attempt)

    def sent(self, card):
        return call(CONFIG[1], "/messages", {"user_id": UID}, ml.menu_card(card))

    async def test_plain_start_and_commands(self):
        await self.mx.handle(started(user={"user_id": UID, "first_name": "Private"}))
        for i, text in enumerate(("/start", " /menu ", "Меню", "/МЕНЮ")):
            await self.mx.handle(message(text, mid=str(i)))
        self.assertEqual(self.send.await_args_list, [self.sent("start")] * 5)
        self.assertFalse(self.mx.pending)
        menu = self.send.await_args.args[3]
        buttons = [row[0] for row in menu["attachments"][0]["payload"]["buttons"]]
        self.assertEqual([b["type"] for b in buttons], ["link"] * 5 + ["callback"] * 2)
        self.assertEqual([b["payload"] for b in buttons[-2:]], ["install-ios", "install-android"])
        self.assertNotIn("Private", str(menu))

    async def test_install_callbacks_preserve_original_menu(self):
        for action, url in (("install-ios", "https://malesthetic.pro/app/"),
                            ("install-android", "https://malesthetic.pro/#app")):
            self.send.reset_mock()
            event = click(action, cid="unique-" + action)
            await asyncio.gather(self.mx.handle(event), self.mx.handle(event))
            self.assertEqual(self.send.await_args_list, [
                call(CONFIG[1], "/answers", {"callback_id": "unique-" + action},
                     {"notification": "Открываю инструкцию"}),
                self.sent(action)])
            buttons = self.send.await_args.args[3]["attachments"][0]["payload"]["buttons"]
            self.assertEqual(buttons[0][0]["url"], url)
            self.assertEqual(buttons[1][0]["payload"], url)
        self.assertFalse(self.mx.pending)

    async def test_ignore_unrelated_or_malformed(self):
        forwarded = message("/menu")
        forwarded["message"]["link"] = {"type": "forward"}
        attached = message("Меню")
        attached["message"]["body"]["attachments"] = [{"type": "contact"}]
        for event in (started(payload="login_expired"), started(payload="unknown"),
                      started(chat_type="chat"), started(user={"user_id": UID, "is_bot": True}),
                      started(timestamp=1), message("комментарий"), message("/start login_invalid"),
                      message("/menu", kind="chat"), forwarded, attached,
                      click("install-ios", kind="channel"), click("install-android", cid=None),
                      click("install-ios", cid="x" * 257), click("install-ios", cid=" "),
                      click("yes_invalid"), click("install-other")):
            await self.mx.handle(event)
        self.send.assert_not_awaited()
        self.assertFalse(self.mx.pending)

    async def test_login_keeps_its_own_state_and_buttons(self):
        request = self.mx.start({"unlock_device": "a" * 32})
        a = self.mx.pending[request["nonce"]]
        await self.mx.handle(started(payload=a.link))
        self.assertEqual(a.state, "awaiting_phone")
        rows = self.send.await_args.args[3]["attachments"][0]["payload"]["buttons"]
        self.assertEqual(rows[0][0]["type"], "request_contact")
        await self.mx.handle(started(payload=""))
        self.send.assert_awaited_once()
        await self.mx.handle(message("/menu"))
        await self.mx.handle(click("install-ios"))
        self.assertEqual((a.state, a.phone, a.challenge), ("awaiting_phone", "", ""))
        self.assertEqual(self.send.await_args, self.sent("install-ios"))
        self.assertEqual(list(self.mx.pending), [request["nonce"]])

    async def test_retry_failure_and_expired_callback(self):
        event = message("Меню")
        self.send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            await self.mx.handle(event)
        self.send.side_effect = None
        await self.mx.handle(event)
        await self.mx.handle(event)
        self.assertEqual(self.send.await_count, 2)
        self.send.side_effect = [TimeoutError, None]
        await self.mx.handle(click("install-android"))
        self.assertEqual(self.send.await_args, self.sent("install-android"))
