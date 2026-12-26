"""Pure Moscow-time scheduling for owner watches. All date bounds are inclusive."""
from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, time
import re
from zoneinfo import ZoneInfo

MOSCOW = ZoneInfo("Europe/Moscow")
LAST = date.max.toordinal()


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("watch_date")
    return date.fromisoformat(value)


def _local(stamp):
    if not isinstance(stamp, datetime) or stamp.utcoffset() is None:
        raise ValueError("watch_timezone")
    return stamp.astimezone(MOSCOW).replace(second=0, microsecond=0)


def _number(spec, key, maximum=LAST):
    n = spec.get(key)
    if type(n) is not int or not 1 <= n <= maximum:
        raise ValueError("watch_" + key)
    return n


def _check(spec):
    if not isinstance(spec, dict):
        raise ValueError("watch_spec")
    start = _date(spec.get("start"))
    end = date.max if spec.get("until", "") == "" else _date(spec["until"])
    if end < start:
        raise ValueError("watch_until")
    at = spec.get("at")
    if not isinstance(at, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", at):
        raise ValueError("watch_at")
    cadence = spec.get("cadence")
    if cadence == "weekly":
        _number(spec, "weekday", 7)
    elif cadence == "monthly":
        _number(spec, "monthday", 31)
    elif cadence == "interval":
        _number(spec, "every")
    elif cadence not in ("daily", "weekdays", "once"):
        raise ValueError("watch_cadence")
    if spec.get("period") in ("previous", "ahead", "today"):
        _number(spec, "days")
    elif spec.get("period") != "since":
        raise ValueError("watch_period")
    return start.toordinal(), end.toordinal(), time.fromisoformat(at)


def _next(spec, floor, *, strict):
    """Jump straight to the next slot even after years offline."""
    start, end, at = _check(spec)
    passed = floor.time() > at or (strict and floor.time() == at)
    # A cumulative report includes only complete days, so it cannot run on day one.
    lo = max(start + (spec["period"] == "since"), floor.toordinal() + passed)
    if lo > end:
        return None
    day = date.fromordinal(lo)
    cadence = spec["cadence"]
    if cadence == "once":
        if lo != start:
            return None
    elif cadence == "weekdays":
        if day.isoweekday() > 5:
            lo += 8 - day.isoweekday()
    elif cadence == "weekly":
        lo += (spec["weekday"] - day.isoweekday()) % 7
    elif cadence == "interval":
        lo += (start - lo) % spec["every"]
    elif cadence == "monthly":
        # Keep the requested day for future months, even after a short February.
        year, month = day.year, day.month
        target = spec["monthday"]
        if day.day > target:
            if (year, month) == (9999, 12):
                return None
            year, month = year + month // 12, month % 12 + 1
        lo = date(year, month, min(target, monthrange(year, month)[1])).toordinal()
    if lo <= end:
        return datetime.combine(date.fromordinal(lo), at, MOSCOW)
    return None


def validate(spec, today):
    """Check a new watch without treating a past anchor as a missed deadline."""
    if type(today) is not date:
        raise ValueError("watch_today")
    due = first(spec, datetime.combine(today, time.min, MOSCOW))
    if due is None:
        raise ValueError("watch_no_dates")
    window(spec, due)


def first(spec, now):
    """Allow a watch created within the scheduled minute to fire immediately."""
    return _next(spec, _local(now), strict=False)


def following(spec, due, now):
    """After one catch-up run, skip backlogs including the just-processed minute."""
    return _next(spec, max(_local(due), _local(now)), strict=True)


def window(spec, due):
    """Anchor the report to its intended run, not to the time of a later retry."""
    start, _, _ = _check(spec)
    day = _local(due).toordinal()
    period = spec["period"]
    if period == "since":
        a, b = start, day - 1
    elif period == "previous":
        a, b = day - spec["days"], day - 1
    else:
        a = day + (period == "ahead")
        b = a + spec["days"] - 1
    if not 1 <= a <= b <= LAST:
        raise ValueError("watch_window")
    return date.fromordinal(a), date.fromordinal(b)
