"""Read-only, branch-scoped tools for the authenticated MAYA CEO dialogue.

Expose only allowlisted aggregate fields. Never serialize YCLIENTS rows, database
rows, exception messages, session keys or identities into tool responses.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
import math
import re

import club_insights as ci
import owner_analytics as reports
import owner_prices
from owner_analytics import Clarify

DAY = timedelta(days=1)
DATE = {"type": "string", "description": "Дата YYYY-MM-DD, включительно, Москва"}
PERIOD = {"start_date": DATE, "end_date": DATE}
STAFF = {"type": "string", "description": "Код из списка мастеров, например М1. Для всего салона пропусти."}


def _tool(name, description, fields=None, required=()):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": fields or {},
                       "required": list(required), "additionalProperties": False}}}


TOOLS = [
    _tool("get_finance_report",
          "Касса в рублях за 1–31 день: выручка и её состав, начисления мастерам, остаток до других расходов. "
          "Для сравнения вызови дважды. С кодом мастера — только его услуги и начисления.",
          {**PERIOD, "include_payroll": {"type": "boolean", "description": "По умолчанию true"},
           "staff_code": STAFF}, PERIOD),
    _tool("compare_visit_metrics",
          "Состоявшиеся визиты, сумма услуг, средний чек и клиенты. Для рейтинга по числу клиентов "
          "укажи group_by_master=true и metric=guests. Лидеры в current.guest_leaders. "
          "Считай людей по unique_guests, а посещения по visits. "
          "Укажи даты основного периода. year — год к году, previous — непосредственно предшествующий "
          "равный интервал (по умолчанию). На сегодня у обоих одинаковое время среза. Это не касса.",
          {**PERIOD, "compare_to": {"type": "string", "enum": ["previous", "year"]},
           "group_by_master": {"type": "boolean"}, "staff_code": STAFF,
           "metric": {"type": "string", "enum": list(reports.VISIT_FOCUS),
                      "description": "Главный показатель карточки. guests — уникальные клиенты, new — новые, "
                                     "repeat — вернувшиеся, visits — визиты, overview — обзор."},
           "weekday": {"type": "integer", "minimum": 1, "maximum": 7, "description": "Понедельник = 1"},
           "hour_from": {"type": "integer", "minimum": 0, "maximum": 23},
           "hour_to": {"type": "integer", "minimum": 1, "maximum": 24, "description": "Не включая этот час"}},
          PERIOD),
    _tool("get_today_live_status",
          "Как проходит день в салоне: смены, состоявшиеся и предстоящие визиты, незакрытые записи и касса. "
          "Без date — сегодня.", {"date": DATE}),
    _tool("get_month_forecast",
          "Текущий месяц: факт, запись до конца месяца, постоянные гости ещё без визита, риск 30–59 дней, "
          "аналогичный месяц прошлого года и ориентир по темпу услуг."),
    _tool("get_staff_shifts_and_windows",
          "Проверь реальные смены и незанятые интервалы журнала YCLIENTS. От 1 до 14 дней за запрос. "
          "Это свободное время в графике, возможность записи на конкретную услугу проверяется отдельно.",
          {"date_from": DATE, "date_to": DATE, "staff_code": STAFF}, ("date_from", "date_to")),
    _tool("get_app_audience_and_consents",
          "Аудитория мобильного приложения: база клиентов, активные авторизации PWA, актуальные согласия "
          "на обработку данных и рекламу по каналам, А ТАКЖЕ точный статус Push-уведомлений каждого сотрудника "
          "команды (мастера М1..М5 и администратор: включены ли пуши в нашем приложении, сколько устройств, Web PWA или Android APK)."),
    _tool("get_service_prices",
          "Актуальный прайс нашего салона по услугам и мастерам из YCLIENTS. "
          "Любая своя цена, стоимость в рекламе или сценарий скидки. Без кода — все мастера. "
          "Для расчёта акции передай discount_percent. Каталог возвращает точные названия и разные тарифы.",
          {"staff_code": STAFF, "discount_percent": owner_prices.DISCOUNT}),
    _tool("get_market_and_ads_summary",
          "Обычные тарифы конкурентов на мужскую стрижку из их прайсов. Отзывы и рейтинги из 2ГИС, статистика VK и Директа. "
          "Отдельно наш тариф на «Мужскую стрижку» из YCLIENTS и расчёт скидки по желанию. "
          "Для прочих услуг используй get_service_prices. Ничего не запускает.",
          {"discount_percent": owner_prices.DISCOUNT}),
]
_SCHEMAS = {item['function']['name']: item['function']['parameters'] for item in TOOLS}


def _validated(name, args, labels):
    schema = _SCHEMAS.get(name)
    if not schema or type(args) is not dict or set(args) - schema['properties'].keys():
        raise Clarify('Проверь инструмент и его параметры.')
    values = {}
    for key, field in schema['properties'].items():
        value = args.get(key)
        if value is None and key not in schema['required']:
            continue
        if field['type'] == 'number':
            if (type(value) not in (int, float) or not field['minimum'] <= value <= field['maximum']):
                raise Clarify('Уточни процент скидки.')
            values[key] = value
            continue
        cls = {'integer': int, 'boolean': bool, 'string': str}[field['type']]
        if type(value) is not cls or (cls == str and len(value) > 12):
            raise Clarify('Проверь тип и обязательные параметры запроса.')
        if cls == int and not field['minimum'] <= value <= field['maximum']:
            raise Clarify('Уточни часы или день недели.')
        if 'enum' in field and value not in field['enum']:
            raise Clarify('Уточни базу сравнения.')
        if key == 'staff_code':
            value = value.upper().replace('M', 'М')
            if value not in labels.values():
                raise Clarify('Такого кода мастера нет.')
        if field is DATE:
            reports.tool_date(value)
        values[key] = value
    return values


def _number(value):
    # Validate even stored numeric fields. A CRM string is never a model fact.
    return value if type(value) in (int, float) and math.isfinite(value) else None


_CASH = {'total_revenue': 'Выручка', 'service_revenue': 'Услуги', 'goods_revenue': 'Товары',
         'certificate_revenue': 'Сертификаты', 'abonement_revenue': 'Абонементы'}


def _ledger(yc, d, a, b):
    from club_api import calculate_period_finance
    # Use the same complete records and transactions as the cash audit.
    # An already wrapped source or an offline ledger must not be wrapped twice.
    from advisor_operations import _LedgerSource
    from yclients import YClientsAPI
    source = _LedgerSource(yc) if isinstance(yc, YClientsAPI) else yc
    report = calculate_period_finance(source, str(a), str(b), now_dt=d.now)
    if any(str(r.get('company_id') or ci.BRANCH) != str(ci.BRANCH)
           for r in report.get('records_in_window', [])):
        raise PermissionError('branch_scope')
    if report.get('service_issue'):
        raise Clarify('В кассе возврат или неполные данные. Нужна сверка сумм, не считай их нулевыми.')
    return report


def get_finance_report(yc, d, labels, start_date, end_date, include_payroll=True, staff_code=None):
    lo, hi = reports.report_range(start_date, end_date, d.day)
    if (hi - lo).days >= 31:
        raise Clarify('Для сверки кассы укажи период до 31 дня включительно.')
    fin = _ledger(yc, d, lo, hi)
    out = dict(start_date=str(lo), end_date=str(hi), currency='RUB', source='Касса YCLIENTS',
               cutoff_msk=d.now.strftime('%H:%M') if hi == d.day else None,
               capped_to_today=end_date != str(hi))
    if not staff_code:
        out.update({key: _number(fin.get(key)) for key in _CASH})
        if out['total_revenue'] is None:
            raise Clarify('Касса за указанный период не подтверждена.')
        if all(out[k] is not None for k in _CASH):
            out['_card'] = '\n'.join([f'Финансовый отчёт · {reports.display(lo)} – {reports.display(hi)}',
                                     *(f'{title} · {reports.fmt(out[k])} ₽' for k, title in _CASH.items())])
    if fin.get('unassigned_service_gross'):
        out['note'] = 'Есть оплаты услуг без привязки к мастеру. Начисления и остаток требуют сверки.'
        return out
    if include_payroll and not staff_code:
        salary = out['hired_salary_total'] = _number(fin.get('hired_salary_total'))
        admin_rate_default = 2500
        admin_payroll_val = None
        admin_shifts_val = None
        try:
            import business_rules as _br
            import club_api as _api
            admin_rate_default = int(getattr(_br, 'ADMIN_SHIFT_RATE_RUB', 2500) or 2500)
            adm_rows = []
            if hasattr(_api, 'database') and hasattr(_api.database, '_db'):
                with _api.database._db() as _conn:
                    adm_rows = _conn.execute(
                        'SELECT yclients_staff_id, shift_rate_rub FROM salon_admin_contacts WHERE is_active=1'
                    ).fetchall()
            if adm_rows:
                adm_total_pay = 0
                adm_total_shifts = 0
                adm_rates = []
                all_days = [str(lo + i * DAY) for i in range((hi - lo).days + 1)]
                ok_all = True
                for adm_sid, adm_rate in adm_rows:
                    rate_int = int(adm_rate or admin_rate_default)
                    adm_rates.append(rate_int)
                    sched_map = _schedule(yc, int(adm_sid), lo, hi)
                    if any(day_iso not in sched_map for day_iso in all_days):
                        ok_all = False
                        continue
                    cal_rows = [
                        dict(
                            date=day_iso,
                            is_working=bool(sched_map[day_iso]),
                            slots=[{'from': ci.clock(a), 'to': ci.clock(b)} for a, b in sched_map[day_iso]],
                        )
                        for day_iso in all_days
                    ]
                    from types import SimpleNamespace as _NS
                    adm_calc = _api.calculate_admin_period_salary(
                        _NS(get_staff_schedule=lambda *a, rows=cal_rows: rows),
                        int(adm_sid), rate_int, str(lo), str(hi), now_dt=d.now,
                    )
                    adm_total_pay += int(adm_calc.get('salary') or 0)
                    adm_total_shifts += int(adm_calc.get('shifts_worked') or 0)
                if adm_rates:
                    admin_rate_default = adm_rates[0]
                if ok_all:
                    admin_payroll_val = adm_total_pay
                    admin_shifts_val = adm_total_shifts
        except Exception:
            pass
        out['admin_staff_code'] = 'А1'
        out['admin_shift_rate_rub'] = admin_rate_default
        if admin_shifts_val is not None and admin_payroll_val is not None:
            out['admin_shifts_worked'] = admin_shifts_val
            out['admin_payroll_rub'] = admin_payroll_val
        if salary is not None and out['total_revenue'] is not None:
            out['revenue_after_hired_payroll'] = out['total_revenue'] - salary
            if admin_payroll_val is not None:
                out['revenue_after_all_payroll_rub'] = out['total_revenue'] - salary - admin_payroll_val
                out['note'] = (
                    'revenue_after_hired_payroll — остаток после мастеров; '
                    'revenue_after_all_payroll_rub — остаток после мастеров и смен администратора А1 '
                    '(до аренды, налогов и материалов).'
                )
            else:
                out['note'] = 'Остаток до расходов на администратора А1 (ставка 2 500 ₽ за смену), аренду, налоги и материалы.'
    if staff_code or include_payroll:
        out['by_master'] = {}
        for sid, code in labels.items():
            if staff_code and staff_code != code:
                continue
            row = fin.get('by_staff_id', {}).get(sid)
            if not row:
                continue
            item = out['by_master'][code] = dict(service_revenue=_number(row.get('gross')))
            if include_payroll:
                item.update(accrued=_number(row.get('salary')), owner=row.get('is_owner') is True)
        if staff_code and not out['by_master']:
            raise Clarify('По этому мастеру нет подтверждённых данных кассы.')
    return out


def _schedule(yc, staff, start, end):
    try:
        rows = yc.get_staff_schedule(staff, str(start), str(end), fresh=True)
        if not isinstance(rows, list) or any(row.get('error') or
                str(row.get('company_id') or ci.BRANCH) != str(ci.BRANCH) or
                str(row.get('staff_id') or staff) != str(staff) for row in rows):
            return {}
    except Exception:
        return {}
    result = {}
    for key in {str(row.get('date'))[:10] for row in rows}:
        # An absent day, contradictory flags or broken interval is not a day off.
        daily = [row for row in rows if str(row.get('date'))[:10] == key]
        if all(str(r.get('is_working')) in ('False', '0') for r in daily):
            result[key] = []
            continue
        try:
            if all(str(r.get('is_working')) in ('True', '1') and r.get('slots') and
                   all(ci.minute(s['from']) < ci.minute(s['to']) for s in r['slots']) for r in daily):
                result[key] = ci.working(daily, key)
        except (KeyError, TypeError, ValueError):
            continue
    return result


def _spans(intervals):
    return [ci.clock(a) + '–' + ci.clock(b) for a, b in intervals]


def _staff_id(row):
    return ci.number(row.get('staff_id') or (row.get('staff') or {}).get('id'))


def get_staff_shifts_and_windows(yc, d, labels, date_from, date_to, staff_code=None):
    start, end = reports.tool_date(date_from), reports.tool_date(date_to)
    if not 0 <= (end-start).days < 14:
        raise Clarify('Для одной проверки задай от одного до 14 дней включительно.')
    busy, uncertain = defaultdict(list), set()
    # Include breaks, pending and paid bookings and any overnight overlap.
    for row in ci._pages(yc, str(start-DAY), date_to):
        if not ci.active(row):
            continue
        stamp, sid, length = ci.stamp(row), _staff_id(row), ci.duration(row)
        if not stamp or not sid:
            raise Clarify('В журнале пропущено время или мастер. Не могу подтвердить окна.')
        day = stamp.date()
        if length > 1440:
            raise Clarify('В журнале есть многодневная запись. Не могу подтвердить окна.')
        if not length:
            uncertain.update(((sid, day), (sid, day+DAY)))
            continue
        minute = stamp.hour*60 + stamp.minute
        stop = minute + length + int(bool(stamp.second))
        busy[sid, day].append((minute, stop))
        if stop > 1440:
            busy[sid, day+DAY].append((0, stop - 1440))
    today_minute = d.now.hour*60 + d.now.minute + int(bool(d.now.second or d.now.microsecond))
    result = {}
    for sid, code in labels.items():
        if staff_code and staff_code != code:
            continue
        schedule = _schedule(yc, sid, start, end)
        result[code] = {}
        for i in range((end - start).days + 1):
            day = start + DAY*i
            shifts = schedule.get(str(day))
            if shifts is None:
                result[code][str(day)] = {'shifts': None, 'free': None}
                continue
            free = None if shifts else []
            if (sid, day) not in uncertain:
                gaps = ci.gaps(shifts, busy[sid, day])
                cutoff = today_minute if day == d.day else 0
                free = _spans((max(a, cutoff), b) for a, b in gaps if b > cutoff)
            result[code][str(day)] = dict(shifts=_spans(shifts), free=free)
    return dict(by_master=result, as_of_msk=d.now.strftime('%Y-%m-%d %H:%M'),
                note='Свободные интервалы журнала, не подтверждённые старты услуги. null — не проверено, [] — нет.')


def get_today_live_status(yc, d, labels, date=None):
    day = reports.tool_date(date) if date else d.day
    date = str(day)
    if day > d.day:
        raise Clarify('Для будущих дат проверь график и окна.')
    try:
        finance = _ledger(yc, d, day, day)
    except PermissionError:
        raise
    except Exception:
        finance = {}
    records = finance.get('records_in_window')
    if records is None:
        records = ci._pages(yc, date, date)
    counts = defaultdict(Counter)
    keys = ('completed', 'upcoming', 'in_progress', 'overdue_unclosed', 'unpaid_completed', 'payment_unknown')
    seen = set()
    for row in records:
        if not ci.active(row) or not ci.real_services(row):
            continue
        stamp = ci.stamp(row)
        if not stamp or ci.number(row.get('company_id', ci.BRANCH)) != ci.BRANCH:
            raise Clarify('Журнал дня неполный, нужна повторная проверка.')
        if stamp.date() != day:
            continue
        if row.get('id') is not None:
            rid = int(row['id'])
            if rid in seen:
                raise Clarify('В журнале есть дубли записей. Не могу подтвердить итог.')
            seen.add(rid)
        bucket = counts[labels.get(_staff_id(row), 'other')]
        if stamp > d.now:
            bucket['upcoming'] += 1
        elif ci.attended(row):
            bucket['completed'] += 1
            paid = row.get('paid_full')
            if paid in (0, '0'):
                bucket['unpaid_completed'] += 1
            elif paid not in (1, '1'):
                bucket['payment_unknown'] += 1
        elif stamp + timedelta(minutes=ci.duration(row)) > d.now:
            bucket['in_progress'] += 1
        else:
            bucket['overdue_unclosed'] += 1
    for sid, code in labels.items():
        shifts = _schedule(yc, sid, day, day).get(date)
        counts[code]['shifts'] = _spans(shifts) if shifts is not None else None
    result = {code: dict({k: row[k] for k in keys}, shifts=row.get('shifts')) for code,row in counts.items()}
    total = {k: sum(row[k] for row in counts.values()) for k in keys}
    total['visits'] = sum(total[k] for k in keys[:4])
    return dict(date=date, as_of_msk=d.now.strftime('%Y-%m-%d %H:%M'),
                total=total, by_master=result, paid_cash_rub=_number(finance.get('total_revenue')),
                note='Незакрытые после окончания — overdue_unclosed. Неоплаченные из состоявшихся — unpaid_completed. '
                     'null — не проверено. Оплата по кассе включает товары и сертификаты.')


def get_month_forecast(d):
    """Split the previous month-year at the same wall-clock minute as today's facts."""
    import owner_growth as growth

    now = d.now.strftime('%Y-%m-%d %H:%M')
    start, end = d.day.replace(day=1), reports.month_end(d.day)
    prev = start.replace(year=start.year - 1)
    prev_end = reports.month_end(prev)
    prev_at = str(reports.dates_back(d.day, 1)) + now[10:]
    buckets = {key: dict(visits=0, services_rub=0) for key in ('actual', 'booked', 'prior_to_date', 'prior_rest')}
    guests = defaultdict(set)
    known = {int(cid):ci._group_key(int(cid), card) for cid,card in d.data['contacts'].items()}
    earliest = None
    seen = set()
    for rid, cid, _, when, done, _, amount in d.data['events']:
        if rid in seen:
            raise Clarify('В журнале есть дубли записей. Нужна сверка.')
        seen.add(rid)
        if done:
            earliest = min(earliest or when, when)
        if str(start) <= when[:10] <= str(end):
            if done and when <= now:
                target = 'actual'
            elif not done and when > now:
                target = 'booked'
            else:
                continue
        elif done and str(prev) <= when[:10] <= str(prev_end):
            target = 'prior_to_date' if when <= prev_at else 'prior_rest'
        else:
            continue
        buckets[target]['visits'] += 1
        buckets[target]['services_rub'] += amount
        if cid in known:
            guests[target].add(known[cid])
    for key, value in buckets.items():
        value['identified_guests'] = len(guests[key])
    buckets['booked']['not_visited_this_month'] = len(guests['booked'] - guests['actual'])

    # Fixed 30–59-day band for the forecast, independent of the owner's
    # configurable lost-customer threshold in the separate directory.
    due = risk = risk_regular = risk_cycle = 0
    for guest in d.people.values():
        history = guest['past']
        if not history or guest['future'] or history[0][3][:10] >= str(start):
            continue
        segment = growth.segment(d, guest, 60)
        if not segment:
            continue
        kind, _, cycle = segment
        if kind == 'due':
            due += 1
        if kind == 'risk':
            risk += 1
            risk_regular += int(any(row[3][:10] != history[0][3][:10] for row in history[1:]))
            risk_cycle += int(cycle is not None)
    actual, booked = buckets['actual'], buckets['booked']
    pace = {}
    previous_complete = bool(earliest and earliest[:10] <= str(prev))
    for k in ('visits', 'services_rub'):
        base = buckets['prior_to_date'][k]
        pace[k] = (round(actual[k] * (base + buckets['prior_rest'][k]) / base)
                   if previous_complete and base > 0 else None)
    if not previous_complete:
        buckets['prior_to_date'] = buckets['prior_rest'] = None
    prior = ({k: buckets['prior_to_date'][k]+buckets['prior_rest'][k] for k in ('visits', 'services_rub')}
             if previous_complete else None)
    return dict(month_start=str(start), month_end=str(end), as_of_msk=now, previous_cutoff_msk=prev_at,
                prior_month_end=str(prev_end), prior_month=prior, **buckets,
                actual_plus_booked={k:actual[k]+booked[k] for k in ('visits','services_rub')},
                no_visit_this_month_or_future_booking=dict(due_by_cycle=due, risk_30_59=risk,
                                                           risk_with_known_cycle=risk_cycle,
                                                           risk_repeat_guests=risk_regular,
                                                           regulars_due_or_at_risk=due+risk_regular),
                projected_month_end=pace, snapshot_msk=d.asof,
                note='Стоимость услуг по визитам, не касса. Прогноз по темпу к прошлому году, '
                     'записи вперёд не прибавляются к нему. До 30 дней сверяю цикл, с 30 по 59 — риск. '
                     'Постоянные в группе риска были в разные дни хотя бы дважды. null — нет надёжной базы.')


def get_app_audience_and_consents(d):
    import app_consent
    import database as db

    # Session timestamps use server-local naive time in database.get_web_session.
    expires = datetime.fromtimestamp(d.now.timestamp()).isoformat(timespec='seconds')
    with db._db() as c:
        clients, phones, tg = c.execute("""SELECT COUNT(*), COUNT(NULLIF(phone_hash,'')),
                                         COUNT(CASE WHEN telegram_chat_id>0 THEN 1 END) FROM clients""").fetchone()
        # Deduplicate active devices without merging distinct signed-in accounts
        # that happen to share a family phone. Count phone-only sessions once.
        users, active = c.execute("""WITH live AS (
                SELECT NULLIF(chat_id,0) AS uid, NULLIF(phone_hash,'') AS phone
                FROM web_sessions WHERE revoked=0 AND expires_at>=?
            )
            SELECT COUNT(DISTINCT uid) + COUNT(DISTINCT CASE WHEN uid IS NULL AND
                   phone NOT IN (SELECT phone FROM live WHERE uid IS NOT NULL AND phone IS NOT NULL)
                   THEN phone END), COUNT(*) FROM live""", (expires,)).fetchone()
        totals = Counter()
        has_stops = c.execute("""SELECT COUNT(*) FROM sqlite_master WHERE type='table'
                              AND name IN ('notify_prefs','maya_stops')""").fetchone()[0] == 2
        ids = c.execute("""SELECT DISTINCT e.client_id FROM app_consent_events e
                           JOIN clients c ON c.id=e.client_id""")
        for (cid,) in ids:
            state = app_consent._status(c, db, cid)
            totals['pdn'] += int(state['account'] is True)
            totals['app'] += int(state['account'] and state['ads'] is True)
            if has_stops and app_consent.permitted(c, db, cid, 'app', state):
                totals['permitted'] += 1
            for key in app_consent.MESSENGERS:
                totals[key] += int(state['messengers'].get(key) is True)
    staff_push = []
    try:
        import os
        import sqlite3
        from club_security import live_push

        labels = {sid: f"М{i}" for i, sid in enumerate(sorted(d.staff), 1)}
        subs_by_sid: dict[int, dict[str, int]] = {}
        push_db_path = os.environ.get(
            "MASTER_PUSH_DB",
            os.path.join(os.path.dirname(__file__), "master_push_subscriptions.sqlite3"),
        )
        if os.path.isfile(push_db_path):
            pconn = sqlite3.connect(push_db_path)
            pconn.row_factory = sqlite3.Row
            try:
                cols = {r["name"] for r in pconn.execute("PRAGMA table_info(master_push_subscriptions)").fetchall()}
                if "staff_id" in cols:
                    sel_tok = "session_token" if "session_token" in cols else "'' AS session_token"
                    for row in pconn.execute(
                        f"SELECT staff_id, endpoint, {sel_tok} FROM master_push_subscriptions WHERE staff_id > 0"
                    ).fetchall():
                        sid_i = int(row["staff_id"] or 0)
                        if not sid_i:
                            continue
                        tok = row["session_token"] or ""
                        if tok and not live_push(db, tok, sid_i):
                            continue
                        slot = subs_by_sid.setdefault(sid_i, {"total": 0, "android_apk": 0, "web_pwa": 0})
                        slot["total"] += 1
                        if str(row["endpoint"] or "").startswith("fcm:"):
                            slot["android_apk"] += 1
                        else:
                            slot["web_pwa"] += 1
            finally:
                pconn.close()
        for sid_i, code in labels.items():
            st = subs_by_sid.get(sid_i) or {"total": 0, "android_apk": 0, "web_pwa": 0}
            staff_push.append({
                "staff_code": code,
                "role": "master",
                "push_enabled": st["total"] > 0,
                "devices_count": st["total"],
                "android_apk_devices": st["android_apk"],
                "web_pwa_devices": st["web_pwa"],
            })
        admins = []
        if hasattr(db, "list_salon_admins"):
            try:
                admins = db.list_salon_admins() or []
            except Exception:
                admins = []
        for idx_a, adm in enumerate(admins, 1):
            a_sid = int((adm or {}).get("yclients_staff_id") or (adm or {}).get("staff_id") or 0)
            st = subs_by_sid.get(a_sid) or {"total": 0, "android_apk": 0, "web_pwa": 0}
            staff_push.append({
                "staff_code": f"АДМ{idx_a}" if len(admins) > 1 else "АДМ",
                "role": "admin",
                "push_enabled": st["total"] > 0,
                "devices_count": st["total"],
                "android_apk_devices": st["android_apk"],
                "web_pwa_devices": st["web_pwa"],
            })
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning("staff_push_status failed: %s", type(exc).__name__)
    return dict(client_cards=clients, with_phone=phones, telegram_linked=tg,
                pwa_signed_in=users, active_sessions=active, pdn=totals['pdn'],
                marketing_consents=dict(app_and_push=totals['app'], whatsapp=totals['whatsapp'],
                                        telegram=totals['telegram'], sms=None, max=None),
                app_after_opt_outs=totals['permitted'] if has_stops else None,
                staff_push_status=staff_push,
                note='Рекламное согласие в приложении и push общее, оно не означает наличие устройства. '
                     'staff_push_status показывает реальный статус подключённых Push-уведомлений в нашем приложении по каждому мастеру (М1..М5) и администратору. '
                     'Каналы пересекаются. null — нет отдельного учёта. Это база приложения, не вся YCLIENTS.')


def _market(now):
    import market_intelligence as mi
    import maya_strategy

    snap = mi.market_snapshot()
    market = maya_strategy.market(now, snap)
    if not market or market['stale']:
        return {'state': 'stale' if market else 'unavailable'}, []
    summary = snap.get('summary') or {}
    topics = {'качество работы', 'сервис', 'ожидание', 'запись', 'цена', 'чистота', 'атмосфера'}
    negative = {x['theme']:_number(x.get('negative')) for x in snap.get('review_themes', [])
                if x.get('theme') in topics}
    leaders, sources = [], []
    for i, row in enumerate(market['leaders'], 1):
        token = 'К' + str(i)
        leaders.append(dict(code=token, reviews=_number(row.get('reviews'))))
        # Public name and branch link go only to the local sources panel.
        sources.append(dict(title=token+' · '+row['name'], url='https://2gis.ru/stavropol/firm/'+row['branch']))
    return dict(source='2ГИС', state='partial' if market['partial'] else 'ok', observed_msk=market['observed'],
                competitors=_number(market['count']),
                leaders=leaders, haircut_comparison=market['haircut_comparison'],
                scope='Сопоставимы рейтинги и отзывы. В выдаче 2ГИС есть только цены «от». '
                      'Какая услуга стоит столько, неизвестно. По 2ГИС положение по цене оценить нельзя.',
                median_rating=_number(summary.get('market_median_rating')),
                our_rating=_number(summary.get('own_rating')),
                our_reviews=_number(summary.get('own_reviews_count')),
                reviews_analyzed=_number(summary.get('reviews_analyzed')),
                negative_reviews=_number(summary.get('negative_reviews_count')),
                negative_mentions=negative), sources


def _ads(now):
    import ad_performance

    # This is the same stored report used by the ads widget. Never refresh an
    # ad account, credentials or marketing state as a side effect of reading it.
    stamp, report = ad_performance.last(now)
    if not report:
        return {'state': 'unavailable'}
    fields = ('bookings','attended','unknown','paid','new','sales','repeaters','returns',
              'returnSales','spend','clicks','balance','cac','roas')
    def metrics(row):
        # The stored advertising dashboard uses minor units. CEO tools speak RUB.
        values={k:_number(row.get(k)) for k in fields}
        for k in ('sales','returnSales','spend','balance','cac'):
            if values[k] is not None:
                values[k]=round(values[k]/100,2)
        return values
    def period(row):
        return dict(start_date=str(reports.tool_date(row['start'])), end_date=str(reports.tool_date(row['end'])),
                    summary=metrics(row['summary']),
                    by_source={x['source']:metrics(x) for x in row['channels'] if x['source'] in ('vk', 'direct')})
    return dict(state='ok' if 0 <= now.timestamp() - stamp < 900 else 'cached',currency='RUB',
                as_of_msk=datetime.fromtimestamp(stamp, ci.TZ).strftime('%Y-%m-%d %H:%M'),
                yesterday=period(report['yesterday']), period=period(report['period']))


def _verified_rates(now, cache):
    """Only service-specific regular tariffs. Names and URLs stay in local source cards."""
    if cache is not None and 'verified_rates' in cache:
        return cache['verified_rates']
    rows, sources, seen = [], [], set()
    try:
        import competitor_prices
        tariffs = competitor_prices.verified_haircuts(now)
    except Exception:
        tariffs = []
    for item in tariffs or []:
        if not isinstance(item, dict):
            continue
        url, name = item.get('url'), item.get('name')
        stamp, prices = item.get('checked_msk'), item.get('prices_rub')
        if (not isinstance(url, str) or not url.startswith('https://') or url in seen
                or not isinstance(name, str) or not name.strip()
                or not isinstance(prices, list) or not prices
                or not all(type(price) is int and 0 < price <= 100000 for price in prices)
                or not isinstance(stamp, str) or not re.fullmatch(r'\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}', stamp)):
            continue
        code = competitor_prices.tariff_code(url)
        if not code:
            continue
        seen.add(url)
        rows.append(dict(code=code, checked_msk=stamp, regular_prices_rub=sorted(set(prices))))
        sources.append(dict(title=code+' · '+name[:90], url=url))
    rates = dict(source='Официальные прайсы салонов Ставрополя', service=owner_prices.HAIRCUT,
                 state='sample' if rows else 'unavailable', verified_salons=len(rows), regular_tariffs=rows,
                 scope='Только перечисленные салоны. Несколько цен в одном прайсе — отдельные тарифы. '
                       'Нет оснований судить обо всём рынке или считать цену «от» ценой услуги.')
    if cache is not None:
        cache['verified_rates'] = (rates, sources)
    return rates, sources


def get_market_and_ads_summary(yc, d, labels, price_cache=None, discount_percent=None):
    if price_cache is None or 'verified_rates' not in price_cache:
        try:
            import competitor_prices
            competitor_prices.prefetch_haircuts(d.now)
        except Exception:
            pass  # Public websites are optional and independent of YCLIENTS.
    try:
        market, sources = _market(d.now)
    except Exception:
        market, sources = {'state': 'unavailable'}, []
    try:
        ads = _ads(d.now)
    except Exception:
        ads = {'state': 'unavailable'}
    salon = owner_prices.catalogue(yc, labels, haircut_only=True, cache=price_cache,
                                   discount_percent=discount_percent)
    rates, links = _verified_rates(d.now, price_cache)
    return dict(our_haircut_yclients=salon, competitor_haircuts=rates, market=market,
                ad_performance=ads, _sources=links+sources)


def execute(name, args, *, yc, d, labels, limit, price_cache=None):
    """Internal dispatch only. The caller authenticates owner and unlock grant."""
    if (str(getattr(yc, 'company_id', '')) != str(ci.BRANCH)
            or str(d.data.get('branch', ci.BRANCH)) != str(ci.BRANCH)
            or set(labels) != set(d.staff) or len(set(labels.values())) != len(labels)
            or not all(re.fullmatch(r'М[1-9][0-9]?', label) for label in labels.values())):
        raise PermissionError('branch_or_staff_scope')
    params = _validated(name, args, labels)
    if name == 'get_finance_report':
        return get_finance_report(yc, d, labels, **params)
    if name == 'compare_visit_metrics':
        return reports.compare_visit_metrics(d, labels, **params)
    if name == 'get_today_live_status':
        return get_today_live_status(yc, d, labels, **params)
    if name == 'get_month_forecast':
        return get_month_forecast(d)
    if name == 'get_staff_shifts_and_windows':
        return get_staff_shifts_and_windows(yc, d, labels, **params)
    if name == 'get_app_audience_and_consents':
        return get_app_audience_and_consents(d)
    if name == 'get_service_prices':
        return dict(our_services_yclients=owner_prices.catalogue(yc, labels, cache=price_cache, **params))
    if name == 'get_market_and_ads_summary':
        return get_market_and_ads_summary(yc, d, labels, price_cache, **params)
    raise Clarify('Уточни запрос.')

