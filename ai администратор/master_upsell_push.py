"""Pre-visit upsell push notifications for barbers (including owner) 10-15 minutes before each guest."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import club_insights as ci
import database as db

log = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")

WINDOW_MIN_BEFORE = 5
WINDOW_MAX_BEFORE = 18


def _install(conn) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS master_upsell_push_log (
            record_id INTEGER PRIMARY KEY,
            staff_id INTEGER NOT NULL,
            sent_at INTEGER NOT NULL,
            offer_title TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_master_upsell_sent_at
            ON master_upsell_push_log(sent_at);
        """
    )


def _already_sent(record_id: int) -> bool:
    with db._db() as c:
        _install(c)
        row = c.execute(
            "SELECT 1 FROM master_upsell_push_log WHERE record_id = ?",
            (int(record_id),),
        ).fetchone()
    return row is not None


def _mark_sent(record_id: int, staff_id: int, offer_title: str = "") -> None:
    now_ts = int(time.time())
    with db._db() as c:
        _install(c)
        c.execute(
            "INSERT OR IGNORE INTO master_upsell_push_log(record_id, staff_id, sent_at, offer_title) VALUES(?,?,?,?)",
            (int(record_id), int(staff_id), now_ts, str(offer_title or "")[:120]),
        )
        c.execute("DELETE FROM master_upsell_push_log WHERE sent_at < ?", (now_ts - 7 * 86400,))


def _fmt_rub(val: int | float) -> str:
    return f"{int(round(val)):,}".replace(",", " ") + " ₽"


def _guest_first_name(rec: dict) -> str:
    client = rec.get("client") or {}
    raw = str(client.get("name") or "").strip()
    if not raw:
        return "Гость"
    first = raw.split()[0].strip()
    return first[:24] if first else "Гость"


def _build_push_content(rec: dict, offer: dict | None, mins_left: int, atmosphere: str = "") -> tuple[str, str]:
    dt = ci.stamp(rec)
    hhmm = dt.strftime("%H:%M") if dt else ""
    guest_name = _guest_first_name(rec)
    title = f"Через {max(1, int(mins_left))} мин · {guest_name} ({hhmm})"

    svcs = [
        str(s.get("title") or "").strip()
        for s in ci.real_services(rec)
        if s.get("title")
    ]
    base_label = ", ".join(svcs[:2]) if svcs else "Запись"

    atmo_note = ""
    atmo_low = str(atmosphere or "").strip().lower()
    if "молч" in atmo_low or "тиш" in atmo_low:
        atmo_note = " · Настрой: тихо"
    elif "общ" in atmo_low or "диалог" in atmo_low:
        atmo_note = " · Настрой: пообщаться"

    if offer:
        add_title = str(offer.get("title") or "").strip()
        extra = int(offer.get("extra_earn") or 0)
        total = int(offer.get("total_earn") or 0)
        base_earn = int(offer.get("base_earn") or 0)
        if offer.get("history"):
            if total > extra and base_earn > 0:
                body = (
                    f"{base_label}. Брал раньше: {add_title.lower()} — предложи "
                    f"(+{_fmt_rub(extra)} тебе, итого {_fmt_rub(total)}){atmo_note}."
                )
            else:
                body = (
                    f"{base_label}. Брал раньше: {add_title.lower()} — предложи "
                    f"(+{_fmt_rub(extra)} к заработку){atmo_note}."
                )
        else:
            room = int(offer.get("room") or 0)
            room_txt = f"Есть {room} мин запаса: " if room > 0 else ""
            if total > extra and base_earn > 0:
                body = (
                    f"{base_label}. {room_txt}предложи {add_title.lower()} "
                    f"(+{_fmt_rub(extra)} тебе, итого {_fmt_rub(total)}){atmo_note}."
                )
            else:
                body = (
                    f"{base_label}. {room_txt}предложи {add_title.lower()} "
                    f"(+{_fmt_rub(extra)} к заработку){atmo_note}."
                )
        return title, body[:240]

    # Fallback when there's no free time window after the visit for a paid service add-on
    body = (
        f"{base_label}. Окно после визита плотное — можно предложить стайлинг или уход с собой"
        f"{atmo_note}."
    )
    return title, body[:240]


async def run_previsit_upsell_tick(yc, *, dry_run: bool = False, now: datetime | None = None) -> dict:
    """Scan today's upcoming records (5-18 min ahead) and send upsell push to each master."""
    import webhook_server as ws

    now_msk = (now or datetime.now(MSK)).astimezone(MSK)
    today_iso = now_msk.date().isoformat()
    stats = {"checked": 0, "due": 0, "sent": 0, "skipped_no_sub": 0, "skipped_sent": 0, "previews": []}

    try:
        records = await asyncio.to_thread(yc.get_company_records, today_iso, today_iso, raise_on_error=True)
    except Exception as exc:
        log.warning("master_upsell_push: failed to read records (%s)", type(exc).__name__)
        return stats

    if not isinstance(records, list):
        return stats

    masters_by_sid = {}
    for m in (db.list_masters() or []):
        sid = m.get("yclients_staff_id")
        if sid:
            masters_by_sid[int(sid)] = m

    for rec in records:
        if not isinstance(rec, dict) or not ci.active(rec) or ci.attended(rec):
            continue
        rid = ci.number(rec.get("id"))
        sid = ci.number(rec.get("staff_id") or (rec.get("staff") or {}).get("id"))
        if not rid or not sid or sid not in masters_by_sid:
            continue
        dt = ci.stamp(rec)
        if not dt:
            continue
        stats["checked"] += 1
        mins_left = (dt - now_msk).total_seconds() / 60.0
        if not (WINDOW_MIN_BEFORE <= mins_left <= WINDOW_MAX_BEFORE):
            continue
        stats["due"] += 1

        if not dry_run and _already_sent(rid):
            stats["skipped_sent"] += 1
            continue

        master = masters_by_sid[sid]
        subs = ws._push_subscriptions_for_master(master)
        if not subs and not dry_run:
            stats["skipped_no_sub"] += 1
            continue

        client_obj = rec.get("client") or {}
        cid = ci.number(client_obj.get("id") or rec.get("client_id"))
        history: list[dict] = []
        if cid > 0 and hasattr(yc, "get_client_records"):
            try:
                history = await asyncio.to_thread(yc.get_client_records, cid) or []
            except Exception:
                history = []

        wishes = ""
        atmosphere = ""
        try:
            if hasattr(db, "get_visit_atmosphere"):
                atmosphere = str(db.get_visit_atmosphere(rid) or "")
            if cid > 0 and hasattr(db, "get_client_wishes_by_yclients_id"):
                wishes = str(db.get_client_wishes_by_yclients_id(cid) or "")
        except Exception:
            pass

        offer = None
        try:
            offer = await asyncio.to_thread(ci.for_record, yc, rec, history, now_msk, wishes)
        except Exception as exc:
            log.debug("master_upsell_push offer calc failed rid=%s (%s)", rid, type(exc).__name__)

        title, body = _build_push_content(rec, offer, round(mins_left), atmosphere=atmosphere)
        if dry_run:
            stats["previews"].append({"record_id": rid, "staff_id": sid, "title": title, "body": body})
            continue

        delivered = await ws._send_master_push(
            master,
            title=title,
            body=body,
            url=f"/app/?tab=schedule&date={today_iso}",
            tag=f"upsell-{rid}",
            data={"event": "master.upsell", "record_id": rid, "date": today_iso},
        )
        if delivered > 0:
            _mark_sent(rid, sid, str((offer or {}).get("title") or "retail"))
            stats["sent"] += 1
            log.info("master_upsell_push sent rid=%s sid=%s delivered=%s", rid, sid, delivered)

    return stats
