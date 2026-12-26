"""Offline contract tests for owner entry and the existing separate financial check."""

import base64
import os
import sqlite3
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

if os.environ.get("STAGE_DIR"):
    sys.path.insert(0, os.environ["STAGE_DIR"])
import app_unlock as unlock


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class FinanceOnceTests(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000
        clock = patch.object(unlock, "time", SimpleNamespace(time=lambda: self.now))
        clock.start()
        self.addCleanup(clock.stop)
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("CREATE TABLE web_sessions(token TEXT PRIMARY KEY, revoked INTEGER, expires_at TEXT)")
        unlock.install(self)
        self.ident = self.session("owner", 1, "first")
        self.signer = ec.generate_private_key(ec.SECP256R1())

    def _db(self):
        return self.conn

    def session(self, role, user, token):
        with self.conn:
            self.conn.execute("INSERT INTO web_sessions VALUES (?, 0, '9999-12-31T23:59:59')", (token,))
        return {"role": role, "chat_id": user, "session_token": token}

    def operation(self, op, grants=None):
        return unlock.operate(self, self.ident, {
            "unlock_device": "a" * 32, **(grants or {}), "unlock": op,
        })

    def start(self, purpose="entry", grants=None, **flags):
        challenge = self.operation(dict(op="start", method="native", purpose=purpose, **flags), grants)
        self.assertNotIn("finance_grant", challenge)
        self.assertNotIn("unlock_grant", challenge)
        return challenge

    def finish(self, challenge, purpose="entry", grants=None, signer=None, signed_as=None, **flags):
        signer = signer or self.signer
        nonce = challenge["nonce"]
        message = f"malesthetic.pro/unlock/v1/{signed_as or purpose}/{nonce}".encode()
        answer = {"signature": b64(signer.sign(message, ec.ECDSA(hashes.SHA256())))}
        if challenge["enroll"]:
            answer["key"] = b64(signer.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
        return self.operation(dict(op="finish", nonce=nonce, purpose=purpose, answer=answer, **flags), grants)

    def entry(self):
        return self.finish(self.start(), include_finance=True)

    def denied(self, grants, finance=True):
        with self.assertRaises(unlock.Locked):
            unlock.require(self, self.ident, grants, finance=finance)

    def test_owner_pair_lasts_for_the_same_entry_only(self):
        pair = self.entry()
        self.assertNotEqual(pair["unlock_grant"], pair["finance_grant"])
        for elapsed in (0, 31 * 60, 12 * 3600 - 1):
            self.now = 1800000000 + elapsed
            unlock.require(self, self.ident, pair)
            unlock.require(self, self.ident, pair, finance=True)
        self.now += 1
        self.denied(pair, finance=False)
        self.denied(pair)

    def test_downgraded_role_cannot_reuse_a_pair(self):
        pair = self.entry()
        for role in ("guest","admin","master"):
            self.ident["role"] = role
            self.denied(pair)

    def test_both_independent_proofs_are_required(self):
        pair = self.entry()
        entry, finance = pair["unlock_grant"], pair["finance_grant"]
        self.denied({"unlock_grant": entry})
        self.denied({"finance_grant": finance})
        self.denied({"unlock_grant": entry, "finance_grant": entry})
        self.denied({"unlock_grant": finance, "finance_grant": finance})
        self.denied({"unlock_grant": finance, "finance_grant": entry})

    def test_lock_and_new_entry_replace_both_proofs(self):
        first = self.entry()
        self.operation({"op": "lock"}, first)
        self.denied(first, finance=False)
        self.denied(first)
        second = self.entry()
        unlock.require(self, self.ident, second, finance=True)
        self.denied(dict(second, finance_grant=first["finance_grant"]))
        self.denied(dict(second, unlock_grant=first["unlock_grant"]))
        third = self.finish(self.start())
        self.assertNotIn("finance_grant", third)
        self.denied(second)
        self.denied(dict(third, finance_grant=second["finance_grant"]))

    def test_same_device_new_session_cannot_reuse_prior_grants(self):
        pair = self.entry()
        self.ident = self.session("owner", 1, "second")
        self.denied(pair, finance=False)
        self.denied(pair)
        ch = self.start()
        self.assertFalse(ch["enroll"])
        new = self.finish(ch, include_finance=True)
        unlock.require(self, self.ident, new, finance=True)
        self.denied(dict(new, finance_grant=pair["finance_grant"]))

    def test_only_literal_true_on_finish_opts_in(self):
        for flags in ({}, {"include_finance": False}, {"include_finance": 1}, {"include_finance": "true"}):
            with self.subTest(flags=flags):
                entry = self.finish(self.start(include_finance=True), **flags)
                self.assertNotIn("finance_grant", entry)
                unlock.require(self, self.ident, entry)
                self.denied(entry)

    def test_separate_finance_stays_at_thirty_minutes(self):
        entry = self.finish(self.start())
        self.denied(entry)
        challenge = self.start("finance", entry)
        separate = self.finish(challenge, "finance", entry, include_finance=True)
        pair = dict(entry, finance_grant=separate["finance_grant"])
        self.now += 1799
        unlock.require(self, self.ident, pair, finance=True)
        self.now += 1
        self.denied(pair)
        unlock.require(self, self.ident, entry)

    def test_finance_not_issued_for_staff_or_guest(self):
        for user, role in enumerate(("master", "admin", "guest"), start=2):
            with self.subTest(role=role):
                self.ident = self.session(role, user, role)
                if role == "guest":
                    enabled = self.finish(self.start("enable"), "enable", include_finance=True)
                    self.assertNotIn("finance_grant", enabled)
                entry = self.entry()
                self.assertNotIn("finance_grant", entry)
                unlock.require(self, self.ident, entry)
                self.denied(entry)
                with self.assertRaises(unlock.Invalid):
                    self.start("finance", entry)

    def test_bad_signature_consumes_challenge_without_unlocking(self):
        first = self.entry()
        self.operation({"op": "lock"}, first)
        ch = self.start()
        with self.assertRaises(unlock.Invalid):
            self.finish(ch, signer=ec.generate_private_key(ec.SECP256R1()), include_finance=True)
        with self.assertRaises(unlock.Invalid):
            self.finish(ch, include_finance=True)
        with self.assertRaises(unlock.Invalid):
            self.finish(self.start(), signed_as="finance", include_finance=True)
        self.denied(first, finance=False)
        self.denied(first)

    def test_cancelled_and_expired_challenges_grant_nothing(self):
        abandoned = self.start()
        self.denied({}, finance=False)
        self.denied({})
        replacement = self.start()
        with self.assertRaises(unlock.Invalid):
            self.finish(abandoned, include_finance=True)
        self.now += 120
        with self.assertRaises(unlock.Invalid):
            self.finish(replacement, include_finance=True)
        self.denied({}, finance=False)
        self.denied({})

    def test_revoked_login_between_start_and_finish(self):
        ch = self.start()
        with self.conn:
            self.conn.execute("UPDATE web_sessions SET revoked=1")
        with self.assertRaises(unlock.Invalid):
            self.finish(ch, include_finance=True)
        self.denied({})


if __name__ == "__main__":
    run = unittest.main(argv=[sys.argv[0]], exit=False)
    if not run.result.wasSuccessful() or not run.result.testsRun:
        raise SystemExit(1)
    print("READY")
