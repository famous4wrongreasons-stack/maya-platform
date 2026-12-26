"""Attach a verified denominator to cycle claims and distinguish price comparisons.
No API or model access. Only canonical records from this turn can supply figures.
"""
from datetime import date
import re


_RISK = re.compile(r'риск\w*|потерян\w*|отток\w*|ушедш\w*', re.I)
_ACTIVE = re.compile(r'\bактивн\w*|недавн\w* (?:гост|визит|клиент)', re.I)
_CYCLE = re.compile(r'цикл|интервал|просроч|задерж|опазд|срок|пора\b|подош|наступ|'
                    r'обычн\w* (?:дата|время)|(?:за|в|через|ближайш\w*)\s*14\s*(?:дн|день)', re.I)
_COST = re.compile(r'скидк|дисконт|прайс|\bцен[ыаеу]|ниже минимума|дешевле|стоимост', re.I)
_LOSS = re.compile(r'потер[яиюь]|теря[ею]|утеч|недобор|недоплат|недостач|убыт|недополуч|'
                   r'недоста[её]т|в минус|вручную|ручн\w* скид|долг\b|мимо касс', re.I)
_CAUTION = re.compile(r'не доказ|не подтвержд|проверить|сверить|не означа|нельзя|не счита|'
                      r'не (?:прям|факт|потер)|не говор|не доказательств|гипотез', re.I)
_CODE = re.compile(r'\bМ[1-9]\d?\b')
_NUMBER = re.compile(r'(?<![\w.,])\d{1,9}(?!\w|[.,]\d|\s*(?:₽|руб|%|дн))', re.I)
_JOIN = re.compile(r'(?<=\d)[\u00a0\u202f ](?=\d{3}(?!\d))')
_SPLIT = re.compile(r'(\n+|(?<=[.!?])[^\S\n]+)')
_RUB = re.compile(r'(?<![\w.,])(\d{1,12}(?:[.,]\d{1,2})?)\s*(?:₽|руб)', re.I)
_BULLET = re.compile(r'^\s*(?:[-•*]|\d{1,2}[.)])\s+')


def _cycles(report):
    by_staff = report.get('risk_by_last_master')
    if not isinstance(by_staff, dict) or not by_staff:
        return {}
    required = ('active','risk','overdue_cycle','due_14d')
    if any(not isinstance(row, dict) or not all(type(row.get(k)) is int and row[k]>=0 for k in required)
           or row['overdue_cycle']+row['due_14d']>row['active'] for row in by_staff.values()):
        return {}
    result = {code:tuple(row[k] for k in required) for code,row in by_staff.items()
              if isinstance(code, str) and _CODE.fullmatch(code)}
    if report.get('staff_code'):
        code = report['staff_code']
        return {code:result[code]} if isinstance(code, str) and code in result else {}
    result['salon'] = tuple(sum(row[k] for row in by_staff.values()) for k in required)
    return result


def _fix_cycles(text, report):
    """Repair only statements that attach actual cycle counts to a different cohort."""
    values = _cycles(report)
    lo, hi = report.get('risk_from_days'), report.get('lost_from_days')
    if not values or type(lo) is not int or type(hi) is not int or not 0 < lo < hi:
        return text
    try:
        day = date.fromisoformat(report['current_as_of']).strftime('%d.%m.%Y')
    except (KeyError,TypeError,ValueError):
        return text
    window = re.compile(rf'(?<!\d){lo}\s*[-–—−]\s*{hi-1}(?!\d)')
    chunks = _SPLIT.split(text)
    previous = ''
    replaced = set()
    for i in range(0, len(chunks), 2):
        clause = chunks[i]
        ids = set(_CODE.findall(clause))
        if not ids and previous:
            ids = set(_CODE.findall(previous))
        if len(ids)>1:
            previous = ''
            continue
        scope = next(iter(ids), report.get('staff_code') or 'salon')
        if scope not in values:
            previous = ''
            continue
        active, risk, due, soon = values[scope]
        numbers = set(map(int, _NUMBER.findall(_JOIN.sub('',clause))))
        has_cycle = bool(_CYCLE.search(clause) and (numbers & {due,soon} - {0}))
        risk_anchor = bool(_RISK.search(clause) or window.search(clause) or (
            risk in numbers and risk != active and re.search(r'(?i)\b(?:из|среди|у)\s+'+str(risk)+r'\b',clause)))
        if _ACTIVE.search(clause):
            previous = ''
            continue
        if has_cycle and (risk_anchor or previous):
            bullet = _BULLET.match(clause)
            prefix = (bullet[0] if bullet else '') + (f'{scope}. ' if scope!='salon' else '')
            if scope not in replaced:
                chunks[i] = (f'{prefix}На {day} без визита {lo}–{hi-1} дней и без новой записи — {risk}. '
                    f'Отдельно среди активных без новой записи ({active}) обычный срок визита уже наступил '
                    f'у {due}, в ближайшие 14 дней наступит ещё у {soon}.')
                replaced.add(scope)
            else:
                chunks[i] = ''
        previous = clause if risk_anchor or (previous and has_cycle) else ''
    return ''.join(chunks).strip()


def _fix_prices(text, reports):
    """Guard price claims only when the cash audit supplied price comparisons."""
    amounts = set()
    for report in reports:
        for key in ('record_price_difference_rub', 'below_catalog_discount_rub'):
            value = report.get(key)
            if type(value) in (int, float) and 0 < value < 10**12:
                amounts.add(value)
        for key, metric in (('record_price_by_master', 'difference_rub'), ('below_catalog_by_master','discount_rub')):
            group = report.get(key)
            if isinstance(group, dict):
                for row in group.values():
                    value = row.get(metric) if isinstance(row, dict) else None
                    if type(value) in (int, float) and 0 < value < 10**12:
                        amounts.add(value)
    if not amounts:
        return text
    chunks = _SPLIT.split(text)
    for i in range(0,len(chunks),2):
        sentence = chunks[i]
        if not _LOSS.search(sentence) or _CAUTION.search(sentence):
            continue
        linked = (i>=2 and _COST.search(chunks[i-2])
                  and re.match(r'(?i)^(?:это|из них|поэтому|отсюда|так|то есть)\b',sentence))
        context = chunks[i-2]+' '+sentence if linked else sentence
        if not _COST.search(context):
            continue
        money = {float(x.replace(',','.')) for x in _RUB.findall(_JOIN.sub('',context))}
        if not (amounts & money) and not re.search(r'(?i)ниже прайса|(?:текущ|сегодняшн)\w* (?:цен|прайс)',context):
            continue
        bullet = _BULLET.match(sentence)
        chunks[i] = (bullet[0] if bullet else '') + (
                     'Сравнение с текущим прайсом и снижение от исходной цены в записи могут пересекаться. '
                     'Для оценки потерь нужны условия акции и цены на дату визита.')
    return ''.join(chunks)


def repair_scopes(answer, rows):
    if not answer:
        return answer
    flows, prices = [], []
    for row in rows:
        if not isinstance(row, dict):
            continue
        data = row.get('result')
        if not isinstance(data, dict) or 'error' in data:
            continue
        if row.get('source') == 'analyze_guest_flow':
            flows.append(data)
        elif row.get('source') == 'audit_cash_and_records':
            prices.append(data)
    # Repeated comparison windows can contain the same current snapshot.
    # Never pick among contradictory snapshots or infer a salon from one worker.
    salon = [r for r in flows if not r.get('staff_code')]
    candidates = salon or flows
    if candidates:
        first = candidates[0]
        fields = ('staff_code','current_as_of','risk_from_days','lost_from_days','risk_by_last_master')
        if all(all(r.get(k)==first.get(k) for k in fields) for r in candidates):
            answer = _fix_cycles(answer, first)
    return _fix_prices(answer, prices)
