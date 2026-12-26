"""Personal shift assistant. Only the authenticated master's live records are eligible.
No chat storage, model calls, booking changes or notifications.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from contextlib import closing
from pathlib import Path
import asyncio
import hashlib
import logging
import re
from statistics import median

import club_insights as ci


def is_stas(chat_id):
    """Both the configured founder account and the active owner card must match."""
    import config
    import database
    from business_rules import OWNER_STAFF_ID

    try:
        uid = int(chat_id)
        if uid not in {int(x) for x in config.FOUNDER_IDS}:
            return False
        row = database.get_master_by_chat_id(uid) or {}
        return int(row.get("yclients_staff_id") or 0) == OWNER_STAFF_ID and int(row.get("is_active") or 0) == 1
    except Exception:
        return False


class InvalidRequest(ValueError):
    pass


def _clean(value, limit=180):
    text = " ".join(str(value or "").split())
    text = re.sub(r"(?:\+?\d[\s().-]*){7,}|(?:https?://|@)\S+|[\w.+-]+@\S+", "… ", text)
    return text.strip()[:limit]


def _scoped(row, sid):
    staff = row.get("staff") or {}
    ids = {ci.number(x) for x in (row.get("staff_id"), staff.get("id")) if x is not None}
    return (ids == {sid} and ci.number(row.get("company_id", ci.BRANCH)) == ci.BRANCH
            and ci.active(row) and not row.get("cancelled") and not row.get("canceled"))


def _name(row):
    name = _clean((row.get("client") or {}).get("name"), 35)
    return name.split()[0] if name else "Гость"


def _services(row):
    return ", ".join(_clean(s.get("title"), 65) for s in ci.real_services(row)) or "Услуга не указана"


def _time(row):
    return ci.stamp(row).strftime("%H:%M")


def _visit_label(row):
    label = _time(row)
    if ci.duration(row):
        label += "–" + (ci.stamp(row) + timedelta(minutes=ci.duration(row))).strftime("%H:%M")
    return f"{label} · {_name(row)}"


def _repeat(past, upcoming, visit, sid=0, catalog=None):
    if upcoming:
        return "Следующая запись к вам уже есть · " + ci.stamp(upcoming[0]).strftime("%d.%m в %H:%M") + "."
    pct = ci.staff_rate(sid) if sid else 0.0
    base_gross = ci.record_gross(visit, catalog or []) if sid else 0
    lock_earn = round(base_gross * pct) if base_gross > 0 and pct > 0 else 0
    days = sorted({ci.stamp(r).date() for r in past})[-6:]
    if len(days) >= 2:
        interval = round(median((b - a).days for a, b in zip(days, days[1:])))
        if 7 <= interval <= 90:
            suggested = ci.stamp(visit).date() + timedelta(days=interval)
            tail = f" — закрепите +{ci.fmt_rub(lock_earn)} вашего дохода в новом цикле." if lock_earn > 0 else "."
            return (f"Обычно возвращается через {interval} дн. "
                    f"Предложите следующий визит около {suggested:%d.%m}{tail}")
    if lock_earn > 0 and ci.stamp(visit):
        suggested = ci.stamp(visit).date() + timedelta(days=24)
        return (f"Следующей записи к вам не вижу. В конце визита предложите слот через 3–4 недели "
                f"(около {suggested:%d.%m}) — это +{ci.fmt_rub(lock_earn)} вашей будущей базы.")
    return "Следующей записи к вам не вижу. В конце визита уточните удобную дату."


def _details(yc, sid, now, visit, shifts, rows, topic, result):
    import database
    import pii_crypto

    client = visit.get("client") or {}
    cid = ci.number(client.get("id"))
    if not cid:
        return ["Карточка не привязана. Уточните пожелания у гостя."]
    key = {"yc_client_id": cid, "phone_hash": pii_crypto.hash_phone(client.get("phone") or "")}
    atmo = ""
    try:
        if hasattr(database, "get_visit_atmosphere"):
            atmo = database.get_visit_atmosphere(ci.number(visit.get("id"))) or ""
    except Exception:
        atmo = ""
    if not atmo:
        raw_comment = str(visit.get("comment") or "").lower()
        if "[атмосфера: в тишине]" in raw_comment:
            atmo = "quiet"
        elif "[атмосфера: открыт к беседе]" in raw_comment:
            atmo = "talk"
    try:
        wishes = (database.get_client_wishes(**key) or {}).get("wishes", "")
        note = (database.get_master_client_note(sid, **key, fallback_key=f"rec:{visit['id']}") or {}).get("note", "")
    except Exception:
        return ["Пожелания и заметки сейчас недоступны. Уточните их у гостя."]
    lines = []
    if topic in ("card", "notes"):
        if atmo == "quiet":
            lines.append("Атмосфера · В тишине (только уточните детали стрижки в начале, без беседы и допродаж)")
        elif atmo == "talk":
            lines.append("Атмосфера · Открыт к беседе")
        if wishes:
            lines.append("Пожелания · " + _clean(wishes))
        if note:
            lines.append("Ваша заметка · " + _clean(note))
        if topic == "notes":
            return lines or ["Пожеланий и личной заметки пока нет."]
    try:
        history = [h for h in yc.get_all_client_records(cid, 25, True)
                   if _scoped(h, sid) and ci.stamp(h) and ci.real_services(h)
                   and ci.number((h.get("client") or {}).get("id")) == cid
                   and ci.number(h.get("id")) != ci.number(visit.get("id"))]
    except Exception:
        return lines + ["История визитов недоступна. Проверьте карточку позже."]
    past = sorted((h for h in history if ci.attended(h) and ci.stamp(h) < min(now, ci.stamp(visit))),
                  key=ci.stamp, reverse=True)
    upcoming = sorted((h for h in history if not ci.attended(h) and ci.stamp(h) > max(now, ci.stamp(visit))),
                      key=ci.stamp)
    if topic in ("card", "history"):
        if past:
            lines.append("У вас ранее · " + "\n".join(
                f"{ci.stamp(h):%d.%m.%Y} — {_services(h)}" for h in past[:3 if topic == "history" else 1]))
        else:
            lines.append("Прошлых визитов к вам в этой карточке не вижу.")
    if topic in ("card", "offer") and ci.stamp(visit) > now and not ci.attended(visit):
        if atmo == "quiet":
            if topic == "offer":
                lines.append("Гость выбрал визит в тишине — допродажи в кресле отключены.")
        else:
            try:
                catalog = yc.get_services(sid)
                if not catalog or any(s.get("error") for s in catalog):
                    raise ValueError("services_unavailable")
                visit_ctx = dict(visit, atmosphere=atmo) if atmo else visit
                advice = ci.offer(visit_ctx, past, catalog, shifts, rows, now,
                                  f"{wishes or ''} {note or ''} {visit.get('comment') or ''}")
                if advice:
                    if 0 < (ci.stamp(visit) - now).total_seconds() <= LEAD_SECONDS:
                        result["advice_key"] = notice_key(sid, visit["id"], ci.stamp(visit))
                    offer_block = "Можно предложить · " + advice["phrase"] + "\n" + advice["reason"]
                    if advice.get("motivation"):
                        offer_block += "\n💰 " + advice["motivation"]
                    lines.append(offer_block)
                elif topic == "offer":
                    lines.append("Подходящего дополнения с учётом времени и пожеланий нет.")
            except Exception:
                lines.append("Сейчас не удалось проверить дополнительные услуги.")
    elif topic == "offer":
        lines.append("Подсказки по дополнительным услугам доступны до начала визита.")
    if topic in ("card", "repeat"):
        cat_for_repeat = []
        try:
            cat_for_repeat = yc.get_services(sid) or []
            if any(isinstance(s, dict) and s.get("error") for s in cat_for_repeat):
                cat_for_repeat = []
        except Exception:
            cat_for_repeat = []
        lines.append(_repeat(past, upcoming, visit, sid=sid, catalog=cat_for_repeat))
    return lines


def _master_range_records(yc, sid, start_date, end_date):
    """Fetch strictly authenticated master's active records in [start_date, end_date]."""
    raw_rows = []
    if hasattr(yc, "get_records_for_master"):
        try:
            raw_rows = yc.get_records_for_master(sid, start_date.isoformat(), end_date.isoformat()) or []
        except Exception:
            raw_rows = []
    if not raw_rows:
        cur = start_date
        seen_ids = set()
        while cur <= end_date:
            try:
                day_batch = yc._records_for_schedule_change(sid, cur.isoformat()) or []
            except Exception:
                day_batch = []
            for r in day_batch:
                if not isinstance(r, dict) or r.get("error"):
                    continue
                rid = ci.number(r.get("id"))
                if rid and rid in seen_ids:
                    continue
                if rid:
                    seen_ids.add(rid)
                raw_rows.append(r)
            cur += timedelta(days=1)
    scoped = []
    for r in raw_rows:
        if not isinstance(r, dict) or not _scoped(r, sid):
            continue
        dt = ci.stamp(r)
        if not dt or not (start_date <= dt.date() <= end_date) or not ci.real_services(r):
            continue
        scoped.append(r)
    return scoped


def _std_prices_for_master(catalog):
    haircut_prices = [
        round(float(s.get("price_min") or 0))
        for s in (catalog or [])
        if isinstance(s, dict)
        and re.search(r"мужск.*стриж|^стрижк", ci.normalized(s.get("title")))
        and "детск" not in ci.normalized(s.get("title"))
        and "бород" not in ci.normalized(s.get("title"))
        and float(s.get("price_min") or 0) > 0
    ]
    beard_prices = [
        round(float(s.get("price_min") or 0))
        for s in (catalog or [])
        if isinstance(s, dict)
        and re.search(r"моделирован.*бород|бород", ci.normalized(s.get("title")))
        and "стриж" not in ci.normalized(s.get("title"))
        and float(s.get("price_min") or 0) > 0
    ]
    haircut = min(haircut_prices) if haircut_prices else 2000
    beard = min(beard_prices) if beard_prices else 1400
    return haircut, haircut + beard


def _parse_goal_amount(raw_text: str) -> int | None:
    m = re.search(r"(\d{1,3}(?:[\s.,]?\d{3})+|\d{2,6})\s*(к|k|тыс\w*)?", raw_text.lower())
    if not m:
        return None
    digits = re.sub(r"\D", "", m.group(1) or "")
    if not digits:
        return None
    val = int(digits)
    if m.group(2) and val < 1000:
        val *= 1000
    elif 10 <= val <= 500 and not m.group(2) and re.search(r"поставь|задай|установи|измени", raw_text.lower()):
        val *= 1000
    if 5000 <= val <= 500000:
        return val
    return None


def _goal_reply(yc, sid, now, raw_question, visits, catalog):
    import database

    pct = ci.staff_rate(sid)
    rate_pct = round(pct * 100)
    today = now.date()
    days_since_thu = (today.weekday() - 3) % 7
    open_start = today - timedelta(days=days_since_thu)
    open_end = open_start + timedelta(days=6)
    payday = open_end + timedelta(days=1)

    parsed_target = _parse_goal_amount(raw_question or "")
    just_saved = False
    if parsed_target and re.search(r"цел|план|поставь|задай|установи|хочу", (raw_question or "").lower()):
        database.set_master_weekly_goal(sid, parsed_target)
        just_saved = True

    goal_row = database.get_master_weekly_goal(sid)
    target_rub = int(goal_row["target_rub"]) if goal_row else 0

    open_gross = None
    open_salary = None
    try:
        import club_api
        fin = club_api.calculate_period_finance(yc, open_start.isoformat(), open_end.isoformat(), now_dt=now)
        row = (fin.get("by_staff_id") or {}).get(sid)
        if row is not None:
            open_gross = int(row.get("gross") or 0)
            open_salary = int(row.get("salary") or 0)
    except Exception:
        open_gross = None
        open_salary = None

    if open_salary is None:
        cycle_recs = _master_range_records(yc, sid, open_start, min(today, open_end))
        open_gross = sum(ci.record_gross(r, catalog) for r in cycle_recs if ci.attended(r))
        open_salary = round(open_gross * pct)

    rem_today_visits = [v for v in visits if not ci.attended(v) and ci.stamp(v) and ci.stamp(v) >= now]
    rem_today_gross = sum(ci.record_gross(v, catalog) for v in rem_today_visits)
    rem_today_earn = round(rem_today_gross * pct)

    haircut_price, combo_price = _std_prices_for_master(catalog)
    haircut_earn = max(500, round(haircut_price * pct))
    combo_earn = max(haircut_earn, round(combo_price * pct))

    header = (
        f"🎯 Цикл Чт {open_start:%d.%m} — Ср {open_end:%d.%m} "
        f"(выплата Чт {payday:%d.%m}) · ставка {rate_pct}%"
    )
    out = [header]
    if just_saved:
        out.append(f"Цель сохранена: {ci.fmt_rub(target_rub)} на текущий цикл.")
    out.append(f"Уже заработано в цикле: {ci.fmt_rub(open_salary)} (оплачено услуг на {ci.fmt_rub(open_gross)}).")

    if target_rub <= 0:
        out.append(
            "Личная цель на неделю ещё не задана. Напишите, например: "
            "«Поставь цель 45 000» — или выберите сумму во вкладке «Зарплата»."
        )
        if rem_today_earn > 0:
            out.append(f"Сегодня в графике ещё записи на +{ci.fmt_rub(rem_today_earn)} вашего базового дохода.")
        return "\n\n".join(out)

    remaining = max(0, target_rub - open_salary)
    progress_pct = min(100, round((open_salary / target_rub) * 100)) if target_rub > 0 else 0
    if remaining == 0:
        over = open_salary - target_rub
        out.append(
            f"Цель {ci.fmt_rub(target_rub)} выполнена на 100%!"
            + (f" Сверху плана уже +{ci.fmt_rub(over)}." if over > 0 else "")
        )
    else:
        need_haircuts = max(1, (remaining + haircut_earn - 1) // haircut_earn)
        need_combos = max(1, (remaining + combo_earn - 1) // combo_earn)
        out.append(
            f"Цель: {ci.fmt_rub(target_rub)} · выполнено {progress_pct}%.\n"
            f"До цели осталось: +{ci.fmt_rub(remaining)} — это ~{need_haircuts} мужских стрижек "
            f"(по {ci.fmt_rub(haircut_earn)} вам) или ~{need_combos} комплексов стрижка + борода "
            f"(по {ci.fmt_rub(combo_earn)} вам)."
        )
        if rem_today_earn > 0:
            after_today = max(0, remaining - rem_today_earn)
            out.append(
                f"В сегодняшней записи уже заложено +{ci.fmt_rub(rem_today_earn)} базы "
                + ("— этого хватит, чтобы закрыть цель сегодня!" if after_today == 0
                   else f"(после текущих записей останется добрать +{ci.fmt_rub(after_today)} допродажами или окнами).")
            )
    return "\n\n".join(out)


def _rebook_plan_reply(yc, sid, now, label, visits, catalog):
    pct = ci.staff_rate(sid)
    rate_pct = round(pct * 100)
    if not visits:
        return f"{label} · Перезапись гостей\n\nНа выбранный день записей пока нет."

    rows_out = []
    already_booked = 0
    total_lock_earn = 0

    for v in visits:
        client = v.get("client") or {}
        cid = ci.number(client.get("id"))
        past, upcoming = [], []
        if cid:
            try:
                history = [
                    h for h in yc.get_all_client_records(cid, 25, True)
                    if _scoped(h, sid) and ci.stamp(h) and ci.real_services(h)
                    and ci.number((h.get("client") or {}).get("id")) == cid
                    and ci.number(h.get("id")) != ci.number(v.get("id"))
                ]
                past = sorted(
                    (h for h in history if ci.attended(h) and ci.stamp(h) < min(now, ci.stamp(v))),
                    key=ci.stamp, reverse=True,
                )
                upcoming = sorted(
                    (h for h in history if not ci.attended(h) and ci.stamp(h) > max(now, ci.stamp(v))),
                    key=ci.stamp,
                )
            except Exception:
                past, upcoming = [], []
        if upcoming:
            already_booked += 1
            continue
        base_gross = ci.record_gross(v, catalog) or 2000
        lock_earn = round(base_gross * pct)
        total_lock_earn += lock_earn
        days = sorted({ci.stamp(r).date() for r in past})[-6:]
        interval = None
        if len(days) >= 2:
            cand = round(median((b - a).days for a, b in zip(days, days[1:])))
            if 7 <= cand <= 90:
                interval = cand
        v_date = ci.stamp(v).date()
        target_date = v_date + timedelta(days=interval or 24)
        cycle_note = f"цикл ~{interval} дн." if interval else "новый цикл 3–4 нед."
        rows_out.append(
            f"• {_time(v)} · {_name(v)} ({cycle_note}) → предложить около {target_date:%d.%m} (+{ci.fmt_rub(lock_earn)} вам)"
        )

    out = [f"{label} · План перезаписи (ставка {rate_pct}%)"]
    if not rows_out:
        out.append(f"У всех гостей смены ({already_booked} чел.) уже оформлена следующая запись к вам.")
        return "\n\n".join(out)
    out.append(
        f"Без следующей записи сейчас {len(rows_out)} гост."
        + (f" (ещё у {already_booked} запись уже есть):\n" if already_booked else ":\n")
        + "\n".join(rows_out)
    )
    out.append(
        f"Если перезаписать их в конце стрижки, вы заранее закрепите +{ci.fmt_rub(total_lock_earn)} "
        f"своего дохода в следующем цикле."
    )
    return "\n\n".join(out)


def _find_own_overdue_regulars(yc, sid, now):
    """Return privacy-safe list of authenticated master's own overdue regulars (first name only, no phones)."""
    import database

    candidates = []
    today = now.date()
    try:
        enc_path = Path(database.DB_PATH).with_name(f".club-insights-{ci.BRANCH}.enc")
        if enc_path.exists():
            data = ci.read_file(enc_path)
            staff_stub = {sid: {"name": "Мастер"}}
            d = ci.Directory(data, now, staff_stub)
            for g in d.people.values():
                p = d.person(g, sid, 60, relation="last")
                if not p or p["status"] == "booked" or p["count"] < 2:
                    continue
                days_ago = int(p.get("days") or 0)
                if not (21 <= days_ago <= 110):
                    continue
                first_name = _clean(p.get("name"), 25).split()[0] if p.get("name") else "Гость"
                candidates.append({
                    "first_name": first_name,
                    "visits": int(p["count"]),
                    "days": days_ago,
                })
            candidates.sort(key=lambda x: (-x["visits"], x["days"]))
            if candidates:
                return candidates
    except Exception:
        candidates = []

    start_hist = today - timedelta(days=100)
    end_future = today + timedelta(days=30)
    recs = _master_range_records(yc, sid, start_hist, end_future)
    by_cid = {}
    for r in recs:
        c = r.get("client") or {}
        cid = ci.number(c.get("id"))
        dt = ci.stamp(r)
        if not cid or not dt:
            continue
        bucket = by_cid.setdefault(cid, {
            "first_name": _name(r),
            "past_dates": set(),
            "has_future": False,
        })
        if dt > now and not ci.attended(r):
            bucket["has_future"] = True
        elif ci.attended(r) and dt <= now:
            bucket["past_dates"].add(dt.date())

    for info in by_cid.values():
        if info["has_future"] or len(info["past_dates"]) < 2:
            continue
        last_dt = max(info["past_dates"])
        days_ago = (today - last_dt).days
        if 21 <= days_ago <= 100:
            candidates.append({
                "first_name": info["first_name"],
                "visits": len(info["past_dates"]),
                "days": days_ago,
            })
    candidates.sort(key=lambda x: (-x["visits"], x["days"]))
    return candidates


def _fill_window_reply(yc, sid, now, day, label, visits, shifts, busy, complete, catalog, result):
    pct = ci.staff_rate(sid)
    current = now.hour * 60 + now.minute + int(bool(now.second)) if day == now.date().isoformat() else 0
    if not shifts:
        msg = "Не удалось проверить рабочие окна." if not complete or visits else "На выбранный день рабочая смена не открыта."
        return f"{label}\n\n{msg}"

    free_60 = [
        (max(a, current), b)
        for a, b in ci.gaps(shifts, busy)
        if b - max(a, current) >= 60
    ]
    if not free_60:
        return f"{label}\n\nСвободных окон от 60 минут не осталось — график плотно закрыт."

    haircut_price, combo_price = _std_prices_for_master(catalog)
    one_earn = round(haircut_price * pct)
    combo_earn = round(combo_price * pct)
    win_list = [f"{ci.clock(a)}–{ci.clock(b)}" for a, b in free_60]
    primary_win = win_list[0]
    total_slots = sum((b - a) // 60 for a, b in free_60)

    candidates = _find_own_overdue_regulars(yc, sid, now)
    out = [
        f"{label} · Свободные окна под запись: {', '.join(win_list)} "
        f"(до {total_slots} виз., потенциал +{ci.fmt_rub(one_earn * total_slots)}…+{ci.fmt_rub(combo_earn * total_slots)} вам)."
    ]
    if candidates:
        preview = ", ".join(
            f"{c['first_name']} ({c['visits']} виз., {c['days']} дн. назад)"
            for c in candidates[:4]
        )
        out.append(
            f"У вас есть {len(candidates)} собственных постоянных гост. без будущей записи, которым уже пора на стрижку: "
            f"{preview}."
        )
        out.append(
            f"Один закрытый слот {primary_win} добавит вам от +{ci.fmt_rub(one_earn)} до +{ci.fmt_rub(combo_earn)}. "
            f"Нажмите кнопку ниже — администратор получит заявку пригласить ваших гостей на это окно."
        )
    else:
        out.append(
            f"Закрытие окна {primary_win} принесёт от +{ci.fmt_rub(one_earn)} до +{ci.fmt_rub(combo_earn)}. "
            f"Можно передать окно администратору для приоритетного заполнения."
        )

    result["window_fill_offer"] = {
        "date": day,
        "window": primary_win,
        "candidates": len(candidates),
        "potential_earn_rub": one_earn,
    }
    return "\n\n".join(out)


def _is_addon_visit(rec) -> bool:
    svcs = ci.real_services(rec)
    if len(svcs) >= 2:
        return True
    if len(svcs) == 1:
        title = ci.normalized(svcs[0].get("title"))
        if "комплекс" in title or ("стриж" in title and "бород" in title):
            return True
    return False


def _check_tracker_reply(yc, sid, now, visits, catalog):
    pct = ci.staff_rate(sid)
    rate_pct = round(pct * 100)
    today = now.date()
    start_14 = today - timedelta(days=13)
    mid_7 = today - timedelta(days=6)

    recs_14 = [r for r in _master_range_records(yc, sid, start_14, today) if ci.attended(r)]
    cur_week = [r for r in recs_14 if ci.stamp(r).date() >= mid_7]
    prev_week = [r for r in recs_14 if ci.stamp(r).date() < mid_7]

    def _stats(items):
        n = len(items)
        if not n:
            return {"n": 0, "gross": 0, "avg_check": 0, "avg_earn": 0, "addons": 0, "addon_pct": 0}
        gross = sum(ci.record_gross(r, catalog) for r in items)
        addons = sum(1 for r in items if _is_addon_visit(r))
        avg_c = round(gross / n)
        return {
            "n": n,
            "gross": gross,
            "avg_check": avg_c,
            "avg_earn": round(avg_c * pct),
            "addons": addons,
            "addon_pct": round((addons / n) * 100),
        }

    st_cur = _stats(cur_week)
    st_prev = _stats(prev_week)

    out = [f"🏆 Ваш личный чек за 7 дней ({mid_7:%d.%m}–{today:%d.%m}) · ставка {rate_pct}%"]
    if st_cur["n"] == 0:
        out.append("За последние 7 дней завершённых визитов пока нет — статистика обновится после закрытия первых записей.")
        return "\n\n".join(out)

    delta_line = ""
    if st_prev["n"] > 0:
        diff = st_cur["avg_check"] - st_prev["avg_check"]
        sign = "+" if diff > 0 else ("−" if diff < 0 else "±")
        delta_line = f" ({sign}{ci.fmt_rub(abs(diff))} к прошлым 7 дням: было {ci.fmt_rub(st_prev['avg_check'])})"

    out.append(
        f"• Средний чек кресла: {ci.fmt_rub(st_cur['avg_check'])}{delta_line}\n"
        f"• Ваш средний доход с гостя: {ci.fmt_rub(st_cur['avg_earn'])} ({st_cur['n']} виз.)\n"
        f"• Конверсия в комплекс / доп. услуги: {st_cur['addon_pct']}% ({st_cur['addons']} из {st_cur['n']} виз.)"
    )

    bench_check = max(st_cur["avg_check"], st_prev["avg_check"])
    upcoming_today = [v for v in visits if not ci.attended(v) and ci.stamp(v) and ci.stamp(v) >= now]
    haircut_price, combo_price = _std_prices_for_master(catalog)
    addon_step = max(500, combo_price - haircut_price)
    addon_earn = round(addon_step * pct)

    if st_prev["avg_check"] > st_cur["avg_check"]:
        gap_total = (st_prev["avg_check"] - st_cur["avg_check"]) * st_cur["n"] + addon_step
        need_addons = max(1, (gap_total + addon_step - 1) // addon_step)
        out.append(
            f"Чтобы побить свой показатель прошлой недели ({ci.fmt_rub(bench_check)}), "
            f"достаточно добавить доп. услугу (бороду, воск или уход) примерно {need_addons} гост. "
            f"— каждая даёт около +{ci.fmt_rub(addon_earn)} лично вам."
        )
    else:
        next_milestone = ((st_cur["avg_check"] // 250) + 1) * 250
        gap_total = max(addon_step, (next_milestone - st_cur["avg_check"]) * (st_cur["n"] + 1))
        need_addons = max(1, (gap_total + addon_step - 1) // addon_step)
        out.append(
            f"Вы идёте выше прошлой недели! До нового личного рекорда среднего чека {ci.fmt_rub(next_milestone)} "
            + (f"достаточно сделать {need_addons} допродаж на сегодняшней смене (впереди ещё {len(upcoming_today)} виз.)."
               if upcoming_today
               else f"осталось всего ~{need_addons} допродаж на ближайшей смене (+{ci.fmt_rub(need_addons * addon_earn)} к вашей ЗП).")
        )
    return "\n\n".join(out)


def _shift_potential(yc, sid, now, day, label, visits, shifts, busy, rows, complete, focus_upsells=False):
    import database
    import pii_crypto

    pct = ci.staff_rate(sid)
    rate_pct = round(pct * 100)
    try:
        catalog = yc.get_services(sid) or []
        if any(isinstance(s, dict) and s.get("error") for s in catalog):
            catalog = []
    except Exception:
        catalog = []

    booked_gross = 0
    for v in visits:
        booked_gross += ci.record_gross(v, catalog)
    booked_earn = round(booked_gross * pct)

    upsell_lines = []
    upsell_extra_min = 0
    upsell_extra_max = 0
    upcoming_visits = [v for v in visits if not ci.attended(v) and ci.stamp(v) and ci.stamp(v) > now]

    for v in upcoming_visits:
        client = v.get("client") or {}
        cid = ci.number(client.get("id"))
        if not cid:
            continue
        atmo = ""
        try:
            if hasattr(database, "get_visit_atmosphere"):
                atmo = database.get_visit_atmosphere(ci.number(v.get("id"))) or ""
        except Exception:
            atmo = ""
        if not atmo:
            raw_c = str(v.get("comment") or "").lower()
            if "[атмосфера: в тишине]" in raw_c:
                atmo = "quiet"
        if atmo == "quiet":
            continue
        key = {"yc_client_id": cid, "phone_hash": pii_crypto.hash_phone(client.get("phone") or "")}
        try:
            wishes = (database.get_client_wishes(**key) or {}).get("wishes", "")
            note = (database.get_master_client_note(sid, **key, fallback_key=f"rec:{v['id']}") or {}).get("note", "")
        except Exception:
            wishes, note = "", ""
        try:
            history = [
                h for h in yc.get_all_client_records(cid, 25, True)
                if _scoped(h, sid) and ci.stamp(h) and ci.real_services(h)
                and ci.number((h.get("client") or {}).get("id")) == cid
                and ci.number(h.get("id")) != ci.number(v.get("id"))
                and ci.attended(h) and ci.stamp(h) < min(now, ci.stamp(v))
            ]
        except Exception:
            history = []
        v_ctx = dict(v, atmosphere=atmo) if atmo else v
        adv = ci.offer(
            v_ctx, history, catalog, shifts, rows, now,
            f"{wishes or ''} {note or ''} {v.get('comment') or ''}",
        )
        if not adv:
            continue
        ex_one = int(adv.get("extra_earn") or 0)
        ex_combo = int(adv.get("combo_extra_earn") or ex_one)
        upsell_extra_min += ex_one
        upsell_extra_max += max(ex_one, ex_combo)
        past_addons = adv.get("past_addons") or []
        if len(past_addons) >= 2:
            addon_desc = ", ".join(f"{a['title']} (+{ci.fmt_rub(a['extra_earn'])})" for a in past_addons[:2])
            gain_str = (
                f"+{ci.fmt_rub(ex_one)}…+{ci.fmt_rub(ex_combo)}"
                if ex_combo > ex_one
                else f"+{ci.fmt_rub(ex_one)}"
            )
            upsell_lines.append(
                f"• {_time(v)} · {_name(v)} — сейчас {ci.fmt_rub(adv['base_gross'])} (тебе {ci.fmt_rub(adv['base_earn'])}). "
                f"Брал ранее: {addon_desc} → потенциал {gain_str}"
            )
        elif len(past_addons) == 1:
            a0 = past_addons[0]
            upsell_lines.append(
                f"• {_time(v)} · {_name(v)} — сейчас {ci.fmt_rub(adv['base_gross'])} (тебе {ci.fmt_rub(adv['base_earn'])}). "
                f"Брал {a0['title'].lower()} → +{ci.fmt_rub(ex_one)} тебе (итого {ci.fmt_rub(adv['total_earn'])})"
            )
        else:
            upsell_lines.append(
                f"• {_time(v)} · {_name(v)} — сейчас {ci.fmt_rub(adv['base_gross'])} (тебе {ci.fmt_rub(adv['base_earn'])}). "
                f"{adv['title']} → +{ci.fmt_rub(ex_one)} тебе (итого {ci.fmt_rub(adv['total_earn'])})"
            )

    current_min = now.hour * 60 + now.minute + int(bool(now.second)) if day == now.date().isoformat() else 0
    free_haircut_slots = 0
    if shifts and complete:
        for a, b in ci.gaps(shifts, busy):
            rem = b - max(a, current_min)
            if rem >= 60:
                free_haircut_slots += rem // 60
    haircut_prices = [
        round(float(s.get("price_min") or 0))
        for s in catalog
        if isinstance(s, dict)
        and re.search(r"мужск.*стриж|стрижк", ci.normalized(s.get("title")))
        and "детск" not in ci.normalized(s.get("title"))
        and float(s.get("price_min") or 0) > 0
    ]
    std_haircut_price = min(haircut_prices) if haircut_prices else 2000
    free_slots_earn = round(std_haircut_price * pct) * free_haircut_slots

    out = [label + f" · ваша ставка {rate_pct}%"]
    if not visits:
        out.append("Активных записей на смену пока нет.")
        if free_haircut_slots > 0:
            out.append(
                f"Свободный резерв смены: до {free_haircut_slots} виз. "
                f"(потенциал около {ci.fmt_rub(free_slots_earn)} вашего дохода при записи)."
            )
        return "\n\n".join(out)

    if not focus_upsells:
        out.append(
            f"По текущим записям ({len(visits)} виз. на {ci.fmt_rub(booked_gross)}): "
            f"ваш базовый доход — {ci.fmt_rub(booked_earn)}."
        )

    if upsell_lines:
        gain_summary = (
            f"+{ci.fmt_rub(upsell_extra_min)}…+{ci.fmt_rub(upsell_extra_max)}"
            if upsell_extra_max > upsell_extra_min
            else f"+{ci.fmt_rub(upsell_extra_max)}"
        )
        out.append(f"Точки роста по гостям ({gain_summary} к вашему доходу):\n" + "\n".join(upsell_lines))
        total_with_upsell = booked_earn + upsell_extra_max
        out.append(f"С допродажами за смену выйдет до {ci.fmt_rub(total_with_upsell)}.")
    else:
        out.append(
            "Подходящих допродаж по предстоящим гостям сейчас нет "
            "(учтены плотность записи, пожелания и режим «В тишине»)."
        )

    if not focus_upsells and free_haircut_slots > 0:
        out.append(
            f"Свободные окна под полную запись: ещё до {free_haircut_slots} слот. "
            f"(+{ci.fmt_rub(free_slots_earn)} при заполнении)."
        )
    return "\n\n".join(out)


_STAFF_SURNAME_PATTERNS = {
    1461615: r"\bмосин\w*\b",
    1461618: r"\bдарм\w*\b",
    1460233: r"\bтретьяков\w*\b",
    1461621: r"\bчурсинов\w*\b",
    3278920: r"\bкиянск\w*\b",
}

_STAFF_FIRSTNAME_PATTERNS = {
    1461615: r"(?<!гостя\s)(?<!гость\s)(?<!клиента\s)(?<!клиент\s)\bстас\w*\b",
    1461618: r"(?<!гостя\s)(?<!гость\s)(?<!клиента\s)(?<!клиент\s)\b(?:алексе\w*|леш\w*)\b",
    1460233: r"(?<!гостя\s)(?<!гость\s)(?<!клиента\s)(?<!клиент\s)\bиль[яиюеё]\w*\b",
    1461621: r"(?<!гостя\s)(?<!гость\s)(?<!клиента\s)(?<!клиент\s)\b(?:максим\w*|макс)\b",
    3278920: r"(?<!гостя\s)(?<!гость\s)(?<!клиента\s)(?<!клиент\s)\b(?:александр\w*|саш\w*)\b",
    6047940: r"\b(?:виктори\w*|админ\w*)\b",
}


def _mentions_other_staff(q: str, sid: int) -> bool:
    for other_sid, pat in _STAFF_SURNAME_PATTERNS.items():
        if other_sid != sid and re.search(pat, q):
            return True
    for other_sid, pat in _STAFF_FIRSTNAME_PATTERNS.items():
        if other_sid != sid and re.search(pat, q):
            return True
    return False


def answer(yc, sid, now, body):
    raw = body.get("question", "")
    if not isinstance(raw, str) or len(raw) > 500:
        raise InvalidRequest()
    q = ci.normalized(raw)
    today = now.date()
    tomorrow = today + timedelta(days=1)
    day = str(body.get("date") or today.isoformat())
    if day not in (today.isoformat(), tomorrow.isoformat()):
        raise InvalidRequest()
    if "завтра" in q:
        day = tomorrow.isoformat()
    elif "сегодня" in q:
        day = today.isoformat()
    selected = ci.number(body.get("record_id"))
    if "record_id" in body and selected <= 0:
        raise InvalidRequest()
    when = re.search(r"(?<!\d)([01]?\d|2[0-3])[:.]([0-5]\d)(?!\d)", q)
    if _mentions_other_staff(q, sid):
        topic = "scope"
    else:
        salon_forbidden = bool(re.search(r"прибыл|телефон|номер|других|чуж|общ[аеиую]|салон|вся база|всех клиент|удали|отмен|перенес|перенос", q))
        if salon_forbidden:
            topic = "scope"
        else:
            topic = next((tag for tag, pattern in (
                ("goal", r"цел[ьиюе]|до\s+цел|поставь\s+цел|план\s+по\s+зп|план\s+на\s+(?:недел|цикл)"),
                ("check_tracker", r"мой\s+(?:средн\w+\s+)?чек|средн\w+\s+чек|конверси|трекер\s+чек|доля\s+доп|статистик\w+\s+чек"),
                ("fill_window", r"закрыть\s+окн|заполнить\s+окн|кем\s+закрыть|кого\s+позвать|остывающ|пуст\w+\s+окн"),
                ("rebook_plan", r"(?:кого|всем|список|план).*перезап|перезапис[ьи]\s*(?:₽|сегодня|завтра|смен)"),
                ("scope", r"позавчера|позавтра|вчера|недел|месяц"),
                ("upsells", r"(?:кому|всем|список|план).*(?:предлож|допрод)|допродаж[иуеа]?\s+(?:на\s+)?(?:сегодня|завтра|смен)"),
                ("potential", r"потенциал|сколько.*заработ|мой заработ|мой доход|заработок|доход.*смен|выруч|зарплат"),
                ("windows", r"окн|окош|свобод|перерыв|пауз"),
                ("repeat", r"перезап|повторн|снова|следующ[аиу].*запис|записать"),
                ("offer", r"предлож|допрод|апс[еэ]|дополн|продать"),
                ("notes", r"пожел|замет|предпоч|учесть"),
                ("history", r"истори|прошл|ранее|когда.*был|последн.*визит"),
                ("next", r"ближайш|следующ|дальше|кто сейчас"),
                ("card", r"карточ|расскаж|информаци|про гост|о гост|про клиент|о клиент"),
                ("list", r"запис|смен|распис|график|сегодня|завтра|гости|кто|клиенты"),
            ) if re.search(pattern, q)), "brief" if not q else "help")
    if when and topic in ("help", "list", "next"):
        topic = "card"
    result = {"date": day, "choices": []}
    if topic == "scope":
        return dict(result, reply="Здесь доступны только ваши визиты на сегодня и завтра. Изменить записи в чате нельзя.")
    if topic == "help":
        return dict(result, reply="Спросите «Моя цель», «Потенциал смены», «Кому предложить допродажи?», «Кого перезаписать?», «Кем закрыть окно?» или «Мой средний чек».")
    # Revalidate even a previously selected visit against the current day's assignments.
    records = yc._records_for_schedule_change(sid, day)
    if not isinstance(records, list) or any(r.get("error") for r in records):
        raise ValueError("records_unavailable")
    rows, busy = [], []
    complete = True
    for record in records:
        if not _scoped(record, sid):
            if ci.active(record) and not (record.get("staff_id") or (record.get("staff") or {}).get("id")):
                complete = False
            continue
        dt, length = ci.stamp(record), ci.duration(record)
        if not dt or dt.date().isoformat() != day:
            complete = False
            continue
        if not length or not ci.number(record.get("id")):
            complete = False
        start = dt.hour * 60 + dt.minute
        busy.append((start, start + length))
        rows.append(dict(record, staff_id=sid))
    visits = sorted((r for r in rows if ci.real_services(r) and ci.number(r.get("id")) > 0), key=ci.stamp)
    shifts = []
    try:
        schedule = yc.get_staff_schedule(sid, day, day)
        if complete:
            shifts = ci.working(schedule, day)
            # Avoid advice when two active records already overlap.
            intervals = sorted(busy)
            if any(b > c for (_, b), (c, _) in zip(intervals, intervals[1:])):
                shifts = []
                complete = False
    except Exception:
        complete = False
    label = ("Сегодня" if day == today.isoformat() else "Завтра") + " · " + day[8:] + "." + day[5:7]
    current = now.hour * 60 + now.minute + int(bool(now.second)) if day == today.isoformat() else 0
    if topic in ("goal", "rebook_plan", "fill_window", "check_tracker"):
        if selected and any(ci.number(v.get("id")) == selected for v in visits):
            result["record_id"] = selected
        cat = []
        try:
            cat = yc.get_services(sid) or []
            if any(isinstance(s, dict) and s.get("error") for s in cat):
                cat = []
        except Exception:
            cat = []
        if topic == "goal":
            text = _goal_reply(yc, sid, now, raw, visits, cat)
        elif topic == "rebook_plan":
            text = _rebook_plan_reply(yc, sid, now, label, visits, cat)
        elif topic == "fill_window":
            text = _fill_window_reply(yc, sid, now, day, label, visits, shifts, busy, complete, cat, result)
        else:
            text = _check_tracker_reply(yc, sid, now, visits, cat)
        return dict(result, reply=text)
    if topic in ("potential", "upsells"):
        if selected and any(ci.number(v.get("id")) == selected for v in visits):
            result["record_id"] = selected
        text = _shift_potential(
            yc, sid, now, day, label, visits, shifts, busy, rows, complete,
            focus_upsells=(topic == "upsells"),
        )
        return dict(result, reply=text)
    if topic == "windows":
        if selected and any(ci.number(v.get("id")) == selected for v in visits):
            result["record_id"] = selected
        free = [f"{ci.clock(max(a,current))}–{ci.clock(b)}" for a,b in ci.gaps(shifts,busy) if b-max(a,current) >= 15]
        text = ("Свободно от 15 мин\n" + "\n".join(free)) if free else "Свободных окон от 15 минут не осталось."
        if not shifts:
            text = "Не удалось подтвердить свободные окна." if not complete or visits else "Рабочие часы не указаны."
        return dict(result, reply=label + "\n" + text)
    if topic == "list":
        result["choices"] = [{"record_id": ci.number(r["id"]), "label": f"{_visit_label(r)} · {_services(r)}"}
                             for r in visits]
        return dict(result, reply=label + ("\nВыберите гостя" if visits else "\nЗаписей нет."))
    if when:
        target = f"{int(when[1]):02d}:{when[2]}"
        visit = next((r for r in visits if _time(r) == target), None)
    elif selected and topic != "next":
        visit = next((r for r in visits if ci.number(r["id"]) == selected), None)
    else:
        visit = next((r for r in visits if not ci.attended(r) and ci.stamp(r) >= now), None)
        if topic == "brief" and complete:
            label += " · записей " + str(len(visits))
    if not visit:
        if when or (selected and topic != "next"):
            return dict(result, reply=label + "\nТакой записи у вас сейчас нет. Проверьте список записей.")
        if not complete and not visits:
            return dict(result, reply=label + "\nНе удалось проверить все записи. Обновите смену.")
        return dict(result, reply=label + ("\nПредстоящих визитов нет." if visits else "\nЗаписей нет."))
    result["record_id"] = ci.number(visit["id"])
    detail = "card" if topic in ("brief", "next") else topic
    lines = [label, f"{_visit_label(visit)}\n{_services(visit)}"]
    lines += _details(yc, sid, now, visit, shifts, rows, detail, result)
    return dict(result, reply="\n\n".join(lines))


# Shared with the existing 45 s YCLIENTS watcher. Keep only identifiers and times,
# never a copy of the guest card, wishes, chat or recommendation.
LEAD_SECONDS = 15 * 60
_due = {}
_log = logging.getLogger(__name__)


def notice_key(sid, rid, start):
    return hashlib.sha256(f"maya:{sid}:{rid}:{start.isoformat()}".encode()).hexdigest()[:32]


def observe(records, barbers, now):
    global _due
    latest = {}
    for r in records:
        if not isinstance(r, dict):
            continue
        start = ci.stamp(r)
        if not start or not 0 < (start - now).total_seconds() <= LEAD_SECONDS:
            continue
        sid = ci.number(r.get("staff_id") or (r.get("staff") or {}).get("id"))
        rid = ci.number(r.get("id"))
        if (sid not in barbers or rid <= 0 or not _scoped(r, sid) or ci.attended(r)
                or not ci.real_services(r) or not ci.number((r.get("client") or {}).get("id"))):
            continue
        if sid not in latest or start < latest[sid][0]:
            latest[sid] = (start, rid, notice_key(sid, rid, start), now + timedelta(seconds=120))
    _due = latest


def has_due():
    return bool(_due)


def _current(sid, now):
    item = _due.get(sid)
    return item if item and now < min(item[0], item[3]) else None


def automatic_reply(yc, sid, now, seen=None):
    item = _current(sid, now)
    if not item or seen == item[2]:
        return {}
    start, rid, key, _ = item
    reply = answer(yc, sid, now, {"date": start.date().isoformat(), "record_id": rid, "question": "Что предложить?"})
    if reply.get("advice_key") != key or _due.get(sid, ())[:3] != item[:3]:
        return {}
    return reply


def _eligible(push_db, sid):
    """Use only live, consented employee sessions, including phone sign-in."""
    import database
    with closing(push_db()) as db:
        rows = db.execute(
            "SELECT telegram_chat_id, endpoint, session_token FROM master_push_subscriptions "
            "WHERE staff_id=? AND session_token IS NOT NULL AND session_token<>''", (sid,)
        ).fetchall()
    endpoints = set()
    for uid, endpoint, token in rows:
        if not uid or not endpoint or not database.has_valid_consent_by_chat_id(uid):
            continue
        with database._db() as db:
            session = db.execute(
                "SELECT staff_id FROM web_sessions w WHERE token=? AND revoked=0 AND expires_at>=? "
                "AND (w.chat_id=? OR (COALESCE(w.chat_id,0)=0 AND w.phone_hash<>'' AND EXISTS "
                "(SELECT 1 FROM clients c WHERE c.phone_hash=w.phone_hash AND c.telegram_chat_id=?)))",
                (token, datetime.now().isoformat(timespec="seconds"), uid, uid),
            ).fetchone()
        if session is None:
            continue
        linked = database.get_master_by_chat_id(uid) or {}
        if linked and not ci.number(linked.get("is_active")):
            continue
        if ci.number(linked.get("yclients_staff_id") or session[0]) == sid:
            endpoints.add(endpoint)
    return endpoints


def _delivery_key(key, endpoint):
    return hashlib.sha256((key + "|" + endpoint).encode()).hexdigest()


def _pending(push_db, sid, key, now):
    endpoints = _eligible(push_db, sid)
    if not endpoints:
        return set()
    with closing(push_db()) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS maya_offer_delivery "
                   "(digest TEXT PRIMARY KEY, expires_at INTEGER NOT NULL)")
        db.execute("DELETE FROM maya_offer_delivery WHERE expires_at < ?", (int(now.timestamp()),))
        return {e for e in endpoints if not db.execute(
            "SELECT 1 FROM maya_offer_delivery WHERE digest=?", (_delivery_key(key, e),)).fetchone()}


def _claim(push_db, key, endpoint, start, release=False):
    digest = _delivery_key(key, endpoint)
    with closing(push_db()) as db, db:
        if release:
            db.execute("DELETE FROM maya_offer_delivery WHERE digest=?", (digest,))
            return False
        return db.execute("INSERT OR IGNORE INTO maya_offer_delivery VALUES (?,?)",
                          (digest, int(start.timestamp()) + 86400)).rowcount == 1


async def deliver(yc, push_db, send_push, clock):
    """Deduplicate per device/appointment/assignee/time across restarts and revalidate before sending."""
    for sid, (start, rid, key, _) in list(_due.items()):
        try:
            if (start - clock()).total_seconds() < 70:
                continue
            pending = await asyncio.to_thread(_pending, push_db, sid, key, clock())
            if not pending:
                continue
            answer_now = await asyncio.to_thread(automatic_reply, yc, sid, clock())
            if answer_now.get("advice_key") != key:
                continue
            for endpoint in pending & await asyncio.to_thread(_eligible, push_db, sid):
                item = _current(sid, clock())
                if not item or item[2] != key or (start - clock()).total_seconds() < 70:
                    break
                if not _claim(push_db, key, endpoint, start):
                    continue
                delivered = 0
                try:
                    delivered = await send_push(
                        {"staff_id": sid}, title="Майя · перед визитом",
                        body="В «Моей смене» есть подсказка к ближайшему визиту.",
                        url="/app/?tab=chat", tag="maya-" + key,
                        data={"event": "maya.offer"}, only_endpoint=endpoint,
                    )
                finally:
                    if not delivered:
                        _claim(push_db, key, endpoint, start, release=True)
        except Exception as exc:
            _log.warning("MAYA offer delivery failed (%s)", type(exc).__name__)
