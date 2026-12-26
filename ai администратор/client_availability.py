"""Client-facing presentation of verified starts. Never change tool facts or a booking."""
from datetime import date
import re

STYLE = """
Со всеми гостями и у каждого мастера общайся на «вы», тепло и лично. Например:
«Постараемся подобрать для вас удобное время». Не вставляй эту фразу во все ответы подряд.
Сначала предложи два-три подтверждённых начала записи на нужную услугу, если есть столько.
Учитывай нужные дату, мастера и время. Без пожеланий подбери варианты в разное время дня.
На вопрос о конкретном времени сначала ответь про него. Если просят все варианты, покажи
все подходящие времена по мастерам и датам. Ничего не округляй и не подменяй сменой.
Не оценивай загруженность, не обещай любой час, не говори «море свободного времени».
Не создавай ажиотаж. «Окон осталось немного» допустимо только если проверены все варианты
для нужного мастера, услуги и дня и свободных начал всего одно или два.
"""

_CLOCK = re.compile(r'(?<![\d:])(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)')
_ALL = re.compile(r'\b(?:все(?:х|ми)?(?:\s+(?:свободн|возможн|доступн|подходящ)\w*)?\s+'
                  r'(?:врем\w*|окн\w*|окош\w*|слот\w*|вариант\w*|час\w*|мест\w*)|'
                  r'(?:покажи\w*|перечисли\w*|давай\w*|назови\w*|выведи\w*)\s+все(?=\s+целиком|[.!?,]|$)|'
                  r'(?:полный|весь)\s+(?:список|перечень)|(?:окна|варианты|время)\s+(?:все|полностью)|'
                  r'целиком|без сокращений|^все(?=[.!?,]|$))\b', re.I)
_PLENTY = re.compile(
    r'\b(?:мор[ея]|масса|куча|много|полно|навалом|уйма|огромн\w* выбор)\s+(?:свободн\w*\s+)?'
    r'(?:времени|мест|окон|окошек|слотов)\b|'
    r'\b(?:свободн\w+\s+)?(?:времени|мест|окон|окошек|слотов)\s*[-—–,:]?\s*'
    r'(?:(?:ещ[её]|очень|просто|целое|более чем|предостаточно|в запасе)\s+){0,3}(?:море|много|масса|полно|предостаточно)\b|'
    r'\bлюб(?:ое|ой|ом|ые)\s+(?:(?:удобн\w*|свободн\w*|для вас)\s+){0,2}(?:время|час\w*|момент)\b|'
    r'\b(?:свобод\w* (?:почти )?(?:на )?(?:весь день|целый день)|'
    r'в(?:есь|ся) (?:день|смена) (?:почти )?свобод\w*|каждый час|выбирайте (?:сколько|когда) угодно)\b', re.I)
_SCARCITY = re.compile(r'\b(?:(?:окон|мест|слотов|окошек|времени)\s+(?:остал\w*\s+)?(?:совсем\s+)?(?:немного|мало|пара|не (?:очень |так )?много)|'
                       r'(?:последн\w*|единственн\w*|мало|немного|пара)\s+(?:свободн\w*\s+)?(?:окон|окн\w*|мест\w*|слот\w*|окош\w*)|'
                       r'(?:остал\w*|свободн\w*)\s+(?:всего|лишь|только)\b|почти вс[её] занят\w*|запись (?:очень )?плотн\w*|'
                       r'поторопитесь|успейте записаться|быстро разбирают)\b', re.I)
_FAMILIAR = re.compile(r'\b(?:ты|твой|тебе|тебя|тво[её]|выбирай|подскажи|записывайся|скажи|хочешь)\b', re.I)
_MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()


def _minutes(value):
    hour, minute = value.split(':')
    return int(hour) * 60 + int(minute)


def _period(t):
    return 0 if t < 12 * 60 else 1 if t < 17 * 60 else 2


def _preferences(text):
    """Return matching predicate and, for a precise time, a distance anchor."""
    # Dates such as «на 12.01» must not override «после 18» in the same question.
    text = re.sub(r'\b(?:20\d\d-\d\d-\d\d|\d{1,2}(?:\.\d\d(?:\.\d{4})?|\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря|числа)))\b', '', text)
    interval = re.search(r'\b(?:с\s+)?([01]?\d|2[0-3])(?::([0-5]\d))?\s*(?:до|по|[-–—])\s*([01]?\d|2[0-3])(?::([0-5]\d))?\b', text)
    if interval:
        start = int(interval[1]) * 60 + int(interval[2] or '0')
        end = int(interval[3]) * 60 + int(interval[4] or '0')
        if start < end:
            return (lambda t: start <= t <= end), start
    clock = re.search(r'\b(после|раньше|позже|до|около|в|к|с|на)\s+([01]?\d|2[0-3])(?::([0-5]\d))?\b', text)
    if clock and 8 <= int(clock[2]) <= 22:
        m = int(clock[2]) * 60 + int(clock[3] or '0')
        op = clock[1]
        if op in ('после', 'позже', 'с'):
            return (lambda t: t >= m if op == 'с' else t > m), m
        if op in ('до', 'раньше'):
            return (lambda t: t < m), m
        return (lambda t: t == m), m
    exact = _CLOCK.search(text)
    if exact:
        m = _minutes(exact[0])
        return (lambda t: t == m), m
    periods = {i for i, pat in enumerate((r'\bутр\w*', r'\b(?:дн[её]м|после обеда|в обед)', r'\bвечер\w*')) if re.search(pat, text)}
    return (lambda t: _period(t) in periods) if periods else None, None


def _pick(rows, text, all_times):
    match, anchor = _preferences(text)
    matching = [r for r in rows if match(_minutes(r[2]))] if match else []
    pool = matching or rows
    if all_times:
        return pool, bool(match and not matching)
    if anchor is not None:
        ranked = sorted(pool, key=lambda r: (r[0], abs(_minutes(r[2]) - anchor)))
    else:
        ranked = pool
    # Spread starts across periods, then fill from the remaining distinct times.
    selected = []
    for key in ((lambda r: r[2]) if match else (lambda r: _period(_minutes(r[2]))),
                (lambda r: (r[0], r[2])), (lambda r: r)):
        seen = {key(r) for r in selected}
        for row in ranked:
            if key(row) not in seen:
                seen.add(key(row))
                selected.append(row)
            if len(selected) == 3:
                return sorted(selected), bool(match and not matching)
    return sorted(selected), bool(match and not matching)


def present(reply, question, results, now, master_forms, slot_dates):
    """Keep good natural replies. Replace overstatements or long dumps with verified alternatives."""
    q = question.strip().lower().replace('ё', 'е')
    if not results:
        return reply
    rows, unknown, services = {}, set(), set()
    for obj in results:
        day = obj.get('date')
        if not day:
            continue
        try:
            if date.fromisoformat(day) < now.date():
                continue
        except (TypeError, ValueError):
            continue
        service = tuple(s for s in obj.get('services', []) if isinstance(s, str))
        services.add(service)
        for name in obj.get('unknown', ()):
            unknown.add((day, name))
            rows.pop((day, name, service), None)
        for item in obj.get('masters', ()):
            name = item.get('master')
            if not name:
                unknown.add((day, None))
                continue
            rows[day, name, service] = [t for t in item.get('slots', ()) if isinstance(t, str)
                                         and _CLOCK.fullmatch(t) and
                                         (day > now.date().isoformat() or t.zfill(5) > now.strftime('%H:%M'))]
    days = set(slot_dates(q, now.date(), {k[0] for k in rows}))
    words = set(re.findall(r'[\w-]+', q))
    requested = {n for _, n, _ in rows if words & master_forms(n)}
    available = sorted({(day, name, t.zfill(5)) for (day, name, _), times in rows.items() for t in times},
                       key=lambda r: (r[0], r[2], r[1]))
    preferred = [r for r in available if (not requested or r[1] in requested) and (not days or r[0] in days)]
    pool = preferred or available
    if (not pool and len(rows) == 1 and not unknown and unsuitable(reply, results)
            and not any(rows.values())):
        day, name, service = next(iter(rows))
        dt = date.fromisoformat(day)
        label = ', '.join(service)
        return (f'{dt.day} {_MONTHS[dt.month - 1]}, {name}' + (f', {label}' if label else '') +
                ' — свободных окон нет. Постараемся подобрать для вас удобное время. Проверить другой день?')
    if not pool or len(services) != 1:
        return reply
    all_times = bool(_ALL.search(q))
    chosen, alternatives = _pick(pool, q, all_times)
    clocks = [t.zfill(5) for t in _CLOCK.findall(reply)]
    unsafe = unsuitable(reply, results)
    permitted = {t for _, _, t in pool} | {'10:00', '21:00'}
    has_bad_clock = any(clock not in permitted for clock in clocks)
    # Keep natural human replies from Gemini whenever all mentioned times are real
    # and there are no banned hype/scarcity exaggerations. Never overwrite a helpful
    # multi-master reply with a single-master robotic template.
    if not unsafe and not has_bad_clock and reply.strip():
        return reply
    now_mins = now.hour * 60 + now.minute
    asked_today = (now.date().isoformat() in days) or ('сегодня' in q)
    no_today_slots = not any(r[0] == now.date().isoformat() for r in available)
    if asked_today and no_today_slots and now_mins >= 21 * 60:
        intro = 'Мы работаем до 21:00, сегодня салон уже закрыт. Могу предложить запись на ближайший день:'
    elif asked_today and no_today_slots and now_mins >= 20 * 60 + 30:
        intro = 'Сегодня мы уже не успеем вас принять (работаем до 21:00). Могу предложить запись на ближайший день:'
    else:
        intro = 'Постараемся подобрать для вас удобное время.'
        if len(rows) == 1 and not unknown and len(available) <= 2 and preferred and not alternatives:
            intro = 'Окон осталось немного, но мы постараемся подобрать для вас удобное время.'
        if alternatives or not preferred:
            intro += ' Могу предложить другие варианты.'
    line = ', '.join(next(iter(services)))
    blocks = [intro]
    if line:
        blocks.append(line)
    # If multiple masters are available and no specific master was requested, show up to 3 masters
    # (2 slots each) instead of collapsing everything to a single alphabetically-first master.
    distinct_masters = list(dict.fromkeys(r[1] for r in pool))
    if not requested and len(distinct_masters) > 1 and not all_times:
        multi_chosen = []
        for m_name in distinct_masters[:4]:
            m_rows = [r for r in pool if r[1] == m_name]
            m_pick, _ = _pick(m_rows, q, False)
            multi_chosen.extend(m_pick[:2])
        if multi_chosen:
            chosen = multi_chosen
    groups = {}
    for day, name, time in chosen:
        groups.setdefault((day, name), []).append(time)
    for (day, name), times in groups.items():
        dt = date.fromisoformat(day)
        blocks.append(f'{dt.day} {_MONTHS[dt.month - 1]}, {name} — ' + ', '.join(sorted(times)) + '.')
    if unknown:
        blocks.append('Часть расписания пока не удалось проверить.')
    blocks.append('К кому и на какое время вас записать?' if len(groups) > 1 else ('Какое время вам удобно?' if len(chosen) > 1 else 'Вам подойдёт это время?'))
    return '\n'.join(blocks)


def unsuitable(reply, results):
    if _PLENTY.search(reply):
        return True
    if not _SCARCITY.search(reply):
        return False
    rows = [r for obj in results if isinstance(obj, dict) for r in obj.get('masters', [])]
    return not (len(rows) == 1 and len(results) == 1 and not results[0].get('unknown')
                and 1 <= len(rows[0].get('slots', [])) <= 2
                and re.search(r'окон осталось немного', reply, re.I))
