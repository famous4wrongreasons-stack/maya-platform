"""Ephemeral, ordered selections for the authenticated iOS/PWA owner directory.

Only the parent process uses this module. No names, telephone numbers, Python
source, script results or per-run gids belong in this table.
"""
from __future__ import annotations

import re
import secrets
import time

import database


TTL = 24 * 60 * 60
_KEY = re.compile(r"(?:[0-9a-f]{64}|cid:[1-9][0-9]{0,18})")


def valid_token(token):
    return isinstance(token, str) and re.fullmatch(r"[0-9a-f]{24}", token) is not None


def _install(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS salon_sandbox_cohorts (
            branch INTEGER NOT NULL, token TEXT NOT NULL, pos INTEGER NOT NULL,
            guest_key TEXT NOT NULL, created_at INTEGER NOT NULL,
            PRIMARY KEY (branch, token, pos)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sandbox_created ON salon_sandbox_cohorts(created_at)")
    # The header distinguishes a successful empty selection from a missing token.
    # Keep the old membership table intact so in-flight Python lists still work.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS salon_cohort_headers (
            branch INTEGER NOT NULL, token TEXT NOT NULL, created_at INTEGER NOT NULL,
            n INTEGER NOT NULL, total INTEGER NOT NULL, binding TEXT,
            PRIMARY KEY (branch, token)
        )
    """)


def _expire(conn, cutoff):
    conn.execute("DELETE FROM salon_sandbox_cohorts WHERE created_at <= ?", (cutoff,))
    conn.execute("DELETE FROM salon_cohort_headers WHERE created_at <= ?", (cutoff,))


def save(branch, guest_keys, *, allow_empty=False, binding=None, total=None):
    """Atomically persist a new ordered, duplicate-free cohort. Never replace a token."""
    keys = list(guest_keys)
    if total is None:
        total = len(keys)
    if (branch != 503759 or (not keys and not allow_empty) or
            type(total) is not int or total < len(keys) or
            any(not isinstance(key, str) or not _KEY.fullmatch(key) for key in keys) or
            len(set(keys)) != len(keys)):
        raise ValueError("invalid_sandbox_cohort")
    token = secrets.token_hex(12)
    with database._db() as conn:
        _install(conn)
        now = int(time.time())
        _expire(conn, now - TTL)
        conn.execute(
            "INSERT INTO salon_cohort_headers(branch,token,created_at,n,total,binding) VALUES(?,?,?,?,?,?)",
            (branch, token, now, len(keys), total, binding),
        )
        conn.executemany(
            "INSERT INTO salon_sandbox_cohorts(branch, token, pos, guest_key, created_at) VALUES(?,?,?,?,?)",
            ((branch, token, pos, key, now) for pos, key in enumerate(keys)),
        )
    return token


def read_selection(branch, token):
    """Expiration is absolute. Neither paging nor exporting extends the lifetime."""
    if branch != 503759 or not valid_token(token):
        raise ValueError("invalid_sandbox_cohort")
    with database._db() as conn:
        if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='salon_sandbox_cohorts'"
        ).fetchone():
            return None
        cutoff = int(time.time()) - TTL
        headers = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='salon_cohort_headers'"
        ).fetchone()
        # Only acquire a write lock when there is something to remove.
        if headers and conn.execute("SELECT 1 FROM salon_cohort_headers WHERE created_at <= ? LIMIT 1",
                                    (cutoff,)).fetchone():
            _expire(conn, cutoff)
        elif conn.execute("SELECT 1 FROM salon_sandbox_cohorts WHERE created_at <= ? LIMIT 1",
                          (cutoff,)).fetchone():
            conn.execute("DELETE FROM salon_sandbox_cohorts WHERE created_at <= ?", (cutoff,))
        header = headers and conn.execute(
            "SELECT n,total,binding FROM salon_cohort_headers WHERE branch=? AND token=? AND created_at>?",
            (branch, token, cutoff),
        ).fetchone()
        keys = [row[0] for row in conn.execute(
            "SELECT guest_key FROM salon_sandbox_cohorts "
            "WHERE branch=? AND token=? AND created_at>? ORDER BY pos",
            (branch, token, cutoff),
        )]
        if not header:  # Legacy Python tokens could only store non-empty lists.
            return (keys, len(keys), None) if keys else None
        if len(keys) != header[0] or len(set(keys)) != len(keys):
            return None
        return keys, header[1], header[2]


def resolve(branch, token):
    """Return None for missing/expired selections, [] for a known empty one."""
    selection = read_selection(branch, token)
    return selection[0] if selection is not None else None


def load(branch, token):
    """Backward-compatible list accessor. Never infer an unrestricted scope from it."""
    return resolve(branch, token) or []
