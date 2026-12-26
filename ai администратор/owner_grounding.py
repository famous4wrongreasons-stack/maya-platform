"""Verify measurements in prose, without treating a date or numbered list as sales."""
from __future__ import annotations

from datetime import date as _date_cls
import math
import re

_NUMBER = re.compile(r'(?<![\w])(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d{1,3}(?:\.\d{3})+|\d+)(?:[,.]\d+)?')
_DATE = re.compile(r'(?<!\d)(?:20\d\d-\d\d-\d\d|(?:0?[1-9]|[12]\d|3[01])[./](?:0[1-9]|1[0-2])(?:[./]\d{2,4})?(?!\s*(?:%|₽|руб|тыс|млн))|\d{1,2}:\d\d)(?!\d)')
_UNIT = re.compile(r'^\s*(?:₽|руб|р\.|%|процент|тыс|млн|чек|запис|визит|гост|услуг|клиент|продаж|смен|мастер|человек|мест|окон|покуп|отзыв|пользовател|согласи|балл|пункт|раз[а\s,.])',re.I)
_BUSINESS = re.compile(r'касс|выруч|итог|оплат|доход|расход|прибыл|товар|остат|остал|услуг|сумм|стоим|продаж|заработ|зарплат|начисл|чек|визит|гост|запис|клиент|человек|показател|просел|сниз|сократ|больше|меньше|прирост|разниц|рост|падени|вырос|дол[яи]|загруз|согласи|аудитори|отзыв|реклам|добрал|прогноз|конверси|цена',re.I)
_WORDS = re.compile(r'\b(?:вдвое|втрое|(?:ноль|один|два|три|четыре|пять|шесть|семь|восемь|девять|десять|\w+надцать|двадцать|тридцать|сорок|\w+десят|сто|\w+сот|тысяча|миллион)\s+(?:процент|тысяч|миллион|визит|рубл|клиент|гост))',re.I)
_SKIP = re.compile(r'^date|stamp|^hour$|weekday|cutoff|_id$|staff_code|^note|^source|^time|^asof|^error|^message|^query|^text|^status|^description')
_MONEY = re.compile(r'_rub|revenue|price|[sS]ales|spend|payroll|salary|^cac$|amount|balance|money|accrued|cost|income|rubles|cash|payout|turnover|earned|goods|service_total')


def _measurements(obj, key=''):
    if _SKIP.search(key) and not isinstance(obj,(list,dict,tuple)):
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not k.startswith('_'):
                yield from _measurements(v, k)
    elif isinstance(obj, (list,tuple)):
        for v in obj:
            yield from _measurements(v,key)
    elif type(obj) in (float, int) and math.isfinite(obj):
        kind='pct' if 'percent' in key or 'pct' in key or key=='roas' else 'money' if _MONEY.search(key) else 'count'
        yield kind, abs(obj)
    elif isinstance(obj,str) and re.fullmatch(r'[−+-]?\d+(?:[,.]\d+)?\s*%',obj):
        yield 'pct',float(obj.rstrip('%').strip().lstrip('−+-').replace(',','.'))


def _matches(n, tolerance, kind, values):
    def ok(x):
        return abs(x-n) < tolerance + 1e-7
    if any(ok(x) for x in values[kind]):
        return True
    # Compare only like units. Do not turn a difference in dates into revenue.
    if kind == 'pct':
        for key in ('count','money'):
            for divisor in values[key]:
                if divisor and any(ok(100*x/divisor) or ok(abs(100*(x-divisor)/divisor))
                                   for x in values[key] if x!=divisor):
                    return True
    else:
        for x in values[kind]:
            if any(ok(abs(x-y)) or ok(x+y) for y in values[kind] if y!=x):
                return True
        if kind == 'money':
            if any(ok(x/y) or ok(x*y) for x in values['money'] for y in values['count'] if y and y <= 400):
                return True
            if any(ok(x * p / 100) or ok(x * (1 - p / 100)) for x in values['money'] for p in values['pct'] if 0 < p < 100):
                return True
    return False


_DURATION=re.compile(r'(?<![\w.,])(?:(\d+(?:[,.]\d+)?)\s*ч(?:ас(?:а|ов|у|е)?)?\b'
                     r'(?:\s*(\d{1,2})\s*мин(?:ут\w*)?\b)?|(\d+)\s*мин(?:ут\w*)?\b)',re.I)


def _minutes(m):
    return float((m[1] or '0').replace(',','.'))*60+int(m[2] or m[3] or 0)


_RU_SMALL_NUMS = {
    'один': 1, 'одна': 1, 'одно': 1, 'одного': 1, 'одной': 1, 'одну': 1,
    'два': 2, 'две': 2, 'двух': 2, 'двое': 2, 'двумя': 2,
    'три': 3, 'трех': 3, 'трёх': 3, 'трое': 3, 'тремя': 3,
    'четыре': 4, 'четырех': 4, 'четырёх': 4, 'четверо': 4,
    'пять': 5, 'пяти': 5, 'пятью': 5,
    'шесть': 6, 'шести': 6,
    'семь': 7, 'семи': 7,
    'восемь': 8, 'восьми': 8,
    'девять': 9, 'девяти': 9,
    'десять': 10, 'десяти': 10,
}
_RU_SMALL_RE = re.compile(r'\b(' + '|'.join(_RU_SMALL_NUMS) + r')\b', re.I)


def _parse_num_token(token: str) -> float:
    clean = re.sub(r'[\s\u00a0\u202f]', '', token)
    if re.fullmatch(r'\d{1,3}(?:\.\d{3})+', clean):
        parts = clean.split('.')
        if len(parts) >= 3 or parts[-1] in ('000', '500'):
            return float(''.join(parts))
    return float(clean.replace(',', '.'))


def _inputs(question):
    text=_DATE.sub(' ',question.lower())
    for duration in _DURATION.finditer(text):
        yield _minutes(duration),'minutes'
    text=_DURATION.sub(' ',text)
    for wm in _RU_SMALL_RE.finditer(text):
        tail=text[wm.end():].lstrip()
        val=_RU_SMALL_NUMS[wm[1].lower()]
        kind=('pct' if tail.startswith(('%','процент')) else 'count' if _UNIT.match(tail) or tail.startswith('посещен') else None)
        yield float(val), kind
    for m in _NUMBER.finditer(text):
        tail=text[m.end():].lstrip()
        n=_parse_num_token(m[0])
        scale=1000 if tail.startswith('тыс') or re.match(r'[кk]\b',text[m.end():]) else 1000000 if tail.startswith('млн') else 1
        kind=('pct' if tail.startswith(('%','процент')) else 'money' if scale>1 or
              tail.startswith(('₽','руб','р.')) else 'count' if _UNIT.match(tail) else None)
        yield n*scale,kind


def scenario_inputs(name,args,question):
    """A scenario may use an owner's assumption, not an invented cost or rate."""
    from owner_analytics import Clarify
    known=list(_inputs(question))
    for key,value in args.items():
        if type(value) not in (int,float):continue
        if name=='get_capacity_plan' and key!='hour_value_rub':continue
        unit=('money' if key.endswith('_rub') else 'pct' if key.endswith('_percent')
              else 'minutes' if key=='minutes' else 'count')
        if not any(kind in (None,unit) and abs(n-abs(value))<1e-7 for n,kind in known):
            raise Clarify('Уточни недостающее условие расчёта у владельца или возьми тариф услуги из прайса.')


_PAIR=re.compile(r'\b([МM]\d+)\b\s*(?:[—:–=-]|было|принял[аи]?|обслужил[аи]?)?\s*'
                 r'(\d+)\s+(?:(уникальн\w*|нов\w*|повторн\w*|вернувш\w*)\s+)?(гост\w*|клиент\w*|визит\w*)',re.I)
_CODE=re.compile(r'\b[МM]\d+\b',re.I)
_CLOCK=re.compile(r'(?<!\d)\d{1,2}:\d{2}(?!\d)')


def _attributions(text,facts,question=''):
    rows={}
    starts={}
    durations=set()
    q_clocks={t.zfill(5) for t in _CLOCK.findall(str(question or ''))}
    for fact in facts:
        if not isinstance(fact,dict):continue
        for group in (fact, fact.get('current'),fact.get('previous'),fact.get('baseline')):
            if not isinstance(group,dict):continue
            for values in [group.get('total'),*(group.get('by_master') or {}).values()]:
                if isinstance(values,dict) and 'utilization_pct' in values:
                    durations.update(v for k,v in values.items() if k.endswith('_minutes') and type(v) in (int,float))
            for code,row in (group.get('by_master') or {}).items():
                if not isinstance(row,dict):continue
                if 'starts' in row:
                    starts.setdefault(code,set()).update(row['starts'] or [])
                for field in ('visits','unique_guests','new_guests','returning_guests'):
                    if row.get(field) is not None:
                        rows.setdefault((code,field),set()).add(row[field])
    for code,n,adj,unit in _PAIR.findall(text):
        field=('visits' if unit.lower().startswith('визит') else 'new_guests' if adj.lower().startswith('нов')
               else 'returning_guests' if adj.lower().startswith(('повтор','вернув')) else 'unique_guests')
        known=rows.get((code.upper().replace('M','М'),field))
        if known and int(n) not in known:return False
    if starts:
        all_allowed_starts = set().union(*starts.values()) | q_clocks | {'10:00', '21:00'}
        if set(t.zfill(5) for t in _CLOCK.findall(text)) - all_allowed_starts:
            return False
        for part in re.split(r'[\n;]|(?=[МM]\d+\b)',text):
            code=_CODE.match(part)
            if not code:continue
            times=(starts.get(code[0].upper().replace('M','М'),set()) | q_clocks | {'10:00', '21:00'})
            if any(t.zfill(5) not in times for t in _CLOCK.findall(part)):return False
    if durations:
        for m in _DURATION.finditer(text):
            if not re.search(r'занят|свобод|просто[яй]|заполн|доступн|загруз',text[max(0,m.start()-34):m.start()],re.I):
                continue
            tolerance=3 if m[1] and re.search('[,.]',m[1]) else .01
            if all(abs(_minutes(m)-v)>tolerance for v in durations):return False
    return True


def grounded(reply, facts, *, question=''):
    """Keep ordinary plans, ordinal steps and calendar expressions conversational."""
    # The digit in the name of a source is not a numeric claim.
    text = re.sub(r'\b2(?:гис|gis)\b', 'справочник', reply, flags=re.I)
    if not _attributions(text,facts,question=question):return False
    known_codes={row['code'] for item in facts if isinstance(item,dict)
                 for source in (item.get('channels') or {}).values() if isinstance(source,dict)
                 for row in source.get('ads',[]) if isinstance(row,dict) and 'code' in row}
    if known_codes:
        for code in re.findall(r'\b(?:VK|ЯД)-\d+\b',text):
            if code not in known_codes:return False
        text=re.sub(r'\b(?:VK|ЯД)-\d+\b','объявление',text)
    text = _CODE.sub('мастер',text)
    text = re.sub(r'\b[АA]\d+\b', 'администратор', text, flags=re.I)
    text = re.sub(r'(?:\b(?:id|код)\s*[:#-]?\s*|#|№)\d{3,12}\b', ' объект ', text, flags=re.I)
    text = re.sub(r'\bПЕРЕМЕННАЯ_[А-ЯЁA-Z]+_\d+\b', ' поле ', text)
    text = re.sub(r'(?<!\d)[1-6]\s*/\s*[1-6](?!\d)', ' график ', text)
    text = re.sub(r'(?m)^\s*\d{1,2}[.)]\s+', '',text)
    clock=r'(?<!\d)\d{1,2}:\d{2}(?!\d)'
    if re.search(r'свобод|окн|работа[ею]|смен[аеуы]|выходи[тм]|график',text,re.I):
        allowed_clocks = (
            {t.zfill(5) for t in re.findall(clock, str(facts))}
            | {t.zfill(5) for t in re.findall(clock, str(question))}
        )
        if {t.zfill(5) for t in re.findall(clock, text)} - allowed_clocks:
            return False
    text = _DATE.sub(' дата ',text)
    text = _DURATION.sub(' длительность ',text)
    text = re.sub(r'\b(?:19|20)\d{2}\s*(?:г(?:од\w*)?\.?\b|(?=[–—-]))', ' год ',text)
    text = re.sub(r'\b(?:с\s+)?(?:\d{1,2}(?:\s*[-–]?\s*(?:го|ого|е|ое))?\s*(?:[-–—]|по)\s*)?\d{1,2}(?:\s*[-–]?\s*(?:го|ого|е|ое))?\s+(?:январ|феврал|марта|апрел|мая|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*(?:\s+20\d\d)?',' дата ', text,flags=re.I)
    text = re.sub(r'\b(?:с\s+)?(?:\d{1,2}(?:\s*[-–]?\s*(?:го|ого|е|ое))?\s*(?:[-–—]|по)\s*)?\d{1,2}\s*(?:[-–]?\s*(?:го|ого|е|ое|х|ых|м|ом|му|ому))?\s+числ\w*\b', ' дата ', text, flags=re.I)
    text = re.sub(r'\b(?:после|до|с|со|к|около)\s+\d{1,2}\s*[-–]?\s*(?:го|ого|му|ому)\b', ' дата ', text, flags=re.I)
    text = re.sub(r'\bс\s+\d{1,2}\s+по\s+\d{1,2}\b(?!\s*(?:руб|₽|%))', ' дата ', text, flags=re.I)
    text = re.sub(r'\b[123]\s*[-–]?\s*(?:я|й|ю|ой|ая|ую|е|ей)\s+(?:половин|декад|квартал|недел)\w*\b', ' период ', text, flags=re.I)
    text = re.sub(r'\b(?:на\s+)?100\s*%\s+(?:прав\w*|соглас\w*|понима\w*|верн\w*|точн\w*)\b', ' согласие ', text, flags=re.I)
    text = re.sub(r'\b(?:от\s+)?(?:\d+\s*(?:[-–—]|до|по|или)\s*)?\d+\s*(?:дн\w+|день|дня|недел\w+|час\w*|минут\w*|месяц\w*|год\w*|лет)\b',' период ',text,flags=re.I)
    text = re.sub(r'\b((?:январ|феврал|марта?|апрел|ма[йея]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*)\s+20\d\d\b(?!\s*(?:руб|₽|%))', r'\1',text,flags=re.I)
    text = re.sub(r'\b(?:с|за|в|по|до|к)\s+20\d\d\b(?!\s*(?:руб|₽|%|визит|клиент|гост))',' год ',text,flags=re.I)
    values = {k:set() for k in ('count','money','pct')}
    for kind,n in _measurements(facts):
        if len(values[kind]) < 350:
            values[kind].add(n)
    for item in facts:
        if isinstance(item, dict):
            sd, ed = item.get('start_date') or item.get('month_start'), item.get('end_date') or item.get('month_end')
            if isinstance(sd, str) and isinstance(ed, str) and len(sd) >= 10 and len(ed) >= 10:
                try:
                    span_days = (_date_cls.fromisoformat(ed[:10]) - _date_cls.fromisoformat(sd[:10])).days + 1
                    if 1 <= span_days <= 366:
                        values['count'].update({span_days, span_days // 2, (span_days + 1) // 2})
                except ValueError:
                    pass
    # A single reported number without a unit is still a measurement.
    bare_number=bool(re.fullmatch(r'\s*[−+-]?[\d\s,.]+\s*[.!]?\s*',text))
    assumptions=list(_inputs(question))
    scenario_values = {k: set(v) for k, v in values.items()}
    for a_val, a_kind in assumptions:
        targets = (a_kind,) if a_kind in scenario_values else ('count', 'money', 'pct')
        for tk in targets:
            if len(scenario_values[tk]) < 400:
                scenario_values[tk].add(abs(a_val))
    moneys_list = [m for m in list(scenario_values['money'])[:50] if m > 0]
    for i_m, m1 in enumerate(moneys_list):
        for m2 in moneys_list[i_m + 1:]:
            if len(scenario_values['money']) < 500:
                scenario_values['money'].add(abs(m1 - m2))
    moneys_ext = [m for m in list(scenario_values['money'])[:70] if m > 0]
    for sm in moneys_ext[:45]:
        for sc in list(scenario_values['count'])[:35]:
            if 0 < sc <= 250 and len(scenario_values['money']) < 520:
                scenario_values['money'].add(sm * sc)
    for m_num in moneys_ext[:45]:
        for m_price in moneys_ext[:45]:
            if m_price >= 300 and m_num >= m_price:
                q_cnt = m_num / m_price
                if q_cnt <= 5000 and len(scenario_values['count']) < 480:
                    scenario_values['count'].update({round(q_cnt), math.floor(q_cnt), math.ceil(q_cnt), round(q_cnt, 1)})
    counts_ext = [c for c in list(scenario_values['count'])[:45] if c > 0]
    for c1 in counts_ext:
        for c2 in counts_ext:
            if 1 <= c2 <= 62 and c1 >= c2 and len(scenario_values['count']) < 520:
                q_c = c1 / c2
                scenario_values['count'].update({round(q_c), math.floor(q_c), math.ceil(q_c), round(q_c, 1)})
    has_facts = bool(facts)
    for line in re.split(r'\n|(?<=[.!?])\s+',text):
        hypothesis=bool(re.search(
            r'\b(?:если|при условии|гипотез\w*|сценари\w*|допустим|предположим|при бюджете|при цене|при скидке|для примера|'
            r'обычно|традиционно|как правило|по опыту|сезонн\w*|предпраздничн\w*|перед новым годом|'
            r'при ставке|при графике|за выход|за смен\w*|вычест\w*|вычт\w*|вычл\w*|минус|аренд\w*|налог\w*|материал\w*|расход\w*)\b',
            line, re.I,
        ))
        allow_scenario = hypothesis or (has_facts and bool(assumptions))
        if not hypothesis and _WORDS.search(line) and _BUSINESS.search(line):
            return False  # ask the model to use checkable digits
        for match in _NUMBER.finditer(line):
            tail=line[match.end():].lower()
            before=line[:match.start()].lower()
            if not (bare_number or _UNIT.match(tail) or _BUSINESS.search(line)):
                continue
            if re.match(r'\s*(?:[а-яё-]{2,}\s+){0,2}(?:иде[йи]|вариант|шаг|совет|пример|причин|способ|этап|гипотез|фактор|направлени|категори|групп|волн|пункт|правил|задач|вывод|источник|смысл|вещ|момент|нюанс)',tail):
                continue
            raw_val=_parse_num_token(match[0])
            raw=re.sub(r'[\s\u00a0\u202f]','',match[0]).replace(',','.')
            is_thousands_dot = bool(re.fullmatch(r'\d{1,3}(?:\.\d{3})+', raw) and (raw.count('.') >= 2 or raw.endswith(('.000', '.500'))))
            scale=1e6 if re.match(r'\s*млн',tail) else 1000 if re.match(r'\s*тыс',tail) else 1
            decimals = 0 if is_thousands_dot else len(raw.partition('.')[2])
            tolerance=.5*scale/(10**decimals)
            if re.match(r'\s*(?:%|процент|п\.п\.)',tail):
                kinds=['pct']
            elif re.match(r'\s*(?:(?:тыс\.?|млн)\s*)?(?:₽|руб|р\.)',tail):
                kinds=['money']
            elif re.search(r'(?:визит\w*|клиент\w*|гост\w*|запис\w*|человек|отзыв\w*|согласий|пользовател\w*)\s*[—:=-]?\s*$',before) and not scale>1:
                kinds=['count']
            elif re.search(r'(?:касса|выручк\w*|зарплат\w*|чек\w*|доход\w*|остаток|заработ\w*)\s*[—:=-]?\s*$',before):
                kinds=['money']
            elif _UNIT.match(tail) and scale==1:
                kinds=['count']
            else:
                kinds=['count','money','pct']
            if allow_scenario and any(abs(n-raw_val*scale)<1e-7 and (k is None or k in kinds) for n,k in assumptions):
                continue
            pool = scenario_values if allow_scenario else values
            if not any(_matches(raw_val*scale,tolerance,kind,pool) for kind in kinds):
                return False
    return True

