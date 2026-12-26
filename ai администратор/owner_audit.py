"""A local, read-only audit when a multi-source CEO analysis cannot be completed."""
from datetime import date, timedelta
from fractions import Fraction
import re


def _whole(n):
    return type(n) is int and 0 <= n < 10**13


def _full(report):
    return (isinstance(report, dict) and 'error' not in report and 'source_group_count' not in report
            and report.get('staff_code') is None and report.get('weekday') is None
            and report.get('hour_from', 0) == 0 and report.get('hour_to', 24) == 24
            and not report.get('last_day_cutoff_msk') and not report.get('baseline_history_incomplete'))


def _totals(row):
    n, s = row['visits'], row['services_rub']
    if not _whole(n) or not _whole(s) or (s and not n):
        raise ValueError
    return n, s


def _side(row, codes):
    start, end = (date.fromisoformat(row[k]) for k in ('start_date', 'end_date'))
    if start > end or set(row['by_master']) != codes:
        raise ValueError
    n, s = _totals(row)
    if not n or not s:
        raise ValueError
    staff = {code: _totals(row['by_master'][code]) for code in sorted(codes, key=lambda k:int(k[1:]))}
    # The salon can include visits to former staff absent from today's roster.
    extra = n - sum(v for v, _ in staff.values()), s - sum(a for _, a in staff.values())
    if min(extra) < 0 or (extra[1] and not extra[0]):
        raise ValueError
    staff['other'] = extra
    return dict(start_date=start.isoformat(), end_date=end.isoformat(), visits=n, services_rub=s), staff


def _compare(report, codes):
    if any('задержива' in str(note).lower() for note in report.get('notes', [])):
        raise ValueError
    left, old = _side(report['baseline'], codes)
    right, new = _side(report['current'], codes)
    start, end, lo, hi = (date.fromisoformat(r[k]) for r in (left, right)
                          for k in ('start_date', 'end_date'))
    kind = report['compare_to']
    if kind == 'year':
        expected = date(hi.year - 1, 2, 28) if (hi.month, hi.day) == (2, 29) else hi.replace(year=hi.year-1)
    elif kind == 'previous':
        expected = lo - timedelta(days=1)
    else:
        raise ValueError
    if end != expected or end >= lo or end-start != hi-lo:
        raise ValueError
    v1, v2 = left['visits'], right['visits']
    s1, s2 = left['services_rub'], right['services_rub']
    volume = round(Fraction((v2-v1)*s1, v1))
    changes = {c: dict(visits_before=old[c][0], visits_after=new[c][0],
                       visits_delta=new[c][0]-old[c][0], services_delta_rub=new[c][1]-old[c][1])
               for c in old if c != 'other' or old[c][0] or new[c][0]}
    return dict(baseline=left, current=right, compare_to=kind, by_master=changes,
                services_delta_rub=s2-s1, visits_volume_effect_rub=volume,
                avg_ticket_effect_rub=s2-s1-volume, average_check_rub=round(Fraction(s2, v2)),
                active_masters=sum(new[c][0] > 0 for c in codes))


def _followup(report, summary):
    if (report.get('scope') != 'salon' or report.get('cutoff_msk')
            or report.get('compare_to') != summary['compare_to']):
        return
    for field, side in [('previous_period', 'baseline'), ('current_period', 'current')]:
        r, ref = report[field], summary[side]
        if any(r[k] != ref[k] for k in ('start_date', 'end_date')):
            return
        if r['visits_count'] != ref['visits'] or r['services_rub'] != ref['services_rub']:
            raise ValueError
    cohort = report.get('prior_cohort_followup') or {}
    prior, back, missing = (cohort.get(k) for k in
                            ('prior_unique_guests_count', 'returned_in_current_count', 'not_in_current_count'))
    if (all(map(_whole, (prior, back, missing))) and prior == back + missing
            and 0 < prior <= summary['baseline']['visits'] and back <= summary['current']['visits']):
        summary['cohort'] = dict(prior=prior, returned=back, missing=missing)


def _scenarios(summary):
    cur = summary['current']
    visits, services = cur['visits'], cur['services_rub']
    days = (date.fromisoformat(cur['end_date']) - date.fromisoformat(cur['start_date'])).days + 1
    # Explicit trial targets, never predictions. Use the unrounded current ticket.
    targets = (summary['active_masters'], max(1, days // 7), max(1, visits // 200), max(1, visits // 100))
    result = [dict(extra_visits=n, potential_rub=round(Fraction(services*n, visits))) for n in targets]
    result.append(dict(ticket_pct=2, potential_rub=round(Fraction(services*2, 100))))
    return result


def calculate(rows, valid_codes):
    """Only typed metrics and canonical dates reach the report. Empty means abstain."""
    if not valid_codes or not all(type(c) is str and re.fullmatch(r'М[1-9][0-9]?', c)
                                  for c in valid_codes):
        return {}
    reports = [(r.get('source'), r['result']) for r in rows if isinstance(r, dict) and _full(r.get('result'))]
    try:
        options = {}
        for name, r in reports:
            if name != 'compare_visit_metrics' or not r.get('current', {}).get('by_master'):
                continue
            result = _compare(r, set(valid_codes))
            if options.setdefault(result['compare_to'], result) != result:
                return {}
        summary = options.get('year') or options.get('previous')
        if (not summary or not summary['active_masters'] or not summary['average_check_rub']
                or any(s['current'] != summary['current'] for s in options.values())):
            return {}
        cur = summary['current']
        for name, r in reports:
            if name == 'investigate_performance_drop':
                _followup(r, summary)
            if r.get('start_date') != cur['start_date'] or r.get('end_date') != cur['end_date']:
                continue
            if name == 'analyze_guest_loyalty':
                cohort = r.get('salon',{}).get('retention',{}).get('within_30_days',{})
                n, back = cohort.get('eligible'), cohort.get('returned')
                if _whole(n) and _whole(back) and back <= n <= cur['visits'] and n:
                    summary['retention'] = dict(eligible=n, returned=back)
            if name == 'analyze_visit_quality':
                quality = r.get('summary',{})
                if quality.get('attended') == cur['visits'] and _whole(quality.get('no_shows')):
                    summary['no_shows'] = quality['no_shows']
            if name == 'analyze_guest_flow':
                risks = r.get('risk_by_last_master', {})
                threshold = r.get('lost_from_days')
                if (set(risks) == set(valid_codes) | {'other'} and _whole(threshold) and threshold
                        and all(_whole(bucket.get('lost')) for bucket in risks.values())
                        and r.get('current_as_of') and r['current_as_of'] >= cur['end_date']):
                    summary['absence'] = dict(as_of=date.fromisoformat(r['current_as_of']).isoformat(),
                                              days=threshold, guests=sum(x['lost'] for x in risks.values()))
        summary['scenarios'] = _scenarios(summary)
        return summary
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return {}


def _n(value, signed=False):
    sign = '+' if value > 0 and signed else '−' if value < 0 else ''
    return sign + format(abs(value), ',').replace(',', '\u202f')


def _dates(side):
    return '–'.join(date.fromisoformat(side[k]).strftime('%d.%m.%Y') for k in ('start_date','end_date'))


def _visits(n):
    if 11 <= n % 100 <= 14:
        return 'визитов'
    return 'визит' if n % 10 == 1 else 'визита' if 2 <= n % 10 <= 4 else 'визитов'


def missing(gaps):
    names={'get_owner_income':'доход владельца','get_finance_report':'кассу',
           'analyze_guest_flow':'переходы гостей','analyze_guest_loyalty':'возвраты гостей',
           'investigate_performance_drop':'причины изменения показателей',
           'analyze_visit_quality':'неявки и длительность визитов',
           'audit_cash_and_records':'расхождения в оплатах','analyze_reviews':'отзывы',
           'get_capacity_plan':'загрузку мастеров','compare_visit_metrics':'дополнительное сравнение'}
    items=[]
    for row in gaps:
        label=names.get(row['source'],'часть дополнительных данных')
        try:
            label+=' за '+_dates(row)
        except (KeyError, ValueError, TypeError):
            pass
        if label not in items:items.append(label)
    return 'Отдельно не удалось проверить '+', '.join(items)+'.'


def _check_for(row):
    """An investigation to try, not a judgement about a person or a cause."""
    if not row['visits_before'] or not row['visits_after']:
        return 'Проверить даты работы перед сравнением.'
    if row['visits_delta'] < 0:
        if row['services_delta_rub'] >= 0:
            return 'Проверить, какие услуги поддержали сумму при меньшем числе визитов.'
        return 'Сравнить отмены и загрузку за одинаковое число рабочих часов.'
    if row['services_delta_rub'] < 0:
        return 'Сверить состав услуг и условия скидок на даты визитов.'
    return 'Сопоставить долю повторных визитов за равные сроки.'


def render(summary):
    if not summary:
        return ''
    s = summary
    a, b = s['baseline'], s['current']
    lines = [
        'Сверила визиты в YCLIENTS за ' + _dates(b) + ' и ' + _dates(a) + '.',
        f"Визиты {_n(a['visits'])} → {_n(b['visits'])}. Сумма услуг {_n(a['services_rub'])} → "
        f"{_n(b['services_rub'])} ₽ ({_n(s['services_delta_rub'], True)} ₽).",
        f"При прежнем чеке изменение числа визитов дало бы {_n(s['visits_volume_effect_rub'], True)} ₽. "
        f"Вклад изменения чека — {_n(s['avg_ticket_effect_rub'], True)} ₽.",
        '', 'Изменения по мастерам',
    ]
    for code, row in s['by_master'].items():
        title = code if code != 'other' else 'Вне текущего состава'
        note = ' ' + _check_for(row) if code != 'other' else ''
        lines.append(f"{title} · визиты {_n(row['visits_before'])} → {_n(row['visits_after'])}, "
                     f"изменение суммы услуг {_n(row['services_delta_rub'], True)} ₽." + note)
    staff={k:r for k,r in s['by_master'].items() if k!='other'}
    largest=min(staff,key=lambda k:staff[k]['visits_delta'])
    if staff[largest]['visits_delta']<0:
        lines.append(f"Сначала стоит проверить график и число визитов за смену у {largest}. "
                     "Так можно отделить сокращение смен от снижения спроса.")
    lines.append('')
    if 'cohort' in s:
        c = s['cohort']
        lines.append(f"Из {_n(c['prior'])} гостей базового периода вернулись {_n(c['returned'])}. "
                     f"Без визита в новом периоде — {_n(c['missing'])}. Они ещё могут вернуться.")
    if 'retention' in s:
        r = s['retention']
        lines.append(f"Возврат новых гостей за 30 дней — {_n(r['returned'])} из {_n(r['eligible'])} "
                     "с полным сроком наблюдения.")
    if 'no_shows' in s:
        lines.append(f"Зафиксировано неявок — {_n(s['no_shows'])}.")
    if 'absence' in s:
        r = s['absence']
        day = date.fromisoformat(r['as_of']).strftime('%d.%m.%Y')
        lines.append(f"Отдельно по всей истории на {day} — {_n(r['guests'])} гостей "
                     f"без визита от {_n(r['days'])} дней и без новой записи.")
    if not ('cohort' in s or 'retention' in s):
        lines.append('Возврат гостей за сопоставимый срок подтвердить не удалось.')
    lines.extend(['Гипотезы для проверки — неудобные часы и отсутствие следующей записи после визита. '
                  'По журналу нельзя установить мотивы гостей или доказать потери денег.',
                  '', _scenario_text(s)])
    return '\n'.join(lines)


def _scenario_text(s):
    lines = [f"Пять вариантов на такой же срок при среднем чеке около {_n(s['average_check_rub'])} ₽"]
    prompts = (
        'Предлагать следующую дату при расчёте. Сравнить повторы у тех же мастеров',
        'Заполнять отмены из листа ожидания. Считать только состоявшиеся замены',
        'Дать гостю простой перенос при подтверждении. Сравнить неявки по одинаковым дням недели',
        'Проверить спрос на вечерние окна с тем же числом рабочих часов. Сравнить итог визитов по салону',
    )
    for text, goal in zip(prompts, s['scenarios']):
        n = goal['extra_visits']
        lines.append(f"• {text}. Если добавится {_n(n)} {_visits(n)}, это около +{_n(goal['potential_rub'])} ₽.")
    upsell = s['scenarios'][-1]
    lines.append(f"• Предлагать уход по запросу. Если чек вырастет на {upsell['ticket_pct']}% "
                 f"при тех же визитах, это +{_n(upsell['potential_rub'])} ₽.")
    lines.append('Это отдельные сценарии оборота услуг. Складывать их нельзя. Для оценки прибыли нужны расходы.')
    return '\n'.join(lines)


# Only applied after evidence.review and only to an independently calculated
# salon audit. Ordinary conversation, actions and selected guests bypass it.
_FIVE = re.compile(r'\b(?:пять|пяти|5)\b(?:[\s-]+\w+){0,3}\s+(?:решени|действи|идей|идеи|мер\b|вариант|способ|рекомендац|шаг|гипотез|предложен)')
_TEAM = re.compile(r'\b(?:кажд\w*|всех|всем)\s+(?:из\s+)?(?:мастер|барбер)|\bпо\s+(?:мастерам|барберам)')
_STAFF = re.compile(r'\b[мm]([1-9]\d?)\b')
_ITEM = re.compile(r'^\s*(?:[*•–—-]|\d{1,2}[.)])\s+')
_TITLE = re.compile(r'^(?:\d[.)]\s*)?(?:деньги|финансы|слабые места|экономика|разбор мастер\w*|мастера|'
                    r'выводы|итоги|риски|пять решени\w*|причины оттока|отток|факты|гипотезы|точки роста|рекомендации)\b')
_MONEY = re.compile(r'(?<![\d.,])(\d{1,14})\s*(?:₽|руб\w*)')
_TARGET = re.compile(r'(?<![\d.,])(\d{1,14})\s*(?:дополнительн\w*\s+)?(визит\w*|%)')
_IF = re.compile(r'\b(?:если|при|добав\w*|дополнительн\w*|цель|рост\w*|сценари\w*|даст|прирост)\b')
_RISK = re.compile(r'\b(?:потерял\w*|потер[ияью]\w*|теряем|убыт\w*|упущен\w*|недополуч\w*|ущерб\w*)\b')
_CERTAINTY = re.compile(r'\b(?:гарантирован\w*|точно заработаем|причина оттока\s*[-—]|ушли из-за|'
                        r'причина ухода\s*[-—]|отток вызван|точно потеря\w*)\b')


def _unsafe_claim(lines):
    for line in lines:
        if _CERTAINTY.search(line):
            return True
        # Arithmetic can establish a difference in services, never a proven
        # loss of sales, profit or a particular customer's motivation.
        if _RISK.search(line) and _MONEY.search(line):
            return True
    return False


def _heading(line):
    label = line.strip('# *')
    return label.endswith(':') or (len(label) < 70 and _TITLE.search(label)
                                   and not re.search(r'[\d₽.!?]', _ITEM.sub('', label)))


def _all_masters(lines, summary):
    needed = set(summary['by_master']) - {'other'}
    for line in lines:
        codes = _STAFF.findall(line)
        if len(codes) != 1:
            continue
        code = 'М' + codes[0]
        if code not in needed:
            continue
        row = summary['by_master'][code]
        a, b = row['visits_before'], row['visits_after']
        if re.search(rf'(?<!\d){a}\s*(?:→|->|до)\s*{b}(?!\d)', line):
            needed.remove(code)
    return not needed


def _all_scenarios(lines, summary):
    # Keep duplicate targets on small data sets. Each proposed action still
    # needs its own explanation, target and checked arithmetic.
    expected = [(s.get('extra_visits', s.get('ticket_pct')),
                 'visits' if 'extra_visits' in s else 'ticket', s['potential_rub'])
                for s in summary['scenarios']]
    actions = set()
    for line in lines:
        target = _TARGET.search(line)
        if not target or not _IF.search(line):
            continue
        amounts = _MONEY.findall(line)
        if not amounts:
            continue
        kind = 'ticket' if target[2] == '%' else 'visits'
        if kind == 'ticket' and 'чек' not in line:
            return False
        if len(amounts) != 1:
            return False
        projection = (int(target[1]), kind, int(amounts[0]))
        # Ignore list ordinals and the target itself when detecting repeats.
        action = ' '.join(re.findall(r'[а-яёa-z]+', line[:target.start()]))
        if not action or action in actions or projection not in expected:
            return False
        actions.add(action)
        expected.remove(projection)
    return len(actions) == 5 and not expected


def ensure_complete(question, answer, audit):
    """Repair incomplete complex audits locally. Never re-query a model or a customer."""
    if not audit:
        return answer
    q = question.casefold()
    team, five = bool(_TEAM.search(q)), bool(_FIVE.search(q))
    analysis = bool(re.search(r'\b(?:аудит\b|комплексн\w* разбор|разбор бизнес\w*)', q))
    if not ((analysis and (team or five)) or (team and five)):
        return answer
    lines = [re.sub(r'(?<=\d)[ \u00a0\u202f](?=\d{3}(?!\d))', '', line.strip().casefold())
             for line in answer.splitlines() if line.strip()]
    if _unsafe_claim(lines):
        return render(audit)
    empty = any(_heading(line) and (i + 1 == len(lines) or _heading(lines[i + 1]))
                for i, line in enumerate(lines))
    needs_hypotheses = re.search(r'отток|гипотез|предполож|причин', q)
    separated = re.search(r'гипотез|вероятн|предполож|по данным нельзя|возможн|не доказан', answer.casefold())
    if (not empty and (not team or _all_masters(lines, audit))
            and (not needs_hypotheses or separated)):
        if not five or _all_scenarios(lines, audit):
            return answer
        # Preserve vetted independent findings when the entire plan was
        # omitted. A partial or contradictory plan must be replaced as a unit.
        if (team and not any(_TARGET.search(line) and _MONEY.search(line) for line in lines)
                and any('гипотез' in line for line in lines)):
            return answer.rstrip() + '\n\n' + _scenario_text(audit)
    result = render(audit)
    # A verified short summary can be useful. Do not retain any fragment of an
    # incomplete list, a broken heading or an ungrounded draft during repair.
    if (len(lines) == 1 and len(answer) < 400 and not empty and not _ITEM.search(lines[0])
            and not _STAFF.search(lines[0]) and not _TARGET.search(lines[0])
            and re.search(r'\b(?:визит\w*|сумма услуг|чека)\b', lines[0])):
        result = answer.strip() + '\n\n' + result
    return result
