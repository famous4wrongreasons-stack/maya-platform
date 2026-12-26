"""Owner-only, read-only business measurements for the watch scheduler.

Ranges include both Moscow dates. The optional cohort returned by return_rate
is private state, never input to a model or a chat message. Its first [start,
end] freezes the acquisition cohort. Later calls advance the observation end,
without sliding the acquisition window or admitting newly found customers.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
import hmac

import club_insights as ci
import database as db
import owner_capacity as capacity

_PLANNING = {"free_hours", "occupancy"}
_HISTORY = {"visits", "ticket", "revenue", "return_rate"}


def _key(purpose, *parts):
    from config import PII_ENCRYPTION_KEY
    secret = PII_ENCRYPTION_KEY
    data = "|".join(map(str, ("ceo-watch-v1", ci.BRANCH, purpose, *parts)))
    return hmac.digest(secret.encode() if isinstance(secret, str) else secret,
                       data.encode(), "sha256").hex()


def install(c):
    # The visit index excludes deleted bookings. Count only observations
    # recorded here, not gaps in the calendar or inferred historical zeros.
    c.execute("""CREATE TABLE IF NOT EXISTS ceo_cancel_monitor (
        branch INTEGER PRIMARY KEY, since INTEGER NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS ceo_cancel_events (
        token TEXT PRIMARY KEY, staff INTEGER NOT NULL, observed INTEGER NOT NULL)""")
    c.execute("CREATE INDEX IF NOT EXISTS ceo_cancel_time ON ceo_cancel_events(observed)")
    c.execute("INSERT OR IGNORE INTO ceo_cancel_monitor VALUES(?,?)",
              (ci.BRANCH, int(datetime.now(ci.TZ).timestamp())))


def capture_cancel(record_id, staff_id, now):
    try:
        record_cancel(record_id, staff_id, now)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning('CEO cancel observation unavailable (%s)',type(exc).__name__)


def record_cancel(record_id, staff_id, now):
    """Internal hook after the salon's record.delete checks. Redelivery is safe."""
    rid, sid = ci.number(record_id), ci.number(staff_id)
    if rid <= 0 or sid <= 0 or now.utcoffset() is None:
        raise ValueError("invalid_cancellation")
    with db._db() as c:
        c.execute("""INSERT OR IGNORE INTO ceo_cancel_events VALUES(?,?,?)""",
                  (_key("cancel", rid), sid, int(now.timestamp())))


def _cancellations(staff_id, start, end, now):
    lo = int(datetime.combine(start, datetime.min.time(), ci.TZ).timestamp())
    hi = int(datetime.combine(end + timedelta(days=1), datetime.min.time(), ci.TZ).timestamp())
    with db._db() as c:
        meta = c.execute("SELECT since FROM ceo_cancel_monitor WHERE branch=?",
                         (ci.BRANCH,)).fetchone()
        if not meta or meta[0] > now.timestamp():
            raise ValueError("no_monitor")
        since = datetime.fromtimestamp(meta[0], ci.TZ)
        if start < since.date():
            raise ValueError("before_monitor")
        n = c.execute("""SELECT count(*) FROM ceo_cancel_events
                         WHERE observed>=? AND observed<? AND (? IS NULL OR staff=?)""",
                      (max(lo, meta[0]), min(hi, int(now.timestamp()) + 1),
                       staff_id, staff_id)).fetchone()[0]
    detail = "По дате получения отмены в MAYA, без повторных уведомлений."
    if start == since.date():
        detail += f" Наблюдение с {since:%d.%m в %H:%M} МСК."
    return dict(value=n, detail=detail)


def _check_scope(yc, d, labels, staff_id, start, end):
    if (str(getattr(yc, "company_id", "")) != str(ci.BRANCH)
            or d.data.get("branch") != ci.BRANCH or not labels
            or labels != {s: f"М{i}" for i, s in enumerate(sorted(d.staff), 1)}
            or (staff_id is not None and (type(staff_id) is not int or staff_id not in labels))):
        raise ValueError("invalid_watch_scope")
    if (type(start) is not date or type(end) is not date or start > end
            or d.now.utcoffset() is None or d.now.utcoffset() != d.now.astimezone(ci.TZ).utcoffset()
            or d.day != d.now.date()):
        raise ValueError("invalid_moscow_dates")


def _schedule(yc, d, labels, start, end):
    if start < d.day or (end - start).days >= 14:
        raise ValueError("invalid_planning_window")
    dates = [str(start + timedelta(days=i)) for i in range((end - start).days + 1)]
    journal, calendars = capacity._load(yc, labels, dates)
    if journal is None:
        raise ValueError("missing_journal")
    # _metrics clips the first date to the given time. Tomorrow starts at
    # midnight, even if the check itself ran this evening.
    cutoff = d.now if start == d.day else datetime.combine(start, datetime.min.time(), ci.TZ)
    rows = {}
    for sid in labels:
        shifts, conflict = calendars.get(sid, ({}, True))
        if conflict or any(day not in shifts for day in dates):
            raise ValueError("missing_shift")
        row = capacity._metrics(sid, dates, shifts, journal[0], journal[1], cutoff)
        if row is None or row["blocked_minutes"] < 0:
            raise ValueError("schedule_conflict")
        if row["scheduled_minutes"]:
            rows[sid] = row
    return rows


def _planned(metric, rows):
    if not rows:
        raise ValueError("no_shifts")
    total = Counter()
    for row in rows:
        total.update(row)
    minutes, booked = total["scheduled_minutes"], total["booked_minutes"]
    free, blocked = total["free_minutes"], total["blocked_minutes"]
    value = free / 60 if metric == "free_hours" else booked * 100 / minutes
    detail = (f"По журналу занято {booked} из {minutes} мин смен, "
              f"свободно {free} мин, перерывы и блоки {blocked} мин.")
    if free:
        longest = max(r["longest_gap_minutes"] for r in rows)
        detail += f" Самый длинный промежуток {longest} мин. Старт услуги нужно проверить."
    return dict(value=value, detail=detail, breakdown={
        k: total[k] for k in ("scheduled_minutes", "booked_minutes", "free_minutes", "blocked_minutes")})


def measure_team(metric, yc, d, labels, start, end):
    """One complete journal for all masters on duty. Missing data is not a day off."""
    _check_scope(yc, d, labels, None, start, end)
    if metric not in _PLANNING:
        raise ValueError("invalid_team_metric")
    return {sid: _planned(metric, [row])
            for sid, row in _schedule(yc, d, labels, start, end).items()}


def _history(d, start, end, staff_id):
    # Reuse the materialized, deduplicated service-line totals. Include
    # unlinked visits in monetary and visit totals as in owner_analytics.
    age = d.now.timestamp() - float(d.data.get("updated") or 0)
    if not -60 <= age <= capacity.HISTORY_MAX_AGE:
        raise ValueError("stale_history")
    lowest, highest = str(start), str(end)
    clock = d.now.strftime("%Y-%m-%d %H:%M")
    rows, seen, covered = [], set(), False
    for row in d.data["events"]:
        rid, _, sid, stamp, done, _, amount = row
        if type(rid) is not int or rid <= 0 or rid in seen:
            raise ValueError("invalid_records")
        seen.add(rid)
        if not done or stamp > clock:
            continue
        day = stamp[:10]
        if day <= lowest:
            covered = True
        if lowest <= day <= highest and (staff_id is None or sid == staff_id):
            if type(amount) is not int or amount < 0:
                raise ValueError("unknown_service_value")
            rows.append(row)
    if not covered:
        raise ValueError("short_history")
    return rows


def _returns(d, staff_id, start, end, cohort):
    if cohort is None:
        first, last, pinned = str(start), str(end), None
    else:
        if (not isinstance(cohort, dict) or cohort.get("version") != 1
                or cohort.get("staff_id") != staff_id or not cohort.get("members")):
            raise ValueError("invalid_cohort")
        first, last = cohort["start"], cohort["end"]
        pinned = set(cohort["members"])
        if (len(pinned) != cohort["size"] or len(pinned) != len(cohort["members"])
                or not date.fromisoformat(first) <= date.fromisoformat(last) <= end):
            raise ValueError("invalid_cohort")
    # Directory.past is ordered newest first by (timestamp, record id).
    # The earliest attended salon visit fixes both acquisition date and master.
    # An additional service on that same date is never a return.
    found, returned = set(), 0
    for guest in d.people.values():
        past = guest["past"]
        if not past:
            continue
        rid, _, sid, stamp, *_ = past[-1]
        day = stamp[:10]
        if not first <= day <= last or (staff_id is not None and sid != staff_id):
            continue
        key = _key("guest", rid, sid, stamp, *sorted(guest["cids"]))
        if pinned is not None and key not in pinned:
            continue
        if key in found:
            raise ValueError("duplicate_guest")
        found.add(key)
        if any(day < r[3][:10] <= str(end) and (staff_id is None or staff_id == r[2])
               for r in past):
            returned += 1
    if not found or (pinned is not None and found != pinned):
        raise ValueError("empty_or_stale_cohort")
    size = len(found)
    group = dict(version=1, staff_id=staff_id, start=first, end=last,
                 size=size, members=sorted(found))
    where = "к этому же мастеру" if staff_id is not None else "в салон"
    period = f"{date.fromisoformat(first):%d.%m.%Y}–{date.fromisoformat(last):%d.%m.%Y}"
    detail = (f"Первый визит в салон за {period}. Из {size} новых гостей с карточкой "
              f"вернулись {where} в другой день к {end:%d.%m.%Y} включительно — {returned}.")
    return dict(value=100 * returned / size, detail=detail, cohort=group,
                breakdown=dict(returned=returned, guests=size))


def _return_30(d,staff_id,start,end):
    # Compare fully matured first-visit cohorts with identical exposure.
    low,high=start-timedelta(days=30),end-timedelta(days=30)
    _history(d,low,end,staff_id)
    guests=returned=0
    for g in d.people.values():
        past=g['past']
        if not past:
            continue
        first=past[-1]
        day=date.fromisoformat(first[3][:10])
        if not low<=day<=high or (staff_id is not None and first[2]!=staff_id):
            continue
        guests+=1
        if any(first[3][:10]<r[3][:10]<=str(day+timedelta(days=30)) and
               (staff_id is None or staff_id==r[2]) for r in past):
            returned+=1
    if not guests:
        raise ValueError('empty_or_stale_cohort')
    where='к тому же мастеру' if staff_id is not None else 'в салон'
    return dict(value=100*returned/guests,breakdown=dict(guests=guests,returned=returned),
                detail=f'Первые визиты {low:%d.%m.%Y} – {high:%d.%m.%Y}. Из {guests} гостей с карточкой вернулись {where} в течение 30 дней — {returned}.')


def _services(metric, d, rows):
    n, gross = len(rows), sum(row[6] for row in rows)
    breakdown = dict(visits=n, services_rub=gross)
    if metric == "visits":
        return dict(value=n, detail=f"Состоявшиеся визиты с услугами на {gross} ₽.",
                    breakdown=breakdown)
    if metric == "ticket":
        if not n:
            raise ValueError("no_average")
        return dict(value=gross / n, detail=f"Услуги на {gross} ₽, состоявшихся визитов {n}.",
                    breakdown=breakdown)
    known, receipts = d.data.get("payments", {}), d.data.get("receipts", {})
    paid = amount = 0
    for row in rows:
        key, rub = str(row[0]), row[6]
        status = known.get(key)
        if status not in (0, 1):
            raise ValueError("missing_payment")
        if status == 1:
            if d.data.get("receipt_scan"):
                cents = receipts.get(key, [None])[0]
                if type(cents) is not int or (cents + 50) // 100 != rub:
                    raise ValueError("inconsistent_receipt")
            paid += 1
            amount += rub
    breakdown["paid_visits"] = paid
    return dict(value=amount, detail=f"Услуги в полностью оплаченных визитах. Таких визитов {paid} из {n}.",
                breakdown=breakdown)


def measure(metric, yc, d, labels, staff_id, start, end, *, cohort=None):
    _check_scope(yc, d, labels, staff_id, start, end)
    if cohort is not None and metric != "return_rate":
        raise ValueError("unexpected_cohort")
    if metric in _PLANNING:
        scope = labels if staff_id is None else {staff_id: labels[staff_id]}
        return _planned(metric, _schedule(yc, d, scope, start, end).values())
    if end > d.day:
        raise ValueError("future_actuals")
    if metric == "cancellations":
        return _cancellations(staff_id, start, end, d.now)
    if metric == 'return_30':
        if end >= d.day:
            raise ValueError('immature_period')
        return _return_30(d,staff_id,start,end)
    if metric not in _HISTORY:
        raise ValueError("invalid_metric")
    try:
        rows = _history(d, start, end, staff_id)
        if metric == "return_rate":
            return _returns(d, staff_id, start, end, cohort)
        return _services(metric, d, rows)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError("incomplete_watch_data") from exc
