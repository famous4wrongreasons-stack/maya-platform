"""MAX-only transport and sealed credentials. The CLI never returns private fields."""
import base64
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import sys
import tempfile
from functools import lru_cache

HOST = "platform-api2.max.ru"
CA = Path("/etc/malesthetic-max/ca.pem")
SHA = "d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31"
VAULT = Path("/var/lib/malesthetic-max/bot.enc")
HOOK = "https://malesthetic.147-45-156-232.sslip.io/maya-max-login"
KINDS = ("bot_started", "message_created", "message_callback")
BOT = "мужская эстетика"


class Problem(Exception):
    pass


@lru_cache(maxsize=1)
def tls():
    cert = CA.read_text("ascii").strip()
    der = ssl.PEM_cert_to_DER_cert(cert)
    if hashlib.sha256(der).hexdigest() != SHA:
        raise Problem("certificate")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cadata=der)
    return ctx


def call(token, path, payload=None):
    if path not in ("/me", "/subscriptions") or (payload and path != "/subscriptions"):
        raise ValueError
    conn = http.client.HTTPSConnection(HOST, timeout=9, context=tls())
    try:
        headers = {"Authorization": token, "Accept": "application/json"}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        conn.request("GET" if body is None else "POST", path, body, headers)
        res = conn.getresponse()
        if res.status in (401,403):
            raise Problem("rejected")
        if res.status == 429:
            raise Problem("limited")
        if res.status != 200:
            raise Problem("unavailable")
        raw = res.read(262145)
        if len(raw) > 262144:
            raise Problem("unexpected")
        result = json.loads(raw)
        if not isinstance(result, dict) or result.get("success") is False:
            raise Problem("unexpected")
        return result
    finally:
        conn.close()


def identity(token):
    result = call(token, "/me")
    nick = result.get("username")
    title = " ".join(str(result.get("first_name", "")).split()).casefold()
    if result.get("is_bot") is not True or title != BOT:
        raise Problem("different")
    if not isinstance(nick, str) or not re.fullmatch(r"[A-Za-z0-9_]{2,60}bot", nick):
        raise Problem("unexpected")
    return nick


def subscriptions(token):
    subs = call(token, "/subscriptions").get("subscriptions")
    if not isinstance(subs, list):
        raise Problem("unexpected")
    return subs


def cipher():
    from config import PII_ENCRYPTION_KEY
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    root = base64.urlsafe_b64decode(PII_ENCRYPTION_KEY)
    if len(root) != 32:
        raise ValueError
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
               info=b"maya/max/direct/bot/v1").derive(root)
    return Fernet(base64.urlsafe_b64encode(key))


def check_dir():
    info = VAULT.parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise Problem("storage")


def read():
    check_dir()
    fd = os.open(VAULT, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 8192):
            raise Problem("storage")
        value = json.loads(cipher().decrypt(src.read(8193)))
    if not isinstance(value, list) or len(value)!=3 or not all(isinstance(x,str) for x in value):
        raise Problem("storage")
    return tuple(value)


def save(values):
    check_dir()
    encrypted = cipher().encrypt(json.dumps(values).encode())
    fd, tmp = tempfile.mkstemp(dir=VAULT.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(encrypted)
            out.flush()
            os.fsync(out.fileno())
        os.link(tmp, VAULT)
    finally:
        os.unlink(tmp)


def connect(raw):
    if not re.fullmatch(rb"[!-~]{20,1024}", raw):
        return "invalid"
    token = raw.decode("ascii")
    check_dir()
    if os.path.lexists(VAULT):
        return "checked" if hmac.compare_digest(read()[1], token) else "exists"
    nick = identity(token)
    if subscriptions(token):
        return "busy"
    values = (nick, token, secrets.token_hex(32))
    save(values)
    return "checked" if read() == values else "storage"


def run(action):
    if action == "connect":
        return connect(sys.stdin.buffer.read(1025))
    if action == "status":
        check_dir()
        if not os.path.lexists(VAULT):
            return "missing"
        read()
        return "checked"
    if action not in ("check", "activate", "verify"):
        return "invalid"
    nick, token, secret = read()
    if identity(token) != nick:
        return "different"
    subs = subscriptions(token)
    if action == "check":
        return "busy" if subs else "ready"
    if action == "activate":
        if subs:
            return "busy"
        try:
            call(token, "/subscriptions", {"url": HOOK,"secret": secret,"update_types": list(KINDS)})
        except (Problem, OSError):
            # A lost response does not mean registration failed. Never blindly retry a POST.
            pass
        subs = subscriptions(token)
    if len(subs) == 1 and subs[0].get("url") == HOOK and set(subs[0].get("update_types") or ()) == set(KINDS):
        return "active"
    return "unconfirmed"


def main():
    try:
        state = run(sys.argv[1])
    except Problem as e:
        state = e.args[0]
    except ssl.SSLError:
        state = "certificate"
    except (TimeoutError, ConnectionError, http.client.HTTPException):
        state = "unavailable"
    except Exception:
        state = "storage"
    print(json.dumps({"state":state}))
    return 0 if sys.argv[1] in ("connect","status") or state in ("ready","active") else 1


if __name__ == "__main__":
    # The installer runs as the app user with an isolated Python environment.
    sys.path.append("/opt/barbershop-bot")
    sys.exit(main())
