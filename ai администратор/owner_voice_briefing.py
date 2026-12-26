"""Executive 40-second spoken voice briefing for MAYA CEO (OpenJarvis-style daily audio digest)."""
from __future__ import annotations

import logging
import re
from datetime import timedelta
from zoneinfo import ZoneInfo

import club_insights as ci

log = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")

_BRIEFING_INTENT = re.compile(
    r"(?i)^\s*(?:майя|maya)?[\s,]*?(?:дай|сделай|включи|подготовь|расскажи|прочитай)?\s*"
    r"(?:голосовой\s+брифинг|брифинг\s+голосом|аудио\s*брифинг|аудио\s*сводк\w*|сводк\w*\s+голосом|"
    r"утренний\s+брифинг|вечерний\s+брифинг|брифинг\s+за\s+рул[её]м|голосовая\s+сводка)\s*[?!.]*$"
)


def matches(text: str) -> bool:
    if not isinstance(text, str) or len(text) > 120:
        return False
    return bool(_BRIEFING_INTENT.match(text.strip().lower().replace("ё", "е")))


def _rub_spoken(amount: int) -> str:
    return f"{int(round(amount)):,}".replace(",", " ") + " рублей"


def answer(yc, d, now, limit: int = 120) -> dict:
    """Assemble a concise, natural spoken briefing (~35-45 seconds via neural TTS)."""
    import owner_call_tracker
    import owner_payroll
    import owner_payroll_day
    import owner_tools

    now_msk = now.astimezone(MSK)
    today = now_msk.date()
    hour = now_msk.hour
    greeting = "Доброе утро" if 5 <= hour < 12 else ("Добрый день" if 12 <= hour < 18 else "Добрый вечер")

    parts = [f"{greeting}! Короткий голосовой брифинг по Мужской Эстетике на {today:%d.%m}."]

    # 1. Today's live cash & visits (or yesterday if early morning before 11:00 and 0 visits today)
    try:
        fin_today = owner_tools.execute(
            "get_finance_report",
            {"start_date": today.isoformat(), "end_date": today.isoformat(), "include_payroll": True},
            yc=yc, d=d, labels={}, limit=limit, price_cache={},
        )
        rev = int(fin_today.get("total_revenue") or 0)
        vis = int(fin_today.get("visits_count") or 0)
        if rev > 0 or vis > 0 or hour >= 12:
            parts.append(f"По кассе за сегодня {vis} визитов на сумму {_rub_spoken(rev)}.")
        else:
            yest = today - timedelta(days=1)
            fin_y = owner_tools.execute(
                "get_finance_report",
                {"start_date": yest.isoformat(), "end_date": yest.isoformat(), "include_payroll": True},
                yc=yc, d=d, labels={}, limit=limit, price_cache={},
            )
            parts.append(
                f"За вчера прошло {int(fin_y.get('visits_count') or 0)} визитов, "
                f"касса составила {_rub_spoken(int(fin_y.get('total_revenue') or 0))}."
            )
    except Exception as exc:
        log.debug("voice briefing finance skipped: %s", type(exc).__name__)

    # 2. Daily payroll sheet status (especially useful in evening >= 18:00)
    if hour >= 18 or hour < 4:
        check_day = today if hour >= 18 else (today - timedelta(days=1))
        try:
            snap = owner_payroll_day.build(yc, check_day, now_msk)
            cmp_map = owner_payroll.compare(yc, check_day, today, snap["staff"])
            pending_names = [
                f"{row['name'].split()[0]} ({_rub_spoken(row['amount'])})"
                for row in snap["staff"]
                if row["amount"] > 0 and cmp_map.get(row["staff_id"], ("missing", None))[0] == "estimate"
            ]
            if pending_names:
                parts.append(
                    "По ведомостям в YCLIENTS ещё не проведены: " + ", ".join(pending_names) + "."
                )
            elif snap["total"] > 0:
                parts.append("Ведомости зарплат за смену в YCLIENTS уже проведены.")
        except Exception as exc:
            log.debug("voice briefing payroll skipped: %s", type(exc).__name__)

    # 3. Tomorrow's (or today's if morning) free windows & workload
    try:
        tmrw = ci.tomorrow(yc, d)
        working_rows = [r for r in (tmrw.get("rows") or []) if r.get("working")]
        if working_rows:
            total_free_hrs = round(sum(int(r.get("minutes") or 0) for r in working_rows) / 60, 1)
            emptiest = max(working_rows, key=lambda r: int(r.get("minutes") or 0))
            parts.append(
                f"На завтра выходят {len(working_rows)} мастера, суммарно свободно {str(total_free_hrs).replace('.', ',')} часов. "
                f"Больше всего свободных окон у {emptiest['name'].split()[0]}."
            )
    except Exception as exc:
        log.debug("voice briefing tomorrow skipped: %s", type(exc).__name__)

    # 4. At-risk guests remaining uncalled
    try:
        risk_matches = d._matches({"status": "risk", "staff_id": 0, "relation": "any", "min_days": 0}, limit, True, d.people.values())
        called_keys = owner_call_tracker.load_called_keys()
        uncalled_risk = sum(
            1 for _, g in risk_matches
            if owner_call_tracker.guest_key_for_entry(g) not in called_keys
        )
        if risk_matches:
            parts.append(
                f"В зоне риска сейчас {len(risk_matches)} гостей, из них ещё не отмечены обзвоненными {uncalled_risk}."
            )
    except Exception as exc:
        log.debug("voice briefing risk skipped: %s", type(exc).__name__)

    parts.append("Нажми кнопку прослушивания ниже, если хочешь прослушать сводку вслух.")
    reply = " ".join(parts)
    return dict(
        question="Голосовой брифинг",
        reply=reply,
        voice_briefing=True,
        context=dict(question="Голосовой брифинг", reply=reply, filters={}, reads=[]),
    )
