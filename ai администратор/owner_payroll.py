"""Read-only reconciliation of one salon day. No model, arbitrary paths or payments."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import logging
import re
import time

import requests

BRANCH = 503759
LOG = logging.getLogger(__name__)
MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
DATE = re.compile(r'(?<![\w.])(?:20\d\d-\d\d-\d\d|\d{1,2}\.\d{1,2}(?:\.20\d\d)?|'
                  r'\d{1,2}\s+(?:' + '|'.join(MONTHS) + r')(?:\s+20\d\d)?|сегодня|вчера|позавчера)(?!\w|\.\d)')
INTENT = re.compile(r'\bведомост[а-я]*\b|\bрасчет\w*\s+за\s+день\b|\b(?:закро[йе]|закры|начисл|провед|сформир|провест)\w*\b.{0,48}\b(?:зарплат\w*|зп|смен\w*\s+в\s+расчет\w*)\b')


def matches(text):
    return bool(INTENT.search(text.casefold().replace('ё', 'е')))


def parse_day(text, today):
    """Reject ranges, future dates and unsupported qualifiers, never reinterpret them as today."""
    q = ' '.join(text.casefold().replace('ё', 'е').split())
    parts = DATE.findall(q)
    if len(parts) > 1:
        raise ValueError
    rest = DATE.sub(' ', q)
    if re.search(r'\d|недел|месяц|завтра|прошл|понедель|вторник|сред[ау]|четверг|пятниц|суббот|воскресен|'
                 r'квартал|период|выходн|кажд|предыдущ|позавч|январ|феврал|март|апрел|\bма[ейя]\b|июн|июл|август|сентябр|октябр|ноябр|декабр', rest):
        raise ValueError
    if not parts:
        if re.search(r'\b(?:за|на|от|с|по|год)\b', rest) and not re.search(r'\bза (?:(?:сегодняшний |этот )?день|смену)\b', rest):
            raise ValueError
        return today
    token = parts[0]
    relative = {'сегодня':0, 'вчера':1, 'позавчера':2}
    if token in relative:
        return today - timedelta(days=relative[token])
    if '-' in token:
        day = date.fromisoformat(token)
    else:
        d, m, *year = token.replace('.', ' ').split()
        m = MONTHS.index(m) + 1 if m in MONTHS else int(m)
        candidate = int(year[0]) if year else today.year - int((m,int(d)) > (today.month,today.day))
        day = date(candidate, m, int(d))
        if not year and candidate < today.year and (today-day).days > 31:
            raise ValueError
    if day > today:
        raise ValueError
    return day


class Missing(Exception):
    """Only stable internal categories may leave the reader."""


def money(value):
    if type(value) not in (str,int,float) or not re.fullmatch(r'-?\d{1,12}(?:\.\d{1,6})?', str(value)):
        raise Missing('format')
    amount = Decimal(str(value))
    if amount != amount.quantize(Decimal('0.01')):
        raise Missing('format')
    return amount


def rub(value):
    value = Decimal(str(value))
    return (f'{value:,.0f}' if value == int(value) else f'{value:,.2f}').replace(',', ' ').replace('.', ',') + ' ₽'


class Reader:
    """Use the salon's existing connection. Only three documented salary GETs."""
    def __init__(self, yc, session, budget=21):
        self.base = str(yc.base_url).rstrip('/')
        if (str(yc.company_id) != str(BRANCH) or self.base not in (
            'https://api.yclients.com/api/v1','https://api.yclients.ru/api/v1',
            'https://partner-api.yclients.ru/api/v1')):
            raise Missing('connection')
        self.session, self.headers = session, yc.headers
        self.end = time.monotonic() + budget
        self.next = 0

    def _get(self, suffix, params):
        wait = self.next - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        timeout = min(4., self.end - time.monotonic())
        if timeout < .2:
            raise Missing('timeout')
        self.next = time.monotonic() + .26
        url = f'{self.base}/company/{BRANCH}/salary/{suffix}'
        response = self.session.get(url, headers=self.headers, params=params, timeout=timeout,
                                    allow_redirects=False)
        if response.status_code != 200:
            raise Missing('http_' + str(response.status_code))
        body = response.json()
        if not isinstance(body, dict) or body.get('success') is not True:
            raise Missing('format')
        return body

    def inspect(self, sid, day, today):
        if type(sid) is not int or sid < 1:
            raise Missing('staff')
        # Include surrounding pay periods so a weekly statement is not treated as a free day.
        listing = self._get(f'payroll/staff/{sid}/calculation/', dict(
            date_from=str(day - timedelta(days=31)), date_to=str(min(day + timedelta(days=31), today))))
        rows = listing['data']
        count = (listing.get('meta') or {}).get('count')
        if not isinstance(rows,list) or type(count) is not int or count != len(rows):
            raise Missing('incomplete')
        found = []
        for row in rows:
            if row['company_id'] != BRANCH or row['staff_id'] != sid:
                raise Missing('staff')
            start, end = date.fromisoformat(row['date_from']), date.fromisoformat(row['date_to'])
            if start > end:
                raise Missing('range')
            if start <= day <= end:
                found.append(row)
        if len(found) > 1:
            return 'blocked', 'несколько ведомостей за этот день'
        if found:
            entry = found[0]
            if entry['date_from'] != str(day) or entry['date_to'] != str(day):
                return 'blocked', 'есть ведомость за период, включающий этот день'
            if entry['status'] == 'draft':
                return 'blocked', f'уже есть черновик на {rub(money(entry["amount"]))}'
            cid = entry['id']
            if entry['status'] != 'confirmed' or type(cid) is not int or cid < 1:
                raise Missing('status')
            doc = self._get(f'payroll/staff/{sid}/calculation/{cid}', None)['data']
            if any(entry[k] != doc[k] for k in ('id','company_id','staff_id','date_from','date_to','status')):
                raise Missing('changed')
            amount = money(doc['amount'])
            if money(entry['amount']) != amount:
                raise Missing('changed')
            items = doc['salary_items']
            if not isinstance(items, list) or not items or any(
                    x['salary_discrepancy'] is not None or x['date'] != str(day) for x in items):
                return 'blocked', 'начисление есть, проверь позиции и расхождения в YCLIENTS'
            if (doc.get('currency') or {}).get('symbol','₽') != '₽':
                raise Missing('currency')
            return 'confirmed', amount
        calc = self._get(f'period/staff/{sid}/',dict(date_from=str(day), date_to=str(day)))['data']
        if (calc.get('currency') or {}).get('symbol') != '₽':
            raise Missing('currency')
        return 'estimate', money(calc['salary'])


def compare(yc, day, today, staff):
    out = {}
    with requests.Session() as session:
        try:
            reader = Reader(yc, session)
        except Missing:
            return out
        for item in staff:
            sid = item['staff_id']
            try:
                out[sid] = reader.inspect(sid, day, today)
            except (Missing, requests.RequestException, KeyError, TypeError, AttributeError,
                    ValueError, InvalidOperation) as exc:
                reason = str(exc) if isinstance(exc, Missing) else type(exc).__name__
                LOG.info('CEO payroll read unavailable kind=%s', reason)
                if reason in {'http_401','http_403','http_429','timeout'}:
                    break
    return out


def describe(snapshot, results, now):
    """A row belongs to one employee and one day. Never add unknowns as zero."""
    day = date.fromisoformat(snapshot['day'])
    names = set()
    issues = list(snapshot['issues'])
    lines = []
    confirmed = pending = missing = empty = 0
    for row in snapshot['staff']:
        sid, amount = row['staff_id'], row['amount']
        if sid in names or type(sid) is not int or sid < 1 or amount < 0:
            raise ValueError('staff')
        names.add(sid)
        state, value = results.get(sid, ('missing', None))
        if state == 'missing':
            missing += 1
        if amount == 0 and (state == 'missing' or (state == 'estimate' and value == 0)):
            empty += 1
            continue
        detail = (f"{row['base']} × {rub(row['rate'])}" if row['role'] == 'admin'
                  else f"{rub(row['base'])} × {row['rate']}%")
        if state == 'blocked':
            note = value
            issues.append('Есть пересечение, черновик или расхождение. Сначала проверь существующую ведомость.')
        elif state == 'missing':
            note = 'статус в YCLIENTS неизвестен'
        elif state not in {'estimate', 'confirmed'}:
            raise ValueError('status')
        elif value != amount:
            label = 'начислено' if state == 'confirmed' else 'расчёт'
            note = f'в YCLIENTS {label} {rub(value)}, разница {rub(value - amount)}'
            issues.append('Расчёт MAYA и данные YCLIENTS расходятся. Проверь схему, скидки и дополнительные начисления.')
        elif state == 'confirmed':
            note = 'начисление подтверждено, повторять не нужно'
            confirmed += amount
        else:
            note = 'расчёт совпал, ведомость за день не найдена'
            pending += amount
        lines.append(f"{row['name']} · {detail} = {rub(amount)}\n{note[0].upper() + note[1:]}.")
    if not names or snapshot['total'] != sum(row['amount'] for row in snapshot['staff']):
        raise ValueError('total')
    if missing:
        issues.append(f'Не удалось проверить начисления в YCLIENTS по {missing} из {len(names)} сотрудников. '
                      'Проверь раздел «Расчёт за день» до любых действий.')
    if day == now.date() and now.hour < 21:
        issues.append('Рабочий день ещё идёт. Сверь суммы повторно после окончания смен.')
    title = f"Ведомость за {day:%d.%m.%Y} · {now:%H:%M} МСК"
    if issues:
        headline = 'Нужна сверка. Не повторяй начисления до проверки.'
    elif pending:
        headline = f'По расчёту без ведомости осталось {rub(pending)}.'
    elif confirmed:
        headline = 'YCLIENTS подтвердил начисления за день по всем строкам расчёта.'
    else:
        headline = 'Начислений по этому расчёту нет.'
    text = [title, headline,
            f"Расчёт MAYA для команды — {rub(snapshot['total'])}. Визитов — {snapshot['visits']}. "
            'Твои личные услуги исключены.']
    if confirmed:
        text.append(f'Совпали с проведёнными ведомостями — {rub(confirmed)}.')
    text.extend(lines)
    if empty:
        text.append(f'Строк с нулевым расчётом MAYA — {empty}.')
    if issues:
        text.extend(dict.fromkeys(issues))
    elif pending:
        text.append('В YCLIENTS открой «Расчёт зарплат» → «Расчёт за день». Выбери указанную дату и проверь '
                    'только сотрудников без ведомости. После начисления запроси повторную сверку.')
    text.append('API YCLIENTS не разрешает сторонним программам автоматически проводить ведомости (открыто только чтение), поэтому я не создавала начислений и не проводила выплат.')
    return '\n\n'.join(text)


def answer(yc, now, question, previous=None):
    from zoneinfo import ZoneInfo
    import owner_payroll_day
    now = now.astimezone(ZoneInfo('Europe/Moscow'))
    if str(yc.company_id) != str(BRANCH):
        raise PermissionError('branch')
    try:
        day = date.fromisoformat(previous) if previous else parse_day(question, now.date())
        if day > now.date():
            raise ValueError
    except ValueError:
        return dict(question='Сверка ведомости', reply='Укажи один прошедший день или сегодня. Например, «Проверь ведомость за вчера». Ничего не начисляла.')
    label = f'{day:%d.%m.%Y}'
    public = dict(question=f'Сверь ведомость за {label}',payroll_day=day.isoformat(),
                  context=dict(question=f'Ведомость за {label}',reply='Запрос сверки ведомости за один день.',filters={},reads=[]))
    try:
        snapshot = owner_payroll_day.build(yc, day, now)
        if snapshot['day'] != str(day):
            raise ValueError('date')
        results = compare(yc, day, now.date(), snapshot['staff'])
        public['reply'] = describe(snapshot, results, now)
        public['reply'] += f'\n\nДля новой проверки напиши «Сверь ведомость за {label}».'
        public['sources'] = [dict(title='Кабинет YCLIENTS',url='https://www.yclients.ru/signin'),
                             dict(title='Инструкция «Расчёт за день»',url='https://support.yclients.ru/559')]
    except owner_payroll_day.Unavailable as exc:
        public['reply'] = f'Ведомость за {label}. {exc} Ничего не начисляла.'
    except Exception as exc:
        LOG.warning('CEO payroll check incomplete kind=%s',type(exc).__name__)
        public['reply'] = f'Не удалось полностью сверить ведомость за {label}. Ничего не начисляла.'
    return public
