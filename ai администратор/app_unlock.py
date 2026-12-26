"""Additional local unlock for the /app/ web session. No biometrics or device PINs leave the OS."""
import base64
import hashlib
from datetime import datetime
import json
import re
import secrets
import time

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2.server import Fido2Server
from fido2.webauthn import (
    AttestedCredentialData, AuthenticatorAttachment, PublicKeyCredentialRpEntity,
    PublicKeyCredentialUserEntity, ResidentKeyRequirement, UserVerificationRequirement,
)

RP = "malesthetic.pro"
ORIGINS = {"https://malesthetic.pro", "https://www.malesthetic.pro"}
STAFF = {"owner", "admin", "master"}
FIDO = Fido2Server(PublicKeyCredentialRpEntity(id=RP, name="Мужская Эстетика"),
                   verify_origin=ORIGINS.__contains__)
FIDO.allowed_algorithms = [p for p in FIDO.allowed_algorithms if p.alg == -7]
FIDO.timeout = 90000
UV = UserVerificationRequirement.REQUIRED
CHALLENGE_SECONDS = 120
SCREEN_SECONDS = 12 * 3600
FINANCE_SECONDS = 1800


class Locked(Exception):
    pass


class Invalid(Exception):
    pass


def install(db):
    with db._db() as con:
        con.executescript("""
          CREATE TABLE IF NOT EXISTS app_unlock_keys(
            kid TEXT PRIMARY KEY, kind TEXT NOT NULL, public_key BLOB NOT NULL, last_used INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS app_unlock_sessions(
            ref TEXT PRIMARY KEY, kid TEXT NOT NULL, grant_hash TEXT, until_s INTEGER,
            finance_hash TEXT, finance_s INTEGER);
          CREATE TABLE IF NOT EXISTS app_unlock_challenges(
            ref TEXT PRIMARY KEY, kid TEXT NOT NULL, nonce TEXT NOT NULL,
            kind TEXT NOT NULL, purpose TEXT NOT NULL, expires INTEGER NOT NULL, enroll INTEGER NOT NULL);
        """)
        now = int(time.time())
        con.execute("DELETE FROM app_unlock_challenges WHERE expires < ?", (now,))
        # Keep bindings (including optional guest locks) as long as their login exists.
        con.create_function("unlock_ref", 1, lambda token: digest("app/" + token))
        con.execute("""DELETE FROM app_unlock_sessions WHERE ref NOT IN
                       (SELECT unlock_ref(token) FROM web_sessions WHERE revoked=0 AND expires_at>=?)""",
                    (datetime.now().isoformat(timespec="seconds"),))
        con.execute("""DELETE FROM app_unlock_keys WHERE last_used < ? AND kid NOT IN
                       (SELECT kid FROM app_unlock_sessions)""", (now - 90 * 86400,))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def ref(ident):
    return digest("app/" + (ident.get("session_token") or ""))


def selector(ident, body):
    device = body.get("unlock_device")
    if not isinstance(device, str) or not re.fullmatch(r"[a-f0-9]{32}", device):
        device = ref(ident)
    return digest(f"key/{ident['chat_id']}/{device}")


def _match(token, stored, expiry):
    return bool(isinstance(token, str) and len(token) == 43 and stored and expiry and
                expiry > time.time() and secrets.compare_digest(digest(token), stored))


def inspect(db, ident, body, *, finance=False):
    required = ident.get("role") in STAFF
    with db._db() as con:
        row = con.execute("SELECT * FROM app_unlock_sessions WHERE ref=?", (ref(ident),)).fetchone()
        kid = row["kid"] if row else selector(ident, body)
        key = con.execute("SELECT kind FROM app_unlock_keys WHERE kid=?", (kid,)).fetchone()
    active = bool(row and _match(body.get("unlock_grant"), row["grant_hash"], row["until_s"]))
    enabled = bool(row or required or key)
    locked = enabled and not active
    if finance and active and (ident.get("role") != "owner" or
                               not _match(body.get("finance_grant"), row["finance_hash"], row["finance_s"])):
        locked = True
    return {"locked":locked, "required":required, "enabled":enabled, "method":key[0] if key else None}


def require(db, ident, body, finance=False):
    if inspect(db, ident, body, finance=finance)["locked"]:
        raise Locked("finance" if finance else "entry")


def decode(text):
    if not isinstance(text, str) or not 1 <= len(text) <= 16384:
        raise Invalid
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def _options(kind, nonce, kid, key):
    if kind != "web":
        return {"challenge": nonce}
    challenge = decode(nonce)
    if key:
        opts, _ = FIDO.authenticate_begin([AttestedCredentialData(key)], user_verification=UV,
                                          challenge=challenge)
    else:
        user = PublicKeyCredentialUserEntity(id=bytes.fromhex(kid), name="Кабинет " + kid[:6],
                                             display_name="Мужская Эстетика")
        opts, _ = FIDO.register_begin(user, user_verification=UV, challenge=challenge,
                                     resident_key_requirement=ResidentKeyRequirement.REQUIRED,
                                     authenticator_attachment=AuthenticatorAttachment.PLATFORM)
    return dict(opts)["publicKey"]


def _verify(ch, stored, answer):
    if not isinstance(answer, dict) or len(json.dumps(answer)) > 28000:
        raise Invalid
    if ch["kind"] == "native":
        public = stored or decode(answer.get("key"))
        if len(public) != 65 or public[0] != 4:
            raise Invalid
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)
        message = ("malesthetic.pro/unlock/v1/" + ch["purpose"] + "/" + ch["nonce"]).encode()
        key.verify(decode(answer.get("signature")), message, ec.ECDSA(hashes.SHA256()))
        return public
    client = json.loads(decode(answer["response"]["clientDataJSON"]))
    if client.get("crossOrigin", False) is not False or "topOrigin" in client:
        raise Invalid
    state = {"challenge":ch["nonce"], "user_verification":UV}
    if stored:
        FIDO.authenticate_complete(state, [AttestedCredentialData(stored)], answer)
        return stored
    cred = FIDO.register_complete(state, answer).credential_data
    if (not cred or cred.public_key.get(3) != -7 or
            not secrets.compare_digest(cred.credential_id, decode(answer["rawId"]))):
        raise Invalid
    return bytes(cred)


def operate(db, ident, body):
    op = body.get("unlock")
    if not isinstance(op, dict) or not ident.get("session_token"):
        raise Invalid
    action = op.get("op")
    sid = ref(ident)
    now = int(time.time())
    if action == "lock":
        with db._db() as con:
            con.execute("""UPDATE app_unlock_sessions SET grant_hash=NULL,finance_hash=NULL
                           WHERE ref=? AND grant_hash=?""", (sid, digest(str(body.get("unlock_grant")))))
        return {}
    scope = op.get("purpose")
    if scope not in ("entry","finance","enable","disable"):
        raise Invalid
    if scope in ("enable","disable") and ident["role"] != "guest":
        raise Invalid
    if scope == "finance" and ident["role"] != "owner":
        raise Invalid
    if scope in ("finance","disable"):
        require(db, ident, body)
    with db._db() as con:
        con.execute("BEGIN IMMEDIATE")
        bound = con.execute("SELECT kid FROM app_unlock_sessions WHERE ref=?", (sid,)).fetchone()
        kid = bound[0] if bound else selector(ident, body)
        saved = con.execute("SELECT kind,public_key FROM app_unlock_keys WHERE kid=?", (kid,)).fetchone()
        if (bound or scope in ("disable","finance")) and not saved:
            raise Invalid
        if scope == "entry" and not saved and ident["role"] not in STAFF:
            raise Invalid
        if scope == "enable" and bound:
            raise Invalid
        if action == "start":
            kind = saved[0] if saved else op.get("method")
            if kind not in ("web","native"):
                raise Invalid
            nonce = secrets.token_urlsafe(32)
            con.execute("INSERT OR REPLACE INTO app_unlock_challenges VALUES(?,?,?,?,?,?,?)",
                        (sid,kid,nonce,kind,scope,now+CHALLENGE_SECONDS,int(not saved)))
            return {"method":kind,"enroll":not saved,"nonce":nonce,
                    "options":_options(kind, nonce, kid, saved[1] if saved else None)}
        if action != "finish":
            raise Invalid
        ch = con.execute("SELECT * FROM app_unlock_challenges WHERE ref=?", (sid,)).fetchone()
        if (not ch or ch["expires"] <= now or ch["purpose"] != scope or ch["kid"] != kid or
                ch["nonce"] != op.get("nonce") or bool(ch["enroll"]) != (saved is None)):
            raise Invalid
        con.execute("DELETE FROM app_unlock_challenges WHERE ref=?", (sid,))
    # Consume the challenge even on failed verification. Never log the response.
    try:
        public = _verify(ch, saved[1] if saved else None, op.get("answer"))
    except Exception:
        raise Invalid from None
    grant = secrets.token_urlsafe(32)
    with db._db() as con:
        con.execute("BEGIN IMMEDIATE")
        if not con.execute("SELECT 1 FROM web_sessions WHERE token=? AND revoked=0",
                           (ident["session_token"],)).fetchone():
            raise Invalid
        if saved:
            if not con.execute("UPDATE app_unlock_keys SET last_used=? WHERE kid=? AND public_key=?",
                               (now,kid,public)).rowcount:
                raise Invalid
        elif not con.execute("INSERT OR IGNORE INTO app_unlock_keys VALUES(?,?,?,?)",
                             (kid,ch["kind"],public,now)).rowcount:
            raise Invalid
        if scope in ("finance","disable"):
            old = con.execute("SELECT * FROM app_unlock_sessions WHERE ref=? AND kid=?", (sid,kid)).fetchone()
            if not old or not _match(body.get("unlock_grant"), old["grant_hash"], old["until_s"]):
                raise Invalid
            if scope == "disable":
                con.execute("DELETE FROM app_unlock_sessions WHERE ref=?", (sid,))
                con.execute("""DELETE FROM app_unlock_keys WHERE kid=? AND NOT EXISTS
                               (SELECT 1 FROM app_unlock_sessions WHERE kid=?)""", (kid,kid))
                return {"disabled":True}
            con.execute("UPDATE app_unlock_sessions SET finance_hash=?,finance_s=? WHERE ref=?",
                        (digest(grant),now+FINANCE_SECONDS,sid))
            return {"finance_grant":grant}
        if con.execute("SELECT 1 FROM app_unlock_sessions WHERE ref=? AND kid<>?", (sid,kid)).fetchone():
            raise Invalid
        # Only a verified owner sign-in may open both scopes. Rotate them together
        # so neither the entry key alone nor an older pair can open a report.
        expires = now + SCREEN_SECONDS
        result = {"unlock_grant": grant}
        finance_hash = finance_until = None
        if scope == "entry" and ident["role"] == "owner" and op.get("include_finance") is True:
            result["finance_grant"] = secrets.token_urlsafe(32)
            finance_hash = digest(result["finance_grant"])
            finance_until = expires
        con.execute("""INSERT OR REPLACE INTO app_unlock_sessions
                       (ref,kid,grant_hash,until_s,finance_hash,finance_s) VALUES(?,?,?,?,?,?)""",
                    (sid,kid,digest(grant),expires,finance_hash,finance_until))
        return result
