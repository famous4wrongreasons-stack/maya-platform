"""Read-only ChatPush account check. Key provisioning is via local stdin, never HTTP."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

ACCOUNT = 'https://api.chatpush.ru/api/v1/account'
VAULT = Path('/var/lib/malesthetic-chatpush/account.enc')
MAX_BODY = 131072
_lock = asyncio.Lock()
_last = None


def _cipher():
    from config import PII_ENCRYPTION_KEY
    root = base64.urlsafe_b64decode(PII_ENCRYPTION_KEY)
    if len(root) != 32:
        raise ValueError
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
               info=b'maya/chatpush/account/v1').derive(root)
    return Fernet(base64.urlsafe_b64encode(key))


def _key(raw):
    if not re.fullmatch(rb'[!-~]{1,4096}', raw):
        raise ValueError
    return raw.decode('ascii')


def _load():
    # No symlinks, world-readable files, pipes or oversized values.
    fd = os.open(VAULT, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as inp:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 8192):
            raise ValueError
        data = inp.read(8193)
    return _key(_cipher().decrypt(data))


def _store_new(key):
    directory = VAULT.parent.lstat()
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
            or stat.S_IMODE(directory.st_mode) != 0o700):
        raise ValueError
    encrypted = _cipher().encrypt(key.encode('ascii'))
    fd, name = tempfile.mkstemp(dir=VAULT.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(encrypted)
            out.flush()
            os.fsync(out.fileno())
        # Atomic creation only. Never replace another account on repeated clicks.
        os.link(name, VAULT)
    finally:
        os.unlink(name)


def _state(value, ready, maximum):
    if type(value) not in (int, str) or str(value) not in map(str, range(maximum + 1)):
        return 'unknown'
    return 'connected' if int(value) == ready else 'disconnected'


def _parse(body):
    if not isinstance(body, dict) or any(body.get(k, True) is not True for k in ('ok','success')):
        return dict(state='unexpected')
    meta = body.get('meta') or {}
    if (not isinstance(meta, dict) or meta.get('status', 'success') != 'success'
            or str(meta.get('code', 200)) != '200' or body.get('error')):
        return dict(state='unexpected')
    a = body.get('account')
    if a is None and isinstance(body.get('data'), dict):
        a = body['data'].get('account')
    if not isinstance(a, dict):
        return dict(state='unexpected')
    wa = _state(a.get('whatsapp_session'), 1, 1)
    tg = _state(a.get('tdlib_session'), 3, 5)
    if wa == tg == 'unknown':
        return dict(state='unexpected')
    return dict(state='checked', whatsapp=wa, telegram=tg)


async def _account(key):
    import aiohttp
    try:
        headers = {'Authorization': 'Bearer ' + key, 'Accept': 'application/json',
                   'Accept-Encoding': 'identity', 'Cache-Control': 'no-store'}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=7),
                                         trust_env=False, cookie_jar=aiohttp.DummyCookieJar(),
                                         auto_decompress=False) as session:
            async with session.get(ACCOUNT, headers=headers, allow_redirects=False, ssl=True) as r:
                if r.status != 200:
                    return dict(state={401:'rejected', 403:'forbidden', 429:'limited'}.get(r.status, 'unavailable'))
                buf = bytearray()
                async for block in r.content.iter_chunked(8192):
                    buf.extend(block)
                    if len(buf) > MAX_BODY:
                        return dict(state='unexpected')
                return _parse(json.loads(buf))
    except (ValueError, RecursionError):
        return dict(state='unexpected')
    except Exception:
        # Provider errors and exceptions may contain personal data or request headers.
        return dict(state='unavailable')


async def status():
    global _last
    async with _lock:
        try:
            key = _load()
        except FileNotFoundError:
            return dict(state='missing')
        except Exception:
            return dict(state='storage')
        if _last and time.monotonic() < _last[0]:
            return _last[1].copy()
        result = await _account(key)
        result['checked_at'] = int(time.time())
        _last = (time.monotonic() + (60 if result['state']=='limited' else 15), result.copy())
        return result


async def connect(raw):
    try:
        key = _key(raw)
    except ValueError:
        return dict(state='invalid')
    try:
        previous = _load()
    except FileNotFoundError:
        previous = None
    if previous is not None and previous != key:
        return dict(state='exists')
    result = await _account(key)
    if result['state'] == 'checked' and previous is None:
        _store_new(key)
        if _load() != key:
            return dict(state='storage')
    return result


if __name__ == '__main__':
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    with open(os.devnull, 'w') as null, contextlib.redirect_stdout(null), contextlib.redirect_stderr(null):
        try:
            if sys.argv[1:] == ['connect']:
                result = asyncio.run(connect(sys.stdin.buffer.read(4097)))
            elif sys.argv[1:] == ['status']:
                result = asyncio.run(status())
            else:
                raise ValueError
        except Exception:
            result = dict(state='storage')
    print(json.dumps(result))
