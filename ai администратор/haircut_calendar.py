"""Read one authenticated guest's calendar. Never guess from a name or a partial page."""
from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

BRANCH = 503759
MSK = ZoneInfo("Europe/Moscow")


class Unavailable(Exception):
    """No verified calendar. Defer the reminder instead of treating this as no bookings."""


def _day(value):
    if not isinstance(value, str):
        raise ValueError("invalid_date")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("invalid_date")
    return parsed


def due_date(plan, days, holiday, last_date):
    """One notice per attended haircut, or a single explicit reminder date."""
    if plan == "holiday":
        return _day(holiday).isoformat()
    if plan == "days":
        if type(days) is not int or not 1 <= days <= 180:
            raise ValueError("invalid_interval")
    elif plan not in ("weeks2", "weeks3", "month"):
        raise ValueError("invalid_plan")
    if last_date is None:
        return None
    start = _day(last_date)
    if plan == "month":
        first = start.replace(day=1) + timedelta(days=32)
        end = min(start.day, monthrange(first.year, first.month)[1])
        return first.replace(day=end).isoformat()
    interval = {"weeks2": 14, "weeks3": 21}.get(plan, days)
    return (start + timedelta(days=interval)).isoformat()


def _phone(value):
    value = re.sub(r"[\s()\-]", "", str(value or ""))
    match = re.fullmatch(r"(?:\+?7|8)?([0-9]{10})", value)
    if not match:
        raise Unavailable()
    return match[1]


def _number(value):
    if not re.fullmatch(r"[0-9]{1,19}", str(value)):
        raise Unavailable()
    return int(value)


def _page(response):
    if response.get("success") is not True or response.get("error"):
        raise Unavailable()
    rows = response["data"]
    total = _number(response["meta"]["total_count"])
    if not isinstance(rows, list) or len(rows) > total:
        raise Unavailable()
    for row in rows:
        if not _number(row["id"]) or any(
                _number(row.get(field, BRANCH)) != BRANCH for field in ("company_id", "salon_id")):
            raise Unavailable()
    return rows, total


def _client(yc, digits):
    # YCLIENTS quick_search matches substrings, so never trust its first hit.
    for query in (digits, "7" + digits):
        rows, total = _page(yc._post(f"company/{BRANCH}/clients/search", {
            "fields": ["id", "phone"], "page": 1, "page_size": 20,
            "filters": [{"type": "quick_search", "state": {"value": query}}],
        }))
        if total != len(rows):
            raise Unavailable()
        matches = [row for row in rows if _phone(row["phone"]) == digits]
        if len(matches) > 1:
            raise Unavailable()
        if matches:
            return _number(matches[0]["id"])
        if rows:
            raise Unavailable()
    return None


def _records(yc, cid, digits, today):
    start, end = today - timedelta(days=365), today + timedelta(days=366)
    seen = set()
    expected = None
    for page in range(1, 6):
        rows, total = _page(yc._get(f"records/{BRANCH}", {
            "client_id": cid, "start_date": start.isoformat(), "end_date": end.isoformat(),
            "page": page, "count": 200,
        }))
        if expected is not None and expected != total:
            raise Unavailable()
        expected = total
        for row in rows:
            owner = row.get("client") or {}
            ids = [v for v in (owner.get("id"), row.get("client_id")) if v is not None]
            if not ids or any(_number(v) != cid for v in ids):
                raise Unavailable()
            if owner.get("phone") and _phone(owner["phone"]) != digits:
                raise Unavailable()
            record_id = _number(row["id"])
            if record_id in seen:
                raise Unavailable()
            seen.add(record_id)
            yield row, record_id
        if len(seen) == total:
            return
        if not rows or len(seen) > total:
            raise Unavailable()
    raise Unavailable()


_CUT = re.compile(
    r"(?:(?:мужская|детская|классическая|модельная|удлиненная) )?стрижка"
    r"(?: волос| машинкой| ножницами| под (?:одну |1 )?насадку)?|фейд|fade"
)


def _haircut(row):
    # Match a complete service, including a component of a combination.
    # In particular, neither «Стрижка бороды» nor «Укладка» restarts a cycle.
    services = row["services"]
    if not isinstance(services, list):
        raise Unavailable()
    for service in services:
        title = service["title"]
        if not isinstance(title, str) or not title.strip():
            raise Unavailable()
        text = " ".join(title.casefold().replace("ё", "е").split())
        text = re.sub(r"^комплекс\s*[:—-]?\s*", "", text)
        # Avoid interpreting «стрижка и укладка бороды» as a haircut.
        if text == "стрижка и борода":
            return True
        if any(_CUT.fullmatch(part.strip()) for part in re.split(r"[+,/]", text)):
            return True
    return False


def _local(dt):
    return dt.astimezone(MSK) if dt.tzinfo else dt.replace(tzinfo=MSK)


def read(yc, phone, now):
    """Return dates and opaque IDs only. Identifying fields never leave the lookup."""
    try:
        if _number(yc.company_id) != BRANCH:
            raise Unavailable()
        now = _local(now)
        digits = _phone(phone)
        cid = _client(yc, digits)
        if not cid:
            return dict(last_date=None, last_id=None, booked=False, client_key=None)
        last, booked = None, False
        for row, rid in _records(yc, cid, digits, now.date()):
            flags = [row.get(k, False) for k in ("deleted", "is_deleted")]
            if any(v not in (True, False, "1", "0") for v in flags):
                raise Unavailable()
            if any(v in (True, "1") for v in flags):
                continue
            states = {str(row[k]) for k in ("attendance", "visit_attendance") if row.get(k) is not None}
            if not states <= {"-1", "0", "1", "2"} or {"-1", "1"} <= states:
                raise Unavailable()
            if "-1" in states:
                continue
            stamp = row.get("datetime") or row["date"]
            start = _local(datetime.fromisoformat(stamp.replace("Z", "+00:00")))
            if not -365 <= (start.date() - now.date()).days <= 366:
                raise Unavailable()
            if start >= now or (start.date() == now.date() and "1" not in states):
                booked = True
            elif not states:
                raise Unavailable()
            elif "1" in states:
                duration = _number(row.get("length") or row.get("seance_length") or 0)
                if start + timedelta(seconds=duration) > now:
                    booked = True
                elif _haircut(row) and (last is None or (start, rid) > last):
                    last = start, rid
        return dict(last_date=last[0].date().isoformat() if last else None,
                    last_id=str(last[1]) if last else None, booked=booked, client_key=str(cid))
    except Exception:
        # Network exceptions may embed a CRM URL. Do not propagate their text.
        raise Unavailable() from None
