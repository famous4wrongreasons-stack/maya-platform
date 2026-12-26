"""Advanced CEO intelligence tools: cohort memory & LTV/migration slicing,
multi-factor drop investigation, cash/record anomaly auditing, and price-change
breakeven simulation. Read-only, branch-scoped (503759), zero guest PII on wire.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
import math
import re
from statistics import median

import business_rules as rules
import club_insights as ci
import owner_analytics as reports
import owner_cohort
import owner_tools as core
from owner_analytics import Clarify

DAY = timedelta(days=1)
RUB_DELTA = {
    "type": "number",
    "minimum": -50000,
    "maximum": 50000,
    "description": "Изменение цены в рублях (например 300 или -200).",
}

TOOLS = [
    core._tool(
        "analyze_cohort_slice",
        "Память и глубокий анализ конкретной выборки гостей (деньги, число визитов, средний чек, "
        "переток к другим мастерам) с возможностью сужать группу шаг за шагом («оставь тех, кто был "
        "больше 10 раз», «сколько денег они приносили», «кто из них теперь ходит к Илье»). "
        "Продолжая работу с прошлой группой, сохрани её фильтры из prior_filters и добавь новое условие. "
        "show_list=true дополнительно обновит приватный список гостей в чате без передачи имён в ИИ.",
        {
            "status": {
                "type": "string",
                "enum": list(owner_cohort.STATUSES) + (["other"] if "other" not in owner_cohort.STATUSES else []),
                "description": (
                    "lost — потерянные, risk — в группе риска, booked — с будущей записью, "
                    "active — активные, other — клиенты мастера, чей последний визит был у другого мастера, "
                    "all — любая группа по остальным фильтрам."
                ),
            },
            "staff_code": core.STAFF,
            "relation": {
                "type": "string",
                "enum": list(owner_cohort.RELATIONS),
                "description": "any — был хотя бы раз, primary — основной мастер (>=2 виз. и >50%), last — последний.",
            },
            "min_visits": {
                "type": "integer",
                "minimum": 0,
                "maximum": 9999,
                "description": "Минимум завершённых визитов (для «больше 10 раз» укажи 11; к мастеру если задан staff_code, иначе в салон).",
            },
            "max_visits": {
                "type": "integer",
                "minimum": 0,
                "maximum": 9999,
                "description": "Максимум завершённых визитов (0 — без верхнего порога).",
            },
            "min_days_absent": {
                "type": "integer",
                "minimum": 0,
                "maximum": 20000,
                "description": "Минимум дней без визита и без будущей записи.",
            },
            "max_days_absent": {
                "type": "integer",
                "minimum": 0,
                "maximum": 20000,
                "description": "Максимум дней с последнего визита у выбранного мастера/салона (0 — без порога).",
            },
            "min_spent_rub": {
                "type": "integer",
                "minimum": 0,
                "maximum": 100000000,
                "description": "Минимальная историческая сумма услуг гостя (у выбранного мастера, либо во всём салоне).",
            },
            "switched_to_code": {
                "type": "string",
                "description": "Код другого мастера (М1..М5), к которому перешёл гость (последний визит или будущая запись у него).",
            },
            "top_n": {
                "type": "integer",
                "minimum": 0,
                "maximum": 9999,
                "description": "Оставить только топ N самых частых гостей выборки (0 — вся выборка).",
            },
            "show_list": {
                "type": "boolean",
                "description": "Показать/обновить приватную карточку списка этих гостей в интерфейсе владельца.",
            },
        },
        ["status"],
    ),
    core._tool(
        "investigate_performance_drop",
        "Комплексное расследование причин просадки или роста дохода/выручки салона либо конкретного мастера "
        "(«почему я стал меньше зарабатывать», «из-за чего просадка в этом месяце»). Разом проверяет 6 факторов "
        "за сопоставимые периоды: количество смен и рабочих часов, поток новых и постоянных гостей, средний чек, "
        "математический вклад объёма и чека в рублях, переток клиентов к другим мастерам салона и сколько постоянников "
        "уже записаны вперёд или задержались по циклу. Отделяет доказанные причины от гипотез.",
        {
            **core.PERIOD,
            "compare_to": {
                "type": "string",
                "enum": ["year", "previous"],
                "description": "year — к тем же датам прошлого года, previous — к предыдущему равному интервалу.",
            },
            "staff_code": core.STAFF,
        },
        core.PERIOD,
    ),
    core._tool(
        "audit_cash_and_records",
        "Контроль финансовых расхождений и дисциплины журнала YCLIENTS за период от 1 до 31 дня: "
        "незакрытые записи, отметки об оплате, нулевые чеки, неявки. Отдельные сравнения с исходной ценой "
        "в записи и с текущим прайсом. Обе разницы требуют проверки условий на дату визита. Без имён гостей.",
        {**core.PERIOD, "staff_code": core.STAFF},
        core.PERIOD,
    ),
    core._tool(
        "simulate_price_change",
        "Симулятор изменения цен по реальному потоку визитов салона с учётом точных ставок мастеров "
        "(100% владелец со своих услуг, доли с наёмных мастеров по правилам салона) и расчётом точки безубыточности "
        "(какой максимальный % оттока допустим, чтобы доход владельца не снизился) плюс сценариев чувствительности.",
        {
            "owner_delta_rub": {
                **RUB_DELTA,
                "description": "На сколько ₽ изменить цену услуги у владельца (например 300).",
            },
            "team_delta_rub": {
                **RUB_DELTA,
                "description": "На сколько ₽ изменить цену услуги у остальных мастеров команды (например 200).",
            },
            "staff_code": {
                "type": "string",
                "description": "Код одного мастера (М1..М5), если изменение задано конкретно ему через staff_delta_rub.",
            },
            "staff_delta_rub": {
                **RUB_DELTA,
                "description": "Изменение цены в ₽ для выбранного staff_code.",
            },
            "service_scope": {
                "type": "string",
                "enum": ["haircut", "beard", "all_services"],
                "description": "haircut — стрижки и комплексы со стрижкой (по умолчанию), beard — борода/бритьё, all_services — все услуги.",
            },
            "baseline_days": {
                "type": "integer",
                "minimum": 7,
                "maximum": 90,
                "description": "За сколько последних полных дней брать реальную базу визитов (по умолчанию 30).",
            },
        },
    ),
]

_SCHEMAS = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}


def _pct(part, whole):
    return round(100.0 * part / whole, 1) if whole else None


def _change_pct(old, new):
    if not old:
        return None
    return round(100.0 * (new - old) / old, 1)


def _code_to_sid(code, labels):
    if code is None:
        return 0
    norm = str(code).strip().upper().replace("M", "М")
    for sid, label in labels.items():
        if label == norm:
            return sid
    raise Clarify("Уточни мастера.")


def _paid_rub_for_event(event, data):
    key = str(event[0])
    receipt = (data.get("receipts") or {}).get(key)
    if receipt is not None and core._number(receipt[0]) is not None:
        return round(receipt[0] / 100.0, 2)
    if (data.get("payments") or {}).get(key) == 1:
        return core._number(event[6]) or 0
    return None


def _analyze_cohort_slice(d, labels, limit, args):
    if d.data.get("branch", ci.BRANCH) != ci.BRANCH:
        raise ValueError("wrong_branch")
    status = args.get("status", "all")
    allowed_statuses = set(owner_cohort.STATUSES) | {"other"}
    if status not in allowed_statuses:
        raise Clarify("Уточни статус группы гостей.")
    sid = _code_to_sid(args.get("staff_code"), labels) if args.get("staff_code") else 0
    switched_sid = _code_to_sid(args.get("switched_to_code"), labels) if args.get("switched_to_code") else 0
    relation = args.get("relation", "any")
    if relation not in owner_cohort.RELATIONS:
        raise Clarify("Уточни связь гостя с мастером.")
    if (relation != "any" or status == "other") and not sid:
        raise Clarify("Уточни, чьих именно гостей фильтровать (код мастера).")
    if switched_sid and sid and switched_sid == sid:
        raise Clarify("Мастер перехода совпадает с выбранным мастером. Укажи другого мастера.")

    min_visits = int(args.get("min_visits") or 0)
    max_visits = int(args.get("max_visits") or 0)
    min_days = int(args.get("min_days_absent") or 0)
    max_days = int(args.get("max_days_absent") or 0)
    min_spent = int(args.get("min_spent_rub") or 0)
    top_n = int(args.get("top_n") or 0)
    if max_visits and min_visits and max_visits < min_visits:
        raise Clarify("Верхний порог визитов меньше нижнего.")
    if max_days and min_days and max_days < min_days:
        raise Clarify("Верхний порог дней меньше нижнего.")

    params = {
        "status": status,
        "staff_id": sid,
        "relation": relation,
        "min_days": min_days,
        "max_days": max_days,
        "min_visits": min_visits,
        "max_visits": max_visits,
        "min_spent": min_spent,
        "switched_to": switched_sid,
    }
    rank = bool(top_n or min_visits)
    matches = d._matches(params, limit, rank, d.people.values())
    total_before_top = len(matches)
    if top_n:
        matches = matches[:top_n]

    salon_visits = 0
    master_visits = 0
    salon_rub = 0
    master_rub = 0
    paid_confirmed_rub = 0.0
    unconfirmed_events = 0
    per_guest_rub = []
    booked_ahead = 0
    switched_total = 0
    switched_by_master = defaultdict(lambda: {"guests_count": 0, "past_master_services_rub": 0})

    for p, g in matches:
        past = g["past"]
        here = [r for r in past if r[2] == sid] if sid else past
        s_rub = sum(r[6] for r in past)
        m_rub = sum(r[6] for r in here)
        salon_visits += len(past)
        master_visits += len(here)
        salon_rub += s_rub
        master_rub += m_rub
        per_guest_rub.append(m_rub if sid else s_rub)
        for ev in here:
            paid = _paid_rub_for_event(ev, d.data)
            if paid is None:
                unconfirmed_events += 1
            else:
                paid_confirmed_rub += paid
        if g["future"]:
            booked_ahead += 1
        if sid:
            new_sid = 0
            if g["future"] and g["future"][-1][2] != sid:
                new_sid = g["future"][-1][2]
            elif past and past[0][2] != sid and here and here[0][3] < past[0][3]:
                new_sid = past[0][2]
            if new_sid and new_sid in labels:
                switched_total += 1
                bucket = switched_by_master[labels[new_sid]]
                bucket["guests_count"] += 1
                bucket["past_master_services_rub"] += m_rub

    count = len(matches)
    focus_visits = master_visits if sid else salon_visits
    focus_rub = master_rub if sid else salon_rub
    out = {
        "guests_count": count,
        "cohort_total_before_top": total_before_top,
        "salon_visits_count": salon_visits,
        "salon_services_rub": salon_rub,
        "avg_visit_ticket_rub": round(focus_rub / focus_visits) if focus_visits else None,
        "mean_guest_services_rub": round(focus_rub / count) if count else None,
        "median_guest_services_rub": round(median(per_guest_rub)) if per_guest_rub else None,
        "confirmed_paid_services_rub": round(paid_confirmed_rub, 2) if focus_visits else 0,
        "unconfirmed_payment_visits_count": unconfirmed_events,
        "booked_ahead_guests_count": booked_ahead,
    }
    if sid:
        out["staff_code"] = labels[sid]
        out["master_visits_count"] = master_visits
        out["master_services_rub"] = master_rub
        out["switched_out_guests_count"] = switched_total
        out["switched_by_master"] = dict(sorted(switched_by_master.items()))
    if switched_sid:
        out["switched_to_code"] = labels[switched_sid]

    if args.get("show_list") is True:
        out["_directory_request"] = {
            "cohort": True,
            "context_status": status,
            "context_staff": sid,
            "context_rank": rank,
            "context_count": 0,
            "top_visits": top_n,
            "context_filters": {
                "relation": relation,
                "min_days": min_days,
                "max_days": max_days,
                "min_visits": min_visits,
                "max_visits": max_visits,
                "min_spent": min_spent,
                "switched_to": switched_sid,
            },
        }
    return out


def _window_events(d, lo, hi, cutoff_hm, sid=0):
    lo_s, hi_s = str(lo), str(hi)
    events = []
    for ev in d.data.get("events") or []:
        rid, cid, esid, when, done, mins, rub = ev
        if not done:
            continue
        day_s = when[:10]
        if not (lo_s <= day_s <= hi_s):
            continue
        if cutoff_hm and day_s == hi_s and when[11:16] > cutoff_hm:
            continue
        if sid and esid != sid:
            continue
        events.append(ev)
    return events


def _summarize_window(d, events, lo, hi):
    known = {int(cid): ci._group_key(int(cid), card) for cid, card in (d.data.get("contacts") or {}).items()}
    first_day = {}
    for identity, g in d.people.items():
        if g["past"]:
            first_day[identity] = g["past"][-1][3][:10]

    guests = set()
    new_guests = set()
    ret_guests = set()
    active_days = set()
    services_rub = 0
    busy_minutes = 0
    lo_s, hi_s = str(lo), str(hi)
    for _, cid, _, when, _, mins, rub in events:
        services_rub += rub
        busy_minutes += max(0, mins or 0)
        active_days.add(when[:10])
        ident = known.get(cid)
        if ident is not None:
            guests.add(ident)
            fday = first_day.get(ident)
            if fday and lo_s <= fday <= hi_s:
                new_guests.add(ident)
            else:
                ret_guests.add(ident)
    v_count = len(events)
    return {
        "start_date": lo_s,
        "end_date": hi_s,
        "visits_count": v_count,
        "unique_guests_count": len(guests),
        "new_guests_count": len(new_guests),
        "returning_guests_count": len(ret_guests),
        "active_visit_days": len(active_days),
        "booked_hours": round(busy_minutes / 60.0, 1),
        "services_rub": services_rub,
        "avg_ticket_rub": round(services_rub / v_count) if v_count else 0,
    }, guests


def _schedule_totals(yc, sids, lo, hi):
    if yc is None or not hasattr(yc, "get_staff_schedule") or (hi - lo).days >= 31:
        return None
    shift_days = 0
    work_minutes = 0
    days = [str(lo + i * DAY) for i in range((hi - lo).days + 1)]
    for sid in sids:
        spans = core._schedule(yc, sid, lo, hi)
        if not spans or any(day not in spans for day in days):
            return None
        for day in days:
            intervals = spans.get(day) or []
            if intervals:
                shift_days += 1
                work_minutes += sum(b - a for a, b in intervals)
    return {
        "open_shifts_count": shift_days,
        "open_work_hours": round(work_minutes / 60.0, 1),
    }


def _investigate_performance_drop(yc, d, labels, limit, args):
    lo2, hi2 = reports.report_range(args["start_date"], args["end_date"], d.day)
    compare_to = args.get("compare_to") or ("year" if (hi2 - lo2).days >= 14 or lo2.day == 1 else "previous")
    if compare_to not in ("year", "previous"):
        raise Clarify("Уточни базу сравнения: year или previous.")
    sid = _code_to_sid(args.get("staff_code"), labels) if args.get("staff_code") else 0
    span_days = (hi2 - lo2).days + 1
    if compare_to == "year":
        lo1 = reports.dates_back(lo2, 1)
        hi1 = reports.dates_back(hi2, 1)
    else:
        hi1 = lo2 - DAY
        lo1 = hi1 - timedelta(days=span_days - 1)

    cutoff_hm = d.now.strftime("%H:%M") if hi2 == d.day else None
    all_done = [e for e in (d.data.get("events") or []) if e[4]]
    earliest_done = min((e[3][:10] for e in all_done), default=None)
    history_incomplete = bool(earliest_done and earliest_done > str(lo1))

    ev1 = _window_events(d, lo1, hi1, cutoff_hm, sid)
    ev2 = _window_events(d, lo2, hi2, cutoff_hm, sid)
    sum1, guests1 = _summarize_window(d, ev1, lo1, hi1)
    sum2, guests2 = _summarize_window(d, ev2, lo2, hi2)

    target_sids = [sid] if sid else list(labels.keys())
    sched1 = _schedule_totals(yc, target_sids, lo1, hi1)
    sched2 = _schedule_totals(yc, target_sids, lo2, hi2)
    if sched1 and sched2:
        sum1.update(sched1)
        sum2.update(sched2)

    # Financial / take-home comparison when <=31 days and ledger available
    cash_comparison = None
    if yc is not None and (hi2 - lo2).days < 31 and not history_incomplete:
        try:
            from club_api import calculate_period_finance
            fin1 = calculate_period_finance(yc, str(lo1), str(hi1), now_dt=d.now)
            fin2 = calculate_period_finance(yc, str(lo2), str(hi2), now_dt=d.now)
            if sid:
                r1 = (fin1.get("by_staff_id") or {}).get(sid) or {}
                r2 = (fin2.get("by_staff_id") or {}).get(sid) or {}
                take_key = "gross" if sid == rules.OWNER_STAFF_ID else "salary"
                t1, t2 = core._number(r1.get(take_key)), core._number(r2.get(take_key))
                if t1 is not None and t2 is not None:
                    cash_comparison = {
                        "previous_paid_services_rub": core._number(r1.get("gross")),
                        "current_paid_services_rub": core._number(r2.get("gross")),
                        "previous_master_take_rub": t1,
                        "current_master_take_rub": t2,
                        "master_take_delta_rub": round(t2 - t1, 2),
                        "master_take_change_pct": _change_pct(t1, t2),
                    }
            else:
                c1, c2 = core._number(fin1.get("total_revenue")), core._number(fin2.get("total_revenue"))
                if c1 is not None and c2 is not None:
                    cash_comparison = {
                        "previous_cash_revenue_rub": c1,
                        "current_cash_revenue_rub": c2,
                        "cash_delta_rub": round(c2 - c1, 2),
                        "cash_change_pct": _change_pct(c1, c2),
                    }
        except Exception:
            cash_comparison = None

    # Decompose service revenue change into visit volume effect vs average ticket effect
    v1, v2 = sum1["visits_count"], sum2["visits_count"]
    g1, g2 = sum1["services_rub"], sum2["services_rub"]
    avg1 = (g1 / v1) if v1 else (g2 / v2 if v2 else 0.0)
    total_delta_rub = g2 - g1
    volume_effect_rub = round((v2 - v1) * avg1) if (v1 or v2) else 0
    ticket_effect_rub = total_delta_rub - volume_effect_rub

    # Fate of prior cohort guests (guests from period 1 who did not visit this master/salon in period 2)
    missing_guests = guests1 - guests2
    booked_ahead = 0
    switched_in_period = 0
    switched_by_colleague = Counter()
    in_risk = 0
    lost_long = 0
    active_recent = 0

    salon_ev2_by_guest = defaultdict(list)
    known_map = {int(cid): ci._group_key(int(cid), card) for cid, card in (d.data.get("contacts") or {}).items()}
    for ev in _window_events(d, lo2, hi2, cutoff_hm, 0):
        ident = known_map.get(ev[1])
        if ident is not None:
            salon_ev2_by_guest[ident].append(ev)

    for ident in missing_guests:
        g = d.people.get(ident)
        if not g:
            continue
        if sid and salon_ev2_by_guest.get(ident):
            other_evs = [e for e in salon_ev2_by_guest[ident] if e[2] != sid and e[2] in labels]
            if other_evs:
                switched_in_period += 1
                switched_by_colleague[labels[other_evs[0][2]]] += 1
                continue
        if g["future"]:
            if not sid or g["future"][-1][2] == sid:
                booked_ahead += 1
                continue
            elif g["future"][-1][2] in labels:
                switched_in_period += 1
                switched_by_colleague[labels[g["future"][-1][2]]] += 1
                continue
        last_ev = g["past"][0] if g["past"] else None
        if not last_ev:
            continue
        age = (d.day - date.fromisoformat(last_ev[3][:10])).days
        if age >= limit:
            lost_long += 1
        elif age >= 30:
            in_risk += 1
        else:
            active_recent += 1

    drivers = []
    if sched1 and sched2 and sched1["open_work_hours"] != sched2["open_work_hours"]:
        drivers.append("open_work_hours_changed")
    elif sum1["active_visit_days"] != sum2["active_visit_days"]:
        drivers.append("active_working_days_changed")
    if v2 != v1:
        drivers.append("visits_volume_changed")
    if sum2["new_guests_count"] < sum1["new_guests_count"]:
        drivers.append("new_guests_inflow_dropped")
    if sum2["returning_guests_count"] < sum1["returning_guests_count"]:
        drivers.append("returning_guests_dropped")
    if abs(ticket_effect_rub) >= max(1000, abs(total_delta_rub) * 0.15):
        drivers.append("average_ticket_shifted")
    if sid and switched_in_period > 0:
        drivers.append("guests_visited_other_barbers_in_salon")
    if booked_ahead > 0:
        drivers.append("regulars_booked_for_upcoming_days")

    return {
        "scope": labels[sid] if sid else "salon",
        "compare_to": compare_to,
        "cutoff_msk": cutoff_hm,
        "baseline_history_incomplete": history_incomplete,
        "previous_period": sum1,
        "current_period": sum2,
        "deltas": {
            "visits_delta_count": v2 - v1,
            "visits_change_pct": None if history_incomplete else _change_pct(v1, v2),
            "unique_guests_delta_count": sum2["unique_guests_count"] - sum1["unique_guests_count"],
            "new_guests_delta_count": sum2["new_guests_count"] - sum1["new_guests_count"],
            "returning_guests_delta_count": sum2["returning_guests_count"] - sum1["returning_guests_count"],
            "services_delta_rub": total_delta_rub,
            "services_change_pct": None if history_incomplete else _change_pct(g1, g2),
            "avg_ticket_delta_rub": sum2["avg_ticket_rub"] - sum1["avg_ticket_rub"],
            "avg_ticket_change_pct": None if history_incomplete else _change_pct(sum1["avg_ticket_rub"], sum2["avg_ticket_rub"]),
            "work_hours_delta": (
                round(sched2["open_work_hours"] - sched1["open_work_hours"], 1)
                if (sched1 and sched2)
                else None
            ),
        },
        "revenue_decomposition": {
            "total_services_delta_rub": total_delta_rub,
            "visits_volume_effect_rub": volume_effect_rub,
            "avg_ticket_effect_rub": ticket_effect_rub,
        },
        "cash_and_take_home": cash_comparison,
        "prior_cohort_followup": {
            "prior_unique_guests_count": len(guests1),
            "returned_in_current_count": len(guests1 & guests2),
            "not_in_current_count": len(missing_guests),
            "booked_ahead_count": booked_ahead,
            "visited_colleague_count": switched_in_period if sid else 0,
            "visited_colleague_by_master": dict(sorted(switched_by_colleague.items())) if sid else {},
            "waiting_30_to_limit_days_count": in_risk,
            "absent_over_limit_days_count": lost_long,
            "visited_recently_outside_window_count": active_recent,
        },
        "confirmed_drivers": drivers,
        "unconfirmed_hypotheses_note": (
            "Причины из confirmed_drivers доказаны записями YCLIENTS. Внешний спрос, погоду и активность конкурентов "
            "подавай только как гипотезы для проверки."
        ),
    }


def _audit_cash_and_records(yc, d, labels, args):
    if yc is None:
        raise Clarify("Для ревизии кассы и записей требуется подключение к YCLIENTS.")
    lo, hi = reports.report_range(args["start_date"], args["end_date"], d.day)
    if (hi - lo).days >= 31:
        raise Clarify("Для детальной ревизии кассы и записей выбери период до 31 дня.")
    sid_filter = _code_to_sid(args.get("staff_code"), labels) if args.get("staff_code") else 0

    from club_api import calculate_period_finance
    import advisor_operations as ops

    source = ops._LedgerSource(yc)
    fin = calculate_period_finance(source, str(lo), str(hi), now_dt=d.now)
    records = fin.get("records_in_window")
    if records is None:
        records = list(ci._pages(yc, str(lo), str(hi)))

    # Load minimum catalog prices per master & normalized service title
    catalog_min = defaultdict(dict)
    for sid in ([sid_filter] if sid_filter else list(labels.keys())):
        try:
            svcs = yc.get_services(sid) or []
            for s in svcs:
                if isinstance(s, dict) and s.get("title"):
                    pmin = core._number(s.get("price_min"))
                    if pmin and pmin > 0:
                        title = ci.normalized(s["title"])
                        catalog_min[sid][title] = min(catalog_min[sid].get(title, pmin), round(float(pmin), 2))
        except Exception:
            pass

    unclosed = []
    unpaid_attended = []
    zero_attended = []
    below_catalog = []
    below_by_master = defaultdict(lambda: {"records_count": 0, "discount_rub": 0.0})
    recorded = defaultdict(lambda: {"records_count": 0, "difference_rub": 0.0})
    visited_lines = original_lines = current_lines = 0
    no_shows_count = 0
    no_shows_rub = 0.0

    for row in records:
        sid = core._staff_id(row)
        if sid_filter and sid != sid_filter:
            continue
        code = labels.get(sid, "other")
        svcs = ci.real_services(row)
        if not svcs:
            continue
        stamp = ci.stamp(row)
        if not stamp or not (lo <= stamp.date() <= hi):
            continue
        expected_rub = round(sum(max(0.0, float(s.get("cost") or 0)) for s in svcs), 2)
        first_cost_rub = round(
            sum(max(0.0, float(s.get("first_cost") or s.get("cost") or 0)) for s in svcs), 2
        )

        # No-shows / deleted
        if not ci.active(row):
            no_shows_count += 1
            no_shows_rub += expected_rub or first_cost_rub
            continue

        end_dt = stamp + timedelta(minutes=ci.duration(row))
        when_label = stamp.strftime("%Y-%m-%d %H:%M")

        if ci.attended(row):
            if expected_rub <= 0:
                zero_attended.append({"slot_msk": when_label, "staff_code": code, "first_price_rub": first_cost_rub})
            elif row.get("paid_full") in (0, "0"):
                unpaid_attended.append({"slot_msk": when_label, "staff_code": code, "expected_rub": expected_rub})

            # Two independent comparisons. A current unit price cannot stand in
            # for the original cost or establish a manual discount or debt.
            rec_discount = 0.0
            rec_difference = 0.0
            rec_cat = 0.0
            rec_charged = 0.0
            for s in svcs:
                visited_lines += 1
                if s.get("cost") in (None, ""):
                    continue
                title_norm = ci.normalized(s.get("title"))
                charged = round(max(0.0, float(s.get("cost") or 0)), 2)
                fc = round(max(0.0, float(s.get("first_cost") or 0)), 2)
                if fc > 0:
                    original_lines += 1
                    rec_difference += max(0, fc - charged)
                if ci.number(s.get("amount", 1)) != 1:
                    continue
                cmin = catalog_min.get(sid, {}).get(title_norm, 0.0)
                if cmin > 0:
                    current_lines += 1
                if cmin > charged:
                    rec_discount += cmin - charged
                    rec_cat += cmin
                    rec_charged += charged
            if round(rec_difference, 2) > 0:
                recorded[code]["records_count"] += 1
                recorded[code]["difference_rub"] = round(recorded[code]["difference_rub"] + rec_difference, 2)
            if round(rec_discount, 2) > 0:
                rec_discount = round(rec_discount, 2)
                below_by_master[code]["records_count"] += 1
                below_by_master[code]["discount_rub"] = round(
                    below_by_master[code]["discount_rub"] + rec_discount, 2
                )
                below_catalog.append({
                    "slot_msk": when_label,
                    "staff_code": code,
                    "catalog_price_rub": round(rec_cat, 2),
                    "charged_price_rub": round(rec_charged, 2),
                    "discount_rub": rec_discount,
                })
        elif end_dt <= d.now:
            unclosed.append({"slot_msk": when_label, "staff_code": code, "expected_rub": expected_rub})

    below_catalog.sort(key=lambda r: r["discount_rub"], reverse=True)
    return {
        "start_date": str(lo),
        "end_date": str(hi),
        "staff_code": args.get("staff_code"),
        "cash_total_revenue_rub": core._number(fin.get("total_revenue")),
        "cash_service_revenue_rub": core._number(fin.get("service_revenue")),
        "unassigned_service_revenue_rub": core._number(fin.get("unassigned_service_gross")) or 0,
        "service_ledger_issue": bool(fin.get("service_issue")),
        "unclosed_overdue_count": len(unclosed),
        "unclosed_overdue_services_rub": round(sum(x["expected_rub"] for x in unclosed), 2),
        "unclosed_examples": unclosed[:10],
        "unpaid_attended_count": len(unpaid_attended),
        "unpaid_attended_services_rub": round(sum(x["expected_rub"] for x in unpaid_attended), 2),
        "unpaid_examples": unpaid_attended[:10],
        "zero_check_attended_count": len(zero_attended),
        "zero_check_examples": zero_attended[:10],
        "visited_service_lines": visited_lines,
        "record_price_lines": original_lines,
        "record_price_difference_rub": (round(sum(x["difference_rub"] for x in recorded.values()), 2)
                                        if original_lines else None),
        "record_price_by_master": dict(sorted(recorded.items())),
        "record_price_basis": "Снижения от исходной цены в записи, причины требуют проверки.",
        "catalog_as_of": str(d.day),
        "catalog_price_lines": current_lines,
        "catalog_basis": "Сравнение с сегодняшним прайсом, только сопоставимые единичные услуги.",
        "price_caveat": "Сравнения пересекаются. Их нельзя складывать или считать потерями и долгами.",
        "below_catalog_records_count": len(below_catalog) if current_lines else None,
        "below_catalog_discount_rub": (round(sum(x["discount_rub"] for x in below_catalog), 2)
                                       if current_lines else None),
        "below_catalog_by_master": dict(sorted(below_by_master.items())),
        "below_catalog_top_examples": below_catalog[:10],
        "no_shows_or_deleted_count": no_shows_count,
        "no_shows_expected_rub": round(no_shows_rub, 2),
        "note": (
            "Скидки и нулевые чеки могут включать оплату сертификатом, абонементом или бонусами — "
            "слоты slot_msk указаны для точечной сверки в сетке YCLIENTS без передачи имён гостей."
        ),
    }


def _matches_scope(title_norm, scope):
    if scope == "all_services":
        return True
    if scope == "beard":
        return bool(re.search(r"бород|брить|усы|королев", title_norm))
    # haircut (default): haircuts & haircut complexes
    return bool(re.search(r"стриж|комплекс|фейд|кроп|окантов|папа|отец", title_norm))


def _owner_share_rate(sid):
    if int(sid) == int(rules.OWNER_STAFF_ID):
        return 1.0
    master_rate = float(rules.salary_percent(int(sid)))
    return round(max(0.0, 1.0 - master_rate), 4)


def _simulate_price_change(yc, d, labels, args):
    owner_delta = float(args.get("owner_delta_rub") or 0.0)
    team_delta = float(args.get("team_delta_rub") or 0.0)
    target_sid = _code_to_sid(args.get("staff_code"), labels) if args.get("staff_code") else 0
    staff_delta = args.get("staff_delta_rub")
    if target_sid and staff_delta is None and owner_delta == 0 and team_delta == 0:
        raise Clarify("Укажи, на сколько рублей изменить цену (staff_delta_rub, owner_delta_rub или team_delta_rub).")
    if not target_sid and owner_delta == 0 and team_delta == 0:
        raise Clarify("Укажи ненулевое изменение цены в рублях.")

    scope = args.get("service_scope") or "haircut"
    if scope not in ("haircut", "beard", "all_services"):
        raise Clarify("Уточни категорию услуг: haircut, beard или all_services.")
    days = int(args.get("baseline_days") or 30)
    if not 7 <= days <= 90:
        raise Clarify("Базовый период для симуляции — от 7 до 90 полных дней.")

    hi = d.day - DAY
    lo = hi - timedelta(days=days - 1)
    lo_s, hi_s = str(lo), str(hi)

    def delta_for_sid(sid):
        if target_sid:
            if sid == target_sid:
                return float(staff_delta if staff_delta is not None else (owner_delta if sid == rules.OWNER_STAFF_ID else team_delta))
            return float(owner_delta if sid == rules.OWNER_STAFF_ID else team_delta) if staff_delta is not None else 0.0
        return owner_delta if int(sid) == int(rules.OWNER_STAFF_ID) else team_delta

    # Collect matching completed service items per master
    items_by_sid = defaultdict(list)
    used_live_pages = False
    if yc is not None and hasattr(yc, "_get"):
        try:
            for row in ci._pages(yc, lo_s, hi_s):
                if not ci.attended(row):
                    continue
                sid = core._staff_id(row)
                if sid not in labels:
                    continue
                for s in ci.real_services(row):
                    if _matches_scope(ci.normalized(s.get("title")), scope):
                        cost = float(s.get("cost") or 0.0)
                        if cost > 0:
                            items_by_sid[sid].append(cost)
            used_live_pages = True
        except Exception:
            items_by_sid.clear()
            used_live_pages = False

    if not used_live_pages:
        # Fallback to materialized visit snapshot when offline / in synthetic tests
        for _, _, sid, when, done, _, rub in d.data.get("events") or []:
            if done and lo_s <= when[:10] <= hi_s and sid in labels and rub > 0:
                items_by_sid[sid].append(float(rub))

    total_items = sum(len(v) for v in items_by_sid.values())
    if not total_items:
        raise Clarify("За выбранный базовый период нет завершённых услуг для расчёта сценария.")

    base_rev = 0.0
    base_owner = 0.0
    zero_rev = 0.0
    zero_owner = 0.0
    changed_items = 0
    by_master = {}

    for sid, code in labels.items():
        prices = items_by_sid.get(sid) or []
        if not prices:
            continue
        delta = delta_for_sid(sid)
        share = _owner_share_rate(sid)
        m_base_rev = sum(prices)
        m_new_prices = [max(0.0, p + delta) for p in prices]
        m_new_rev = sum(m_new_prices)
        m_base_owner = m_base_rev * share
        m_new_owner = m_new_rev * share
        base_rev += m_base_rev
        base_owner += m_base_owner
        zero_rev += m_new_rev
        zero_owner += m_new_owner
        if abs(delta) > 1e-7:
            changed_items += len(prices)
        by_master[code] = {
            "services_count": len(prices),
            "avg_current_price_rub": round(m_base_rev / len(prices)),
            "price_delta_rub": round(delta, 2),
            "owner_share_pct": round(share * 100, 1),
            "baseline_services_rub": round(m_base_rev, 2),
            "projected_zero_churn_services_rub": round(m_new_rev, 2),
            "baseline_owner_take_rub": round(m_base_owner, 2),
            "projected_zero_churn_owner_take_rub": round(m_new_owner, 2),
            "owner_gain_zero_churn_rub": round(m_new_owner - m_base_owner, 2),
        }

    # Breakeven churn % applied uniformly across affected masters (where delta != 0)
    affected_base_owner = 0.0
    affected_new_owner = 0.0
    for sid in labels:
        prices = items_by_sid.get(sid) or []
        delta = delta_for_sid(sid)
        if prices and abs(delta) > 1e-7:
            share = _owner_share_rate(sid)
            affected_base_owner += sum(prices) * share
            affected_new_owner += sum(max(0.0, p + delta) for p in prices) * share

    breakeven_churn_pct = None
    breakeven_lost_visits = None
    if affected_new_owner > affected_base_owner and affected_new_owner > 0:
        churn_ratio = 1.0 - (affected_base_owner / affected_new_owner)
        breakeven_churn_pct = round(churn_ratio * 100.0, 1)
        breakeven_lost_visits = int(math.floor(changed_items * churn_ratio))

    unaffected_rev = zero_rev - sum(
        sum(max(0.0, p + delta_for_sid(sid)) for p in (items_by_sid.get(sid) or []))
        for sid in labels if abs(delta_for_sid(sid)) > 1e-7
    )
    unaffected_owner = zero_owner - affected_new_owner
    affected_new_rev = zero_rev - unaffected_rev

    scenarios = []
    for churn_pct in (0, 5, 10, 15):
        keep = 1.0 - churn_pct / 100.0
        s_rev = round(unaffected_rev + affected_new_rev * keep, 2)
        s_owner = round(unaffected_owner + affected_new_owner * keep, 2)
        scenarios.append({
            "assumed_churn_pct": churn_pct,
            "projected_services_rub": s_rev,
            "services_delta_rub": round(s_rev - base_rev, 2),
            "services_change_pct": _change_pct(base_rev, s_rev),
            "projected_owner_take_rub": s_owner,
            "owner_take_delta_rub": round(s_owner - base_owner, 2),
            "owner_take_change_pct": _change_pct(base_owner, s_owner),
        })

    return {
        "baseline_start_date": lo_s,
        "baseline_end_date": hi_s,
        "baseline_days": days,
        "service_scope": scope,
        "total_services_count": total_items,
        "affected_services_count": changed_items,
        "baseline_services_rub": round(base_rev, 2),
        "baseline_owner_take_rub": round(base_owner, 2),
        "zero_churn_services_rub": round(zero_rev, 2),
        "zero_churn_services_gain_rub": round(zero_rev - base_rev, 2),
        "zero_churn_owner_take_rub": round(zero_owner, 2),
        "zero_churn_owner_gain_rub": round(zero_owner - base_owner, 2),
        "breakeven_max_churn_pct": breakeven_churn_pct,
        "breakeven_max_lost_visits": breakeven_lost_visits,
        "by_master": by_master,
        "sensitivity_scenarios": scenarios,
        "note": (
            "Доли владельца рассчитаны по реальным ставкам мастеров (до вычета смен админов, аренды и налогов). "
            "Проценты оттока в sensitivity_scenarios — сценарии чувствительности, а не прогноз; твёрдый ориентир — "
            "порог безубыточности breakeven_max_churn_pct."
        ),
    }


def execute(name, args, *, yc, d, labels, limit, price_cache=None):
    if name not in _SCHEMAS or not isinstance(args, dict):
        raise Clarify("Проверь инструмент расчёта.")
    if name == "analyze_cohort_slice":
        return _analyze_cohort_slice(d, labels, limit, args)
    if name == "investigate_performance_drop":
        return _investigate_performance_drop(yc, d, labels, limit, args)
    if name == "audit_cash_and_records":
        return _audit_cash_and_records(yc, d, labels, args)
    if name == "simulate_price_change":
        return _simulate_price_change(yc, d, labels, args)
    raise Clarify("Неизвестный инструмент аналитики.")
