"""Staff booking attribution against the offline club API, fake CRM and a disposable DB."""
import asyncio
import unittest
from unittest.mock import patch

import test_club_acceptance as fixtures


DAY = "2027-01-05"
STAFF = 1460233


class StaffBookingSources(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.case = fixtures.ClubAcceptanceTestCase()
        await self.case.asyncSetUp()
        self.addAsyncCleanup(self.case.asyncTearDown)
        import ad_performance
        import config
        self.ads = ad_performance
        self.crm = self.case.yc
        self.users = {
            "owner": fixtures.OWNER_TG_ID,
            "admin": next(i for i in config.INITIAL_ADMIN_IDS if i != fixtures.OWNER_TG_ID),
            "master": fixtures.MASTER_ILYA_TG_ID,
            "guest": fixtures.GUEST_1_TG_ID,
        }

    async def login(self, role):
        token = "staff_sources_" + role
        self.case.database.create_web_session(token, chat_id=self.users[role], display_name="Демо")
        await self.case._open_app(token)
        headers = {"X-Session-Token": token}
        profile = await self.case.client.post("/api/club/me", headers=headers, json={})
        self.assertEqual((await profile.json())["role"], role)
        return headers

    async def book(self, headers, hour=10, expected=200, **fields):
        payload = dict(mode="staff_book", staff_id=STAFF, service_ids=[101],
                       date=DAY, time=f"{hour}:00", request_id=f"staff-source-{hour}",
                       client_name="Демо", client_phone="+70000001111", comment="Пожелание")
        response = await self.case.client.post("/api/club/schedule", headers=headers,
                                               json={**payload, **fields})
        result = await response.json()
        self.assertEqual(response.status, expected, result.get("error"))
        self.assertIs(result["ok"], expected == 200)
        if expected != 200 or "ad_source" not in fields:
            self.assertNotIn("ad_saved", result)
        return result

    def evidence(self):
        return self.ads.booking_refs(DAY, history=True)

    async def test_confirmed_records_preserve_ad_and_origin(self):
        master, admin, owner = await self.login("master"), await self.login("admin"), await self.login("owner")
        expected = {}
        rows = [
            (admin, "direct", ""), (owner, "vk", ""),
            (owner, "direct", "1"), (admin, "vk", "9" * 19),
            (admin, "2gis", ""), (owner, "yandex_maps", ""),
            (master, "sarafan", ""), (admin, "instagram", ""),
        ]
        with patch.object(self.ads, "remember_source", wraps=self.ads.remember_source) as save:
            for hour, (actor, channel, ad) in enumerate(rows, 10):
                fields = {"ad_source": channel}
                if ad:
                    fields["ad_id"] = ad
                result = await self.book(actor, hour, **fields)
                self.assertIs(result["ad_saved"], True)
                rid = result["record_id"]
                self.assertEqual(self.crm.records[rid]["comment"], "Пожелание")
                save.assert_called_once_with(channel, rid, DAY, ad, "manual")
                save.reset_mock()
                expected[self.ads.digest("booking/" + str(rid))] = (channel, ad, "manual")
        self.assertEqual(self.evidence(), expected)

    async def test_unmarked_booking_does_not_allocate_credit(self):
        with patch.object(self.ads, "remember_source") as save:
            for hour, role in enumerate(("master", "admin", "owner"), 10):
                result = await self.book(await self.login(role), hour)
                self.assertIn(result["record_id"], self.crm.records)
            save.assert_not_called()
        self.assertEqual(self.crm.create_calls, 3)
        self.assertEqual(self.evidence(), {})

    async def test_guest_and_other_master_cannot_assign_source_outside_permissions(self):
        with patch.object(self.ads, "remember_source") as save:
            guest = await self.login("guest")
            for fields in ({"ad_source": "direct"}, {"ad_source": "2gis"},
                           {"ad_source": "vk", "ad_id": "4"}, {"ad_id": "7"}):
                with self.subTest(role="guest", fields=fields):
                    await self.book(guest, expected=403, **fields)
            master = await self.login("master")
            await self.book(master, expected=403, staff_id=1461615, ad_source="sarafan")
            save.assert_not_called()
        self.assertEqual(self.crm.create_calls, 0)

    async def test_bad_fields_rejected_before_booking(self):
        actor = await self.login("admin")
        invalid = [
            {"ad_id": "8"}, {"ad_source": "organic"}, {"ad_source": ["direct"]},
            {"ad_source": "vk_message"}, {"ad_source": "vk_message", "ad_id": "123"},
            {"ad_source": "2gis", "ad_id": "123"}, {"ad_source": "sarafan", "ad_id": "1"},
        ]
        invalid.extend({"ad_source": "vk", "ad_id": value} for value in
                       ("0", "01", "1" * 20, "-1", "1.2", "１２", "ad_8", "1\n", 7, True, ["7"]))
        with patch.object(self.ads, "remember_source") as save:
            for fields in invalid:
                with self.subTest(fields=fields):
                    await self.book(actor, expected=400, **fields)
            save.assert_not_called()
        self.assertEqual(self.crm.create_calls, 0)

    async def test_failed_booking_never_creates_evidence_or_blocks_retry(self):
        actor = await self.login("owner")
        self.crm.taken_slots.add((STAFF, DAY, "10:00"))
        with patch.object(self.ads, "remember_source", wraps=self.ads.remember_source) as save:
            await self.book(actor, expected=409, ad_source="direct")
            self.assertFalse(self.crm.records)
            save.assert_not_called()
            self.crm.taken_slots.clear()
            result = await self.book(actor, ad_source="direct")
            self.assertIs(result["ad_saved"], True)
            save.assert_called_once_with("direct", result["record_id"], DAY, "", "manual")

    async def test_duplicate_submissions_do_not_create_or_reattribute_a_booking(self):
        actor = await self.login("admin")
        with patch.object(self.ads, "remember_source", wraps=self.ads.remember_source) as save:
            first, second = await asyncio.gather(*(
                self.book(actor, ad_source="2gis") for _ in range(2)))
            self.assertEqual(first, second)
            self.assertIs(first["ad_saved"], True)
            self.assertEqual(first, await self.book(actor, ad_source="direct", ad_id="22"))
            save.assert_called_once_with("2gis", first["record_id"], DAY, "", "manual")
        self.assertEqual(self.crm.create_calls, 1)
        self.assertEqual(list(self.evidence().values()), [("2gis", "", "manual")])

    async def test_binding_failure_preserves_booking_and_cached_result(self):
        actor = await self.login("admin")
        for hour, failure in enumerate((False, RuntimeError("demo storage failure")), 10):
            with self.subTest(failure=failure), patch.object(
                    self.ads, "remember_source", side_effect=[failure]) as save:
                result = await self.book(actor, hour, ad_source="vk", ad_id="33")
                self.assertIs(result["ad_saved"], False)
                self.assertIn(result["record_id"], self.crm.records)
                self.assertEqual(result, await self.book(actor, hour, ad_source="vk", ad_id="33"))
                save.assert_called_once()
        self.assertEqual(self.crm.create_calls, 2)
        self.assertEqual(self.evidence(), {})


if __name__ == "__main__":
    unittest.main()
