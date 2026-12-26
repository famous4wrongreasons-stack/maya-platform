"""Read-only cash register pagination for financial reports.

A page boundary can repeat a payment while dropping another payment. Never
return a partial list. At most one split and one shared page budget per read.
"""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from math import isfinite


class WindowOverlap(ValueError):
    def __init__(self, total, seen):
        super().__init__('duplicate_cash_page')
        self.total = total
        self.seen = seen


def _integer(value, *, minimum=1):
    # Do not silently truncate a fractional ID or accept True as transaction 1.
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or value < minimum:
        raise ValueError('invalid_transaction')
    return value


def _signature(row, lo, hi):
    """Only payment and attribution fields, never compare guest data."""
    day = str(row.get('date') or row.get('datetime') or '')[:10]
    kind = str(row.get('sold_item_type') or '').strip()
    amount = row.get('amount')
    if kind and (not day or amount is None):
        raise ValueError('incomplete_transaction')
    if day and (not lo <= day <= hi or date.fromisoformat(day).isoformat() != day):
        raise ValueError('transaction_outside_window')
    if amount is not None:
        try:
            amount = Decimal(str(amount))
            if not amount.is_finite() or not isfinite(float(amount)):
                raise ValueError('invalid_transaction_amount')
        except (InvalidOperation, OverflowError):
            raise ValueError('invalid_transaction_amount') from None
    master = row.get('master')
    sid = master.get('id') if isinstance(master, dict) else None
    sid = sid or row.get('master_id') or row.get('staff_id')
    return day, kind, amount, str(row.get('record_id') or ''), str(sid or '')


def transactions(yc, start, end, max_pages=40):
    company = _integer(yc.company_id)
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if a > b or a.isoformat() != start or b.isoformat() != end:
        raise ValueError('invalid_transaction_window')
    remaining = _integer(max_pages)

    def window(lo, hi):
        nonlocal remaining
        result, signatures = {}, {}
        page, expected = 1, None
        while remaining:
            remaining -= 1
            response = yc._get(f'transactions/{company}', dict(
                start_date=lo, end_date=hi, page=page, count=200))
            if (not isinstance(response, dict) or response.get('success') is not True
                    or response.get('error') or not isinstance(response.get('data'), list)):
                raise ValueError('unconfirmed_transactions')
            rows = response['data']
            meta = response.get('meta') or {}
            if not isinstance(meta, dict):
                raise ValueError('unconfirmed_transactions')
            total = meta.get('total_count')
            if total is not None:
                total = _integer(total, minimum=0)
            if page == 1:
                expected = total
            if total != expected:
                raise ValueError('transactions_changed')
            batch, overlap = set(), False
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError('invalid_transaction')
                key = _integer(row.get('id'))
                if key in batch or _integer(row.get('company_id', company)) != company:
                    raise ValueError('invalid_transaction')
                signature = _signature(row, lo, hi)
                if key in signatures:
                    if signature != signatures[key]:
                        raise ValueError('transactions_changed')
                    overlap = True
                batch.add(key)
                signatures[key] = signature
                result[key] = row
            if overlap:
                raise WindowOverlap(expected, signatures)
            # Some registers omit total_count. A short page alone does not
            # prove completion; wait for an actual empty page in that case.
            if len(result) == expected or (expected is None and not rows):
                return result, signatures
            if not rows or (expected is not None and len(result) > expected):
                break
            page += 1
        raise ValueError('partial_transactions')

    try:
        complete, _ = window(start, end)
        return list(complete.values())
    except WindowOverlap as original:
        if a == b:
            raise
        mid = a + (b - a) // 2
        left, left_signatures = window(start, mid.isoformat())
        right, right_signatures = window((mid + timedelta(days=1)).isoformat(), end)
        if left.keys() & right.keys():
            raise ValueError('overlapping_transactions')
        joined = {**left_signatures, **right_signatures}
        if ((original.total is not None and len(joined) != original.total)
                or any(joined.get(key) != value for key, value in original.seen.items())):
            raise ValueError('inconsistent_transactions')
        return [*left.values(), *right.values()]
