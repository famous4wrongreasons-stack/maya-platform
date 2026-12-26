"""Semi-automatic retention radar for MAYA CEO.

Finds loyal guests (3+ visits, primary master) who missed their personal haircut
cycle and have no upcoming booking, while strictly respecting each client's
in-app haircut reminder settings (haircut_settings) and notify_prefs.cycle.

Never sends anything to clients automatically:
- Daily at 11:05 MSK sends one concise push summary to the owner.
- In MAYA CEO chat ("Радар заботы" / "Кого вернуть сегодня"), returns a
  master-by-master breakdown, a ready-to-confirm Push card (with {имя}) for
  push-eligible guests, and the call list for guests without active Push.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from datetime import date, datetime
from zoneinfo import ZoneInfo

import club_insights as ci
import database as db
import owner_call_tracker as tracker
import owner_cohort
import owner_push_broadcast as opb
from owner_sandbox_data import guest_keys

log = logging.getLogger(__name__)
TZ = ZoneInfo("Europe/Moscow")

MIN_LOYAL_VISITS = 3
MIN_CYCLE_DAYS = 14
MAX_CYCLE_DAYS = 65
DEFAULT_CYCLE_DAYS = 35
MIN_ABSENT_DAYS = 25
MAX_ABSENT_DAYS = 95
DAILY_PUSH_SETTING = "owner_retention_radar_last_day_503759"

_TRIGGER_RE = re.compile(
    r"(?i)(?:\bрадар\w*\s+(?:забот\w*|постоянн\w*|возврат\w*|клиент\w*|гост\w*)\b|"
    r"\bкто\s+пропустил\w*\s+(?:свой\s+)?цикл\b|"
    r"\bкого\s+(?:вернуть|позвать)\s+сегодня\b|"
    r"\bзабот\w*\s+о\s+постоянн\w*\b|"
    r"^\s*радар\s*[!?.]*\s*$)"
)


def matches(question: str) -> bool:
    return bool(question and _TRIGGER_RE.search(question))


def _avg_cycle_days(past_events: list) -> int:
    dates = sorted({date.fromisoformat(r[3][:10]) for r in past_events if r and r[3]})
    if len(dates) < 2:
        return DEFAULT_CYCLE_DAYS
    intervals = [
        (dates[i + 1] - dates[i]).days
        for i in range(len(dates) - 1)
        if MIN_CYCLE_DAYS <= (dates[i + 1] - dates[i]).days <= MAX_CYCLE_DAYS
    ]
    if not intervals:
        return DEFAULT_CYCLE_DAYS
    return max(MIN_CYCLE_DAYS, min(MAX_CYCLE_DAYS, round(sum(intervals) / len(intervals))))


def _load_client_reminder_prefs() -> tuple[dict[str, dict], set[str]]:
    """Return (haircut_by_phone_hash, cycle_optout_phone_hashes) from local DB."""
    haircut_by_hash: dict[str, dict] = {}
    cycle_optout: set[str] = set()
    try:
        with db._db() as conn:
            has_hs = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='haircut_settings'"
            ).fetchone()
            if has_hs:
                rows = conn.execute(
                    """SELECT hs.phone_hash, c.phone_hash AS c_hash, hs.state, hs.due, hs.plan, hs.days, hs.channel
                       FROM haircut_settings hs
                       LEFT JOIN clients c ON c.id = hs.cid
                       WHERE hs.state <> 'off'"""
                ).fetchall()
                for row in rows:
                    ph = str(row["phone_hash"] or row["c_hash"] or "").strip()
                    if ph:
                        haircut_by_hash[ph] = {
                            "state": str(row["state"] or ""),
                            "due": str(row["due"] or ""),
                            "plan": str(row["plan"] or ""),
                            "days": row["days"],
                            "channel": str(row["channel"] or "app"),
                        }
            has_np = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='notify_prefs'"
            ).fetchone()
            if has_np:
                rows = conn.execute(
                    """SELECT c.phone_hash, np.prefs
                       FROM notify_prefs np
                       JOIN clients c ON c.id = np.client_id
                       WHERE c.phone_hash IS NOT NULL AND c.phone_hash <> ''"""
                ).fetchall()
                for row in rows:
                    try:
                        prefs = json.loads(row["prefs"] or "{}")
                        if isinstance(prefs, dict) and prefs.get("cycle") is False:
                            cycle_optout.add(str(row["phone_hash"]))
                    except Exception:
                        continue
    except Exception as exc:
        log.warning("owner_retention_radar prefs read failed: %s", type(exc).__name__)
    return haircut_by_hash, cycle_optout


def scan_radar(d, limit: int = ci.DEFAULT_LIMIT) -> dict:
    """Scan local YCLIENTS Directory for overdue loyal guests respecting in-app reminder prefs."""
    today = d.day
    today_iso = today.isoformat()
    called = tracker.load_called_keys(ci.BRANCH)
    haircut_by_hash, cycle_optout = _load_client_reminder_prefs()

    people = list(d.people.values())
    all_keys = guest_keys(people)

    candidates = []
    deferred_by_haircut_pref = 0
    skipped_cycle_optout = 0
    requested_due_count = 0

    for key, g in zip(all_keys, people):
        if key in called:
            continue
        p = d.person(g, 0, limit)
        if not p or p["status"] in ("booked", "check", "none"):
            continue
        if g["future"]:
            continue
        if p["visits"] < MIN_LOYAL_VISITS or not p["usual"]:
            continue
        days = p["days"]
        if days is None or days < MIN_ABSENT_DAYS or days > MAX_ABSENT_DAYS:
            continue

        avg_cycle = _avg_cycle_days(g["past"])
        prev_month = (today.replace(day=1) - __import__("datetime").timedelta(days=1))
        was_prev_month = bool(p["last"] and p["last"].startswith(f"{prev_month.year:04d}-{prev_month.month:02d}"))
        if days < avg_cycle and not was_prev_month:
            continue

        ph = str(g["card"][1] or "")
        if ph and ph in cycle_optout:
            skipped_cycle_optout += 1
            continue

        requested_due = False
        hs = haircut_by_hash.get(ph) if ph else None
        if hs:
            due = hs.get("due") or ""
            if due and due > today_iso:
                # Client explicitly chose a future reminder date in the app — respect it!
                deferred_by_haircut_pref += 1
                continue
            requested_due = True
            requested_due_count += 1

        candidates.append({
            "key": key,
            "master": p["usual"],
            "visits": p["visits"],
            "days": days,
            "cycle": avg_cycle,
            "requested_due": requested_due,
        })

    candidates.sort(key=lambda x: (not x["requested_due"], -x["visits"], x["days"]))
    all_cand_keys = [c["key"] for c in candidates]
    by_master = Counter(c["master"] for c in candidates)

    push_keys: list[str] = []
    if all_cand_keys:
        try:
            inspected = opb.inspect(
                d,
                {"exclude_upcoming_bookings": True},
                limit=limit,
                scope_keys=frozenset(all_cand_keys),
            )
            push_keys = list(inspected.get("_selection_keys") or [])
        except Exception as exc:
            log.warning("owner_retention_radar push inspect failed: %s", type(exc).__name__)

    push_set = set(push_keys)
    call_keys = [k for k in all_cand_keys if k not in push_set]

    return {
        "day": today_iso,
        "total": len(all_cand_keys),
        "push_keys": push_keys,
        "call_keys": call_keys,
        "all_keys": all_cand_keys,
        "by_master": dict(by_master.most_common()),
        "deferred_by_haircut_pref": deferred_by_haircut_pref,
        "skipped_cycle_optout": skipped_cycle_optout,
        "requested_due_count": requested_due_count,
    }


def _default_push_copy(today: date) -> tuple[str, str]:
    if today.month == 12 and today.day >= 15:
        return (
            "Пора освежить стрижку к Новому году",
            "{имя}, заметили, что уже прошёл твой обычный интервал между визитами. "
            "До праздников осталось мало свободных окон — загляни в приложение и выбери удобное время в «Мужской Эстетике»!",
        )
    return (
        "Пора обновить стрижку",
        "{имя}, прошёл твой привычный интервал с последнего визита в «Мужскую Эстетику». "
        "Загляни в приложение — твой мастер ждёт, можно выбрать удобное окно в пару кликов.",
    )


def answer_in_chat(d, owner: int, limit: int = ci.DEFAULT_LIMIT) -> dict:
    """Build semi-automatic chat response with ready Push confirmation card + call list."""
    res = scan_radar(d, limit=limit)
    total = res["total"]
    n_push = len(res["push_keys"])
    n_call = len(res["call_keys"])
    deferred = res["deferred_by_haircut_pref"]
    req_due = res["requested_due_count"]

    if total == 0:
        extra = f" Ещё {deferred} чел. ждут своей выбранной даты напоминания в приложении — их не беспокоим." if deferred else ""
        return {
            "reply": (
                "Радар заботы проверил всю базу: сегодня нет постоянных гостей (3+ визита), "
                "которые пропустили свой цикл и ещё не записаны или не обзвонены." + extra
            )
        }

    lines = [
        f"Радар заботы на {d.day:%d.%m.%Y}: нашёл {total} постоянных гостей (3+ визита, есть основной мастер), "
        f"у которых вышел привычный цикл стрижки и нет записи."
    ]
    if res["by_master"]:
        parts = [f"{m} — {cnt}" for m, cnt in res["by_master"].items()]
        lines.append("По мастерам: " + ", ".join(parts) + ".")
    if req_due:
        lines.append(f"Из них {req_due} чел. сами включили напоминание о стрижке в приложении и срок уже наступил.")
    if deferred:
        lines.append(f"Учтены настройки приложения: {deferred} чел. выбрали напоминание на более позднюю дату — их не трогаем.")

    out: dict = {}
    if n_push:
        title, body = _default_push_copy(d.day)
        try:
            prop = opb.propose(
                d,
                owner,
                {
                    "title": title,
                    "body_template": body,
                    "personalize_with_name": True,
                    "exclude_upcoming_bookings": True,
                },
                limit=limit,
                scope_keys=frozenset(res["push_keys"]),
            )
            push_action = prop.get("_push_action")
            if push_action:
                out["push_action"] = push_action
                lines.append(
                    f"• С приложением и Push ({n_push} чел.): подготовила персональное напоминание с подстановкой имени — "
                    "проверь текст на карточке ниже и нажми «Отправить»."
                )
        except Exception as exc:
            log.warning("owner_retention_radar propose failed: %s", type(exc).__name__)

    if n_call:
        req = owner_cohort.from_keys(d, res["call_keys"])
        out["directory_request"] = dict(req, selection_size=n_call)
        out["private"] = True
        lines.append(
            f"• Без активного Push ({n_call} чел.): собрала готовый список на обзвон ниже (уже без тех, кого обзвонили)."
        )
    elif n_push and "directory_request" not in out:
        req = owner_cohort.from_keys(d, res["push_keys"])
        out["directory_request"] = dict(req, selection_size=n_push)
        out["private"] = True

    out["reply"] = "\n\n".join(lines)
    return out


async def run_daily_owner_radar_job(yc, send_push_fn, now_fn=None) -> dict:
    """Daily 11:05 MSK semi-automatic radar: notifies owner via push, never sends to clients."""
    import asyncio
    import club_api
    import yclients as yc_mod

    now = now_fn() if callable(now_fn) else datetime.now(TZ)
    today_iso = now.date().isoformat()
    if str(db.get_setting(DAILY_PUSH_SETTING) or "") == today_iso:
        return {"skipped": "already_notified_today"}

    try:
        insights = club_api._insights_service(yc) if hasattr(club_api, "_insights_service") else None
        if insights is None:
            return {"skipped": "no_insights_service"}
        d = await insights.get(now)
    except Exception as exc:
        log.warning("owner_retention_radar snapshot unavailable: %s", type(exc).__name__)
        return {"skipped": "snapshot_unavailable"}

    limit = ci.number(db.get_setting("club_return_limit_503759")) or ci.DEFAULT_LIMIT
    res = await asyncio.to_thread(scan_radar, d, limit)
    if res["total"] <= 0:
        db.set_setting(DAILY_PUSH_SETTING, today_iso)
        return {"total": 0, "notified": False}

    n_push = len(res["push_keys"])
    n_call = len(res["call_keys"])
    owner_staff_id = getattr(yc_mod, "OWNER_STAFF_ID", 1461615)
    owner_master = db.get_master_by_yclients_id(owner_staff_id)
    if not owner_master:
        return {"total": res["total"], "notified": False, "reason": "owner_master_not_found"}

    title = f"🎯 Радар заботы: {res['total']} постоянных без записи"
    body = (
        f"Готовы к Push: {n_push} чел., на обзвон: {n_call} чел. "
        "Открой MAYA CEO и напиши «Радар заботы» — карточка отправки уже готова."
    )
    sent = await send_push_fn(
        owner_master,
        title=title,
        body=body,
        tag=f"owner-radar-{today_iso}",
        url="/app/?tab=chat",
        event_type="owner.radar",
    )
    if sent:
        db.set_setting(DAILY_PUSH_SETTING, today_iso)
    return {"total": res["total"], "push_ready": n_push, "call_ready": n_call, "notified": bool(sent)}
