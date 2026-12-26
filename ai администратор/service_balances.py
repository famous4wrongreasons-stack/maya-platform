"""Private owner snapshots, separate from forecasts, renewals and AI context."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import os
import re
import sqlite3
import time

import database as db
import pii_crypto as crypto

SERVICES = {'beget': 'RUB', 'timeweb': 'RUB', 'gemini': 'USD'}
_PREFIX = 'owner.service_balance.v1.'
_MSK = timezone(timedelta(hours=3))
_TTL = 300
_last_try = {}


class Conflict(Exception):
    pass


def _money(value, *, manual=False):
    if manual and not isinstance(value, str):
        raise ValueError
    raw = str(value).strip().replace(',', '.')
    if not re.fullmatch(r'-?[0-9]{1,8}(?:\.[0-9]{1,2})?' if manual else
                        r'-?[0-9]{1,8}(?:\.[0-9]{1,16})?', raw):
        raise ValueError
    n = Decimal(raw).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if abs(n) >= 100000000:
        raise ValueError
    return format(n if n else abs(n), '.2f')


def _read(c, name):
    row = c.execute('SELECT value FROM settings WHERE key=?', (_PREFIX + name,)).fetchone()
    if row is None:
        return {}
    data = json.loads(crypto.decrypt(row[0]) or 'null')
    if (not isinstance(data, dict) or data.get('id') != name
            or data.get('source') not in ('manual', 'api')
            or type(data.get('checked_at')) is not int or data['checked_at'] < 1
            or data.get('amount') != _money(data.get('amount'), manual=True)):
        raise ValueError
    return data


def _put(c, name, amount, stamp, source):
    val = crypto.encrypt(json.dumps(dict(id=name, amount=amount, checked_at=stamp,
                                         source=source), separators=(',', ':')))
    c.execute('INSERT INTO settings(key,value,updated_at) VALUES (?,?,?) '
              'ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
              (_PREFIX + name, val, datetime.now().isoformat(timespec='seconds')))


def _save(name, amount, previous, source):
    if name not in SERVICES or (previous is not None and type(previous) is not int):
        raise ValueError
    amount = _money(amount, manual=source == 'manual')
    with db._db() as c:
        c.execute('BEGIN IMMEDIATE')
        current = _read(c, name)
        if previous != current.get('checked_at'):
            raise Conflict
        _put(c, name, amount, max(int(time.time()), (previous or 0)+1), source)


def _managed(name):
    # The timer owns its credentials. Only its status marker is readable by MAYA.
    return name in ('beget','timeweb') and os.path.isfile('/etc/maya-balances/'+name+'.enabled')


def _configured(name):
    if _managed(name):
        return True
    # Dedicated account read credentials only. Never accept URLs or keys from the app.
    if name == 'beget':
        return bool(os.getenv('BEGET_BALANCE_LOGIN') and os.getenv('BEGET_BALANCE_API_PASSWORD'))
    if name == 'timeweb':
        return bool(os.getenv('TIMEWEB_FINANCE_TOKEN'))
    return False


async def _fetch(name):
    import httpx
    async with httpx.AsyncClient(timeout=4, follow_redirects=False, trust_env=False) as client:
        if name == 'timeweb':
            response = await client.get('https://api.timeweb.cloud/api/v1/account/finances',
                                        headers={'Authorization':'Bearer ' + os.environ['TIMEWEB_FINANCE_TOKEN']})
            response.raise_for_status()
            info = response.json()['finances']
            if str(info['currency']).upper() not in ('RUB', 'RUR'):
                raise ValueError
            return info['balance']
        if name == 'beget':
            response = await client.post('https://api.beget.com/api/user/getAccountInfo', data={
                'login':os.environ['BEGET_BALANCE_LOGIN'], 'passwd':os.environ['BEGET_BALANCE_API_PASSWORD'],
                'output_format':'json'})
            response.raise_for_status()
            packet = response.json()
            if packet['status'] != 'success' or packet['answer']['status'] != 'success':
                raise ValueError
            return packet['answer']['result']['user_balance']
    raise ValueError


async def _item(name, refresh):
    warning = False
    now = int(time.time())
    try:
        with db._db() as c:
            record = _read(c, name)
    except (ValueError, TypeError):
        record, warning = {}, True
    if _managed(name):
        warning = (warning or record.get('source') != 'api' or
                   now - record.get('checked_at',0) > 720)
    elif _configured(name) and not warning:
        last, failed = _last_try.get(name, (0, False))
        if refresh and (not last or time.monotonic()-last >= 30) and (
            record.get('source') != 'api' or now-record['checked_at'] >= _TTL
        ):
            _last_try[name] = (time.monotonic(), failed)
            try:
                value = await asyncio.wait_for(_fetch(name), timeout=6)
                _save(name, value, record.get('checked_at'), 'api')
                failed = False
            except Conflict:
                failed = False
            except Exception:
                # Never pass upstream payloads, exceptions or authentication details to UI/logs.
                failed = True
            _last_try[name] = (time.monotonic(), failed)
            with db._db() as c:
                record = _read(c, name)
        warning = failed
    stamp = record.get('checked_at')
    return dict(id=name, currency=SERVICES[name], amount=record.get('amount'),
                source=record.get('source','missing'), checked_at=stamp,
                stale=warning or bool(stamp and now-stamp>=86400), warning=warning,
                editable=not _configured(name))


def _maya_month():
    # ai_usage_log.at stores server-local, timezone-naive ISO datetimes.
    start = datetime.now(_MSK).replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    end = (start + timedelta(days=32)).replace(day=1)
    bounds = tuple(x.astimezone().replace(tzinfo=None).isoformat(timespec='seconds') for x in (start, end))
    try:
        with db._db() as c:
            # Flash's historic cached-token price was higher than its current text rate.
            cost = c.execute("""SELECT SUM(CASE WHEN model='gemini-3-flash-preview'
                THEN (input_tokens*0.50+cache_read_tokens*0.05+output_tokens*3.0)/1000000.0
                ELSE cost_usd END)
                FROM ai_usage_log WHERE at>=? AND at<? AND model LIKE 'gemini-%'
                AND feature IN ('maya_dialogue','maya_client','masters_advice')""", bounds).fetchone()[0]
        return None if cost is None else format(Decimal(str(cost)).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP),'.2f')
    except (sqlite3.Error,InvalidOperation):
        return None


async def status(*, refresh=True):
    items = await asyncio.gather(*(_item(name, refresh) for name in SERVICES))
    return dict(items=items, maya_month_usd=_maya_month())


async def confirm(body):
    name = body.get('service')
    if not isinstance(name, str) or name not in SERVICES or 'previous_at' not in body:
        raise ValueError
    if _configured(name):
        raise Conflict
    _save(name, body.get('amount'), body['previous_at'], 'manual')
    return await status(refresh=False)
