"""Project the local Directory onto a fixed numeric/enum schema for the child.

The gid-to-key index is returned separately and must never leave the parent.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta

import business_rules as rules
import owner_call_tracker as tracker


def _pay_cycles_for_day(today: date) -> dict:
    """Зарплатный цикл мастеров: Чт 00:00 → Ср 23:59, выплата в четверг."""
    is_thu = today.weekday() == 3
    days_since_thu = (today.weekday() - 3) % 7
    open_start = today - timedelta(days=days_since_thu)
    open_end = open_start + timedelta(days=6)
    open_payday = open_end + timedelta(days=1)
    prev_start = open_start - timedelta(days=7)
    prev_end = open_start - timedelta(days=1)
    return {
        "rule": "thu_to_wed_payout_thursday",
        "is_thursday": is_thu,
        "default_cycle": "previous_cycle" if is_thu else "open_cycle",
        "open_cycle": {
            "start": open_start.isoformat(),
            "end": open_end.isoformat(),
            "payday": open_payday.isoformat(),
        },
        "previous_cycle": {
            "start": prev_start.isoformat(),
            "end": prev_end.isoformat(),
            "payday": open_start.isoformat(),
        },
    }


class StaleScope(ValueError):
    """The directory can no longer identify every member of the pinned group."""


def guest_keys(people) -> list[str]:
    """Resolve a shared family phone to separate cards, including on later pages."""
    people = list(people)
    keys = [tracker.guest_key_for_entry(g) for g in people]
    counts = Counter(keys)
    return [
        key if counts[key] == 1 else f"cid:{min(g['cids'])}"
        for key, g in zip(keys, people)
    ]


def _guest(d, g, gid, labels, limit, called, pasted, consented, event_services):
    # Directory is authoritative for pending appointments, absence and primary
    # master rules. Never forward the person dictionary (it contains contacts).
    p = d.person(g, 0, limit)
    counts, amounts, svc_counts = Counter(), Counter(), Counter()
    for rid, _, sid, _, _, _, gross in g["past"]:
        if sid in labels:
            counts[labels[sid]] += 1
            amounts[labels[sid]] += int(gross)
        for title in event_services.get(str(rid)) or ():
            svc_counts[title] += 1
    primary = next((code for code, n in counts.items() if n == p["usual_count"]), "")
    key = tracker.guest_key_for_entry(g)
    return {
        "gid": gid,
        "status": p["status"],
        "days_absent": p["days"],
        "visits_total": p["visits"],
        "spent_total_rub": int(p["spent_here"]),
        "last_visit_date": date.fromisoformat(p["last"]).isoformat() if p["last"] else "",
        "next_visit_date": date.fromisoformat(p["next"][:10]).isoformat() if p["next"] else "",
        "primary_master": primary,
        "last_master": labels.get(p["last_sid"], ""),
        "visits_by_master": dict(counts),
        "spent_by_master": dict(amounts),
        "services_by_name": dict(svc_counts),
        "is_called": key in called,
        "is_pasted": key in pasted,
        "app_consented": id(g) in consented,
    }


def _visit(event, gids, labels, point, payments, event_services):
    rid, cid, sid, when, done, minutes, amount = event
    dt = datetime.fromisoformat(when)
    paid = payments.get(str(rid))
    return {
        "gid": gids.get(cid, 0) if cid else 0,
        "master": labels.get(sid, "OTHER"),
        "date": dt.date().isoformat(),
        "time": f"{dt.hour:02d}:{dt.minute:02d}",
        "weekday": dt.isoweekday(),
        "hour": dt.hour,
        "attended": done == 1,
        "is_future": when > point,
        "duration_min": int(minutes),
        "amount_rub": int(amount),
        "paid_full": int(paid) if paid in (0, 1, "0", "1") else None,
        "services": list(event_services.get(str(rid)) or ()),
    }


def build_data(d, labels, limit, branch, *, scope_keys=None):
    """Return (JSON-compatible DATA, parent-only {gid: guest_key}). No CRM calls."""
    if str(branch) != "503759" or str(d.data.get("branch", branch)) != str(branch):
        raise ValueError("invalid_sandbox_branch")
    if (type(limit) is not int or limit <= 0 or
            not set(labels.values()) <= {"М1", "М2", "М3", "М4", "М5"} or
            len(set(labels.values())) != len(labels)):
        raise ValueError("invalid_sandbox_metadata")
    people = d.people.values()
    # Resolve shared numbers before narrowing the directory. Otherwise one
    # member of a family could acquire another member's key after filtering.
    keys = guest_keys(people)
    if scope_keys is not None:
        if not isinstance(scope_keys, (set, frozenset)):
            raise StaleScope()
        chosen = [(k, g) for k, g in zip(keys, people) if k in scope_keys]
        if len(chosen) != len(scope_keys) or {k for k, _ in chosen} != scope_keys:
            raise StaleScope()
        keys = [k for k, _ in chosen]
        people = [g for _, g in chosen]
    index = dict(enumerate(keys, 1))
    called = tracker.load_called_keys(int(branch))
    pasted = tracker.load_pasted_keys(int(branch))
    # Same current version, opt-out, and marketing checks as the CEO directory.
    consented = {id(g) for _, g in d._matches({"app_consented": 1}, limit, False, people)}
    event_services = d.data.get("event_services") or {}
    gids = {}
    guests = []
    for gid, g in enumerate(people, 1):
        for cid in g["cids"]:
            gids[cid] = gid
        guests.append(_guest(d, g, gid, labels, limit, called, pasted, consented, event_services))

    point = d.now.strftime("%Y-%m-%d %H:%M")
    payments = d.data.get("payments") or {}
    services_catalog = sorted({t for titles in event_services.values() for t in titles if t})
    data = {
        "today": str(d.day),
        "time_msk": point[11:],
        "return_limit_days": limit,
        "admin_shift_rate_rub": rules.ADMIN_SHIFT_RATE_RUB,
        "owner_master_code": labels.get(rules.OWNER_STAFF_ID),
        "pay_cycles": _pay_cycles_for_day(d.day),
        "masters": [
            {"code": code, "is_owner": sid == rules.OWNER_STAFF_ID,
             "commission_pct": round(100 * rules.salary_percent(sid))}
            for sid, code in labels.items()
        ],
        "services_catalog": services_catalog,
        "guests": guests,
        "visits": [_visit(e, gids, labels, point, payments, event_services) for e in d.data["events"]
                   if scope_keys is None or (e[1] and e[1] in gids)],
    }
    return data, index
