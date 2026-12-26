"""Owner-only operational reads. Return verified aggregates and explicit scenarios only."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from types import SimpleNamespace

import business_rules as rules
import club_insights as ci
import maya_slots
import owner_analytics as reports
import owner_prices
import owner_tools as core
from owner_analytics import Clarify

DAY = timedelta(days=1)
SERVICE = dict(type='string', minLength=1, maxLength=90, description='Точное название одной услуги по прайсу.')
RUB = dict(type='number', minimum=0, maximum=100000000)
TOOLS = [
    core._tool('get_owner_income',
        'Сколько я заработал, сколько мне осталось. Личный доход владельца по оплаченным услугам '
        'после долей мастеров и смен администраторов. До 31 дня. Кассу считай отдельно.',
        core.PERIOD, core.PERIOD),
    core._tool('get_capacity_plan',
        'Загрузка в процентах по каждому мастеру и салону в том числе на завтра, простои, минуты '
        'и число записей за период до 31 дня. Для цены простоя нужен тариф владельца за час.',
        {**core.PERIOD, 'staff_code': core.STAFF, 'hour_value_rub': {**RUB, 'minimum': 1,
         'description': 'Только явно заданная стоимость свободного часа для сценария.'}}, core.PERIOD),
    core._tool('get_service_starts',
        'Свободные старты услуги у мастеров на конкретную дату. Учитывает график, занятость, '
        'длительность и варианты онлайн-записи. Ничего не бронирует.',
        {'date': core.DATE, 'service': SERVICE, 'staff_code': core.STAFF}, ['date', 'service']),
    core._tool('model_unit_economics',
        'Расчёт сценария цены, скидки, выручки за час, маржи и безубыточности. Назови service '
        'для прайса или price_rub для гипотезы. Только явно заданные условия. Пропуск расхода не равен нулю. '
        'Доля владельца берётся из правил выбранного мастера либо задаётся для сценария.',
        {'service': SERVICE, 'staff_code': core.STAFF, 'price_rub': {**RUB, 'minimum': 0.01},
         'price_delta_rub': {**RUB, 'minimum': -100000000, 'description': 'Изменение до скидки, в ₽.'},
         'discount_percent': owner_prices.DISCOUNT,
         'volume': dict(type='integer', minimum=0, maximum=1000000, description='Услуг за весь период.'),
         'period_days': dict(type='integer', minimum=1, maximum=3660, description='Рабочих дней за период.'),
         'minutes': dict(type='integer', minimum=1, maximum=1440, description='Минут на одну услугу.'),
         'owner_share_percent': dict(type='number', minimum=0, maximum=100),
         'variable_cost_rub': {**RUB, 'description': 'На услугу сверх доли мастера.'},
         'fixed_cost_rub': {**RUB, 'description': 'Постоянные расходы за весь период.'}})
]
_SCHEMA = {t['function']['name']: t['function']['parameters'] for t in TOOLS}


def _parameters(name, args, labels):
    if name not in _SCHEMA:
        raise Clarify('Проверь задачу расчёта.')
    spec = _SCHEMA[name]
    fields = spec['properties']
    if not isinstance(args, dict) or args.keys() - fields.keys() or set(spec['required']) - args.keys():
        raise Clarify('Проверь параметры расчёта.')
    for k, v in args.items():
        f = fields[k]
        if f['type'] == 'string':
            if not isinstance(v, str) or not v.strip() or len(v) > f.get('maxLength', 12):
                raise Clarify('Проверь дату, мастера и услугу.')
            if f is core.DATE:
                reports.tool_date(v)
        elif (type(v) not in (int, float) or (f['type'] == 'integer' and type(v) != int)
              or not f['minimum'] <= v <= f['maximum'] or not math.isfinite(v)):
            raise Clarify('Проверь числа для расчёта.')
        elif k.endswith('_rub') and round(v, 2) != v:
            raise Clarify('Для денег нужна точность до копеек.')
    if 'staff_code' in args and args['staff_code'] not in labels.values():
        raise Clarify('Уточни мастера.')
    return {sid: code for sid, code in labels.items() if args.get('staff_code', code) == code}


def _days(start, end):
    if not 0 <= (end - start).days < 31:
        raise Clarify('Для одного расчёта укажи от 1 до 31 дня.')
    return [str(start + i*DAY) for i in range((end - start).days + 1)]


def _schedule_rows(yc, sid, days):
    """Reject incomplete calendars. Merge overlaps once, preserving mid-shift gaps."""
    spans = core._schedule(yc, sid, days[0], days[-1])
    if any(day not in spans for day in days):
        return None
    return [dict(date=day, is_working=bool(spans[day]),
                 slots=[{'from': ci.clock(a), 'to': ci.clock(b)} for a, b in spans[day]]) for day in days]


class _LedgerSource:
    """Feed the cabinet calculator only complete pages, including cash data."""

    def __init__(self, yc):
        self.yc = yc

    def get_company_records(self, start, end, **kwargs):
        return list(ci._pages(self.yc, start, end))

    def get_company_transactions(self, start, end, **kwargs):
        from verified_ledger import transactions
        if str(self.yc.company_id) != str(ci.BRANCH):
            raise ValueError('wrong_branch')
        return transactions(self.yc, start, end, kwargs.get('max_pages', 40))


def _owner_income(yc, d, labels, args):
    import club_api as api
    lo, hi = reports.report_range(args['start_date'], args['end_date'], d.day)
    days = _days(lo, hi)
    try:
        fin = core._ledger(_LedgerSource(yc), d, lo, hi)
    except api.CRMUnavailableError:
        raise Clarify('Не удалось сверить все страницы кассы и журнала YCLIENTS.') from None
    if set(fin['by_staff_id']) != set(labels) or fin.get('unassigned_service_gross'):
        raise Clarify('Есть оплаты без подтверждённого мастера. Нужна сверка кассы.')
    rates = {}
    # Read the active admin payroll fields only. No profile, name or phone.
    with api.database._db() as db:
        rows = db.execute('SELECT yclients_staff_id, shift_rate_rub FROM salon_admin_contacts WHERE is_active=1').fetchall()
    for sid, rate in rows:
        if rate is None:
            rate = rules.ADMIN_SHIFT_RATE_RUB
        if (type(sid) is not int or sid < 1 or sid in labels or type(rate) is not int or
                rate <= 0 or rates.get(sid, rate) != rate):
            raise Clarify('Не удалось подтвердить ставку или состав администраторов.')
        rates[sid] = rate
    if not rates:
        raise Clarify('Нет подтверждённых данных администраторов для расчёта остатка.')
    admins = []
    for sid, rate in rates.items():
        calendar = _schedule_rows(yc, sid, days)
        if calendar is None:
            raise Clarify('Не удалось подтвердить все смены администраторов.')
        source = SimpleNamespace(get_staff_schedule=lambda *a, rows=calendar: rows)
        admins.append(api.calculate_admin_period_salary(source, sid, rate, str(lo), str(hi), now_dt=d.now))
    result = api.owner_income(fin, admins, str(d.day))
    if result.get('status') != 'ok':
        raise Clarify('Суммы по услугам и начислениям не сошлись, нужна сверка.')
    by_master = {}
    for sid, code in labels.items():
        item = fin['by_staff_id'][sid]
        cost = 0 if item['is_owner'] else item['salary']
        by_master[code] = dict(service_revenue_rub=item['gross'], owner_rub=item['gross'] - cost,
                             owner_percent=100 if item['is_owner'] else 100 - item['percent'])
    return dict(source='Кабинет · оплаченные услуги YCLIENTS', start_date=str(lo), end_date=str(hi),
                as_of_msk=d.now.strftime('%Y-%m-%d %H:%M'), own_services_rub=result['own'],
                team_after_admins_rub=result['from_team'], owner_income_rub=result['total'],
                service_revenue_rub=fin['service_revenue'], hired_payroll_rub=fin['hired_salary_total'],
                admin_payroll_rub=sum(a['salary'] for a in admins),
                admin_shifts=sum(a['shifts_worked'] for a in admins),
                admin_rates_rub=sorted(set(rates.values())), by_master=by_master,
                note='Смена засчитывается с начала первого интервала. Личная работа и администраторы '
                     'уже учтены в итоге. По мастерам доли показаны до администраторов. Другие расходы, '
                     'товары и подтверждения переводов сюда не входят.')


def _events(records, staff):
    """The same validated active records feed utilization and the slot check."""
    for record in records:
        if not ci.active(record):
            continue
        sid = core._staff_id(record)
        if not sid:
            raise Clarify('В журнале есть запись без мастера.')
        if sid not in staff:
            continue
        when, length = ci.stamp(record), ci.duration(record)
        raw_time = str(record.get('datetime') or record.get('date') or '')
        if not when or ':' not in raw_time or not 0 < length <= 1440:
            raise Clarify('Не удалось подтвердить время или длительность записи.')
        yield sid, when, length, record


def _blocks(records, staff, days):
    """Split active intervals across Moscow midnights and isolate non-service blocks."""
    booked, blocked = defaultdict(list), defaultdict(list)
    counts = Counter()
    for sid, when, length, record in _events(records, staff):
        start = when.hour*60 + when.minute
        end = start + length + int(bool(when.second or when.microsecond))
        dest = booked if ci.real_services(record) else blocked
        day = str(when.date())
        if day in days:
            dest[sid, day].append((start, min(end, 1440)))
            if dest is booked:
                counts[sid] += 1
        if end > 1440:
            dest[sid, str(when.date() + DAY)].append((0, end - 1440))
    return booked, blocked, counts


def _capacity(yc, d, staff, args):
    import club_api as api
    start, end = map(reports.tool_date, (args['start_date'], args['end_date']))
    days = _days(start, end)
    records = ci._pages(yc, str(start - DAY), str(end))
    booked, blocked, counts = _blocks(records, staff, days)
    calendars = {}
    missing = []
    extra = defaultdict(Counter)
    normalized = []
    for sid, code in staff.items():
        rows = _schedule_rows(yc, sid, days)
        if rows is None:
            missing.append(code)
            continue
        calendars[sid] = rows
        for row in rows:
            day = row['date']
            shifts = ci.working([row], day)
            occupied = booked[sid, day]
            # Overlaps count once. Service time takes precedence over technical blocks.
            for a, b in occupied:
                normalized.append(dict(staff_id=sid, date=day + ' ' + ci.clock(a), length=(b - a)*60))
            gaps = ci.gaps(shifts, occupied + blocked[sid, day])
            metrics = extra[sid]
            metrics['free_minutes'] += sum(b - a for a, b in gaps)
            cutoff = (1440 if day < str(d.day) else 0 if day > str(d.day)
                    else d.now.hour*60 + d.now.minute + int(bool(d.now.second or d.now.microsecond)))
            metrics['remaining_free_minutes'] += sum(b - max(a, cutoff) for a, b in gaps if b > cutoff)
            metrics['between_shifts_minutes'] += sum(a[0] - b[1] for a, b in zip(shifts[1:], shifts))
            metrics['shifts_count'] += int(bool(shifts))
    if not calendars:
        raise Clarify('График на эти даты пока не подтверждён.')
    source = SimpleNamespace(get_staff_schedule=lambda sid, *a: calendars[sid])
    totals = api.calculate_utilization_for_period(source, str(start), str(end), normalized, staff_ids=tuple(calendars))

    def summarize(item, additions):
        row = {k: item[k] for k in ('available_minutes', 'busy_minutes', 'utilization_pct')}
        row.update(additions)
        row['blocked_minutes'] = row['available_minutes'] - row['busy_minutes'] - row['free_minutes']
        if row['blocked_minutes'] < 0:
            raise Clarify('Нужно сверить пересечения записей и смен.')
        row['elapsed_free_minutes'] = row['free_minutes'] - row['remaining_free_minutes']
        if 'hour_value_rub' in args:
            for label in ('elapsed', 'remaining'):
                row[label + '_scenario_rub'] = _rub(Decimal(str(args['hour_value_rub']))*row[label + '_free_minutes']/60)
        return row

    combined = Counter()
    by_master = {}
    for sid in calendars:
        extra[sid]['bookings'] = counts[sid]
        by_master[staff[sid]] = summarize(totals['by_master'][sid], extra[sid])
        combined.update(extra[sid])
    return dict(source='Журнал и смены YCLIENTS', start_date=str(start), end_date=str(end),
                as_of_msk=d.now.strftime('%Y-%m-%d %H:%M'), by_master=by_master,
                total=None if missing else summarize(totals['salon'], combined),
                unverified_staff=missing, hour_value_assumption_rub=args.get('hour_value_rub'),
                note='Загрузка по журналу за полные смены, включая будущие записи. Число записей с услугами '
                     'за период по дате начала. Технические блоки показаны отдельно, разрывы графика вне смен. '
                     'Свободные минуты не гарантируют онлайн-запись. Стоимость простоя условная.')


def _service(yc, staff, args, cache):
    # Do not echo free-form arguments. Return only a title validated against YCLIENTS.
    catalog = owner_prices.catalogue(yc, staff, cache=cache)
    found = [r for r in catalog['services'] if ci.normalized(r['service']) == ci.normalized(args['service'])]
    if not found:
        raise Clarify('Уточни название услуги по действующему прайсу.')
    return found


def _duration(yc, sid, title):
    # Use the current service, not the application's 30-minute booking cache.
    fresh = SimpleNamespace(get_services=yc._fetch_services)
    svc = maya_slots.service_set(fresh, sid, [title])
    if not 0 < svc['duration'] <= 86400 or not ci.number(svc['ids'][0]):
        raise ValueError('unconfirmed_duration')
    return svc


def _calendar_source(yc, sid, day):
    """Validate the branch and master before intersecting starts with the diary."""
    def read(path, params=None):
        if path.startswith('schedule/'):
            rows = _schedule_rows(yc, sid, [day])
            return {'success': bool(rows), 'data': rows}
        result = yc._get(path, params=params)
        if result.get('success') is not True or result.get('error'):
            raise ValueError('unconfirmed_slots')
        if any(str(r.get('company_id', ci.BRANCH)) != str(ci.BRANCH) or
               str(r.get('staff_id', sid)) != str(sid) for r in result['data']):
            raise ValueError('wrong_calendar')
        count = (result.get('meta') or {}).get('total_count')
        if count is not None and int(count) != len(result['data']):
            raise ValueError('partial_calendar')
        return result
    return SimpleNamespace(company_id=ci.BRANCH, _get=read)


def _starts(yc, d, staff, args, cache):
    day = args['date']
    if reports.tool_date(day) < d.day:
        raise Clarify('Для записи нужна текущая или будущая дата.')
    found = _service(yc, staff, args, cache)
    records = ci._pages(yc, str(reports.tool_date(day) - DAY), day)
    rows = [dict(staff_id=sid, datetime=when.isoformat(), length=length*60)
            for sid, when, length, _ in _events(records, staff)]
    result = {}
    for sid, code in staff.items():
        try:
            if not any(code in row['staff_codes'] for row in found):
                continue
            svc = _duration(yc, sid, found[0]['service'])
            times = maya_slots.starts(_calendar_source(yc, sid, day), sid, day, svc, rows, d.now)
            result[code] = dict(minutes=svc['duration']/60, starts=times)
        except Exception:
            continue
    if not result:
        raise Clarify('Не удалось подтвердить доступные старты услуги.')
    return dict(source='YCLIENTS · онлайн-запись', date=day, service=found[0]['service'], by_master=result,
                unverified_staff=[c for c in staff.values() if c not in result],
                as_of_msk=d.now.strftime('%Y-%m-%d %H:%M'))


def _rub(value):
    return owner_prices._rub(value)


def _scenario(yc, staff, args, cache):
    if ('price_rub' in args) == ('service' in args):
        raise Clarify('Нужна услуга из прайса или исходная цена для сценария.')
    data = dict(scenario_only=True, assumptions={k: v for k, v in args.items() if k != 'service'},
              note='При указанных условиях. Не менять тарифы. Условия модели не подтверждают расходы салона.')
    minutes = args.get('minutes')
    if 'service' in args:
        found = _service(yc, staff, args, cache)
        if len(found) != 1 or 'price_rub' not in found[0] or set(found[0]['staff_codes']) != set(staff.values()):
            raise Clarify('Нужен один подтверждённый тариф. Уточни мастера или исходную цену.')
        data.update(service=found[0]['service'], price_source='Прайс YCLIENTS')
        price = Decimal(str(found[0]['price_rub']))
        if minutes is None:
            try:
                durations = {_duration(yc, sid, data['service'])['duration'] for sid in staff}
                if len(durations) == 1:
                    seconds = durations.pop()
                    minutes = Decimal(seconds) / 60
                    data['catalogue_minutes'] = seconds / 60
            except Exception:
                # A missing duration does not invalidate a verified tariff.
                pass
    else:
        data['price_source'] = 'Сценарий'
        price = Decimal(str(args['price_rub']))
    adjusted = price + Decimal(str(args.get('price_delta_rub', 0)))
    if adjusted < 0:
        raise Clarify('Цена после изменения не может быть отрицательной.')
    final = (adjusted*(100 - Decimal(str(args.get('discount_percent', 0))))/100).quantize(
        Decimal('.01'), rounding=ROUND_HALF_UP)
    data.update(base_price_rub=_rub(price), before_discount_rub=_rub(adjusted), price_after_rub=_rub(final),
                saving_rub=_rub(adjusted - final), price_change_rub=_rub(final - price))
    if 'volume' in args:
        data.update(revenue_rub=_rub(final*args['volume']), revenue_change_rub=_rub((final - price)*args['volume']))
    if minutes:
        data['revenue_per_hour_rub'] = _rub(final*60/minutes)
    else:
        data['missing_for_hourly'] = 'Уточни длительность услуги в минутах.'
    share = args.get('owner_share_percent')
    if share is None and 'staff_code' in args:
        sid = next(iter(staff))
        share = 100 if sid == rules.OWNER_STAFF_ID else 100 - round(100*rules.salary_percent(sid))
        data['owner_share_rule_percent'] = share
    if share is None or 'variable_cost_rub' not in args:
        data['missing_for_margin'] = [s for s, v in [('доля владельца', share),
                                      ('расходы на одну услугу', args.get('variable_cost_rub'))] if v is None]
        return data
    unit = (final*Decimal(str(share))/100 - Decimal(str(args['variable_cost_rub']))).quantize(
        Decimal('.01'), rounding=ROUND_HALF_UP)
    data['contribution_per_service_rub'] = _rub(unit)
    data['margin_percent'] = _rub(unit*100/final) if final else None
    if minutes:
        data['contribution_per_hour_rub'] = _rub(unit*60/minutes)
    if 'fixed_cost_rub' not in args:
        data['missing_for_break_even'] = 'Постоянные расходы за период.'
        return data
    fixed = Decimal(str(args['fixed_cost_rub']))
    if 'volume' in args:
        data['period_after_specified_costs_rub'] = _rub(unit*args['volume'] - fixed)
    if not fixed:
        data.update(break_even_services=0, break_even_revenue_rub=0)
        if unit < 0:
            data['break_even_note'] = 'При такой цене каждая услуга приносит убыток.'
        return data
    if unit <= 0:
        data['break_even_note'] = 'Дополнительные услуги не покрывают постоянные расходы при такой марже.'
        return data
    needed = int((fixed/unit).to_integral_value(rounding=ROUND_CEILING))
    data.update(break_even_services=needed, break_even_revenue_rub=_rub(final*needed))
    if args.get('period_days'):
        data['break_even_average_daily_rub'] = _rub(final*needed/args['period_days'])
    return data


def execute(name, args, *, yc, d, labels, limit, price_cache=None):
    if (str(yc.company_id) != str(ci.BRANCH) or str(d.data.get('branch', ci.BRANCH)) != str(ci.BRANCH)
        or not labels or set(d.staff) != set(labels) or len(set(labels.values())) != len(labels)
        or any(not re.fullmatch(r'М[1-9][0-9]?', c) for c in labels.values())):
        raise PermissionError('branch_or_staff_scope')
    staff = _parameters(name, args, labels)
    if name == 'get_owner_income':
        return _owner_income(yc, d, labels, args)
    if name == 'get_capacity_plan':
        return _capacity(yc, d, staff, args)
    if name == 'get_service_starts':
        return _starts(yc, d, staff, args, price_cache)
    if name == 'model_unit_economics':
        return _scenario(yc, staff, args, price_cache)
    raise Clarify('Проверь задачу расчёта.')
