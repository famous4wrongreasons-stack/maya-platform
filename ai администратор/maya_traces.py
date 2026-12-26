"""Local anonymized execution traces for MAYA (OpenJarvis-style observability).

Privacy invariant:
- NEVER store user text, guest names, phone numbers, or assistant replies.
- Store only timing (ms), provider/model, fallback flag, tool names, round count,
  and short internal status codes so bottlenecks and failures are immediately visible.
"""
from __future__ import annotations

import logging
import re
import statistics
import time
from collections import Counter

import database as db

log = logging.getLogger(__name__)

_DIAG_INTENT = re.compile(
    r"(?i)^\s*(?:майя|maya)?[\s,]*?(?:покажи|дай|открой|проверь)?\s*"
    r"(?:трейс\w*|диагностик\w*|скорость|задержк\w*|ошибк\w*)\s*(?:майи|мая|maya|ответов|работы)?\s*[?!.]*$"
)


def matches_report(text: str) -> bool:
    if not isinstance(text, str) or len(text) > 120:
        return False
    return bool(_DIAG_INTENT.match(text.strip().lower().replace("ё", "е")))


def install(conn) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS maya_traces (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts INTEGER NOT NULL,
            surface TEXT NOT NULL,
            provider TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            fallback_used INTEGER NOT NULL DEFAULT 0,
            effort TEXT NOT NULL DEFAULT '',
            rounds INTEGER NOT NULL DEFAULT 0,
            tools_csv TEXT NOT NULL DEFAULT '',
            latency_ms INTEGER NOT NULL DEFAULT 0,
            llm_ms INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'ok',
            fail_reason TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_maya_traces_ts ON maya_traces(ts);
        """
    )


def record(
    *,
    surface: str,
    provider: str = "",
    model: str = "",
    fallback_used: bool = False,
    effort: str = "",
    rounds: int = 0,
    tools: list[str] | tuple[str, ...] = (),
    latency_ms: int = 0,
    llm_ms: int = 0,
    status: str = "ok",
    fail_reason: str = "",
) -> None:
    try:
        now_ts = int(time.time())
        tools_csv = ",".join(str(t)[:40] for t in (tools or ())[:12])
        with db._db() as c:
            install(c)
            c.execute(
                """INSERT INTO maya_traces
                   (ts, surface, provider, model, fallback_used, effort, rounds, tools_csv, latency_ms, llm_ms, status, fail_reason)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    now_ts,
                    str(surface)[:16],
                    str(provider)[:20],
                    str(model)[:48],
                    1 if fallback_used else 0,
                    str(effort)[:16],
                    max(0, int(rounds)),
                    tools_csv[:240],
                    max(0, int(latency_ms)),
                    max(0, int(llm_ms)),
                    str(status)[:24],
                    str(fail_reason)[:80],
                ),
            )
            # Keep last 14 days of traces bounded
            c.execute("DELETE FROM maya_traces WHERE ts < ?", (now_ts - 14 * 86400,))
    except Exception as exc:
        log.debug("maya_traces record skipped: %s", type(exc).__name__)


def owner_report(days: int = 7) -> dict:
    cutoff = int(time.time()) - max(1, int(days)) * 86400
    try:
        with db._db() as c:
            install(c)
            rows = c.execute(
                """SELECT surface, provider, model, fallback_used, rounds, tools_csv, latency_ms, llm_ms, status, fail_reason
                   FROM maya_traces WHERE ts >= ? ORDER BY ts DESC LIMIT 500""",
                (cutoff,),
            ).fetchall()
    except Exception:
        rows = []

    if not rows:
        reply = (
            "Трейсы MAYA подключены. Статистика скорости, фолбэков и ошибок начнёт собираться "
            "с ближайших диалогов — спроси «Диагностика MAYA» чуть позже."
        )
        return dict(
            question="Диагностика MAYA",
            reply=reply,
            context=dict(question="Диагностика MAYA", reply="Трейсы пока пустые.", filters={}, reads=[]),
        )

    def _fmt_sec(ms_val: float) -> str:
        return f"{ms_val / 1000:.1f} с".replace(".", ",")

    by_surface: dict[str, list] = {}
    fallbacks = 0
    errors: Counter = Counter()
    slow_tools: Counter = Counter()
    for r in rows:
        surf, prov, mod, fb, rnds, tcsv, lat, lms, st, reason = r
        by_surface.setdefault(surf, []).append((lat, lms, rnds))
        if fb:
            fallbacks += 1
        if st != "ok":
            errors[reason or st] += 1
        if lat >= 6000 and tcsv:
            for tname in tcsv.split(","):
                if tname:
                    slow_tools[tname] += 1

    lines = [f"Диагностика и трейсы MAYA за {days} дн. · {len(rows)} запросов"]
    for surf_key, label in (("ceo", "MAYA CEO"), ("client", "MAYA Админ")):
        items = by_surface.get(surf_key)
        if not items:
            continue
        lats = sorted(x[0] for x in items)
        med = statistics.median(lats)
        p90 = lats[min(len(lats) - 1, int(len(lats) * 0.9))]
        avg_r = sum(x[2] for x in items) / len(items)
        lines.append(
            f"{label}: {len(items)} отв. · медиана {_fmt_sec(med)} · p90 {_fmt_sec(p90)} · ср. раундов {avg_r:.1f}".replace(".", ",")
        )
    lines.append(f"Авто-фолбэки на резервную модель: {fallbacks}.")
    if errors:
        top_err = ", ".join(f"{k} ({v})" for k, v in errors.most_common(4))
        lines.append(f"Сбои / повторы: {top_err}.")
    else:
        lines.append("Сбоев и отказов за период не зафиксировано.")
    if slow_tools:
        top_slow = ", ".join(f"{k} ({v})" for k, v in slow_tools.most_common(3))
        lines.append(f"Самые долгие шаги (>6 с): {top_slow}.")

    reply = "\n".join(lines)
    return dict(
        question="Диагностика MAYA",
        reply=reply,
        context=dict(question="Диагностика MAYA", reply=reply, filters={}, reads=[]),
    )
