"""Exact CEO menu questions. Fresh YCLIENTS reads, no customer index or model."""
from __future__ import annotations

from concurrent.futures import wait
from datetime import timedelta
import re
from time import monotonic

import club_insights as ci
import owner_capacity as capacity


_WHEN = r"(?:сегодня и завтра|сегодня|завтра)"
_WHO = r"кто(?: из мастеров)?"
_WORK = r"(?:работает|в смене|на смене)"
_SHIFTS = re.compile(rf"{_WHO} (?:{_WORK} {_WHEN}|{_WHEN} {_WORK}|в смене)")
_WINDOWS = re.compile(
    rf"(?:какие (?:есть )?|покажи )?свободные окна(?: есть)? "
    rf"(?:у мастеров (?:на )?{_WHEN}|(?:на )?{_WHEN}(?: у мастеров)?)"
)


def _calendars(yc, labels, days):
    # Share the planner's bounded pool. No journal is needed for a roster.
    jobs = {sid: capacity._READS.submit(capacity._calendar, yc, sid, days[0], days[-1])
            for sid in labels}
    done, pending = wait(jobs.values(), timeout=capacity.READ_SECONDS)
    for future in pending:
        future.cancel()
    return {sid: f.result() for sid, f in jobs.items()
            if f in done and not f.cancelled() and f.exception() is None}


def _free(sid, day, shifts, journal, now):
    # Treat tomorrow as a full day even when today's check runs late.
    start = now if day == str(now.date()) else now.replace(hour=0, minute=0, second=0, microsecond=0)
    booked, holds, _ = journal
    counts = capacity._metrics(sid, [day], shifts, booked, holds, start)
    if counts is None or counts["blocked_minutes"] < 0:
        return None
    cutoff = start.hour * 60 + start.minute + int(bool(start.second or start.microsecond))
    remaining = [(max(a, cutoff), b) for a, b in shifts[day] if b > cutoff]
    gaps = ci.gaps(remaining, booked[sid, day] + holds[sid, day])
    lengths = [b - a for a, b in gaps]
    if (sum(lengths) != counts["free_minutes"] or len(gaps) != counts["gap_count"]
            or max(lengths, default=0) != counts["longest_gap_minutes"]):
        return None
    return gaps


def _day(day, today, calendars, labels, journal, now):
    lines = [("Сегодня" if day == today else "Завтра") + ", " + day[8:] + "." + day[5:7]]
    unknown = []
    for sid, code in labels.items():
        shifts, conflict = calendars.get(sid, ({}, True))
        if conflict or day not in shifts:
            unknown.append(code)
            continue
        spans = shifts[day]
        if journal is not None:
            spans = _free(sid, day, shifts, journal, now)
            if spans is None:
                unknown.append(code)
                continue
        if spans:
            lines.append(code + " · " + ", ".join(f"{ci.clock(a)}–{ci.clock(b)}" for a, b in spans))
        elif shifts[day]:
            lines.append(code + " · свободных промежутков нет")
    if unknown:
        lines.append("Не удалось сверить данные — " + ", ".join(unknown) + ".")
    elif len(lines) == 1:
        lines.append("По графику у мастеров выходной.")
    return "\n".join(lines)


def matches(q):
    return bool(_WINDOWS.fullmatch(q) or _SHIFTS.fullmatch(q))


def answer(q, yc, d):
    """Only handle a whole menu question. Date or service refinements go to the agent."""
    windows = _WINDOWS.fullmatch(q)
    if not windows and not _SHIFTS.fullmatch(q):
        return None
    error = dict(reply="Не удалось сверить " + ("записи и смены" if windows else "смены")
                 + " в YCLIENTS. Попробуй ещё раз чуть позже.")
    if (str(getattr(yc, "company_id", "")) != str(ci.BRANCH) or d.data.get("branch") != ci.BRANCH
            or not d.staff or d.now.utcoffset() is None or d.day != d.now.date()
            or d.now.utcoffset() != d.now.astimezone(ci.TZ).utcoffset()):
        return error
    labels = {sid: f"М{i}" for i, sid in enumerate(sorted(d.staff), 1)}
    today, tomorrow = str(d.day), str(d.day + timedelta(days=1))
    days = [today, tomorrow] if "сегодня и завтра" in q else [tomorrow if "завтра" in q else today]
    started = monotonic()
    if windows:
        journal, calendars = capacity._load(yc, labels, days)
        if journal is None:
            return error
    else:
        journal, calendars = None, _calendars(yc, labels, days)
    now = d.now + timedelta(seconds=int(monotonic() - started))
    if now.date() != d.day:
        return dict(reply="В Москве уже наступил новый день. Спроси ещё раз, чтобы сверить даты.")
    header = ("Свободные промежутки по журналу" if windows else "Смены по графику")
    parts = [f"{header} YCLIENTS · {now:%H:%M} МСК"]
    parts.extend(_day(day, today, calendars, labels, journal, now) for day in days)
    if windows:
        parts.append("Для записи нужно отдельно проверить время начала и длительность услуги.")
    summary = "\n\n".join(parts)
    names = {code: d.master(sid) for sid, code in labels.items()}
    reply = re.sub(r"\bМ\d+\b", lambda m: names[m[0]], summary)
    reads = [dict(name="get_staff_shifts_and_windows", args=dict(date_from=days[0], date_to=days[-1]))]
    return dict(reply=reply, context=dict(question=q, reply=summary, filters={}, reads=reads))
