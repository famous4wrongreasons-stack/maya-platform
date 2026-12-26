"""Owner-only return groups. Synthetic YCLIENTS events and in-memory consent log."""
from datetime import datetime, timedelta
import json
import sqlite3
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import app_consent

with patch.dict(sys.modules, pii_crypto=SimpleNamespace(hash_phone=lambda _: "unused")):
    import club_insights as ci


STAS, OTHER = 1461615, 1460233
FILTER = dict(staff_id=STAS, relation="primary", status="lost")
COUNTS = dict(whatsapp=2, telegram=1, max=None)


def directory(size):
    now = datetime(2026, 12, 17, 14, tzinfo=ci.TZ)
    contacts, events = {}, []

    def visits(cid, days, staff, done=1):
        contacts[str(cid)] = [f"Гость {cid}", f"hash-{cid}", f"{cid:04d}"]
        for i, sid in enumerate(staff):
            stamp = (now - timedelta(days=days+i)).strftime("%Y-%m-%d %H:%M")
            events.append([len(events)+1, cid, sid, stamp, done, 60, 2000])

    for i in range(1, size+1):
        visits(i, 59+i, [STAS, STAS, OTHER])
    visits(size+1, 60, [STAS])                       # only once
    visits(size+2, 60, [STAS, OTHER, STAS, OTHER])    # no majority
    visits(size+3, 59, [STAS, STAS])                 # too recent
    visits(size+4, 65, [STAS, STAS])
    visits(size+4, -1, [STAS], done=0)               # already booked
    visits(size+5, 65, [STAS, STAS])
    visits(size+5, 1, [STAS], done=0)                # uncertain attendance
    data = dict(contacts=contacts, events=events, updated=now.timestamp())
    return ci.Directory(data, now, {STAS: {"name": "Стас"}, OTHER: {"name": "Илья"}})


class ReturnGroups(unittest.TestCase):
    def test_primary_lost_290_guests_in_29_disjoint_groups(self):
        d = directory(290)
        review = Mock(return_value=COUNTS.copy())
        for i in range(1, 30):
            result = d.customers(dict(FILTER, return_group=i), 60, review=review)
            numbers = range(10*i-9, 10*i+1)
            self.assertEqual([g["name"] for g in result["items"]], [f"Гость {n}" for n in numbers])
            self.assertEqual((result["page"], result["page_size"], result["total"]), (i, 10, 290))
            self.assertEqual(result["more"], i < 29)
            self.assertEqual(result["return_group"], dict(COUNTS, number=i, total=29))
            self.assertCountEqual(review.call_args.args[0], [f"hash-{n}" for n in numbers])
            self.assertNotIn("hash-", json.dumps(result))
        self.assertEqual(review.call_count, 29)

    def test_short_last_group_and_regular_pagination(self):
        d = directory(23)
        review = Mock(return_value=COUNTS.copy())
        first = d.customers(FILTER.copy(), 60)
        self.assertEqual(len(first["items"]), 15)
        self.assertNotIn("return_group", first)
        last = d.customers(dict(FILTER, return_group=3), 60, review=review)
        self.assertEqual([g["days"] for g in last["items"]], [80, 81, 82])
        self.assertFalse(last["more"])
        self.assertCountEqual(review.call_args.args[0], ["hash-21", "hash-22", "hash-23"])

    def test_missing_review_or_wrong_filter_never_reads_permissions(self):
        d = directory(23)
        with self.assertRaises(ValueError):
            d.customers(dict(FILTER, return_group=1), 60)
        review = Mock()
        for change in [dict(return_group=x) for x in (0, -1, 4, True, 1.5, "bad")] + [dict(status="all")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                d.customers({**FILTER, "return_group": 1, **change}, 60, review=review)
        review.assert_not_called()

    def test_unlinked_or_shared_phone_never_used_even_for_duplicate_outside_group(self):
        d = directory(23)
        d.data["contacts"]["1"][1] = ""
        d.data["contacts"]["24"][1] = "hash-2"
        d = ci.Directory(d.data, d.now, d.staff)
        review = Mock(return_value=COUNTS.copy())
        result = d.customers(dict(FILTER, return_group=1), 60, review=review)
        self.assertEqual(len(result["items"]), 10)
        self.assertCountEqual(review.call_args.args[0], [f"hash-{n}" for n in range(3, 11)])

    def test_inline_top_13_cuts_the_group_before_checking_permissions(self):
        d = directory(23)
        body = dict(inline=True, question="Посмотри", context_status="lost", context_staff=STAS,
                    context_filters={"relation": "primary"}, top_visits=13, page=2, return_group=2)
        review = Mock(return_value=COUNTS.copy())
        reply = ci.maya_answer(d, body, 60, review=review)
        group = reply["directory"]
        self.assertEqual((group["total"], group["page_size"], group["more"]), (13, 10, False))
        self.assertEqual(group["return_group"], dict(COUNTS, number=2, total=2))
        self.assertEqual([g["name"] for g in group["items"]], ["Гость 11", "Гость 12", "Гость 13"])
        self.assertCountEqual(review.call_args.args[0], ["hash-11", "hash-12", "hash-13"])
        self.assertNotIn("hash-", json.dumps(reply))
        self.assertNotIn("return_group", reply["filters"])


class ReturnPermissions(unittest.TestCase):
    def setUp(self):
        c = self.c = sqlite3.connect(":memory:")
        self.addCleanup(c.close)
        c.row_factory = sqlite3.Row
        self.db = SimpleNamespace(CONSENT_VERSION="test", _db=lambda: c)
        c.executescript("""
            CREATE TABLE clients(id INTEGER PRIMARY KEY, phone_hash TEXT);
            CREATE TABLE consents(id INTEGER PRIMARY KEY, client_id INTEGER,
                                  consent_version TEXT, consent_given INTEGER);
            CREATE TABLE maya_stops(fingerprint TEXT PRIMARY KEY, channel TEXT, received INTEGER);
        """)
        app_consent.install(self.db)
        for cid in (1, 2, 3):
            c.execute("INSERT INTO clients VALUES(?,?)", (cid, f"hash-{cid}"))
            c.execute("INSERT INTO consents VALUES(NULL,?,'test',1)", (cid,))
            for purpose in ("account", "promotion", "ads"):
                self.event(cid, purpose)

    def event(self, cid, purpose, yes=True, phone=None, version=None):
        eid = self.c.execute("""INSERT INTO app_consent_events
            (client_id,purpose,decision,version,recorded_at,source,session_ref)
            VALUES(?,?,?,?,'2026-12-17','club_app','test')""",
            (cid, purpose, yes, version or app_consent.VERSIONS[purpose])).lastrowid
        self.c.execute("INSERT INTO maya_consent_context VALUES(?,?,'profile')",
                       (eid, phone or f"hash-{cid}"))

    def counts(self, wa, tg):
        self.c.commit()
        before = self.c.total_changes
        got = ci.return_permissions(self.db, ["hash-1", "hash-2", "hash-3", "unknown"])
        self.assertEqual(got, dict(whatsapp=wa, telegram=tg, max=None))
        self.assertEqual(self.c.total_changes, before)

    def test_app_consent_is_independent_and_both_messenger_documents_are_required(self):
        self.counts(0, 0)
        self.event(1, "whatsapp")
        self.event(2, "telegram_data")
        self.counts(0, 0)
        self.event(1, "whatsapp_data")
        self.event(2, "telegram")
        self.event(2, "whatsapp_data")
        self.event(2, "whatsapp")
        self.counts(2, 1)
        self.event(2, "telegram", False)
        self.event(1, "whatsapp_data", False)
        self.counts(1, 0)

    def test_stopped_ambiguous_or_wrong_phone(self):
        for cid in (1, 2, 3):
            self.event(cid, "whatsapp_data")
            self.event(cid, "whatsapp", phone="old" if cid == 3 else None)
        self.event(1, "telegram_data", phone="old")
        self.event(1, "telegram")
        self.counts(2, 0)
        self.c.execute("INSERT INTO maya_stops VALUES('hash-1','telegram',1)")
        self.c.execute("INSERT INTO clients VALUES(4,'hash-2')")
        self.counts(0, 0)

    def test_current_account_shared_and_document_versions(self):
        for cid in (1, 2, 3):
            self.event(cid, "telegram_data")
            self.event(cid, "telegram")
        self.counts(0, 3)
        self.event(1, "account", False)
        self.c.execute("INSERT INTO consents VALUES(NULL,2,'test',0)")
        self.event(3, "telegram", version="old")
        self.counts(0, 0)

    def test_limits_and_duplicate_inputs(self):
        self.event(1, "telegram_data")
        self.event(1, "telegram")
        self.c.commit()
        with self.assertRaises(ValueError):
            ci.return_permissions(self.db, [f"hash-{i}" for i in range(11)])
        got = ci.return_permissions(self.db, ["hash-1", "", "hash-1"])
        self.assertEqual(got, dict(whatsapp=0, telegram=0, max=None))
class DialogueParity(unittest.TestCase):
    def test_primary_filters_from_natural_question(self):
        d = directory(290)
        manual = d.customers(FILTER, 60)
        for q in ("У Стаса открой тех кто вероятно потеряны но у кого Стас основной мастер",
                  "Открой вероятно потерянных у Стаса, где он основной мастер",
                  "Покажи тех для кого я основной мастер из вероятно потерянных",
                  "Раздели моих вероятно потерянных гостей у которых я был основным мастером на группы по 10 человек"):
            inline = ci.maya_answer(d, dict(inline=True, question=q), 60)
            self.assertEqual(inline["total"], 290, q)
            self.assertEqual(inline["directory"]["items"], manual["items"], q)
            self.assertEqual(inline["filters"], dict(FILTER,page=1))
        params = ci._inline_query("у ильи открой вероятно потерянных у которых илья основной мастер", {}, d.staff)[0]
        self.assertEqual(params, dict(FILTER,staff_id=OTHER,page=1))
        params = ci._inline_query('покажи потерянных у стаса где он основной мастер клиент «стас»', {}, d.staff)[0]
        self.assertEqual(params["search"], "стас")
        self.assertEqual(params["staff_id"], STAS)


import test_club_acceptance as base

class Access(base.ClubAcceptanceTestCase):
    async def test_only_owner_can_review(self):
        from test_owner_growth import audience_fixture
        owner = await self._login_via_telegram_bot(base.OWNER_TG_ID,'Стас')
        guest = await audience_fixture(self)
        master = await self._login_via_telegram_bot(base.MASTER_ILYA_TG_ID, 'Мастер')
        async def check(token, expected, **kw):
            res = await self.client.post('/api/club/report', headers={'X-Session-Token':token},
                json={**dict(mode="clients", status="lost", return_group=1),**kw})
            self.assertEqual(res.status,expected)
            return await res.json()
        for token in (guest,master):
            await check(token,403, role="owner")
        with patch('master_maya.is_stas',return_value=False):
            await check(owner,403)
        for changes in [dict(return_group=False),dict(return_group=0),dict(mode="client_limit", days=120),
                        dict(mode="maya_clients"),dict(return_group=999)]:
            await check(owner,400, **changes)
        for body in [{},dict(mode="maya_clients",inline=True,question="Покажи вероятно потерянных гостей")]:
            res = await check(owner,200,**body)
            group = res.get("directory",res)["return_group"]
            self.assertEqual(group,dict(number=1,total=1,whatsapp=0,telegram=0,max=None))
            self.assertNotIn("hash",json.dumps(res))

