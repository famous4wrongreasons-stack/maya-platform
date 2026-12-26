from unittest.mock import patch,AsyncMock
from test_max_login import action, signed, TESTING, DEVICE
import max_login
import test_club_acceptance as fixtures
import unittest

class Flow(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.ClubAcceptanceTestCase.asyncSetUp
    asyncTearDown=fixtures.ClubAcceptanceTestCase.asyncTearDown

    async def asyncSetUp(self):
        orig=max_login.MaxLogin
        def gate(_,respond):
            self.gate=orig(TESTING,respond,deliver=AsyncMock())
            return self.gate
        with patch.object(max_login,"MaxLogin",gate):
            await fixtures.ClubAcceptanceTestCase.asyncSetUp(self)

    async def api(self, path, **data):
        r=await self.client.post("/api/club/"+path,json=dict(data,unlock_device=DEVICE))
        return await r.json()

    async def auth(self,phone):
        self.assertTrue((await self.api("login",mode="max_status"))["max_enabled"])
        start=await self.api("login",mode="max_start")
        await self.gate.handle(action("bot_started",payload=start["deep_link"].split("=")[1]))
        await self.gate.handle(action("message_created",attachment=signed(phone)))
        choice=self.gate.deliver.await_args.args[3]["attachments"][0]["payload"]["buttons"][0][0]["payload"]
        self.assertEqual((await self.api("poll",nonce=start["nonce"]))["status"],"confirm")
        await self.gate.handle(action("message_callback",payload=choice))
        with patch("web_auth._fetch_yc_staff_cached",return_value=[]):
            done=await self.api("poll",nonce=start["nonce"])
        self.assertEqual(done["status"],"ready")
        return done["token"]

    async def test_existing(self):
        token=await self.auth("79991112233")
        session=self.database.get_web_session(token)
        self.assertEqual(session["chat_id"],fixtures.GUEST_1_TG_ID)
        self.assertFalse(session.get("staff_id"))
        self.assertNotIn("token",await self.api("me",session_token=token,consent_ui=1,unlock_ui=1))

    async def test_new_repeat(self):
        a=await self.auth("79991239876")
        b=await self.auth("79991239876")
        self.assertNotEqual(a,b)
        self.assertEqual(self.database.get_web_session(a)["chat_id"],self.database.get_web_session(b)["chat_id"])
        self.assertLess(self.database.get_web_session(a)["chat_id"],0)

