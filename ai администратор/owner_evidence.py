"""Typed, per-turn evidence for the CEO's analytical prose. No client records or text logs."""
from __future__ import annotations

from dataclasses import dataclass, replace
import math
import re

# Only named aggregates from a result row are observations. Never mine arbitrary
# descendants for individual record values, staff ids, constants or example rows.
_NAMES = {
    'visits': ('visits', 'visits_count', 'salon_visits_count'),
    'guests': ('unique_guests', 'unique_guests_count', 'guests_count', 'matched_guests_count'),
    'new': ('new_guests', 'new_guests_count'),
    'repeat': ('returning_guests', 'returning_guests_count'),
    'services': ('services_rub', 'salon_services_rub'),
    'paid': ('paid_services_rub',),
    'ticket': ('average_check_rub', 'avg_ticket_rub', 'avg_visit_ticket_rub'),
    'revenue': ('total_revenue',),
    'service_cash': ('service_revenue', 'cash_service_revenue_rub'),
    'goods': ('goods_revenue',),
    'income': ('revenue_after_all_payroll_rub',),
    'profit': ('net_profit_rub','profit_rub'),
    'payroll': ('hired_salary_total', 'accrued'),
    'utilization': ('utilization_pct',),
    'no_shows': ('no_shows',),
    'consents': ('consented_count',),
    'recipients': ('matched_recipients_count', 'with_active_push_device_count'),
    'group': ('source_group_count', 'group_size', 'scope_count'),
    'visited': ('visited_count',),
    'absent': ('absent_count',),
    'prior': ('prior_unique_guests_count',),
    'came_back': ('returned_in_current_count',),
    'missing': ('not_in_current_count',),
    'volume_effect': ('visits_volume_effect_rub',),
    'ticket_effect': ('avg_ticket_effect_rub',),
}
_FIELDS = {k: field for field, keys in _NAMES.items() for k in keys}
_COUNT = {'visits','guests','new','repeat','no_shows','consents','recipients','group','visited','absent',
          'prior','came_back','missing'}
_STAFF = re.compile(r'\b[МM]\d{1,2}\b', re.I)
_BASE = re.compile(r'\b(?:в\s+)?(?:прошл\w*|предыдущ\w*|базов\w*|год назад|ранее)\b')
_NOW = re.compile(r'\b(?:сейчас|теперь|текущ\w*|этом|стало)\b')
_MONTH = re.compile(r'\b(январ|феврал|март|апрел|ма[йяе]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*')
_DATE = re.compile(r'(?<!\d)(?:20\d\d-\d\d-\d\d|\d{1,2}\.\d{2}\.20\d\d)(?!\d)')
_YEAR = re.compile(r'\b20\d{2}\b(?!\s*(?:руб|₽|визит|гост|клиент|%))')
_LOSS = re.compile(r'сниз|сократ|падени|упал|упало|снижен|меньше|потер|просел|минус|спад')
_GAIN = re.compile(r'вырос|прибав|рост|увелич|больше|плюс|добавил')
_CHANGE = re.compile(r'изменени|разниц|динамик|дельт')
_CONDITIONAL = re.compile(r'\b(?:если|при условии|допустим|предположим|при сохранении|при скидке|при цене|при ставке|при графике|в сценарии|для примера)\b')
_METRIC = re.compile(r'\b(?:'
    r'(?P<ticket_effect>вклад (?:изменения |среднего )?чека)|'
    r'(?P<volume_effect>вклад (?:числа |количества )?визит\w*)|'
    r'(?P<ticket>средн\w+ чек\w*)|(?P<paid>оплаченн\w+ услуг\w*)|'
    r'(?P<goods>выручк\w+ (?:от |за |по )?товар\w*)|'
    r'(?P<service_cash>выручк\w+ (?:за |от |по )услуг\w*)|'
    r'(?P<services>(?:сумм\w+|выручк\w+|оборот\w*) услуг\w*)|'
    r'(?P<income>остат\w* после (?:всех )?зарплат\w*)|'
    r'(?P<profit>(?:чист\w* )?прибыл[ьи])|'
    r'(?P<payroll>зарплат\w+ мастер\w*)|(?P<revenue>выручк\w*|касс[аеуы])|'
    r'(?P<utilization>загрузк\w*)|(?P<no_shows>неяв\w*)|'
    r'(?P<new>(?:нов\w*|первичн\w*) (?:гост\w*|клиент\w*))|'
    r'(?P<repeat>(?:повторн\w*|вернувш\w*) (?:гост\w*|клиент\w*))|'
    r'(?P<missing>без визита в новом периоде|не вернулись)|(?P<came_back>вернулись)|'
    r'(?P<guests>(?:уникальн\w* )?(?:гост(?:ь|я|ю|ем|е|и|ей|ям|ями|ях)|клиент\w*))|'
    r'(?P<visits>визит\w*|посещени\w*)|(?P<consents>согласий|согласия|согласие)|'
    r'(?P<recipients>получател\w*)|(?P<group>исходн\w+ групп\w*)|'
    r'(?P<visited>пришли|посетили)|(?P<absent>не пришли|не приходили))\b')
# A value can be on either side of its label, or one side of a paired comparison.
_NUM = r'(?<!\w)(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d{1,3}(?:\.\d{3})+|\d+)(?:[,.]\d+)?'
_NUM_RE = re.compile(_NUM)
_TRANSITION = re.compile(r'(?P<left>'+_NUM+r')\s*(?:₽|руб\.?|%|визит\w*|гост\w*)?\s*'
                         r'(?:→|->|\bдо\b|[,;]\s*(?:а\s+)?(?:стало|теперь|сейчас))\s*(?P<right>'+_NUM+r')')
_MONEY = re.compile(r'^\s*(?:тыс|млн|₽|руб|р\.)')
_PERCENT = re.compile(r'^\s*(?:%|процент)')
_CODE = re.compile(r'[МM]\d{1,2}', re.I)


def _code(value):
    return value.upper().replace('M','М') if isinstance(value, str) and _CODE.fullmatch(value) else ''


def _day(value):
    s = str(value or '')[:10]
    return s if re.fullmatch(r'20\d\d-\d\d-\d\d', s) else ''


@dataclass(frozen=True)
class Observation:
    metric: str
    value: float
    master: str
    start: str
    end: str
    side: str
    operation: str = 'value'
    source: int = -1


def _rows(data, master):
    yield master, data
    staff = data.get('by_master')
    if isinstance(staff, dict):
        for tag, row in staff.items():
            if _code(tag) and isinstance(row, dict):
                yield _code(tag), row
    elif isinstance(staff, list):
        for row in staff:
            if isinstance(row,dict):
                yield _code(row.get('staff_code') or row.get('code')), row
    for key in ('total', 'salon', 'summary'):
        if isinstance(data.get(key), dict):
            yield master, data[key]


def _observations(data):
    """Derive changes only between the two sides of this very result."""
    master = _code(data.get('staff_code')) or _code(data.get('scope'))
    prior = {}
    for key, side in (('baseline','before'), ('previous','before'), ('previous_period','before'),
                      ('prior_to_date','before'), ('current','after'), ('current_period','after'),
                      ('actual','after'), ('','after')):
        part = data.get(key) if key else data
        if not isinstance(part,dict):
            continue
        start = _day(part.get('start_date') or part.get('month_start'))
        end = _day(part.get('end_date') or part.get('month_end'))
        for code, row in _rows(part,master):
            for name, value in row.items():
                field = _FIELDS.get(name)
                if not field or type(value) not in (int,float) or not math.isfinite(value):
                    continue
                if name.startswith('salon_'):
                    yield Observation(field,value,'',start,end,side)
                    continue
                yield Observation(field,value,code,start,end,side)
                if side == 'before':
                    prior[code,field] = value
                elif (code,field) in prior:
                    left = prior[code,field]
                    delta = value-left
                    yield Observation(field,delta,code,start,end,side,'delta')
                    if left:
                        yield Observation(field,100*delta/left,code,start,end,side,'rate')
                if name == 'service_revenue' and code:
                    yield Observation('services',value,code,start,end,side)
    if 'guests_count' in data and master:
        for field,name in (('visits','master_visits_count'),('services','master_services_rub')):
            if type(data.get(name)) in (int,float):
                yield Observation(field,data[name],master,'','','after')
    for key in ('cohort','prior_cohort_followup'):
        cohort = data.get(key)
        if not isinstance(cohort,dict):
            continue
        for k,n in cohort.items():
            field = {'prior':'prior','returned':'came_back','missing':'missing'}.get(k,_FIELDS.get(k))
            if field in ('prior','came_back','missing') and type(n) is int and n>=0:
                yield Observation(field,n,master,'','','after')


def sandbox_measures(result):
    """Project to allowlisted numeric fields only, without trusting codes, text or custom keys."""
    for row in _observations(result):
        yield row
    for code,row in _rows(result,''):
        for key,metric in [('gross_rub','services'),('revenue_rub','revenue')]:
            if type(row.get(key)) in (int,float) and math.isfinite(row[key]):
                yield Observation(metric,row[key],code,'','','after')


def _period(fragment):
    dates = []
    for item in _DATE.findall(fragment):
        dates.append('-'.join(reversed(item.split('.'))) if '.' in item else item)
    if dates:
        return dates[0],dates[-1]
    months = ['январ','феврал','март','апрел','ма','июн','июл','август','сентябр','октябр','ноябр','декабр']
    names = [next(i for i,v in enumerate(months,1) if x.startswith(v)) for x in _MONTH.findall(fragment)]
    years = _YEAR.findall(fragment)
    if names:
        return (years[0] if years else '')+f'-{names[0]:02}',(years[-1] if years else '')+f'-{names[-1]:02}'
    if len(years)==1 and re.search(r'\b(?:в|за|по|к)\s+20\d\d\b|\b20\d\d\s*год',fragment):
        return years[0],years[0]
    return '',''


def _date_ok(row, period):
    for part, date in zip(period,(row.start,row.end)):
        if not part:
            continue
        if not date:
            return False
        if (date[4:7] if part.startswith('-') else date[:len(part)]) != part:
            return False
    return True


def _metric(line, start, end):
    # Prefer an adjacent unit ("5 визитов"), then a preceding label ("визиты — 5").
    after = line[end:end+45]
    label = _METRIC.match(after.lstrip())
    if label and label.lastgroup in _COUNT:
        return label.lastgroup
    prior = list(_METRIC.finditer(line, max(0,start-60), start))
    if prior:
        between = line[prior[-1].end():start]
        if not re.search(r'[,;!?]|\d(?!\s*$)', _STAFF.sub('',between)):
            return prior[-1].lastgroup
    return ''


def _side(fragment):
    if _BASE.search(fragment):
        return 'before'
    if _NOW.search(fragment):
        return 'after'
    return ''


def _master(fragment, start):
    prior = list(_STAFF.finditer(fragment,0,start))
    if prior:
        return _code(prior[-1][0])
    codes = set(_code(x) for x in _STAFF.findall(fragment))
    return next(iter(codes)) if len(codes)==1 else ''


def _direction(fragment):
    if _LOSS.search(fragment):
        return -1
    if _GAIN.search(fragment):
        return 1
    return 0


def _scenario_error(text, scenarios, parse):
    """A target and its projected gain must belong to the same calculation."""
    if not scenarios or not _CONDITIONAL.search(text):
        return False
    target = re.search(r'('+_NUM+r')\s*(?:дополнительн\w*\s+)?(визит\w*|%)',text)
    if not target:
        return False
    key = 'ticket_pct' if target[2]=='%' else 'extra_visits'
    if key=='ticket_pct' and 'чек' not in text:
        return False
    gain = re.search(r'('+_NUM+r')\s*(тыс\.?|млн)?\s*(?:руб|₽)',text[target.end():])
    if not gain:
        return False
    scale = 1_000_000 if gain[2]=='млн' else 1000 if gain[2] else 1
    expected = [x['potential_rub'] for x in scenarios if x.get(key)==parse(target[1])
                and type(x.get('potential_rub')) in (int,float)]
    return bool(expected) and not any(abs(n-parse(gain[1])*scale)<0.5*scale for n in expected)

class Evidence:
    """Per-answer index. Restrict first, then compare. No mixing of arbitrary measures."""
    def __init__(self, facts):
        self.rows = {}
        self.scenarios = []
        self.comparisons = {}
        computed = {}
        for origin,fact in enumerate(facts):
            if not isinstance(fact,dict) or 'error' in fact:
                continue
            if fact.get('compare_to') in ('previous','year'):
                self.comparisons[origin]=fact['compare_to']
            for row in _observations(fact):
                self.rows.setdefault(row.metric,set()).add(replace(row,source=origin))
            for row in fact.get('_aggregates',()):
                if isinstance(row,Observation):
                    computed.setdefault(row.metric,set()).add(replace(row,source=origin))
            if isinstance(fact.get('scenarios'),list):
                self.scenarios.extend(x for x in fact['scenarios'] if isinstance(x,dict))
        # A free-form calculation cannot override a typed source observation.
        for metric,rows in computed.items():
            self.rows.setdefault(metric,rows)

    def _check(self, field, value, tolerance, code, side, period, op, direction, sources=None):
        rows = self.rows.get(field,())
        if not rows:
            return 'missing_metric'
        if code:
            rows = [row for row in rows if row.master == code]
        elif any(not row.master for row in rows):
            rows = [row for row in rows if not row.master]
        elif len({row.master for row in rows}) > 1:
            return 'ambiguous_master'
        if not rows:
            return 'master'
        if sources is not None:
            rows = [row for row in rows if row.source in sources]
        if any(period) and any(row.start for row in rows):
            rows = [row for row in rows if _date_ok(row,period)]
        if side or not any(period):
            rows = [row for row in rows if row.side == (side or 'after')]
        if not rows:
            return 'period'
        rows = [r for r in rows if r.operation == op]
        if not rows:
            return 'calculation'
        matches = {row.source for row in rows if (not direction or direction*row.value > 0)
                   and abs(abs(row.value)-value) < tolerance+1e-7}
        if not matches:
            return 'mismatch'
        if sources is not None:
            sources.intersection_update(matches)
        return ''

    def check(self, line, parse_number, heading=''):
        """Return a safe diagnostic and the residue still needing generic checks."""
        text = line.lower().replace('ё','е')
        if not _NUM_RE.search(text):
            return '', '', line
        if _scenario_error(text, self.scenarios, parse_number):
            return 'scenario','projection',line
        # Preserve dates as scope, but do not treat their components as observations.
        masked = _DATE.sub(lambda m:' '*len(m[0]),text)
        masked = _YEAR.sub(lambda m: '    ' if _MONTH.search(text[max(0,m.start()-14):m.start()])
                           or re.search(r'\b(?:в|за|по|к)\s*$',text[:m.start()]) else m[0],masked)
        masked = re.sub(r'(?<!\d)\d{1,2}:\d{2}(?!\d)|(?<!\d)\d{1,2}[./]\d{2}(?![\d%])'
                        r'(?!\s*(?:₽|руб|%))|^\s*\d{1,2}[.)]\s+',lambda m:' '*len(m[0]),masked)
        pairs = {}
        pair_sources = {}
        comparison_text = heading.lower()+' '+text
        mode = ('year' if re.search(r'год к году|год назад|прошл\w+ год',comparison_text)
                else 'previous' if re.search(r'предыдущ\w+ период',comparison_text) else '')
        origins = {i for i,v in self.comparisons.items() if v==mode}
        for m in _TRANSITION.finditer(masked):
            pairs[m.start('left')] = (m.start(),m.end(),'before')
            pairs[m.start('right')] = (m.start(),m.end(),'after')
            pair_sources[m.start()] = set(origins) if origins else {r.source for rows in self.rows.values() for r in rows}
        chars = list(line)
        labels = list(_METRIC.finditer(heading.lower()))
        previous = labels[-1].lastgroup if len(labels)==1 else ''
        last_pair = None
        for number in _NUM_RE.finditer(masked):
            lo,hi = number.span()
            left,right,side = pairs.get(lo,(lo,hi,''))
            prefix,tail = masked[:lo],masked[hi:]
            if re.match(r'\s*(?:дн\w*|день|час\w*|мин\w*|месяц\w*|лет|год\w*|недел\w*|смен\w*|из\s+\d)\b',tail):
                continue
            if _MONTH.match(tail.lstrip()) or (len(number[0])==4 and _YEAR.match(masked,lo) and
                                                (re.search(r'(?:за|в|по|к)\s*$',prefix) or _MONTH.search(prefix[-14:]))):
                continue
            field = _metric(masked,left,right)
            paired_change = last_pair is not None and re.fullmatch(r'[\s₽(,+−-]*',masked[last_pair[1]:lo])
            if paired_change and previous:
                field = previous
            if not field and side:
                pair_label = _METRIC.search(masked,left,right)
                if pair_label:
                    field = pair_label.lastgroup
            bare_master = re.search(r'\b[мm]\d+\s*[:—–=-]?\s*$',prefix)
            if not field and bare_master and not _MONEY.match(tail) and not _PERCENT.match(tail):
                if previous:
                    field = previous
                elif re.match(r'^\s*(?:[.,;!?]|$)',tail):
                    return 'missing_metric','master',line
            if not field and previous and re.search(r'\b(?:стало|теперь|сейчас)\s*$',prefix):
                field = previous
            if not field:
                continue
            previous = field
            if field=='guests' and re.search(r'\b(?:из|среди)\s+(?:этих\s+|тех\s+)?$',prefix):
                if 'group' in self.rows:
                    field = 'group'
                elif 'prior' in self.rows and _BASE.search(tail):
                    field = 'prior'
            if field == 'guests' and 'guests' not in self.rows and re.match(r'\s*(?:гост|клиент)',tail):
                # An unqualified guest count is used by many tools (e.g. cohorts, ads).
                # Never infer a visit count from it.
                if not self.rows.keys() & {'new','repeat','visits'} or any(x in masked for x in ('переш','вернул','ушл','потер','лояльн','из них','среди','из ')):
                    continue
            if field in ('visited','absent','consents','recipients','group','came_back','missing') and field not in self.rows:
                continue
            if field in ('income','payroll','no_shows','utilization','volume_effect','ticket_effect') and field not in self.rows:
                continue
            if field == 'service_cash' and not self.rows.get(field):
                field = 'services'
            if not self.rows and field not in ('visits','new','repeat','profit'):
                continue
            # Do not assign a monetary effect to the adjacent visit count or vice versa.
            if field in _COUNT and _MONEY.match(tail):
                if re.search(r'(?:визит\w*|клиент\w*|гост\w*)\s*[:—–=-]?\s*$',prefix):
                    return 'unit',field,line
                continue
            if field in _COUNT and re.search(r'(?:средн\w+\s+чек\w*|сумма услуг|выручк\w+)\s*[:—–=-]?\s*$',prefix):
                return 'unit',field,line
            if field not in _COUNT and re.match(r'\s*(?:визит|гост|клиент|чел)',tail):
                continue
            clause_start = max(prefix.rfind(';'),prefix.rfind(', '))+1
            clause_end = re.search(r';|,\s',masked[right:])
            stop = right+clause_end.start() if clause_end else len(text)
            clause = text[clause_start:stop]
            scope = _period(clause)
            if not any(scope) and len(_MONTH.findall(text))<=1:
                scope = _period(text)
            code = _master(masked,lo) or _master(heading,0)
            if not any(scope):
                scope = _period(heading.lower())
            before = masked[clause_start:left]
            change = _direction(before)
            endpoint = bool(re.search(r'\bдо\s*$',before))
            if endpoint:
                change = 0
            elif not change and re.search(r'\bна\s*$',before):
                change = _direction(masked[right:stop])
            if side:
                last_pair = left,right
                if side=='after' and change:
                    old = parse_number(_NUM_RE.match(masked,left)[0])
                    new = parse_number(number[0])
                    if change*(new-old)<=0:
                        return 'direction',field,line
                change = 0
            elif not any(scope) and field not in ('prior','came_back','missing'):
                side = _side(clause)
            if _CONDITIONAL.search(masked[:lo]) and re.search(
                    r'добав\w*|дополнит\w*|будет|выраст\w*|прибав\w*|получ\w*|увелич\w*|снизится|привед\w*|привлеч\w*|предположим|допустим|если\s*$',
                    masked[:lo]):
                # Still subject to the scenario arithmetic checks, never treated as evidence.
                continue
            percent = _PERCENT.match(tail)
            sign = re.search(r'([−+-])\s*$',prefix)
            if lo not in pairs and sign and (sign[1]!='-' or prefix.endswith('-')):
                change = 1 if sign[1]=='+' else -1
            if percent and not change and field != 'utilization' and not _CHANGE.search(before):
                continue  # a share, not an asserted growth rate
            op = 'value'
            if field not in ('ticket_effect','volume_effect') and (change or _CHANGE.search(before)) and lo not in pairs:
                op = 'rate' if percent else 'delta'
            if field in ('ticket_effect','volume_effect') and not _MONEY.match(tail):
                continue
            raw = number[0]
            value = parse_number(raw)
            scale = 1e6 if re.match(r'\s*млн',tail) else 1000 if re.match(r'\s*тыс',tail) else 1
            decimals = len(raw.replace(',','.').partition('.')[2])
            tolerance = 0.5*scale/10**decimals
            sources = pair_sources.get(left)
            if paired_change:
                sources = pair_sources[last_pair[0]]
            elif sources is None and origins and (op!='value' or side=='before'):
                sources = set(origins)
            issue = self._check(field,value*scale,tolerance,code,side,scope,op,change,sources)
            if issue:
                return issue,field,line
            chars[lo:hi] = ' '*len(raw)
        return '', '', ''.join(chars)
