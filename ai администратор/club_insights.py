"""Read-only YCLIENTS analytics for one salon. No client data goes into AI prompts."""
from __future__ import annotations

import asyncio
from collections import defaultdict, Counter
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, datetime, timedelta
import json
import logging
import os
from pathlib import Path
import re
import statistics
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
import threading
from zoneinfo import ZoneInfo

import pii_crypto
from business_rules import salary_percent

TZ = ZoneInfo("Europe/Moscow")
BRANCH = 503759
FIRST = "2010-01-01"
LAST = "2035-12-31"
DEFAULT_LIMIT = 120
PAGE = 15


def number(v):
    try:
        return int(v or 0)
    except (ValueError, TypeError, OverflowError):
        return 0


def normalized(s):
    return " ".join(str(s or "").casefold().replace("ё", "е").split())


def stamp(rec):
    raw = str(rec.get("datetime") or rec.get("date") or "")
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(TZ) if dt.tzinfo else dt.replace(tzinfo=TZ)


def active(r):
    return (not number(r.get("deleted")) and number(r.get("attendance")) != -1
            and number(r.get("visit_attendance")) != -1)


def attended(r):
    return active(r) and 1 in (number(r.get("attendance")), number(r.get("visit_attendance")))


def real_services(r):
    return [s for s in (r.get("services") or []) if isinstance(s, dict)
            and not re.search(r"сертификат|абонемент|техническ.*перерыв", normalized(s.get("title")))]


def service_value_rub(services):
    # YCLIENTS records expose the final amount for the entire service line.
    # Quantity still matters for counts and unit-price catalogue estimates.
    # Fractions allocated to separate services can add up to a full ruble.
    # Keep decimals until the per-visit total is ready for the ruble report.
    total = sum((Decimal(str(item.get("cost") or 0)) for item in services), Decimal(0))
    return int(total.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def duration(r):
    seconds = number(r.get("length")) or number(r.get("seance_length"))
    return max(1, (seconds + 59) // 60) if seconds > 0 else 0


def _contact(c):
    name = " ".join(str(c.get(k) or "").strip() for k in ("name", "surname")).strip()
    phone = re.sub(r"\D", "", str(c.get("phone") or ""))
    # Сравниваем телефоны в хешированном виде. В выдаче только последние 4 цифры.
    valid = len(phone) in (10, 11) and len(set(phone)) > 2
    return [name[:100], pii_crypto.hash_phone(phone) if valid else "", phone[-4:] if valid else ""]


def _pages(yc, start=None, end=None):
    if int(yc.company_id) != BRANCH:
        raise ValueError("wrong_branch")
    seen = set()
    expected = None
    page = 1
    while True:
        for attempt in range(3):
            try:
                if start:
                    res = yc._get(f"records/{BRANCH}", {
                        "start_date": start, "end_date": end, "page": page, "count": 200,
                    })
                else:
                    res = yc._post(f"company/{BRANCH}/clients/search", {
                        "fields": ["id", "name", "surname", "phone"], "filters": [],
                        "page": page, "page_size": 200,
                    })
                if not res.get("success") or not isinstance(res.get("data"), list):
                    raise ValueError("crm_failure")
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(1 + 2 * attempt)
        total = int(res["meta"]["total_count"])
        if expected is None:
            expected = total
        if total != expected:
            raise ValueError("source_changed")
        before = len(seen)
        for row in res["data"]:
            if number(row.get("company_id") or BRANCH) != BRANCH:
                raise ValueError("wrong_branch")
            ident = number(row.get("id"))
            if not ident or ident in seen:
                raise ValueError("invalid_page")
            seen.add(ident)
            yield row
        if len(seen) == expected:
            return
        if len(seen) == before or len(seen) > expected:
            raise ValueError("partial_page")
        page += 1
        time.sleep(0.28)


def _events(yc, contacts, start, end, *, add_new=False, payments=None, receipts=None, event_services=None):
    if receipts is not None:
        from ad_performance import paid_value, tag
    rows = []
    for r in _pages(yc, start, end):
        if not active(r):
            continue
        dt = stamp(r)
        if not dt:
            raise ValueError("missing_datetime")
        c = r.get("client") or {}
        cid = number(c.get("id") or r.get("client_id"))
        if add_new and cid and str(cid) not in contacts and c:
            contacts[str(cid)] = _contact(c)
        services = real_services(r)
        if not services:
            continue
        amount = service_value_rub(services)
        if event_services is not None:
            key = str(number(r["id"]))
            titles = [str(s.get("title") or "").strip()[:80] for s in services if str(s.get("title") or "").strip()]
            if titles:
                event_services[key] = titles
            else:
                event_services.pop(key, None)
        if payments is not None:
            key = str(number(r["id"]))
            # Missing payment state is unknown, never an unpaid visit.
            payments.pop(key, None)
            if attended(r) and r.get("paid_full") in (0, 1, "0", "1"):
                payments[key] = int(r["paid_full"])
        if receipts is not None:
            # Same encrypted snapshot and lifetime as the appointment. No raw
            # referrers, message contents, click IDs or additional guest data.
            key = str(number(r["id"]))
            receipts.pop(key, None)
            if attended(r):
                receipts[key] = [paid_value(r), tag(r.get("from_url"))]
        rows.append([number(r["id"]), cid, number(r.get("staff_id") or (r.get("staff") or {}).get("id")),
                     dt.strftime("%Y-%m-%d %H:%M"), int(attended(r)), duration(r), amount])
    return rows


def store_file(path, snapshot):
    token = pii_crypto.encrypt(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")))
    if not token:
        raise ValueError("encryption_failed")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as f:
        f.write(token)
        tmp_name = f.name
    try:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            ref = path if path.exists() else path.with_name("barbershop.db")
            if ref.exists():
                st = ref.stat()
                if st.st_uid != 0:
                    os.chown(tmp_name, st.st_uid, st.st_gid)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def read_file(path):
    data = json.loads(pii_crypto.decrypt(path.read_text()) or "{}")
    if data.get("branch") != BRANCH or data.get("schema") != 1:
        raise ValueError("wrong_snapshot")
    return data


def build(yc, now, previous=None, progress=None):
    # On an old snapshot fill the two comparison windows first. The historical
    # rebuild is independent, so a stale API page cannot hide today's totals.
    migrate = previous and not (previous.get("payment_scan") or previous.get("payment_window"))
    cut = (now.date() - timedelta(days=56 if migrate else 8)).isoformat()
    payments = {}
    receipts = {}
    event_services = {}
    if previous is None:
        contacts = {str(c["id"]): _contact(c) for c in _pages(yc)}
        if not contacts:
            raise ValueError("empty_directory")
        if progress:
            progress("directory", len(contacts))
        historical = _events(yc, contacts, FIRST, (date.fromisoformat(cut)-timedelta(days=1)).isoformat(),
                             payments=payments, receipts=receipts, event_services=event_services)
        if progress:
            progress("historical", len(historical))
    else:
        contacts = dict(previous["contacts"])
        historical = [r for r in previous["events"] if r[3][:10] < cut]
        old = previous.get("payments", {})
        payments = {str(r[0]): old[str(r[0])] for r in historical if str(r[0]) in old}
        old_receipts = previous.get("receipts", {})
        receipts = {str(r[0]): old_receipts[str(r[0])] for r in historical if str(r[0]) in old_receipts}
        old_svcs = previous.get("event_services", {})
        event_services = {str(r[0]): old_svcs[str(r[0])] for r in historical if str(r[0]) in old_svcs}
    recent = _events(yc, contacts, cut, LAST, add_new=previous is not None, payments=payments, receipts=receipts,
                     event_services=event_services)
    index = {r[0]: r for r in historical}
    index.update((r[0], r) for r in recent)
    if not index:
        raise ValueError("empty_calendar")
    return {"schema": 1, "branch": BRANCH, "contacts": contacts, "events": list(index.values()),
            "receipts": receipts, "receipt_scan": previous is None or previous.get("receipt_scan", False),
            "event_services": event_services, "service_scan": previous is None or previous.get("service_scan", False),
            "payments": payments, "payment_window": True, "payment_scan": previous is None or previous.get("payment_scan", False),
            "full": previous["full"] if previous else now.timestamp(), "updated": now.timestamp()}


def _group_key(cid, card):
    # Никогда не склеиваем людей по одному имени или одному семейному телефону.
    name, digest, _ = card
    key = normalized(name)
    if digest and len(key) > 1 and key not in ("клиент", "гость", "без имени", "не указан"):
        return digest, key
    return cid


def return_permissions(db, phones):
    """Counts for a single review page. This function never selects a delivery route."""
    import app_consent
    counts = {"whatsapp": 0, "telegram": 0, "max": None}
    if len(phones) > 10:
        raise ValueError("invalid_group")
    with db._db() as c:
        if not c.in_transaction:
            c.execute("BEGIN")
        for digest, n in Counter(phones).items():
            if not digest or n != 1:
                continue
            if c.execute("SELECT 1 FROM maya_stops WHERE fingerprint=?", (digest,)).fetchone():
                continue
            links = c.execute("SELECT id FROM clients WHERE phone_hash=? LIMIT 2", (digest,)).fetchall()
            if len(links) != 1:
                continue
            cid = links[0][0]
            choices = app_consent._status(c, db, cid)["messengers"]
            for route in ("whatsapp", "telegram"):
                # _status checks the latest pair of versions, account and number
                # on the advertising event. Verify the paired data event too.
                if choices.get(route) is True and c.execute("""
                    SELECT 1 FROM maya_consent_context WHERE phone_hash=? AND event_id=(
                        SELECT id FROM app_consent_events WHERE client_id=? AND purpose=?
                        ORDER BY id DESC LIMIT 1)""", (digest, cid, route+"_data")).fetchone():
                    counts[route] += 1
    return counts


class InvalidGroup(ValueError):
    pass


def _sandbox_request(body):
    filters = body.get("context_filters")
    return ("sandbox_token" in body or body.get("py_sandbox") is True or
            (isinstance(filters, dict) and "sandbox_token" in filters))


def group_number(body):
    value = body.get("return_group")
    if type(value) is not int or not 1 <= value <= 10000:
        raise InvalidGroup()
    return value


class Directory:
    """Materialized visit index. One guest can have history with several barbers."""
    def __init__(self, data, now, staff):
        self.data, self.staff, self.now = data, staff, now
        self.day = now.date()
        self.asof = datetime.fromtimestamp(data["updated"], TZ).strftime("%d.%m %H:%M")
        self.people = {}
        self.unlinked = []
        self.cohorts = {sid: [set(), set(), set()] for sid in staff}
        self.checks = defaultdict(list)
        keys = {}
        for key, card in data["contacts"].items():
            cid = int(key)
            identity = _group_key(cid, card)
            keys[cid] = identity
            entry = self.people.setdefault(identity, {"card": card, "cids": [], "past": [], "future": [], "pending": None})
            entry["cids"].append(cid)
        point = now.strftime("%Y-%m-%d %H:%M")
        for event in sorted(data["events"], key=lambda r: (r[3], r[0]), reverse=True):
            rid, cid, sid, when, done, mins, rub = event
            guest = self.people.get(keys.get(cid))
            if not guest:
                # Keep completed services for financial totals without creating a guest.
                if done and when <= point:
                    self.unlinked.append(event)
                continue
            if when > point:
                guest["future"].append(event)
                continue
            if not done:
                if not guest["pending"]:
                    guest["pending"] = event
                continue
            guest["past"].append(event)
            age = (self.day - date.fromisoformat(when[:10])).days
            if sid in staff and 1 <= age <= 180:
                self.cohorts[sid][(age - 1) // 60].add(keys[cid])
                if age <= 90 and rub > 0 and 5 <= mins <= 300:
                    self.checks[sid].append((mins, rub))

    def master(self, sid):
        return self.staff[sid]["name"] if sid in self.staff else "Другой мастер"

    def retention(self, sid):
        recent, middle, older = self.cohorts[sid]
        def pair(before, after):
            n = len(before)
            count = len(before & after)
            return {"n": n, "back": count, "pct": round(100*count/n, 1) if n else None}
        current = pair(middle, recent)
        prev = pair(older, middle)
        change = None
        if current["pct"] is not None and prev["pct"] is not None:
            change = round(current["pct"] - prev["pct"], 1)
        return {"now": current, "prev": prev, "change": change}

    def person(self, g, sid, limit, relation="any"):
        past, future = g["past"], g["future"]
        visits = [r for r in past if r[2] == sid] if sid else past
        if sid and not visits:
            return None
        last = past[0] if past else None
        next_rec = future[-1] if future else None
        last_date = date.fromisoformat(last[3][:10]) if last else None
        days = (self.day-last_date).days if last_date else None
        pending = g["pending"]
        if next_rec:
            state = "booked"
        elif pending and (not last or pending[3] > last[3]):
            state = "check"
        elif not last:
            state = "none"
        elif days >= limit:
            state = "lost"
        elif days >= limit // 2:
            state = "risk"
        else:
            state = "active"
        counts = Counter(r[2] for r in past)
        usual = counts.most_common(1)[0] if counts else None
        primary = usual[0] if usual and usual[1] >= 2 and usual[1]*2 > len(past) else None
        if sid and (relation == "primary" and sid != primary or relation == "last" and last[2] != sid):
            return None
        other = bool(sid and last and last[2] != sid and visits[0][3] < last[3])
        return {
            "name": g["card"][0] or "Без имени", "tail": g["card"][2], "status": state,
            "last": last[3][:10] if last else "", "days": days,
            "last_master": self.master(last[2]) if last else "",
            "last_here": visits[0][3][:10] if visits else "", "count": len(visits),
            "visits": len(past),
            "other": other, "next": next_rec[3] if next_rec else "",
            "next_master": self.master(next_rec[2]) if next_rec else "",
            "pending": pending[3][:10] if state == "check" else "",
            "since": (last_date + timedelta(days=limit if state == "lost" else limit//2)).isoformat()
                     if state in ("risk", "lost") else "",
            "usual": self.master(primary) if primary else "",
            "usual_count": usual[1] if primary else 0,
            "last_sid": last[2] if last else 0,
            "next_sid": next_rec[2] if next_rec else 0,
            "spent_here": sum(r[6] for r in visits),
        }

    def _pinned_matches(self, params, limit, rank, people):
        from owner_cohort import pinned_selection
        from owner_sandbox_data import guest_keys
        if self.data.get("branch") != BRANCH:
            raise InvalidGroup()
        order, total = pinned_selection(params, rank)
        # Derive keys before narrowing scope so a shared phone remains ambiguous.
        # A missing member invalidates the page, never backfill from other guests.
        entries = self.people.values()
        by_key = dict(zip(guest_keys(entries), entries))
        if len(by_key) != len(entries):
            raise InvalidGroup()
        allowed = {id(g) for g in people}
        matches = []
        for key in order:
            g = by_key.get(key)
            if g is None or id(g) not in allowed:
                raise InvalidGroup()
            p = self.person(g, params["staff_id"], limit)
            if not p:
                raise InvalidGroup()
            matches.append((p, g))
        return matches, total

    def _matches(self, params, limit, rank, people):
        if "sandbox_token" in params:
            return self._pinned_matches(params, limit, rank, people)[0]
        sid = number(params.get("staff_id"))
        if sid not in self.staff and sid != 0:
            raise ValueError("invalid_staff")
        status = params.get("status") or "all"
        if status not in ("all","risk","lost","active","booked","other","none","check"):
            raise ValueError("invalid_filter")
        raw = normalized(params.get("search"))[:100]
        digits = re.sub(r"\D", "", raw)
        if digits and len(digits) not in (4,10,11):
            raise ValueError("phone_length")
        phone = pii_crypto.hash_phone(digits) if len(digits)>=10 else None
        relation = params.get("relation") or "any"
        max_days = number(params.get("max_days"))
        since_days = number(params.get("since_days"))
        min_days = max(0, min(20000, number(params.get("min_days"))))
        min_visits = max(0, min(99999, number(params.get("min_visits"))))
        max_visits = max(0, min(99999, number(params.get("max_visits"))))
        min_spent = max(0, min(100000000, number(params.get("min_spent"))))
        switched_to = number(params.get("switched_to"))
        if switched_to not in self.staff and switched_to != 0:
            raise ValueError("invalid_staff")
        app_consented = bool(number(params.get("app_consented")))
        exclude_booked = bool(number(params.get("exclude_booked")))
        exclude_called = bool(number(params.get("exclude_called")))
        exclude_pasted = bool(number(params.get("exclude_pasted")))
        only_called = bool(number(params.get("only_called")))
        excluded_guest_keys: set[str] | None = None
        only_called_keys: set[str] | None = None
        if exclude_called or exclude_pasted or only_called:
            import owner_call_tracker as oct_mod
            called_set = oct_mod.load_called_keys() if (exclude_called or only_called) else set()
            pasted_set = oct_mod.load_pasted_keys() if exclude_pasted else set()
            if exclude_called or exclude_pasted:
                excluded_guest_keys = called_set | pasted_set
            if only_called:
                only_called_keys = called_set
        consented_fps = None
        if app_consented:
            import app_consent
            import database as db_mod
            consented_fps = set()
            with db_mod._db() as c:
                has_ev = c.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_consent_events'"
                ).fetchone()
                if has_ev:
                    cols = {r[1] for r in c.execute("PRAGMA table_info(clients)").fetchall()}
                    if "phone_hash" in cols:
                        for cid_row, fp_row in c.execute(
                            """SELECT DISTINCT u.id, u.phone_hash FROM clients u
                               JOIN app_consent_events e ON e.client_id=u.id
                               WHERE e.purpose='ads' AND e.decision=1 AND length(coalesce(u.phone_hash,''))>0"""
                        ).fetchall():
                            if app_consent.permitted(c, db_mod, int(cid_row), "app"):
                                consented_fps.add(fp_row)
        matches = []
        for g in people:
            name, digest, tail = g["card"]
            if excluded_guest_keys is not None or only_called_keys is not None:
                g_key = str(digest) if digest else (f"cid:{int(g['cids'][0])}" if g.get("cids") else "")
                if excluded_guest_keys is not None and g_key and g_key in excluded_guest_keys:
                    continue
                if only_called_keys is not None and (not g_key or g_key not in only_called_keys):
                    continue
            if consented_fps is not None and (not digest or digest not in consented_fps):
                continue
            if digits:
                if (digest != phone if phone else tail != digits):
                    continue
            elif raw and not all(term in normalized(name) for term in raw.split()):
                continue
            p = self.person(g, sid, limit, relation)
            if not p or (rank and not p["count"]):
                continue
            if status == "other" and not p["other"]:
                continue
            if status not in ("all", "other") and p["status"] != status:
                continue
            if exclude_booked and p["status"] == "booked":
                continue
            if min_days and (p["days"] is None or p["days"] < min_days or p["status"] in ("booked","check")):
                continue
            if max_days and (not p["last_here"] or (self.day-date.fromisoformat(p["last_here"])).days>max_days):
                continue
            if since_days and (not p["since"] or (self.day-date.fromisoformat(p["since"])).days>=since_days):
                continue
            if min_visits and p["count"] < min_visits:
                continue
            if max_visits and p["count"] > max_visits:
                continue
            if min_spent and p["spent_here"] < min_spent:
                continue
            if switched_to and not ((p["other"] and p["last_sid"] == switched_to) or p["next_sid"] == switched_to):
                continue
            matches.append((p,g))
        matches.sort(key=lambda pair: (pair[0]["last_here"], pair[0]["last"]), reverse=True)
        if rank:
            # Rank the entire filtered cohort before slicing. A tie keeps the
            # most recent visit first. count is scoped to sid if one is set.
            matches.sort(key=lambda pair: pair[0]["count"], reverse=True)
        elif status == "booked":
            matches.sort(key=lambda pair: pair[0]["next"])
        return matches

    def customers(self, params, limit, *, rank=False, scope=None, review=None, include_cids=False,
                  export_all=False, sandbox=False):
        # The regular "clients" endpoint passes an untrusted JSON body directly.
        # Only maya_answer can set this separate keyword after checking access.
        if _sandbox_request(params) and not sandbox:
            raise InvalidGroup()
        grouped = "return_group" in params
        if grouped and (params.get("status") != "lost" or not callable(review)):
            raise InvalidGroup()
        sid = number(params.get("staff_id"))
        status = params.get("status") or "all"
        min_days = max(0, min(20000, number(params.get("min_days"))))
        page = min(10000, max(1, number(params.get("page"))))
        people = self.people.values()
        if scope:
            # Narrow a previously selected top N *before* applying a new barber.
            # Recompute on this snapshot. Never round-trip guest identifiers.
            ranked = self._matches(scope, limit, True, people)
            people = (g for _,g in ranked[:scope["top_visits"]])
        extra = {}
        if "sandbox_token" in params:
            matches, original_total = self._pinned_matches(params, limit, rank, people)
            if params.get("top_visits"):
                extra["cohort_total"] = original_total
        else:
            matches = self._matches(params, limit, rank, people)
        size = PAGE
        if grouped:
            size = 10
            page = group_number(params)
            if rank and params.get("top_visits"):
                extra.setdefault("cohort_total", len(matches))
                matches = matches[:params["top_visits"]]
            total_groups = (len(matches) + size - 1) // size
            if page > max(1, total_groups):
                raise InvalidGroup()
        offset = 0 if (export_all and not grouped) else size*(page-1)
        if export_all and not grouped:
            cap = min(len(matches), number(params.get("top_visits"))) if (rank and params.get("top_visits")) else len(matches)
            visible = matches[:cap]
        else:
            visible = matches[offset:offset+size]
        if grouped:
            # A shared number on a different page or outside this segment
            # must also exclude this match from permission counts.
            counts = Counter(card[1] for card in self.data["contacts"].values() if card[1])
            phones = [g["card"][1] for _, g in visible if counts[g["card"][1]] == 1]
            review_counts = review(phones)
            extra.update(page_size=size, return_group={
                "number": page, "total": total_groups,
                "whatsapp": review_counts["whatsapp"], "telegram": review_counts["telegram"],
                "max": None,
            })
        items = []
        for p, g in visible:
            p["recent"] = [] if export_all else [{"at":r[3],"master":self.master(r[2])} for r in g["past"][:6]]
            if include_cids:
                p["_cids"] = list(g.get("cids") or ())
                p["_hash"] = g["card"][1] if len(g["card"]) > 1 else ""
            items.append(p)
        has_more = False if (export_all and not grouped) else (len(matches)>offset+size)
        return {"staff_id": sid, "total": len(matches), "page": 1 if (export_all and not grouped) else page, "status": status,
                "items": items, "more": has_more, **extra,
                "limit": limit, "asof": self.asof, "min_days": min_days}

    def summary(self, limit):
        totals = Counter(self.person(g, 0, limit)["status"] for g in self.people.values())
        return {"count": len(self.people), "cards": len(self.data["contacts"]),
                "asof": self.asof, "full_sync": datetime.fromtimestamp(self.data["full"], TZ).strftime("%d.%m %H:%M"), "limit": limit, "risk": totals["risk"], "lost": totals["lost"],
                "booked": totals["booked"], "check": totals["check"],
                "masters": [{"staff_id": sid, "name": self.master(sid), **self.retention(sid)}
                            for sid in self.staff]}


def minute(t):
    h, m = map(int, str(t).split(":")[:2])
    if not (0 <= h <= 24 and 0 <= m < 60 and 60*h + m <= 1440):
        raise ValueError("invalid_time")
    return 60*h + m


def clock(n):
    return f"{n//60:02d}:{n%60:02d}"


def working(rows, day):
    pieces = []
    for r in rows:
        if r.get("error"):
            raise ValueError("schedule_unavailable")
        if str(r.get("date"))[:10] != day or not r.get("is_working"):
            continue
        for slot in r.get("slots") or []:
            a, b = minute(slot["from"]), minute(slot["to"])
            if a < b:
                pieces.append((a,b))
    merged = []
    for a, b in sorted(pieces):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b,merged[-1][1]))
        else:
            merged.append((a,b))
    return merged


def gaps(shifts, busy):
    free = []
    for start, end in shifts:
        cur = start
        for a, b in sorted(busy):
            if b <= cur or a >= end:
                continue
            if a > cur:
                free.append((cur, a))
            cur = max(cur,b)
        if cur < end:
            free.append((cur,end))
    return free


def tomorrow(yc, directory):
    day = (directory.day+timedelta(days=1)).isoformat()
    busy = defaultdict(list)
    for rec in _pages(yc, day, day):
        dt = stamp(rec)
        if not active(rec) or not dt or dt.date().isoformat()!=day:
            continue
        start = dt.hour*60 + dt.minute
        length = duration(rec)
        if not length:
            raise ValueError("unknown_duration")
        busy[number(rec.get("staff_id"))].append((start,start+length))
    rows = []
    for sid in directory.staff:
        slots = working(yc.get_staff_schedule(sid, day, day), day)
        free = gaps(slots, busy[sid])
        checks = directory.checks[sid]
        typical = round(statistics.median(t for t,_ in checks)) if checks else None
        price = round(statistics.median(p for _,p in checks)) if checks else None
        capacity = sum((b-a)//typical for a,b in free) if typical else None
        rows.append({"staff_id": sid, "name": directory.master(sid), "working": bool(slots),
                     "minutes": sum(b-a for a,b in free), "duration": typical, "price": price,
                     "windows": [clock(a)+"–"+clock(b) for a,b in free],
                     "estimate": capacity*price if typical else None})
    known = all(r["estimate"] is not None or not r["minutes"] for r in rows)
    return {"date": day, "minutes": sum(r["minutes"] for r in rows),
            "estimate": sum((r["estimate"] or 0) for r in rows) if known else None, "rows": rows}


class Insights:
    """Single-flight per salon. Never publish an incomplete refresh."""
    def __init__(self, yc, path, staff):
        self.yc, self.path, self.staff = yc, Path(path), staff
        self.lock = asyncio.Lock()
        self.refresh = None
        self.retry_after = 0
        self.directory = None
        self.windows = None

    def rebuild(self, now, full=False):
        data = self.directory.data if self.directory else None
        if not data and self.path.exists() and not full:
            data = read_file(self.path)
        if full or not data or now.timestamp()-data["updated"] >= 180:
            data = build(self.yc, now, None if full else data)
            store_file(self.path, data)
        return Directory(data, now, self.staff)

    async def _refresh_all(self, now):
        try:
            result = await asyncio.to_thread(build, self.yc, now)
            async with self.lock:
                at = datetime.now(TZ)
                # Подхватываем новые записи, созданные за время полной синхронизации.
                result = await asyncio.to_thread(build, self.yc, at, result)
                directory = await asyncio.to_thread(Directory, result, at, self.staff)
                await asyncio.to_thread(store_file, self.path, result)
                self.directory = directory
        except Exception as exc:
            logging.getLogger(__name__).warning("Visit history update postponed (%s)",type(exc).__name__)
            self.retry_after = time.monotonic()+900

    async def get(self, now, *, require_payments=False, require_receipts=False):
        async with self.lock:
            if not self.directory and not self.path.exists():
                if (not self.refresh or self.refresh.done()) and time.monotonic() > self.retry_after:
                    self.refresh = asyncio.create_task(self._refresh_all(now))
                raise RuntimeError("sync_pending")
            if not self.directory or (now - self.directory.now).total_seconds() >= 60:
                self.directory = await asyncio.to_thread(self.rebuild, now)
            if ((now.timestamp()-self.directory.data["full"] > 86400 or
                 (require_receipts and not self.directory.data.get("receipt_scan")) or
                 (require_payments and not self.directory.data.get("payment_scan")))
                    and (not self.refresh or self.refresh.done()) and time.monotonic() > self.retry_after):
                self.refresh = asyncio.create_task(self._refresh_all(now))
            return self.directory

    async def brief(self, d, limit):
        summary = await asyncio.to_thread(d.summary, limit)
        try:
            if not self.windows or self.windows[0] != d.day or time.monotonic() > self.windows[1]:
                windows = await asyncio.to_thread(tomorrow, self.yc, d)
                self.windows = (d.day, time.monotonic()+90, windows)
            summary["tomorrow"] = self.windows[2]
        except Exception:
            summary["tomorrow"] = None
        return summary


# Разбор запросов владельца и ответы выполняются на сервере, без передачи базы в историю чата.
ALIASES = {
    1461615: r"стас(?:а|у|ом|е)?|мосин[ау]?|станислав[ау]?",
    1461618: r"алексе[йюяе]|дарм[аыу]|леш[аиуе]",
    1460233: r"иль[яиюе]|третьяков[ау]?",
    1461621: r"максим(?:а|у|ом|е)?|макс[ау]?|чурсинов[ау]?",
    3278920: r"александр(?:а|у|ом|е)?|саш[аиуе]|киянск(?:ий|ого|ому)",
}
LABELS = {"active":"Недавний визит", "risk":"В группе риска", "lost":"Вероятно потерян",
          "booked":"Есть запись", "none":"Нет визитов", "check":"Уточнить явку"}


def parse_question(text, staff, context=0):
    q = normalized(text)[:500]
    params = {"staff_id": 0, "status":"all"}
    if re.search(r"у меня|ко мне|мо[ия]х? (?:клиент|гост)|\bя (?:был |являюсь )?(?:основн|постоянн)|\b(?:основн|постоянн)\w* мастер\w* (?:был )?я\b", q):
        params["staff_id"] = 1461615
    if re.search(r"основно|основны|постоянн|чаще всего", q):
        params["relation"]="primary"
    elif re.search(r"последн\w* мастер|последний раз (?:был\w* )?у|последн\w* визит у", q):
        params["relation"]="last"
    if re.search(r"возвращаем|удержани|падает возврат", q):
        params["metric"] = "retention"
    if re.search(r"переш|друг(?:ому|ого|им)|сменил.{0,8}мастер", q):
        params["status"]="other"
    elif re.search(r"потер|ушед|ушл|отток|пропа|перестал", q):
        params["status"]="lost"
    elif re.search(r"риск|спящ|задержал", q):
        params["status"]="risk"
    elif re.search(r"записан|записал|новая запись|запись впереди", q):
        params["status"]="booked"
    days = re.search(r"\b(\d{1,3})\s*(дн|ден|нед|ме[сc])[а-я]*", q)
    if not days and re.search(r"давно|не (?:были|приходили|возвращались|ходят)",q) and params["status"]=="all":
        params["overdue"] = True
    if days:
        time_key = "max_days" if re.search(r"за (последн\w+ )?\d|за прошедш", q) and not re.search(r"не был|не приход|без визит",q) else "min_days"
        params[time_key]=int(days[1])*(30 if days[2].startswith("ме") else 7 if days[2]=="нед" else 1)
        q = q[:days.start()] + " " + q[days.end():]
        if params["status"] == "risk":
            params["status"]="all"
    phone = re.search(r"(?<!\d)(?:\+?[78][\s()-]*)?(?:\d[\s()-]*){9}\d(?!\d)|\b\d{4}\b",q)
    if phone:
        params["search"] = re.sub(r"\D", "", phone[0])
        q=q.replace(phone[0]," ")
    # Имя в кавычках всегда относится к гостю, даже если совпадает с именем мастера.
    named = re.search(r'[«"]([^»"]+)[»"]',q)
    if named:
        params["search"]=named[1]
        q=q.replace(named[0]," ")
    for sid, pattern in ALIASES.items():
        if sid not in staff:
            continue
        match = re.search(r"\b(?:"+pattern+r")\b",q)
        if match and re.search(r"(?:клиент|гость|зовут) $", q[:match.start()]):
            continue
        if match and (re.search(r"(?:у |к |от |мастер\w* |клиентов |клиенты |клиентами |гостей |по )$", q[:match.start()])
                      or re.search(r"потерял|клиент[ыа] |гости |возвращаем|риск|были|ходили|потерянн|ушедш",q)
                      or q == match[0]):
            params["staff_id"] = sid
            # Consume repeated references to the same barber in a different case.
            # Keep guest names after explicit "клиент", "гость", "зовут" markers.
            q = q[:match.start()] + " " + q[match.end():]
            if params.get("relation") == "primary":
                q = re.sub(r"(?<!клиент )(?<!гость )(?<!зовут )\b(?:"+pattern+r")\b", " ", q)
            break
    if not params["staff_id"] and context in staff and re.search(r"^(?:а |и |из них|кто из них|покажи еще)|у него|его клиент",q):
        params["staff_id"]=context
    if params.get("status")=="lost" and re.search(r"за (?:этот |последний )?месяц",q):
        params["since_days"]=30
        q = re.sub(r"за (?:этот |последний )?месяц", "", q)
    if not params.get("search") and not params.get("metric"):
        ignore = r"открой|открыть|покажешь|но|или|где|являюсь|является|вероятно|он|она|они|мы|их|ко|нам|нас|кто|долго|сколько|прошло|точно|лет|часто|про|расскажи|оценить|постоянный|дальше|сюда|вообще|майя|ма[йи]я|maya|постоянн\w*|основн\w*|чаще|всего|база|только|данн\w*|конкретн\w*|снова|давност\w*|ходил|ходят|стриж\w*|всей|всю|раньше|есть|нет|был|перестал\w*|больше|посмотр\w*|посчитай|выведи|дай|показывай|приход\w*|еще|хотя|раза|визит\w*|вход\w*|попа\w*|падает|второй|дней|дня|день|считается|пожалуйста|подскажи|расскажи|как\w*|кого|где|кто|как|почему|сколько|когда|все[хго]*|мне|из|этих|них|него|его|последн\w*|перв\w*|раз|ход\w*|давно|не|был\w*|прих\w*|приш\w*|посещ\w*|пропа\w*|запис\w*|есть|нов\w*|возвращ\w*|вернул\w*|потер\w*|уш\w*|отток|под|спустя|самые|последние|этого|времени|тех|тоже|теперь|затем|без|ранее|остал\w*|новую|уход\w*|групп\w*|риск\w*|друг\w*|мастер\w*|барбер\w*|клиент\w*|гост\w*|баз\w*|салон\w*|визит\w*|спис\w*|котор\w*|найди|проверь|покажи|за|по|больше|более|уже|дольше|ли|на|мы|стриг\w*|обслуж\w*|истори\w*|номер\w*|телефон\w*|зовут|имени|меня|мои\w*|моих|сменил\w*|переш\w*|для|скольк\w*|статус|время|дата"
        tokens = [w for w in re.findall(r"[а-яa-z-]{2,}",q) if not re.fullmatch(ignore,w)]
        if tokens:
            params["search"]=" ".join(tokens[:4])
    if not params["staff_id"] and params["status"]=="other":
        params["ask_master"] = True
    if params.get("search") and re.search(r"\bли\b|когда|статус|как давно",normalized(text)):
        params["status"]="all"
        params.pop("overdue",None)
    return params


def pretty(day):
    return datetime.strptime(day[:10],"%Y-%m-%d").strftime("%d.%m.%Y") + day[10:]


def _inline_query(question, body, staff):
    """Resolve a short CEO follow-up without treating the cohort size as a phone or a limit."""
    q = re.sub(r'[«"](вероятно потерян\w*|(?:в )?групп\w* риска)[»"]', r'\1', question)
    ref = re.search(r"\b(?:(?:из|среди)\s+(?:этих\s*)?|этих\s*)(\d{1,6})\b", q)
    expected = int(ref[1]) if ref else number(body.get("context_count"))
    if ref:
        q = q[:ref.start()] + " " + q[ref.end():]
    rank = body.get("context_rank") is True or bool(re.search(
        r"\b(?:чаще|сам\w* част\w+|больше всего (?:визит|ход|был|приход)\w*|"
        r"по (?:числу|количеству) визит\w*|топ|рейтинг)\b", q))
    # Avoid making a name search out of a confirmation or ranking instruction.
    # Keep explicitly quoted names intact, including names shared with staff.
    if not re.search(r'[«"]', q):
        q = re.sub(r"\b(?:по всему салону|конкретн\w*|поименно|выведи|назови|посмотр\w*|"
                   r"перечисли|отсортируй|частоте|ранжируй|дай|можеш\w*|посмотри)\b", " ", q)
        q = re.sub(r"\b(?:да|давай|хочу|ок|окей|хорошо|глянь|проверь|именно|вероятно|среди|этой|человек\w*|"
                   r"быва\w*|одн(?:ого|ому)|того|тому|же|весь|от(?= \d)|"
                   r"кому|людей|числу|количеству|сам(?:ые|ых|ый)|част\w*|топ|рейтинг\w*|следующ\w*|отсортируй)\b", " ", q)
        for alias in ALIASES.values():
            q = re.sub(r"\b(" + alias + r")\s+(?:" + alias + r")\b", r"\1", q)
            q = re.sub(r"\b(" + alias + r")(?= (?:основн|постоянн))", r"мастер \1", q)
    if not re.search(r'[«"]', q) and re.search(r"\bпо (?:10|десять)\b", q):
        q = re.sub(r"\b(?:раздели|разбей|разбить|разделить|сгруппируй|сформируй|десять|человек\w*|группами)\b", " ", q)
    context = number(body.get("context_staff"))
    # The number in "из этих 300" is a reference. Only an explicit top-N request limits the ranking.
    top = re.search(r"\b(?:топ[- ]*|первые |первых |(?=\d{1,4} сам(?:ых|ые) част))(\d{1,4})\b", question)
    take = int(top[1]) if top and not ref else number(body.get("top_visits"))
    params = parse_question(q, staff)
    if 1 <= take <= 9999:
        params["top_visits"] = take
        rank = True
    if not params["staff_id"] and context in staff and not re.search(r"весь салон|по (?:всему )?салону|всех мастер", question):
        params["staff_id"] = context
    if rank and params.get("relation") == "primary" and not re.search(r"основн|постоянн", q):
        # "Чаще всего ходили к Илье" asks for visit counts, even for people
        # whose regular barber is somebody else.
        params.pop("relation")
    status = body.get("context_status")
    if params["status"] == "all" and status in ("risk", "lost", "active", "booked", "other", "check", "none"):
        params["status"] = status
    if params["status"] == "other":
        params["ask_master"] = not params["staff_id"]
    # Reuse only known, bounded filters when narrowing a previous group.
    # Never carry across names, phone numbers, pages or arbitrary query keys.
    prior = body.get("context_filters")
    days = ("min_days", "max_days", "since_days")
    if isinstance(prior, dict) and (not status or params["status"] == status) and not params.get("search"):
        if not params.get("overdue") and not any(k in params for k in days):
            for key in days:
                value = prior.get(key)
                if type(value) is int and 1 <= value <= 20000:
                    params[key] = value
        if params["staff_id"] and prior.get("relation") in ("primary", "last"):
            params.setdefault("relation", prior["relation"])
    scope = prior.get("scope") if isinstance(prior, dict) else None
    if (isinstance(scope, dict) and scope.get("status") == params["status"]
            and 0 < number(scope.get("top_visits")) <= 9999
            and (not number(scope.get("staff_id")) or number(scope["staff_id"]) in staff)
            and not any(params.get(k) for k in ("search","top_visits"))):
        previous = dict(status=params["status"], staff_id=number(scope.get("staff_id")),
                        top_visits=number(scope["top_visits"]))
        for key in days:
            if 0 < number(scope.get(key)) <= 20000:
                previous[key] = number(scope[key])
        if scope.get("relation") in ("last","primary"):
            previous["relation"] = scope["relation"]
        params["scope"] = previous
        expected = 0
    if params["status"] == "all" and not any(params.get(k) for k in (*days, "overdue", "scope")):
        if ref or expected or re.search(r"\b(?:из них|из этих|среди них)\b", question):
            return None
        if not params["staff_id"] and status != "all" and re.fullmatch(
                r"(?:посмотри|покажи|пожалуйста|еще|[\s!?,.])*", q):
            return None
    if params["staff_id"] != context or params.get("search") or (params["status"] != status and not ref):
        expected = 0
    params["page"] = min(10000, max(1, number(body.get("page"))))
    return params, rank, expected


def _inline_answer(result, params, title, rank, expected):
    total = result["total"]
    result.update(rank=rank, staff_name=title)
    result.setdefault("page_size", PAGE)
    status = result["status"]
    label = {"lost": "Вероятно потеряны", "risk": "В группе риска", "booked": "Есть запись",
             "other": "Сменили мастера", "none": "Нет визитов", "check": "Уточнить явку",
             "active": "Недавно приходили"}.get(status, "Гости")
    lines = [f'{title} · {label} · {total}']
    if params.get("min_days"):
        lines.append(f'Без визита от {params["min_days"]} дн. и без новой записи.')
    if params.get("max_days"):
        lines.append(f'Были за последние {params["max_days"]} дн.')
    if params.get("since_days"):
        lines.append(f'Вошли в группу за последние {params["since_days"]} дн.')
    if status == "lost":
        lines.append(f'Без визита от {result["limit"]} дней и без новой записи.')
    elif status == "risk":
        lines.append(f'Без визита от {result["limit"]//2} до {result["limit"]-1} дней и без новой записи.')
    if params.get("top_visits"):
        lines.append(f'Первые {total} по числу визитов из {result["cohort_total"]} гостей.')
    elif 0 < expected <= 999999 and expected != total:
        lines.append(f"В разговоре было {expected}. В YCLIENTS по этим условиям — {total}. Отдельная выборка из {expected} не подтверждена.")
        if rank and expected < total and expected <= 9999:
            result["suggest_top"] = expected
    if params.get("scope"):
        lines.append(f'Среди {params["scope"]["top_visits"]} самых частых гостей.')
    if not total:
        lines.append("Совпадений нет. Можно уточнить группу, мастера или имя гостя.")
    elif not result["items"]:
        lines.append("В этой группе больше нет гостей.")
    elif rank and not params.get("top_visits"):
        scope = "у этого мастера" if result["staff_id"] else "в салоне"
        lines.append(f"Сначала те, у кого больше завершённых визитов {scope}.")
    # A search can contain a full phone number. Neither the answer nor the
    # structured continuation should echo the search term.
    filters = {k: v for k, v in params.items() if k not in ("search", "return_group", "sandbox_token")}
    if params.get("top_visits") and not params.get("search"):
        filters["scope"] = {k:v for k,v in filters.items() if k != "page"}
    for item in result["items"]:
        item["name"] = re.sub(r"\+?(?:\d[\s().-]*){9,}\d", "••••", item["name"])
        item["tail"] = (item["tail"] or "")[-4:]
    return {"reply": "\n".join(lines), "filters": filters, "staff_id": result["staff_id"],
            "total": total, "directory": result}


def maya_answer(d, body, limit, *, review=None, include_cids=False, export_all=False):
    question = normalized(body.get("question"))[:500]
    inline = body.get("inline") is True
    sandbox = _sandbox_request(body)
    # report_handler checks role, branch and is_stas. Only an unlocked owner
    # session grants include_cids, including for pagination and export_all.
    if sandbox and (not include_cids or body.get("mode") != "maya_clients"
                    or not inline or body.get("cohort") is not True
                    or body.get("py_sandbox") is not True or body.get("client_shell") not in ("ios_native", "pwa")
                    or "sandbox_token" in body or not isinstance(body.get("context_filters"), dict)
                    or "sandbox_token" not in body["context_filters"]):
        raise InvalidGroup()
    if inline and body.get("cohort") is True:
        # Model-selected filters are authoritative. A typo, a follow-up phrase
        # or a staff alias in the question must not turn into a guest search.
        from owner_cohort import cohort_filters
        params, rank, expected = cohort_filters(body, d.staff)
    elif inline and body.get("private_search") is True:
        from owner_cohort import lookup_key
        term = lookup_key(body.get("question"))
        if not term:
            return {"reply": "Уточни последние четыре цифры телефона или укажи имя гостя в кавычках.",
                    "staff_id": 0, "total": 0}
        params = dict(status="all", staff_id=0, search=term, page=number(body.get("page")) or 1)
        rank, expected = False, 0
    elif inline:
        # Older, already open PWA copies send only a free-form query.
        query = _inline_query(question, body, d.staff)
        if query is None:
            return {"reply": "Уточни, о какой группе речь. Например, «вероятно потеряны» или «в группе риска».",
                    "staff_id": 0, "total": 0}
        params, rank, expected = query
    else:
        params = parse_question(question, d.staff, number(body.get("context_staff")))
        if (params["status"]=="all" and re.match(r"^(?:а |и |у |теперь )",question)
                and not params.get("search") and not re.search(r"все|всех|давно|дн", question)
                and body.get("context_status") in ("risk","lost","active","booked","other")):
            params["status"] = body["context_status"]
    if params.get("ask_master"):
        return {"reply":"Укажите, чьих гостей проверить. Например, «Кто из клиентов Ильи был у другого мастера?»",
                "staff_id":0, "total":0}
    sid = params["staff_id"]
    title = d.master(sid) if sid else "Весь салон"
    if params.get("metric"):
        if inline:
            params.pop("search", None)
        lines = []
        for master in ([sid] if sid else sorted(d.staff, key=lambda k: d.retention(k)["change"] or 0)):
            stats = d.retention(master)
            cur, prev = stats["now"], stats["prev"]
            value = f'{cur["pct"]}% ({cur["back"]} из {cur["n"]})' if cur["n"] else "нет базы"
            if prev["n"]:
                value += f', ранее {prev["pct"]}%'
            if stats["change"] is not None:
                value += f', {stats["change"]:+.1f} п. п.'
            lines.append(f'{d.master(master)} · {value}')
        return {"reply": "Вернулись к тому же мастеру за следующие 60 дней\n"+"\n".join(lines),
                "filters": params, "staff_id":sid, "total":0}
    if params.pop("overdue", False):
        params["min_days"] = limit//2
    if inline:
        if "return_group" in body:
            params["return_group"] = group_number(body)
        result = d.customers(
            params, limit, rank=rank, scope=params.get("scope"),
            review=review, include_cids=include_cids, export_all=export_all, sandbox=sandbox,
        )
        if params.get("top_visits") and "return_group" not in body:
            result.setdefault("cohort_total", result["total"])
            result["total"] = min(params["top_visits"], result["total"])
            if export_all:
                result["items"] = result["items"][:result["total"]]
                result["more"] = False
            else:
                result["items"] = result["items"][:max(0, result["total"] - PAGE*(result["page"]-1))]
                result["more"] = PAGE*result["page"] < result["total"]
        return _inline_answer(result, params, title, rank, expected)
    result = d.customers(params, limit, include_cids=include_cids, export_all=export_all)
    header = f'{title} · найдено {result["total"]}'
    if sid and params.get("relation")=="primary":
        header += " · основной мастер"
    if sid and params.get("relation")=="last":
        header += " · последний мастер"
    if params.get("status")!="all":
        header += " · " + {"lost":"вероятно ушли", "risk":"в группе риска", "booked":"есть запись",
                           "other":"позднее были у другого мастера"}.get(params["status"],"")
    if params.get("max_days"):
        header += f' · визит за последние {params["max_days"]} дн.'
    if params.get("since_days"):
        header += " · достигли порога за 30 дней"
    if params.get("min_days"):
        header += f' · от {params["min_days"]} дней без визита и новой записи'
    lines = [header]
    if not result["total"]:
        lines.append("Совпадений нет. Уточните имя в кавычках или последние четыре цифры телефона.")
    for p in result["items"][:5]:
        line = p["name"] + (" · ••"+p["tail"] if p["tail"] else "")
        if sid:
            line += f'\nУ мастера {p["count"]} виз., последний {pretty(p["last_here"])}.'
        if p["last"] and (not sid or p["other"]):
            line += f'\nВ салоне {pretty(p["last"])} · {p["last_master"]}.'
        if p["usual"]:
            line += f'\nЧаще всего · {p["usual"]}.'
        if p["days"] is not None:
            line += f'\nБез визита {p["days"]} дн. '
        line += LABELS[p["status"]]
        if p["since"]:
            line += " с "+pretty(p["since"])
        if p["next"]:
            line += " · "+pretty(p["next"])+" · "+p["next_master"]
        if p["pending"]:
            line += " за "+pretty(p["pending"])
        lines.append(line)
    if result["total"]>5:
        lines.append("Показываю первые 5. Откройте список, чтобы посмотреть всех.")
    lines.append(f"Риск с {limit//2} дней, возможный уход со {limit}. Данные на {d.asof} МСК.")
    return {"reply":"\n\n".join(lines), "filters":params, "staff_id":sid, "total":result["total"]}


# Детерминированная рекомендация. Ничего не добавляем в заказ автоматически.
def category(title):
    t = normalized(title)
    for word, label in (("детск","kid"),("эпиляц","wax"),("воск","wax"),("массаж","massage"),
                        ("патчи","patch"),("кожей головы","scalp"),("укладк","style"),
                        ("бород","beard"),("маск","mask"),("spa","spa"),("тонирован","tone")):
        if word in t:
            return label
    return ""


def fmt_rub(val) -> str:
    return f"{round(float(val or 0)):,}".replace(",", "\u00a0") + "\u00a0₽"


def staff_rate(sid) -> float:
    pct = float(salary_percent(number(sid)) or 0.0)
    return pct if pct > 0 else 0.5


def record_gross(rec, catalog=None) -> int:
    cat_by_id = {}
    cat_by_title = {}
    for s in (catalog or []):
        if not isinstance(s, dict):
            continue
        p = round(float(s.get("price_min") or s.get("cost") or 0))
        if p <= 0:
            continue
        sid_num = number(s.get("id"))
        if sid_num:
            cat_by_id[sid_num] = p
        nt = normalized(s.get("title"))
        if nt:
            cat_by_title[nt] = p
    total = 0
    for item in real_services(rec):
        qty = max(1, number(item.get("amount") or 1))
        raw = item.get("cost")
        unit = round(float(raw)) if raw is not None and float(raw or 0) > 0 else 0
        if unit <= 0:
            fc = item.get("first_cost") if item.get("first_cost") is not None else item.get("price_min")
            unit = round(float(fc or 0))
        if unit <= 0:
            unit = cat_by_id.get(number(item.get("id")), 0) or cat_by_title.get(normalized(item.get("title")), 0)
        total += max(0, unit) * qty
    return total


def offer(rec, history, catalog, slots, day_records, now, wishes=""):
    dt = stamp(rec)
    if not dt or dt <= now or not active(rec) or attended(rec):
        return None
    if str(rec.get("atmosphere") or "").strip().lower() == "quiet":
        return None
    if "[атмосфера: в тишине]" in str(rec.get("comment") or "").lower():
        return None
    cid = number((rec.get("client") or {}).get("id"))
    sid = number(rec.get("staff_id"))
    current = real_services(rec)
    ordered = " ".join(normalized(s.get("title")) for s in current)
    if not cid or not sid or not current or "детск" in ordered:
        return None
    if re.search(r"не предлаг|без доп|не навяз|не прода|без продаж|не беспоко",normalized(wishes)):
        return None
    duration_now = duration(rec)
    if not duration_now or not catalog or not slots:
        return None
    start = dt.hour*60+dt.minute
    end = start+duration_now
    stop = next((b for a,b in slots if a<=start<b),0)
    for r in day_records:
        other = stamp(r)
        if not other or other.date()!=dt.date() or not active(r) or number(r.get("id"))==number(rec.get("id")):
            continue
        if number(r.get("staff_id")) != sid:
            continue
        t = other.hour*60+other.minute
        if t>=start:
            stop = min(stop,t)
    room = stop-end
    if room < 5:
        return None
    if re.search(r"без |отказ|не хочет|не надо|не нуж|противопоказа|аллерг",normalized(wishes)):
        return None
    dates = defaultdict(set)
    for h in history:
        prev = stamp(h)
        if (not prev or prev>=now or not attended(h) or number((h.get("client") or {}).get("id"))!=cid
                or number(h.get("company_id") or BRANCH)!=BRANCH):
            continue
        for item in real_services(h):
            if float(item.get("cost") or 0)>0:
                dates[normalized(item.get("title"))].add(prev.date())

    pct = staff_rate(sid)
    rate_pct = round(pct * 100)
    base_gross = record_gross(rec, catalog)
    base_earn = round(base_gross * pct)

    past_addons_ranked = []
    seen_past_titles = set()
    candidates = []
    for s in catalog:
        name = str(s.get("title") or "").strip()
        title, kind = normalized(name), category(name)
        minutes = (number(s.get("duration") or s.get("seance_length"))+59)//60
        price = round(float(s.get("price_min") or 0))
        if (not kind or kind=="kid" or minutes <= 0 or price<=0
                or re.search("стрижк|комплекс|фейд",title)
                or title in ordered or any(number(i.get("id"))==number(s.get("id")) for i in current)):
            continue
        if any(category(i.get("title"))==kind for i in current):
            continue
        if kind=="beard" and ("бород" in ordered or "брить" in ordered or "окантовк" in title):
            continue
        prior = dates[title]
        extra_earn_item = round(price * pct)
        fits_room = bool(0 < minutes <= room)
        if prior and title not in seen_past_titles:
            seen_past_titles.add(title)
            last_dt = max(prior)
            past_addons_ranked.append((
                len(prior),
                last_dt,
                -minutes,
                {
                    "title": name,
                    "kind": kind,
                    "price": price,
                    "minutes": minutes,
                    "extra_earn": extra_earn_item,
                    "count": len(prior),
                    "last_date": last_dt.strftime("%d.%m.%Y"),
                    "fits_room": fits_room,
                },
            ))
        if not fits_room:
            continue
        # Без истории не предполагаем вкусы гостя: только короткое дополнение к стрижке.
        if not prior and not (kind=="massage" and minutes<=10 and "стриж" in ordered):
            continue
        reason = ("В прошлых визитах · " + str(len(prior)) + ". Последний раз — " +
                  max(prior).strftime("%d.%m.%Y") + ".") if prior else "Короткое дополнение к стрижке. Сначала уточните интерес."
        text = f'«{"Повторим" if prior else "Добавим"} {name.lower()}? Займёт ещё {minutes} мин, от {fmt_rub(price)}».'
        offer_data = {
            "title": name,
            "kind": kind,
            "price": price,
            "minutes": minutes,
            "reason": reason,
            "phrase": text,
            "history": bool(prior),
            "room": room,
        }
        candidates.append((len(prior),max(prior,default=date.min),-minutes,offer_data))

    if not candidates:
        return None

    best = dict(max(candidates, key=lambda item: item[:3])[-1])
    best_kind = best.pop("kind", "")
    past_addons_sorted = [row[-1] for row in sorted(past_addons_ranked, key=lambda item: item[:3], reverse=True)]

    extra_earn = round(best["price"] * pct)
    total_earn = base_earn + extra_earn

    # Проверяем, помещаются ли сразу 2+ любимых доп. услуги клиента в свободный запас времени room
    combo_items = []
    used_kinds = set()
    used_minutes = 0
    for addon in past_addons_sorted:
        if not addon["fits_room"] or addon["kind"] in used_kinds:
            continue
        if used_minutes + addon["minutes"] <= room:
            combo_items.append(addon)
            used_kinds.add(addon["kind"])
            used_minutes += addon["minutes"]
        if len(combo_items) >= 3:
            break

    combo_gross = sum(a["price"] for a in combo_items) if len(combo_items) >= 2 else best["price"]
    combo_extra_earn = sum(a["extra_earn"] for a in combo_items) if len(combo_items) >= 2 else extra_earn
    combo_total_earn = base_earn + combo_extra_earn

    clean_past_addons = [
        {k: v for k, v in a.items() if k != "kind"}
        for a in past_addons_sorted[:3]
    ]

    prefix = (
        f"Сейчас запись на {fmt_rub(base_gross)} — твой заработок {fmt_rub(base_earn)} ({rate_pct}%). "
        if base_gross > 0
        else f"Твоя ставка — {rate_pct}%. "
    )
    if len(clean_past_addons) >= 2:
        hist_str = ", ".join(f"{a['title']} (+{fmt_rub(a['extra_earn'])} тебе)" for a in clean_past_addons)
        if len(combo_items) >= 2:
            combo_names = " + ".join(a["title"].lower() for a in combo_items)
            motivation = (
                f"{prefix}Ранее гость покупал: {hist_str}. "
                f"Если предложишь и сделаешь ({combo_names}) — заработаешь с визита {fmt_rub(combo_total_earn)} "
                f"(+{fmt_rub(combo_extra_earn)} дополнительно)."
            )
        else:
            motivation = (
                f"{prefix}Ранее гость покупал: {hist_str}. "
                f"Если предложишь {best['title'].lower()} — заработаешь с визита {fmt_rub(total_earn)} "
                f"(+{fmt_rub(extra_earn)} дополнительно)."
            )
    elif len(clean_past_addons) == 1:
        a0 = clean_past_addons[0]
        motivation = (
            f"{prefix}Ранее гость покупал {a0['title'].lower()} ({fmt_rub(a0['price'])}). "
            f"Предложишь и продашь — получишь с визита {fmt_rub(total_earn)} (+{fmt_rub(extra_earn)} дополнительно)."
        )
    else:
        motivation = (
            f"{prefix}Если предложишь {best['title'].lower()} ({fmt_rub(best['price'])}), "
            f"получишь с визита {fmt_rub(total_earn)} (+{fmt_rub(extra_earn)} дополнительно)."
        )

    best.update({
        "rate_pct": rate_pct,
        "base_gross": base_gross,
        "base_earn": base_earn,
        "extra_earn": extra_earn,
        "total_earn": total_earn,
        "combo_gross": combo_gross,
        "combo_extra_earn": combo_extra_earn,
        "combo_total_earn": combo_total_earn,
        "past_addons": clean_past_addons,
        "motivation": motivation,
    })
    return best


def for_record(yc, rec, history, now, wishes=""):
    dt = stamp(rec)
    if not dt or dt<=now or attended(rec) or not active(rec):
        return None
    sid = number(rec.get("staff_id"))
    day = dt.date().isoformat()
    slots = working(yc.get_staff_schedule(sid,day,day),day)
    return offer(rec,history,yc.get_services(sid),slots,yc._records_for_schedule_change(sid,day),now,wishes)


_OWNER_PHONE_CACHE: dict[int, tuple[str, str]] = {}
_OWNER_BULK_LOCK = threading.Lock()
_OWNER_BULK_AT: float = 0.0
_OWNER_BULK_WARMING: bool = False


def _bulk_warm_owner_phones(yc) -> None:
    """Populate _OWNER_PHONE_CACHE in bulk (200 clients/request) so full-list export is near-instant."""
    global _OWNER_BULK_AT
    if yc is None or not hasattr(yc, "_post") or int(getattr(yc, "company_id", 0) or 0) != BRANCH:
        return
    with _OWNER_BULK_LOCK:
        now = time.monotonic()
        if _OWNER_BULK_AT and (now - _OWNER_BULK_AT) < 1200.0 and len(_OWNER_PHONE_CACHE) >= 200:
            return
        try:
            first = yc._post(f"company/{BRANCH}/clients/search", {
                "fields": ["id", "phone"], "filters": [], "page": 1, "page_size": 200,
            })
            if not first.get("success") or not isinstance(first.get("data"), list):
                return
            total = int((first.get("meta") or {}).get("total_count") or 0)
            local_map: dict[int, tuple[str, str]] = {}
            for row in first["data"]:
                cid = number(row.get("id"))
                if cid:
                    pair = format_owner_phone(row.get("phone") or "")
                    if pair[0]:
                        local_map[cid] = pair
            total_pages = min(80, (total + 199) // 200)
            if total_pages > 1:
                def _load_page(pg: int) -> list[dict]:
                    try:
                        r = yc._post(f"company/{BRANCH}/clients/search", {
                            "fields": ["id", "phone"], "filters": [], "page": pg, "page_size": 200,
                        })
                        return r.get("data") if (r.get("success") and isinstance(r.get("data"), list)) else []
                    except Exception:
                        return []

                with ThreadPoolExecutor(max_workers=5) as pool:
                    for rows in pool.map(_load_page, range(2, total_pages + 1)):
                        for row in rows:
                            cid = number(row.get("id"))
                            if cid:
                                pair = format_owner_phone(row.get("phone") or "")
                                if pair[0]:
                                    local_map[cid] = pair
            if len(_OWNER_PHONE_CACHE) > 30000:
                _OWNER_PHONE_CACHE.clear()
            _OWNER_PHONE_CACHE.update(local_map)
            _OWNER_BULK_AT = time.monotonic()
        except Exception:
            pass


def _schedule_bulk_warm_async(yc) -> None:
    global _OWNER_BULK_WARMING
    if _OWNER_BULK_WARMING or (_OWNER_BULK_AT and (time.monotonic() - _OWNER_BULK_AT) < 1200.0):
        return
    _OWNER_BULK_WARMING = True

    def _bg():
        global _OWNER_BULK_WARMING
        try:
            _bulk_warm_owner_phones(yc)
        finally:
            _OWNER_BULK_WARMING = False

    threading.Thread(target=_bg, daemon=True).start()


def format_owner_phone(raw_phone: str) -> tuple[str, str]:
    """Normalize a client phone into ('+7 928 123-45-67', '+79281234567') for the salon owner."""
    digits = re.sub(r"\D", "", str(raw_phone or ""))
    if not digits:
        return "", ""
    if len(digits) == 10 and digits.startswith("9"):
        digits = "7" + digits
    elif len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    if len(digits) == 11 and digits.startswith("7"):
        pretty_ph = f"+7 {digits[1:4]} {digits[4:7]}-{digits[7:9]}-{digits[9:11]}"
        return pretty_ph, f"+{digits}"
    if 10 <= len(digits) <= 15:
        return f"+{digits}", f"+{digits}"
    return "", ""


def enrich_owner_phones(yc, database, payload: dict) -> dict:
    """Attach full formatted phone numbers to visible directory items strictly for the unlocked owner."""
    if not isinstance(payload, dict):
        return payload
    target = payload.get("directory") if isinstance(payload.get("directory"), dict) else payload
    items = target.get("items")
    if not isinstance(items, list) or not items:
        return payload

    pending_by_item: list[tuple[dict, list[int]]] = []
    hashes_needed: dict[str, list[dict]] = {}

    for item in items:
        if not isinstance(item, dict):
            continue
        cids = [int(x) for x in (item.pop("_cids", None) or ()) if int(x) > 0]
        ph_hash = str(item.pop("_hash", "") or "")
        resolved = ("", "")
        for cid in cids:
            cached = _OWNER_PHONE_CACHE.get(cid)
            if cached and cached[0]:
                resolved = cached
                break
        if resolved[0]:
            item["phone"], item["phone_e164"] = resolved
            continue
        if ph_hash:
            hashes_needed.setdefault(ph_hash, []).append(item)
        if cids:
            pending_by_item.append((item, cids))

    if hashes_needed and database is not None and hasattr(database, "_db"):
        try:
            placeholders = ",".join("?" for _ in hashes_needed)
            with database._db() as conn:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(clients)").fetchall()}
                if "phone_hash" in cols:
                    sel = "phone_hash, phone" + (", phone_enc" if "phone_enc" in cols else "")
                    rows = conn.execute(
                        f"SELECT {sel} FROM clients WHERE phone_hash IN ({placeholders})",
                        tuple(hashes_needed.keys()),
                    ).fetchall()
                    for r in rows:
                        h_val = r[0]
                        raw_p = r[1] or ""
                        if (not raw_p or raw_p.startswith("gAAAAA")) and len(r) > 2 and r[2]:
                            raw_p = pii_crypto.decrypt(r[2]) or ""
                        elif raw_p.startswith("gAAAAA"):
                            raw_p = pii_crypto.decrypt(raw_p) or ""
                        disp, e164 = format_owner_phone(raw_p)
                        if disp and h_val in hashes_needed:
                            for it in hashes_needed[h_val]:
                                it["phone"], it["phone_e164"] = disp, e164
        except Exception:
            pass

    to_fetch: list[tuple[dict, int]] = []
    for item, cids in pending_by_item:
        if item.get("phone"):
            for cid in cids:
                _OWNER_PHONE_CACHE[cid] = (item["phone"], item.get("phone_e164", ""))
            continue
        to_fetch.append((item, cids[0]))

    if to_fetch and yc is not None:
        unique_cids = list(dict.fromkeys(cid for _, cid in to_fetch))
        if len(unique_cids) > 18:
            _bulk_warm_owner_phones(yc)
            still_missing: list[tuple[dict, int]] = []
            for item, cid in to_fetch:
                cached = _OWNER_PHONE_CACHE.get(cid)
                if cached and cached[0]:
                    item["phone"], item["phone_e164"] = cached
                else:
                    still_missing.append((item, cid))
            to_fetch = still_missing[:24]
            unique_cids = list(dict.fromkeys(cid for _, cid in to_fetch))
        else:
            _schedule_bulk_warm_async(yc)

        if unique_cids and hasattr(yc, "get_client"):
            def _fetch_one(cid: int) -> tuple[int, tuple[str, str]]:
                try:
                    if int(getattr(yc, "company_id", 0) or 0) != BRANCH:
                        return cid, ("", "")
                    c_data = yc.get_client(cid) or {}
                    return cid, format_owner_phone(c_data.get("phone") or "")
                except Exception:
                    return cid, ("", "")

            fetched_map: dict[int, tuple[str, str]] = {}
            with ThreadPoolExecutor(max_workers=min(6, len(unique_cids))) as pool:
                for cid, pair in pool.map(_fetch_one, unique_cids):
                    if pair[0]:
                        if len(_OWNER_PHONE_CACHE) > 30000:
                            _OWNER_PHONE_CACHE.clear()
                        _OWNER_PHONE_CACHE[cid] = pair
                    fetched_map[cid] = pair
            for item, cid in to_fetch:
                disp, e164 = fetched_map.get(cid, ("", ""))
                if disp:
                    item["phone"], item["phone_e164"] = disp, e164

    return payload
