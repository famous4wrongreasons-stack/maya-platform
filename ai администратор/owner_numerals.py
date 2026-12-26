"""A numeric view of Russian measurements, for verification only."""
from __future__ import annotations

import re


def _lexicon():
    forms = {
        0: 'ноль нуль нуля нулю нулем',
        1: 'один одна одно одного одной одну одному одним',
        2: 'два две двое двух двум двумя',
        3: 'три трое трех трем тремя',
        4: 'четыре четверо четырех четырем четырьмя',
        20: 'двадцать двадцати двадцатью', 30: 'тридцать тридцати тридцатью',
        40: 'сорок сорока', 50: 'пятьдесят пятидесяти пятьюдесятью',
        60: 'шестьдесят шестидесяти шестьюдесятью',
        70: 'семьдесят семидесяти семьюдесятью', 80: 'восемьдесят восьмидесяти',
        90: 'девяносто девяноста', 100: 'сто ста', 200: 'двести двухсот двумстам',
        300: 'триста трехсот тремстам', 400: 'четыреста четырехсот четыремстам',
        1000: 'тысяча тысячи тысяч тысячу тысяче тысячей тысячам тысячами тысячах',
        10**6: 'миллион миллиона миллионов миллиону миллионом миллионам миллионами миллионах',
        10**9: 'миллиард миллиарда миллиардов миллиарду миллиардом миллиардам миллиардами миллиардах',
    }
    small = ('пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать '
             'четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать')
    for n, name in enumerate(small.split(), 5):
        stem = 'восьм' if n == 8 else name[:-1]
        forms[n] = f'{name} {stem}и {stem}ью'
        if n < 10:
            forms[n * 100] = f'{name}сот {stem}исот {stem}истам'
    return {word: n for n, names in forms.items() for word in names.split()}


_NUMS = _lexicon()
_TOKEN = re.compile(r'\b(?:' + '|'.join(_NUMS) + r')\b')
# Bound both the distance to the unit and the adjectives allowed between them.
_AFTER = re.compile(
    r'^[ \t\u00a0\u202f]*(?:(?:нов|уникальн|повторн|вернувш|постоянн|потерянн|'
    r'активн|первичн|оплаченн|завершенн|отмененн|свободн|подтвержденн|рабоч|'
    r'рекламн|дополнительн)\w*[^\S\n]+){0,3}'
    r'(?:[%₽]|(?:руб\w*|тыс|млн|процент\w*|визит\w*|посещени\w*|клиент\w*|гост(?:ь|я|ю|ем|е|и|ей|ям|ями|ях)|'
    r'человек\w*|людей|заказ\w*|отзыв\w*|покуп\w*|чек\w*|смен\w*|мастер\w*|запис\w*|'
    r'согласи\w*|пользовател\w*|окон|окно|окна|услуг\w*|продаж\w*|отмен\w*|неяв\w*|'
    r'подпис\w*|переход\w*|клик\w*|балл\w*|пункт\w*|пуш\w*|получател\w*|стриж\w*)\b)')
_BEFORE = re.compile(
    r'\b(?:визит|гост|клиент|посещени|запис|услуг|отмен|неяв|отзыв|выручк|сумм|чек|касс|'
    r'продаж|доход|прибыл|зарплат|расход|остат|заработ|загруз|стоимост|цена|согласи)\w*'
    r'\s*(?:(?:составил\w*|было|стало|всего|около|ровно|уже|до|на|от)\s+){0,2}[—–:=+-]?\s*$')


def _cardinal(parts):
    """Reject malformed groups instead of summing unrelated adjacent numbers."""
    total = group = 0
    scale_limit = 10**12
    limit = 1000
    if 0 in parts:
        return 0 if len(parts) == 1 else None
    for n in parts:
        if n >= 1000:
            if n >= scale_limit or (total and not group):
                return None
            total += (group or 1) * n
            scale_limit, group, limit = n, 0, 1000
        else:
            if n >= limit:
                return None
            group += n
            limit = 100 if n >= 100 else 10 if n >= 20 else 1
    return total + group


def normalize_measurements(text: str) -> str:
    """Normalize only measurement spans. Keep dates, step counts and wording intact."""
    # Lowercase only Russian letters so offsets still point into the original.
    plain = text.translate(_LOWER)
    matches = list(_TOKEN.finditer(plain))
    spans, i = [], 0
    while i < len(matches):
        start = end = matches[i].start()
        parts = []
        while i < len(matches):
            gap = plain[end:matches[i].start()]
            if parts and (not gap.isspace() or '\n' in gap):
                break
            parts.append(_NUMS[matches[i][0]])
            end = matches[i].end()
            i += 1
        value = _cardinal(parts)
        if value is not None:
            spans.append((start, end, value))

    # A measurement can have two bounds sharing a unit, e.g. «от пяти до семи визитов».
    out, offset = [], len(text)
    for start, end, value in reversed(spans):
        before, after = plain[max(0, start - 96):start], plain[end:end + 128]
        if value >= 1000 and re.search(r'\b\d+\s*$', before):
            continue  # Already numeric, e.g. «25 тысяч рублей».
        linked = out and offset - end <= 12 and re.fullmatch(
            r'[ \t]*(?:до|из|или|[-–—])[ \t]*', plain[end:offset])
        if not linked and not _AFTER.match(after) and not (
            _BEFORE.search(before) and re.match(r'\s*(?:$|[.,!?;:)]|из\b)', after)
        ):
            continue
        if value == 1 and re.search(r'\bни\s+$', before):
            value = 0  # «ни одного визита»
        out.extend((text[end:offset], str(value)))
        offset = start
    return text[:offset] + ''.join(reversed(out))


_LOWER = str.maketrans('АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯё',
                       'абвгдеежзийклмнопрстуфхцчшщъыьэюяе')
