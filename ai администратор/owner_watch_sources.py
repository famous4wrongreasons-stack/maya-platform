"""Read-only, local sources for the private CEO scheduler.

Caller authenticates the owner and stores replies in the locked owner chat only.
Do not include balance values in model context, logs or push notifications.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import json
from zoneinfo import ZoneInfo

_MSK = ZoneInfo("Europe/Moscow")
_DAY = timedelta(days=1)
_BALANCES = {"balance_beget": "beget", "balance_timeweb": "timeweb", "balance_gemini": "gemini"}
_FIELDS = {"spend": "расходы, ₽", "clicks": "клики",
           "bookings": "записи с указанным источником по дате визита",
           "paid": "оплаченные визиты с указанным источником"}
_SOURCES = {"vk": "VK Реклама", "direct": "Яндекс Директ"}
_ADS = {f"ad_{field}_{src}": (src, field) for field in _FIELDS for src in _SOURCES}


def _require(condition):
    if not condition:
        raise ValueError


def _balance(name, start, end, now):
    import database as db
    import service_balances as balances

    _require(start == end == now.date())
    with db._db() as c:
        row = balances._read(c, name)  # decrypted and validated by the existing balance reader
    stamp = row["checked_at"]
    manual = row["source"] == "manual"
    age = now.timestamp() - stamp
    if manual:
        _require(not balances._managed(name) and 0 <= age < 86400)
    else:
        _require(0 <= age <= 720)
    _require(not balances._last_try.get(name, (0, False))[1])
    source = "введено вручную" if manual else "по данным сервиса"
    when = datetime.fromtimestamp(stamp, _MSK).strftime("%d.%m.%Y %H:%M")
    return dict(value=float(row["amount"]),
                detail=f"Остаток в {balances.SERVICES[name]}, {source} · {when} МСК")


def _ad_number(period, src, field, start, end):
    _require((period["start"], period["end"]) == (str(start), str(end)))
    row, = [item for item in period["channels"] if item["source"] == src]
    _require(row["state"] == "ok")
    if field == "paid":
        _require(type(row["unknown"]) is int and row["unknown"] == 0)
    value = row[field]
    _require(type(value) is int and value >= 0)
    return value


def _ad(src, field, start, end, now):
    import ad_performance as ads
    import database as db
    import pii_crypto

    _require(now.date() - 90 * _DAY <= start <= end < now.date())
    # Use the full 28-day report when it matches the window exactly. For other
    # spans require every individual day instead of extrapolating from totals.
    full = (end - start).days + 1 == ads.WINDOW
    first = end if full else start
    with db._db() as c:
        rows = c.execute("SELECT day,generated,summary FROM maya_ad_days "
                         "WHERE day BETWEEN ? AND ? ORDER BY day", (str(first), str(end))).fetchall()
    _require(len(rows) == (end - first).days + 1)
    total = 0
    for i, (day, stamp, raw) in enumerate(rows):
        expected = first + i * _DAY
        _require(day == str(expected) and type(stamp) is int and stamp <= now.timestamp())
        generated = datetime.fromtimestamp(stamp, _MSK)
        _require(generated.date() == expected + _DAY and generated.hour >= ads.DAILY_HOUR)
        report = json.loads(pii_crypto.decrypt(raw))
        _require(report["schema"] == ads.REPORT_SCHEMA)
        if full:
            total = _ad_number(report["period"], src, field, start, end)
        else:
            total += _ad_number(report["yesterday"], src, field, expected, expected)
    _require(total < 2**53)
    return dict(value=total / 100 if field == "spend" else total,
                detail=f"{_SOURCES[src]} · {_FIELDS[field]} по сохранённым отчётам")


def measure(metric, start, end, now):
    """Read an exact, inclusive MSK window. A balance is a point-in-time value."""
    try:
        _require(type(start) is date and type(end) is date and now.utcoffset() is not None)
        now = now.astimezone(_MSK)
        if metric in _BALANCES:
            return _balance(_BALANCES[metric], start, end, now)
        src, field = _ADS[metric]
        return _ad(src, field, start, end, now)
    except Exception:
        # Provider payloads, decryption errors and account details are private.
        raise ValueError("Нет проверенных данных за указанный период.") from None
