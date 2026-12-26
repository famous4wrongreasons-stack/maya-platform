"""Prices from the current branch's online booking catalogue. No customer records or writes."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import club_insights as ci
import llm_provider

HAIRCUT = 'Мужская стрижка'
DISCOUNT = {'type': 'number', 'minimum': 0, 'maximum': 100,
            'description': 'Процент для расчёта идеи скидки. Например, для минус 25% передай 25. Акция не создаётся.'}


def _amount(raw):
    if isinstance(raw, bool):
        return None
    try:
        price = Decimal(str(raw))
        if price.is_finite() and 0 < price <= 1_000_000 and price == price.quantize(Decimal('.01')):
            return price
    except InvalidOperation:
        pass
    return None


def _catalogue(yc, sid):
    """Read fresh once per master and turn. Avoid the global half-hour cache."""
    try:
        response = yc._get(f'book_services/{ci.BRANCH}', params={'staff_id': sid})
        if response.get('success') is not True:
            return None
        data = response['data']
        rows = data['services']
        if not isinstance(rows, list) or not rows:
            return None
        prices = {}
        for item in [data, *rows]:
            if (str(item.get('company_id', ci.BRANCH)) != str(ci.BRANCH)
                    or str(item.get('staff_id', sid)) != str(sid)):
                return None
        for row in rows:
            title = ' '.join(str(row.get('title') or '').split())
            if (not re.fullmatch(r'[\w .()+,/\-–&№]{2,90}', title)
                    or re.search(r'\d{5}', title) or llm_provider.redact(title) != title):
                continue
            lo = _amount(row.get('price_min'))
            hi = _amount(row.get('price_max'))
            if lo is None or hi is None or hi < lo:
                continue
            # Keep distinct tariffs, even when the same service is listed twice.
            prices.setdefault(title, set()).add((lo, hi))
        return prices or None
    except Exception:
        # Network errors can contain secrets or identifiers. Publish only coverage.
        return None


def _rub(x):
    value = x.quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
    return int(value) if value == int(value) else float(value)


def _quote(price, percent):
    result = {'price_rub': _rub(price)}
    if percent is not None:
        final = (price * (100 - Decimal(str(percent))) / 100).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
        result.update(after_discount_rub=_rub(final), saving_rub=_rub(price - final))
    return result


def catalogue(yc, labels, *, staff_code=None, discount_percent=None, haircut_only=False, cache=None):
    """The cache is owned by a single authenticated turn and is never global."""
    if str(yc.company_id) != str(ci.BRANCH):
        raise PermissionError('branch')
    wanted = {sid: code for sid, code in labels.items() if staff_code is None or code == staff_code}
    if not wanted:
        return dict(source='YCLIENTS', state='unavailable', services=[])
    if cache is None:
        cache = {}
    missing = [sid for sid in wanted if sid not in cache]
    if missing:
        with ThreadPoolExecutor(max_workers=min(3, len(missing))) as pool:
            cache.update(zip(missing, pool.map(lambda sid: _catalogue(yc, sid), missing)))
    groups = {}
    unknown = []
    for sid, code in wanted.items():
        found = False
        for service, prices in (cache[sid] or {}).items():
            if haircut_only and service.casefold() != HAIRCUT.casefold():
                continue
            found = True
            for lo, hi in sorted(prices):
                groups.setdefault((service, lo, hi), []).append(code)
        if not found:
            unknown.append(code)
    rows = []
    for (service, lo, hi), codes in groups.items():
        row = dict(service=service, staff_codes=codes)
        if hi == lo:
            row.update(_quote(lo, discount_percent))
        else:
            row.update(minimum=_quote(lo, discount_percent), maximum=_quote(hi, discount_percent))
        rows.append(row)
    result = dict(source='YCLIENTS', state='unavailable' if not rows else 'partial' if unknown else 'ok',
                  services=rows, unverified_staff=unknown)
    if discount_percent is not None:
        result.update(scenario_discount_percent=discount_percent, scenario_only=True)
    if not rows:
        result['note'] = 'Свой тариф не подтверждён. Не подставляй другую услугу, средний чек или цены из справочника.'
    return result

