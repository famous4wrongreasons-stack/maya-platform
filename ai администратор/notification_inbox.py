"""In-app notification inbox for all roles (owner, masters, admin, guests).

Persists delivered staff & client notifications into SQLite so users can always
open the bell icon on the Home screen and review recent alerts even if an OS
push banner was dismissed or missed.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import database as db

log = logging.getLogger(__name__)
TZ = ZoneInfo("Europe/Moscow")
MAX_KEEP_PER_USER = 80


def _ensure(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS app_notification_inbox (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            audience TEXT NOT NULL,
            staff_id INTEGER NOT NULL DEFAULT 0,
            chat_id INTEGER NOT NULL DEFAULT 0,
            phone_hash TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            url TEXT NOT NULL DEFAULT '/app/',
            event_type TEXT NOT NULL DEFAULT '',
            created_ts INTEGER NOT NULL,
            created_msk TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_inbox_staff ON app_notification_inbox(audience, staff_id, id DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_inbox_guest ON app_notification_inbox(audience, chat_id, phone_hash, id DESC)"
    )


def _now_pair() -> tuple[int, str]:
    now = datetime.now(TZ)
    return int(time.time()), now.strftime("%Y-%m-%d %H:%M")


def record_staff(
    staff_id: int | None,
    title: str,
    body: str,
    *,
    url: str = "/app/?tab=schedule",
    event_type: str = "",
) -> None:
    sid = int(staff_id or 0)
    t = str(title or "").strip()[:140]
    b = str(body or "").strip()[:500]
    if sid <= 0 or (not t and not b):
        return
    try:
        ts, msk = _now_pair()
        with db._db() as conn:
            _ensure(conn)
            dup = conn.execute(
                """SELECT 1 FROM app_notification_inbox
                   WHERE audience='staff' AND staff_id=? AND title=? AND body=? AND created_ts>=?
                   LIMIT 1""",
                (sid, t, b, ts - 90),
            ).fetchone()
            if dup:
                return
            conn.execute(
                """INSERT INTO app_notification_inbox
                   (audience, staff_id, chat_id, phone_hash, title, body, url, event_type, created_ts, created_msk, is_read)
                   VALUES ('staff', ?, 0, '', ?, ?, ?, ?, ?, ?, 0)""",
                (sid, t, b, str(url or "/app/?tab=schedule")[:160], str(event_type or "")[:64], ts, msk),
            )
            conn.execute(
                """DELETE FROM app_notification_inbox
                   WHERE audience='staff' AND staff_id=? AND id NOT IN (
                       SELECT id FROM app_notification_inbox
                       WHERE audience='staff' AND staff_id=?
                       ORDER BY id DESC LIMIT ?
                   )""",
                (sid, sid, MAX_KEEP_PER_USER),
            )
    except Exception as exc:
        log.warning("notification_inbox.record_staff failed: %s", type(exc).__name__)


def record_guest(
    *,
    chat_id: int | None = 0,
    phone_hash: str = "",
    title: str = "",
    body: str = "",
    url: str = "/app/?tab=records",
    event_type: str = "",
) -> None:
    cid = int(chat_id or 0)
    ph = str(phone_hash or "").strip()
    t = str(title or "").strip()[:140]
    b = str(body or "").strip()[:500]
    if (cid <= 0 and not ph) or (not t and not b):
        return
    try:
        ts, msk = _now_pair()
        with db._db() as conn:
            _ensure(conn)
            if cid > 0 and not ph:
                row = conn.execute(
                    "SELECT phone_hash FROM clients WHERE telegram_chat_id=? LIMIT 1", (cid,)
                ).fetchone()
                if row and row["phone_hash"]:
                    ph = str(row["phone_hash"])
            dup = conn.execute(
                """SELECT 1 FROM app_notification_inbox
                   WHERE audience='guest' AND ((chat_id>0 AND chat_id=?) OR (phone_hash<>'' AND phone_hash=?))
                     AND title=? AND body=? AND created_ts>=?
                   LIMIT 1""",
                (cid, ph, t, b, ts - 90),
            ).fetchone()
            if dup:
                return
            conn.execute(
                """INSERT INTO app_notification_inbox
                   (audience, staff_id, chat_id, phone_hash, title, body, url, event_type, created_ts, created_msk, is_read)
                   VALUES ('guest', 0, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
                (cid, ph, t, b, str(url or "/app/?tab=records")[:160], str(event_type or "")[:64], ts, msk),
            )
    except Exception as exc:
        log.warning("notification_inbox.record_guest failed: %s", type(exc).__name__)


def _where_for_ident(ident: dict) -> tuple[str, list]:
    role = str((ident or {}).get("role") or "guest")
    sid = int((ident or {}).get("staff_id") or 0)
    cid = int((ident or {}).get("chat_id") or 0)
    ph = str((ident or {}).get("phone_hash") or "").strip()

    if role in ("owner", "master", "admin") and sid > 0:
        # Staff see all their work alerts (+ any personal client alerts on their own phone if any)
        clauses = ["(audience='staff' AND staff_id=?)"]
        params: list = [sid]
        if ph:
            clauses.append("(audience='guest' AND phone_hash=?)")
            params.append(ph)
        return " OR ".join(clauses), params

    clauses = []
    params = []
    if cid > 0:
        clauses.append("(audience='guest' AND chat_id=?)")
        params.append(cid)
    if ph:
        clauses.append("(audience='guest' AND phone_hash=?)")
        params.append(ph)
    if not clauses:
        return "1=0", []
    return " OR ".join(clauses), params


def list_for_ident(ident: dict, limit: int = 50) -> dict:
    where, params = _where_for_ident(ident)
    lim = max(1, min(100, int(limit or 50)))
    try:
        with db._db() as conn:
            _ensure(conn)
            rows = conn.execute(
                f"""SELECT id, audience, title, body, url, event_type, created_msk, is_read
                    FROM app_notification_inbox
                    WHERE {where}
                    ORDER BY id DESC LIMIT ?""",
                (*params, lim),
            ).fetchall()
            unread = conn.execute(
                f"SELECT COUNT(*) FROM app_notification_inbox WHERE ({where}) AND is_read=0",
                tuple(params),
            ).fetchone()[0]
        items = [
            {
                "id": int(r["id"]),
                "audience": str(r["audience"]),
                "title": str(r["title"]),
                "body": str(r["body"]),
                "url": str(r["url"]),
                "event_type": str(r["event_type"]),
                "created_msk": str(r["created_msk"]),
                "is_read": bool(r["is_read"]),
            }
            for r in rows
        ]
        return {"items": items, "unread_count": int(unread or 0)}
    except Exception as exc:
        log.warning("notification_inbox.list_for_ident failed: %s", type(exc).__name__)
        return {"items": [], "unread_count": 0}


def mark_all_read(ident: dict) -> None:
    where, params = _where_for_ident(ident)
    if where == "1=0":
        return
    try:
        with db._db() as conn:
            _ensure(conn)
            conn.execute(
                f"UPDATE app_notification_inbox SET is_read=1 WHERE ({where}) AND is_read=0",
                tuple(params),
            )
    except Exception as exc:
        log.warning("notification_inbox.mark_all_read failed: %s", type(exc).__name__)
