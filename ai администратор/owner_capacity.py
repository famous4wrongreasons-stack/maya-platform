"""Owner-only, read-only planning over remaining shift minutes in Moscow.

Each calendar day is clipped to the part of the shift still ahead. Occupancy is
the union of service minutes inside those shifts divided by the shift minutes.
Service takes precedence over technical holds. Free gaps are journal intervals,
never verified appointment starts. Compare the unrounded fraction to the
threshold, display one decimal. Zero scheduled minutes means no percentage.
_groups contains private, short-lived membership references for the caller.
Do not serialize it into a model prompt, a public report, or an export.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta
import re
from time import monotonic
from types import SimpleNamespace

import advisor_operations as ops
import club_insights as ci
from owner_sandbox_data import guest_keys
from owner_tools import _schedule

DAY = timedelta(days=1)
HISTORY_MAX_AGE = 900
READ_SECONDS = 30
# Shared across all reads. Keep the number of concurrent CRM requests bounded,
# including when a call already in flight outlives the caller's deadline.
_READS = ThreadPoolExecutor(max_workers=3, thread_name_prefix="capacity_read")
_METRICS = ("scheduled_minutes", "booked_minutes", "blocked_minutes",
            "free_minutes", "gap_count", "longest_gap_minutes")
_STAMP = "%Y-%m-%d %H:%M"


def _active(r):
    # ci.active handles numeric strings, booleans and both attendance flags.
    # Do not let a textual deletion marker fall through int(...) as zero.
    flag = str(r.get("deleted") or "").strip().lower()
    if flag == "true" or not ci.active(r):
        return False
    if flag not in ("", "false", "0"):
        raise ValueError("unrecognized_deletion_flag")
    for field in ("attendance", "visit_attendance"):
        value = r.get(field)
        if value not in (None, "", True, False) and not re.fullmatch(r"-?\d+", str(value).strip()):
            raise ValueError("unrecognized_attendance")
    return True


def _record_id(r, key):
    """A merged or moved record must identify the same guest and master in both fields."""
    direct = ci.number(r.get(key + "_id"))
    nested = ci.number((r.get(key) or {}).get("id"))
    if direct < 0 or nested < 0 or (direct and nested and direct != nested):
        raise ValueError("inconsistent_journal_identity")
    return direct or nested


def _journal(yc, days, labels, deadline):
    # Reuse complete, duplicate-checked pagination. The underlying YCLIENTS
    # client also enforces its own per-request timeout on the socket.
    def read(path, params):
        if monotonic() >= deadline or params["page"] > 20:
            raise TimeoutError("journal_limit")
        result = yc._get(path, params)
        if result.get("error") or result.get("success") is not True:
            raise ValueError("invalid_journal")
        return result

    source = SimpleNamespace(company_id=ci.BRANCH, _get=read)
    start = str(date.fromisoformat(days[0]) - DAY)
    # A newly made booking with *any* master excludes that guest immediately,
    # even if the refreshed visit index has not yet received the booking.
    records, reserved = [], set()
    for r in ci._pages(source, start, days[-1]):
        if not _active(r):
            continue
        when = ci.stamp(r)
        if not when or not start <= str(when.date()) <= days[-1]:
            raise ValueError("invalid_journal_date")
        _record_id(r, "staff")
        cid = _record_id(r, "client")
        if cid:
            reserved.add(cid)
        # The interval helper rounds both endpoints outwards. Align the start
        # first so a partial minute at both ends isn't rounded twice.
        offset = when.second + int(bool(when.microsecond))
        seconds = ci.number(r.get("length")) or ci.number(r.get("seance_length"))
        if offset and 0 < seconds <= 86400 - offset:
            r = dict(r, datetime=when.replace(second=0, microsecond=0).isoformat(),
                     length=seconds + offset)
        records.append(r)
    booked, holds, _ = ops._blocks(records, labels, days)
    return booked, holds, reserved


def _calendar(yc, sid, first, last):
    rows = yc.get_staff_schedule(sid, first, last, fresh=True)
    on, off = set(), set()
    for r in rows:
        day, flag = str(r.get("date"))[:10], str(r.get("is_working"))
        if flag in ("False", "0"):
            if r.get("slots"):
                return {}, True
            off.add(day)
        if flag in ("True", "1"):
            on.add(day)
    if on & off:
        return {}, True
    # Use the standard schedule parser on precisely the response inspected above.
    source = SimpleNamespace(get_staff_schedule=lambda *a, **kw: rows)
    return _schedule(source, sid, first, last), False


def _load(yc, labels, days):
    deadline = monotonic() + READ_SECONDS
    journal = _READS.submit(_journal, yc, days, labels, deadline)
    calendars = {sid: _READS.submit(_calendar, yc, sid, days[0], days[-1]) for sid in labels}
    done, pending = wait([journal, *calendars.values()], timeout=max(0, deadline - monotonic()))
    for f in pending:
        f.cancel()
    if journal not in done or journal.exception() is not None:
        return None, {}
    return journal.result(), {sid: f.result() for sid, f in calendars.items()
                              if f in done and f.exception() is None}


def _audience(d, labels, limit, reserved):
    """The directory defines a primary master via a strict majority of visits."""
    if not d.people or not d.data.get("events"):
        return None
    age = d.now.timestamp() - float(d.data.get("updated") or 0)
    if not -60 <= age <= HISTORY_MAX_AGE:
        return None
    ids = [r[0] for r in d.data["events"]]
    if len(set(ids)) != len(ids):
        return None
    people = list(d.people.values())
    keys = guest_keys(people)
    if len(keys) != len(set(keys)):
        return None
    result = {c: [] for c in labels.values()}
    for k, g in zip(keys, people):
        if g["future"] or not g["past"] or not reserved.isdisjoint(g["cids"]):
            continue
        # 'check' includes an unclosed entry newer than the last attended visit.
        p = d.person(g, 0, limit)
        if p["status"] == "check" or p["days"] is None or p["days"] < 20 or p["visits"] < 3:
            continue
        for sid, code in labels.items():
            local = d.person(g, sid, limit, "primary")
            if local and local["count"] >= 3:
                result[code].append(k)
                break
    return {code: sorted(group) for code, group in result.items()}


def _metrics(sid, days, shifts, booked, holds, now):
    scheduled = busy = free = longest = count = outside = 0
    cutoff = now.hour * 60 + now.minute + int(bool(now.second or now.microsecond))
    for day in days:
        lo = cutoff if day == days[0] else 0
        intervals = [(max(a, lo), b) for a, b in shifts[day] if b > lo]
        services = [(max(a, lo), b) for a, b in booked[sid, day] if b > lo]
        # An actual booking on a day off or outside all working intervals is
        # contradictory. Do not display zero occupancy or suggest invitations.
        if any(not any(s < b and a < e for s, e in intervals) for a, b in services):
            return None
        minutes = sum(b - a for a, b in intervals)
        scheduled += minutes
        # ci.gaps computes the complement of a union, so service overlaps
        # and technical blocks never count the same minute twice.
        unused = ci.gaps(intervals, services)
        inside = minutes - sum(b - a for a, b in unused)
        busy += inside
        # For partial overlaps keep the cabinet's clipped, deduplicated minutes.
        outside += 1440 - lo - sum(b-a for a,b in ci.gaps([(lo, 1440)], services)) - inside
        for a, b in ci.gaps(unused, holds[sid, day]):
            free += b - a
            count += 1
            longest = max(longest, b - a)
    return dict(scheduled_minutes=scheduled, booked_minutes=busy,
                blocked_minutes=scheduled - busy - free, free_minutes=free,
                gap_count=count, longest_gap_minutes=longest, outside_shift_minutes=outside)


def _decision(row, threshold):
    total, busy = row["scheduled_minutes"], row["booked_minutes"]
    return (round(busy / total * 100, 1) if total else None,
            bool(row["free_minutes"] and busy * 100 < threshold * total))


def _settings(days, threshold):
    if type(days) is not int or not 1 <= days <= 14:
        raise ValueError("invalid_window")
    if type(threshold) not in (float, int) or not 0 < threshold <= 100:
        raise ValueError("invalid_threshold")


def build(yc, d, labels, limit, *, days=14, threshold=60):
    """A read failure produces unknown values, never a simulated empty calendar."""
    _settings(days, threshold)
    if (str(getattr(yc, "company_id", "")) != str(ci.BRANCH)
            or d.data.get("branch") != ci.BRANCH or not labels
            or labels != {sid: f"М{i}" for i, sid in enumerate(sorted(d.staff), 1)}):
        raise PermissionError("invalid_scope")
    if (d.now.utcoffset() is None or d.now.utcoffset() != d.now.astimezone(ci.TZ).utcoffset()
            or d.day != d.now.date()):
        raise ValueError("moscow_time_required")
    dates = [str(d.day + i * DAY) for i in range(days)]
    journal, calendars = _load(yc, labels, dates)
    groups = _audience(d, labels, limit, journal[2]) if journal is not None else None
    rows, members = [], {}
    for sid, code in sorted(labels.items()):
        shifts, conflict = calendars.get(sid, ({}, False))
        row = None
        if journal is not None and all(day in shifts for day in dates):
            row = _metrics(sid, dates, shifts, journal[0], journal[1], d.now)
            conflict = row is None
        if row is None:
            rows.append(dict.fromkeys(_METRICS) | dict(code=code, status="unknown",
                        calendar_conflict=conflict, outside_shift_minutes=None,
                        load_pct=None, needs_attention=None, eligible_count=None))
            continue
        pct, attention = _decision(row, threshold)
        row.update(code=code, status="ok" if pct is not None else "no_shifts",
                   load_pct=pct, needs_attention=attention, eligible_count=None, calendar_conflict=False)
        if groups is not None:
            members[code] = groups[code]
            row["eligible_count"] = len(groups[code])
        rows.append(row)
    return validate(dict(start_date=dates[0], end_date=dates[-1], days=days,
                         as_of=d.now.strftime(_STAMP), threshold=threshold,
                         complete=len(members) == len(labels), rows=rows, _groups=members))


def validate(report):
    """Re-check the period, occupancy, decision, and optional private membership."""
    try:
        _settings(report["days"], report["threshold"])
        asof = datetime.strptime(report["as_of"], _STAMP)
        if (report["start_date"] != str(asof.date())
                or report["end_date"] != str(asof.date() + (report["days"] - 1) * DAY)):
            raise ValueError("period")
        rows = report["rows"]
        if not isinstance(rows, list) or not rows:
            raise ValueError("rows")
        codes, counted, seen = set(), set(), set()
        for row in rows:
            code = row["code"]
            if code in codes or not re.fullmatch(r"М[1-9][0-9]?", code):
                raise ValueError("master")
            codes.add(code)
            if type(row.get("calendar_conflict", False)) is not bool:
                raise ValueError("calendar_conflict")
            if row["status"] == "unknown":
                if row.get("outside_shift_minutes") is not None or any(
                        row[k] is not None for k in (*_METRICS, "load_pct", "needs_attention", "eligible_count")):
                    raise ValueError("unknown_metrics")
                continue
            if any(type(row[k]) is not int or row[k] < 0 for k in _METRICS):
                raise ValueError("minutes")
            outside = row.get("outside_shift_minutes", 0)
            if row.get("calendar_conflict") or type(outside) is not int or outside < 0:
                raise ValueError("unverified_calendar")
            total = row["scheduled_minutes"]
            free, gaps, longest = row["free_minutes"], row["gap_count"], row["longest_gap_minutes"]
            if (total != row["booked_minutes"] + row["blocked_minutes"] + free
                    or total + outside > report["days"] * 1440 - asof.hour * 60 - asof.minute
                    or longest > 1440 or longest + max(0, gaps - 1) > free
                    or free > gaps * longest or bool(gaps) != bool(longest)):
                raise ValueError("inconsistent_intervals")
            pct, attention = _decision(row, report["threshold"])
            if (row["status"] != ("ok" if total else "no_shifts")
                    or row["load_pct"] != pct or type(row["load_pct"]) is bool
                    or row["needs_attention"] is not attention):
                raise ValueError("inconsistent_load")
            n = row["eligible_count"]
            if n is not None:
                if type(n) is not int or n < 0:
                    raise ValueError("guest_count")
                counted.add(code)
                if "_groups" in report:
                    keys = report["_groups"][code]
                    if (not isinstance(keys, list) or len(keys) != n or len(set(keys)) != n
                            or not seen.isdisjoint(keys)
                            or any(not re.fullmatch(r"[0-9a-f]{64}|cid:[1-9][0-9]{0,18}", k) for k in keys)):
                        raise ValueError("membership")
                    seen.update(keys)
        if codes != {f"М{i}" for i in range(1, len(rows) + 1)}:
            raise ValueError("incomplete_master_codes")
        if ("_groups" in report and set(report["_groups"]) != counted) or report["complete"] is not (codes == counted):
            raise ValueError("coverage")
    except (KeyError, TypeError, OverflowError, AttributeError) as exc:
        raise ValueError("malformed_capacity_report") from exc
    return report
