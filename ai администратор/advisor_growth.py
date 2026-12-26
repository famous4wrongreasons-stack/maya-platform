"""Read-only, local aggregation for MAYA CEO. No CRM rows or free text in model output."""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
import re
import sqlite3
from statistics import median

import club_insights as ci
from owner_analytics import Clarify, report_range, tool_date
from owner_tools import PERIOD, STAFF, _tool, _staff_id, _number

DAYS = timedelta(days=1)
_RANGE = {**PERIOD, "staff_code": STAFF}
TOOLS = [
    _tool("analyze_guest_loyalty",
          "Удержание и историческая ценность (LTV) новых клиентов. Даты первого визита в салон. "
          "Возврат в салон и к первому мастеру за 30/60/90 дней, суммы услуг и полностью оплаченных визитов.",
          _RANGE, PERIOD),
    _tool("analyze_guest_flow",
          "Последние переходы гостей к другим мастерам в выбранном периоде, текущие риски оттока "
          "и приближающиеся сроки повторного визита. Фильтр мастера для переходов означает от кого уходят.",
          _RANGE, PERIOD),
    _tool("analyze_visit_quality",
          "Неявки, видимые удалённые записи, незакрытые визиты и оборот услуг за час записи. "
          "До 92 дней включительно. В разбивке по услугам только визиты с одной услугой.",
          _RANGE, PERIOD),
    _tool("analyze_ad_performance",
          "Сохранённая реклама VK и Яндекс Директ по объявлениям, подтверждённые источники, "
          "стоимость привлечения, ROAS, повторы и предложения по бюджету. period — последние 28 полных дней, "
          "yesterday — вчера, lifetime — накопленные оплаты по первому источнику. Только чтение.",
          {"period":{"type":"string","enum":["period","yesterday","lifetime"]},
           "source":{"type":"string","enum":["all","vk","direct"]}}),
    _tool("analyze_reviews",
          "Оценки нашего салона на Яндекс Картах и в 2ГИС, темы в отзывах с низкими и высокими оценками. "
          "Сохранённые отзывы за 30 дней, 90 дней или год.",
          {"days":{"type":"integer","enum":[30,90,365],"minimum":30,"maximum":365}}),
]
_SCHEMAS = {t["function"]["name"]:t["function"]["parameters"] for t in TOOLS}


def _pct(n, total):
    return round(100 * n / total, 1) if total else None


def _rub(kopecks):
    return round(kopecks / 100, 2) if _number(kopecks) is not None else None


def _day(event):
    return date.fromisoformat(event[3][:10])


def _receipt(event, data):
    key = str(event[0])
    receipt = data.get("receipts", {}).get(key)
    if receipt is not None:
        return _rub(receipt[0])
    if data.get("payments", {}).get(key) == 1:
        return _number(event[6])
    return None


def _cohort(guests, data, today, sid=None):
    # Each tuple is a guest's first day and completed records through the analysis date.
    totals, settled = [], []
    unpaid_or_unknown = 0
    windows = {n: Counter() for n in (30, 60, 90)}
    for first, history in guests:
        totals.append(sum(e[6] for e in history))
        payments = [_receipt(e, data) for e in history]
        unpaid_or_unknown += sum(x is None for x in payments)
        settled.extend(x for x in payments if x is not None)
        ages = [(_day(e)-first).days for e in history]
        next_visit = min((age for age in ages if age>0), default=None)
        same = min((age for age,e in zip(ages,history) if e[2]==sid and age>0), default=None)
        for n, group in windows.items():
            if (today-first).days <= n:  # Wait for the last follow-up day to close.
                continue
            group['eligible'] += 1
            group['back'] += int(next_visit is not None and next_visit <= n)
            group['same'] += int(same is not None and same <= n)
            # Compare LTV at equal ages, without silently dropping guests with no repeat visit.
            for age,payment in zip(ages,payments):
                if age<=n:
                    group['unknown'] += int(payment is None)
                    group['paid'] += payment or 0
    rates = {}
    for n, counts in windows.items():
        eligible, back = counts['eligible'], counts['back']
        row = dict(eligible=eligible, returned=back, returned_pct=_pct(back, eligible))
        row['mean_paid_ltv_rub'] = round(counts['paid']/eligible,2) if eligible and not counts['unknown'] else None
        if sid is not None:
            row.update(same_master=counts['same'], same_master_pct=_pct(counts['same'],eligible))
        rates[f'within_{n}_days'] = row
    count = len(totals)
    return dict(new_guests=count, retention=rates,
                mean_services_rub=round(sum(totals)/count, 2) if count else None,
                median_services_rub=median(totals) if count else None,
                paid_services_rub=round(sum(settled),2) if settled else None,
                mean_paid_ltv_rub=round(sum(settled)/count,2) if count and not unpaid_or_unknown else None,
                unconfirmed_full_payments=unpaid_or_unknown)


def _loyalty(d, labels, lo, hi, staff_code):
    groups = defaultdict(list)
    all_guests = []
    for g in d.people.values():
        history = g['past']
        if not history:
            continue
        first = _day(history[-1])
        if not lo <= first <= hi:
            continue
        masters = {e[2] for e in history if _day(e) == first}
        item = (first, history)
        all_guests.append(item)
        if len(masters) == 1 and next(iter(masters)) in labels:
            groups[next(iter(masters))].append(item)
    staff = {code:_cohort(groups[sid], d.data, d.day, sid)
             for sid,code in labels.items() if not staff_code or code==staff_code}
    return dict(salon=_cohort(all_guests, d.data, d.day), by_master=staff,
                unassigned_first_master=len(all_guests)-sum(map(len, groups.values())),
                note='Когорта по первому дню визита в доступной истории салона. Несколько мастеров в первый '
                     'день учитываются только по салону. В возврат входят другие дни, знаменатель — гости с '
                     'полным сроком наблюдения. Если eligible=0, вывод об удержании пока невозможен. '
                     'Ценность — накопленные услуги у всех мастеров по сегодня, без экстраполяции будущих оплат. '
                     'Частичные и неизвестные оплаты исключены из подтверждённых сумм. '
                     'Сравнивай когорты по средним оплатам за одинаковый срок с первого дня включительно. '
                     'Общий накопленный итог зависит от длительности наблюдения.')


def _flow(d, labels, lo, hi, staff_code, limit):
    import owner_growth
    moves, primary_moves, risks = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    ambiguous = 0
    for g in d.people.values():
        past = g['past']
        if not past:
            continue
        latest = {e[2] for e in past if _day(e)==_day(past[0])}
        bucket = labels.get(past[0][2]) if len(latest)==1 else None
        current = risks[bucket or 'other']
        status = d.person(g,0,limit)['status']
        current[status] += 1
        if status == 'active':
            segment = owner_growth.segment(d,g,limit)
            if segment:
                kind, elapsed, cycle = segment
                if kind == 'due':
                    current['overdue_cycle'] += 1
                elif cycle and 0 < cycle-elapsed <= 14:
                    current['due_14d'] += 1

        # One outbound transition per customer. Never infer an order inside the same visit day.
        history = [e for e in past if _day(e)<=hi]
        if not history or _day(history[0])<lo:
            continue
        last = _day(history[0])
        older = [e for e in history if _day(e)<last]
        if not older:
            continue
        previous = {e[2] for e in older if _day(e)==_day(older[0])}
        final = {e[2] for e in history if _day(e)==last}
        if len(final)!=1 or len(previous)!=1:
            ambiguous += 1
            continue
        source, target = next(iter(previous)), next(iter(final))
        destination = labels.get(target, 'other')
        if source!=target:
            moves[labels.get(source, 'other')][destination] += 1
        main, n = Counter(e[2] for e in older).most_common(1)[0]
        if main != target and n>=2 and 2*n > len(older):
            primary_moves[labels.get(main, 'other')][destination] += 1

    statuses = ('active','booked','check','risk','lost')
    keys = (*statuses,'overdue_cycle','due_14d')
    # The selected dates limit transitions only. Status counts form a partition
    # at d.day; both cycle counts are subsets of the active bucket exclusively.
    by_last = {code:{k:risks[code][k] for k in keys}
               for code in list(labels.values())+['other'] if not staff_code or code==staff_code}
    counts = {k:sum(r[k] for r in by_last.values()) for k in keys}
    return dict(current_as_of=str(d.day), risk_from_days=limit//2, lost_from_days=limit,
                risk_by_last_master=by_last,
                guest_status_counts={k:counts[k] for k in statuses},
                active_cycle=dict(parent='active', as_of=str(d.day), last_master=staff_code or 'salon',
                                  active_without_booking=counts['active'],
                                  overdue_cycle=counts['overdue_cycle'], due_14d=counts['due_14d']),
                cycle_scope='Оба срока относятся только к активным без записи. Группа риска отдельная.',
                status_scope='Срез на текущую дату. Период отчёта относится только к переходам.',
                changes_from_to={src:dict(row) for src,row in moves.items() if not staff_code or src==staff_code},
                former_primary_to={src:dict(row) for src,row in primary_moves.items() if not staff_code or src==staff_code},
                ambiguous_salon_transitions=ambiguous,
                note='Последний визит в периоде против предыдущего дня визита. Одна смена мастера на гостя, '
                     'не доказательство ухода навсегда. Отдельно бывший основной мастер до последнего дня '
                     '(от двух визитов и больше половины). Показатели пересекаются. '
                     'Риски на сегодня по последнему мастеру, без будущей записи и незакрытых визитов. '
                     'Внутри активных — срок уже наступил или ожидается за 14 дней по обычному интервалу. '
                     'Это ориентир, не вероятность оттока.')


# Render only canonical catalogue labels. A note entered as a service must never reach the model.
_TITLES = (
    'Мужская стрижка', 'Стрижка машинкой + фейд', 'Бритьё головы', 'Моделирование бороды',
    'Окантовка бороды', 'Гладкое бритьё лица', 'Окантовка', 'Окантовка волос', 'Укладка',
    'Детская стрижка', 'Тонирование головы', 'Камуфляж бороды', 'Камуфляж седины',
    'Массаж головы', 'Бритьё лица', 'Коррекция бровей', 'Стрижка бороды',
    'Стрижка машинкой', 'Стрижка под одну насадку', 'Уход за лицом', 'Восковая депиляция',
)
_SERVICES = {ci.normalized(k):k for k in _TITLES}


def _outcome(row):
    # Deletions can include corrections. The ordinary record list may not include every cancellation.
    att = {ci.number(row.get(k)) for k in ('attendance','visit_attendance')}
    if any(str(row.get(k)).strip().lower() in ('1','true') for k in ('deleted','is_deleted')):
        return 'deleted'
    if -1 in att:
        return 'uncertain' if 1 in att else 'no_show'
    return 'attended' if 1 in att else 'uncertain'


def _yield(row):
    closed = row['attended']+row['no_show']
    minutes = row['minutes']
    return dict(attended=row['attended'], no_shows=row['no_show'], unclosed_or_conflicting=row['uncertain'],
                deleted_seen=row['deleted'] or None, no_show_pct=_pct(row['no_show'],closed),
                measured_visits=row['measured'], minutes=minutes,
                services_rub=_rub(row['gross']) if minutes else None,
                gross_per_hour_rub=_rub(row['gross']*60/minutes) if minutes else None)


def _quality(yc,d,labels,lo,hi,staff_code):
    from ad_performance import amount
    if (hi-lo).days>=92:
        raise Clarify('Для детализации журнала возьми до 92 дней за один запрос.')
    staff, services = defaultdict(Counter), defaultdict(Counter)
    total = Counter()
    for rec in ci._pages(yc,str(lo),str(hi)):
        parts = ci.real_services(rec)
        if not parts:
            continue
        start = ci.stamp(rec)
        if start is None or not lo<=start.date()<=hi:
            raise Clarify('В журнале есть запись с неподтверждённой датой.')
        if start>d.now:
            continue
        code = labels.get(_staff_id(rec),'other')
        if staff_code and code!=staff_code:
            continue
        kind = _outcome(rec)
        for target in (staff[code],total):
            target[kind] += 1
        if kind!='attended':
            continue
        minutes = ci.duration(rec)
        if not minutes or any(s.get('cost') is None for s in parts):
            continue
        try:
            # YCLIENTS cost already covers the full service line.
            gross = sum(amount(p['cost']) for p in parts)
        except (ValueError,ArithmeticError,TypeError):
            continue
        targets = [staff[code], total]
        if len(parts)==1 and len(rec['services'])==1:
            title = _SERVICES.get(ci.normalized(parts[0].get('title')))
            if title:
                targets.append(services[title])
            else:
                total['unnamed'] += 1
        else:
            total['complex'] += 1
        for target in targets:
            target.update(minutes=minutes, gross=gross, measured=1)
    ranked = sorted(services, key=lambda t:services[t]['gross']/services[t]['minutes'], reverse=True)
    return dict(summary=_yield(total), by_master={code:_yield(c) for code,c in staff.items()},
                single_service=[dict(service=k,**{field:v for field,v in _yield(services[k]).items()
                                  if field in ('measured_visits','minutes','services_rub','gross_per_hour_rub')}) for k in ranked],
                mixed_excluded_from_ranking=total['complex'], other_titles_excluded=total['unnamed'],
                note='Записи с услугами до текущего времени. Неявки по отметке −1 среди пришедших и неявок. '
                     'Удалённые строки — только видимые в журнале, включая возможные исправления. '
                     'Полное число отмен из него неизвестно. Оборот за час по сумме услуг и длительности '
                     'состоявшихся записей с известными данными, без учёта себестоимости или факта оплаты. '
                     'Комплексный визит нельзя разнести по услугам без индивидуальной длительности.')


# ad_performance stores all money as integer kopecks. The model sees only rubles.
_COUNT_KEYS = ('bookings','attended','unknown','paid','new','repeaters','returns','clicks')
_MONEY_KEYS = {'sales':'sales_rub','firstSales':'first_sales_rub','returnSales':'returns_rub',
               'spend':'spend_rub','cac':'cac_rub','balance':'sales_minus_spend_rub'}
_SIGNALS = {'no_cost':'нет расходов','check_link':'проверь метки записей','no_new':'проверь привлечение новых',
            'sample':'малая выборка','high_cost':'первые оплаты ниже затрат','measure':'продолжай измерять',
            'expensive':'высокая цена привлечения относительно других объявлений'}
_SOURCES = ('vk','direct')
_ORIGINS = ('app','site','message','manual','link')


def _ad_numbers(row, costs_available):
    out = {k:_number(row[k]) for k in _COUNT_KEYS if k in row}
    out.update({out_key:_rub(row[k]) for k,out_key in _MONEY_KEYS.items() if k in row})
    if not costs_available:
        for k in ('spend_rub','clicks','cac_rub','sales_minus_spend_rub'):
            out.pop(k,None)
    else:
        out['roas_pct'] = _number(row.get('roas'))
        if out.get('unknown') or not out.get('paid') or out.get('spend_rub') is None:
            out.update(roas_pct=None, sales_minus_spend_rub=None)
        if not out.get('spend_rub'):
            out['roas_pct'] = None
        if out.get('unknown') or not out.get('new') or not out.get('spend_rub'):
            out.update(cac_rub=None)
        if row.get('signal') in _SIGNALS and not out.get('unknown'):
            out['signal'] = _SIGNALS[row['signal']]
    origins = row.get('byOrigin',{})
    out['by_origin'] = {k:dict(bookings=_number(v.get('bookings')), paid=_number(v.get('paid')),
                               sales_rub=_rub(v.get('sales'))) for k,v in origins.items()
                        if k in _ORIGINS and (v.get('bookings') or v.get('paid'))}
    return out


def _inquiries(row):
    total,booked = _number(row.get('total')), _number(row.get('booked'))
    if total is None or booked is None or not 0<=booked<=total:
        return None
    return dict(total=total, booked=booked, booked_pct=_pct(booked,total))


def _ads(now, period='period', source='all'):
    import ad_performance
    stamp, report = ad_performance.last(now)
    if not report or not stamp or not report.get(period):
        return {'error':'Сохранённой рекламной сводки за этот период нет.'}
    window = report[period]
    end = tool_date(window['end'])
    if end != now.date()-DAYS or stamp > now.timestamp()+60:
        return {'error':'Дата сохранённой рекламной сводки не подтверждена.'}
    start = tool_date(window['start']) if window.get('start') else None
    if ((start and start>end) or (period=='yesterday' and start!=end)
            or (period=='period' and start!=end-(ad_performance.WINDOW-1)*DAYS)):
        return {'error':'Неверный период рекламной сводки.'}
    inquiries = window.get('inquiries') or {}
    vk_messages = {a['id']:_inquiries(a) for a in inquiries.get('ads',[])}
    channels, codes = {}, {}
    for channel in window['channels']:
        src = channel['source']
        if src not in _SOURCES or source not in ('all',src):
            continue
        costs = period!='lifetime' and channel.get('state')=='ok'
        ads = channel.get('ads',[])
        rows = []
        # Preserve the order shown in the cabinet, but never copy IDs, titles, URLs or targeting.
        for i, ad in enumerate(ads[:15],1):
            code = ('VK' if src=='vk' else 'ЯД')+'-'+str(i)
            codes[src,ad['id']] = code
            row = dict(code=code, **_ad_numbers(ad,costs))
            if src=='vk' and ad['id'] in vk_messages:
                row['inquiries'] = vk_messages[ad['id']]
            rows.append(row)
        channels[src] = dict(costs_available=costs, totals=_ad_numbers(channel,costs), ads=rows,
                             omitted_ads=max(0,len(ads)-len(rows)))
        if src=='vk' and inquiries:
            channels[src]['inquiries'] = _inquiries(inquiries)
    if not channels:
        return {'error':'Нет сведений по выбранному каналу.'}
    moves = []
    if period=='period':
        for move in report.get('moves',[]):
            src = move['source']
            donor = codes.get((src, move['donor']))
            recipient = codes.get((src,move['recipient']))
            if not donor or not recipient or not channels[src]['costs_available']:
                continue
            if channels[src]['totals'].get('unknown') or window.get('overall',{}).get('unknown'):
                continue
            moves.append(dict(source=src, donor=donor, recipient=recipient,
                              old_cac_rub=_rub(move['old']), target_cac_rub=_rub(move['target']),
                              suggested_test_rub=_rub(move['test'])))
    coverage = window if period=='lifetime' else window.get('overall',{})
    return dict(source='Сохранённая сводка VK, Яндекс Директа и YCLIENTS',
                as_of_msk=datetime.fromtimestamp(stamp, ci.TZ).strftime('%Y-%m-%d %H:%M'),
                state='cached' if now.timestamp()-stamp>=900 else 'ok',
                start_date=str(start) if start else None, end_date=str(end),
                period=period, channels=channels, suggested_moves=moves,
                partial_history=bool(window.get('partial')) if period=='lifetime' else None,
                salon_coverage={k:_number(coverage[k]) for k in ('unlinked','unmarked','missing','unknown',
                                'bookings','tagged','linked') if k in coverage},
                note='Код объявления — позиция внутри канала в выбранной сводке, может измениться. В отчёте '
                     'только привязанные источники. app и site — привязка к записи, message — к обращению, '
                     'manual — ручная отметка, link — метка ссылки. Источник не доказывает причинную связь. '
                     'ROAS в процентах по полностью оплаченным визитам, это не прибыль. '
                     'При unknown известна только часть оплат. Сравнение ведётся по дате визита. '
                     'Обращения VK считаются отдельно по дате обращения, запись могла появиться позднее. '
                     'Повторы отнесены к первичному источнику, к обороту их повторно не прибавляй. '
                     'В lifetime дана история оплат клиентов с известным первым источником без затрат. '
                     'Перенос бюджета — только идея для проверки.')


def _review_rows(lo, hi):
    # The general database.list_external_reviews helper performs a lazy schema migration.
    # This chat is read-only even on a fresh installation.
    import database
    uri = Path(database.DB_PATH).resolve().as_uri()+'?mode=ro'
    with closing(sqlite3.connect(uri,uri=True,timeout=2)) as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute("""
            SELECT source, rating, review_text, published_at, imported_at
              FROM external_reviews
             WHERE source IN ('yandex','2gis')
               AND substr(coalesce(nullif(published_at,''),imported_at),1,10) BETWEEN ? AND ?
             ORDER BY coalesce(nullif(published_at,''),imported_at) DESC LIMIT 1001
        """, (str(lo),str(hi)))]


def _reviews(now, days=30):
    import reputation
    hi = now.date()
    lo = hi-(days-1)*DAYS
    try:
        rows = _review_rows(lo,hi)
    except sqlite3.Error:
        return {'error':'Хранилище отзывов временно недоступно.'}
    if not rows:
        return {'error':'За этот период в приложении нет загруженных отзывов. На картах отзывы могут быть.'}
    result = {'start_date':str(lo),'end_date':str(hi),'limited':len(rows)>1000}
    rows = rows[:1000]
    analysis = reputation.analyze_reviews(rows)
    result.update({k:_number(analysis[k]) for k in ('reviews_count','avg_rating','negative_count','positive_count')})
    result.update(by_source={src:{k:_number(info.get(k)) for k in ('count','avg_rating')}
                             for src,info in analysis['by_source'].items() if src in ('yandex','2gis')},
                  themes=[dict(theme=t['theme'], mentions=_number(t.get('mentions')),
                               positive=_number(t.get('positive')),negative=_number(t.get('negative')))
                          for t in analysis['themes'] if t.get('theme') in reputation._THEMES],
                  dated_by_import=sum(not x.get('published_at') for x in rows),
                  note='Выборка загруженных отзывов, максимум 1000. При отсутствии даты публикации взята '
                       'дата импорта. Низкие оценки до 3, высокие от 4. Совпадения слов по темам '
                       'встречаются и в смешанных отзывах, это сигнал для проверки, а не установленная причина.')
    return result


def _scope(name,args,yc,d,labels):
    if (str(getattr(yc,'company_id',''))!=str(ci.BRANCH)
            or str(d.data.get('branch',ci.BRANCH))!=str(ci.BRANCH)
            or set(labels)!=set(d.staff) or len(set(labels.values()))!=len(labels)
            or not all(re.fullmatch(r'М[1-9][0-9]?',code) for code in labels.values())):
        raise PermissionError('branch_or_staff_scope')
    schema = _SCHEMAS.get(name)
    if (not schema or not isinstance(args,dict) or set(args)-schema['properties'].keys()
            or set(schema['required'])-args.keys()):
        raise Clarify('Проверь параметры анализа.')
    for field,value in args.items():
        spec = schema['properties'][field]
        if (type(value) is not {'integer':int,'string':str}[spec['type']]
                or ('enum' in spec and value not in spec['enum'])
                or (field=='staff_code' and value not in labels.values())):
            raise Clarify('Проверь параметры и мастера.')


def execute(name,args,*,yc,d,labels,limit,price_cache=None):
    _scope(name,args,yc,d,labels)
    if name=='analyze_ad_performance':
        return _ads(d.now,**args)
    if name=='analyze_reviews':
        return _reviews(d.now,**args)
    staff = args.get('staff_code')
    lo,hi = report_range(args['start_date'],args['end_date'],d.day)
    common = dict(start_date=str(lo),end_date=str(hi),staff_code=staff)
    if name=='analyze_visit_quality':
        return dict(common,source='YCLIENTS',as_of_msk=d.now.strftime('%Y-%m-%d %H:%M'),
                    **_quality(yc,d,labels,lo,hi,staff))
    if not getattr(d,'people',None) or not d.data.get('updated'):
        return {'error':'Не хватает истории визитов для анализа.'}
    stamp = datetime.fromtimestamp(d.data['updated'],ci.TZ)
    if (d.now-stamp).total_seconds()>900 or stamp>d.now+timedelta(minutes=1):
        return {'error':'Обновление истории задерживается. Нельзя подтвердить состав групп.'}
    common.update(source='История визитов YCLIENTS',as_of_msk=stamp.strftime('%Y-%m-%d %H:%M'),
                  unlinked_salon_visits=sum(lo<=_day(e)<=hi for e in d.unlinked),
                  scope='Только визиты, связанные с карточкой гостя. Первый визит по доступной истории.')
    if name=='analyze_guest_loyalty':
        return dict(common,**_loyalty(d,labels,lo,hi,staff))
    return dict(common,**_flow(d,labels,lo,hi,staff,limit))

