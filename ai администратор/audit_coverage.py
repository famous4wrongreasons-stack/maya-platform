"""Track only coverage. Never add amounts or hide staff-specific warnings."""
from datetime import date
from math import isfinite


class Coverage:
    keys = {'get_owner_income': 'owner_income_rub',
            'audit_cash_and_records': 'cash_total_revenue_rub'}

    def __init__(self):
        self.windows = set()
        self.protected = set()

    def observe(self, source, args, data):
        if (source not in self.keys or not isinstance(args, dict)
                or not isinstance(data, dict)):
            return
        try:
            lo, hi = [date.fromisoformat(args[k]).toordinal()
                      for k in ('start_date', 'end_date')]
        except (KeyError, TypeError, ValueError):
            return
        key = (source, lo, hi)
        if set(args) != {'start_date', 'end_date'} or data.get('staff_code'):
            if 'error' in data:
                self.protected.add(key)
            return
        value = data.get(self.keys[source])
        if ('error' in data or data.get('service_ledger_issue')
                or data.get('unassigned_service_revenue_rub') or data.get('partial')
                or data.get('status') not in (None, 'ok', 'success')
                or type(value) not in (float, int)
                or (type(value) is float and not isfinite(value))
                or not all(data.get(k) == v for k, v in args.items()) or hi < lo):
            return
        self.windows.add(key)

    def resolved(self, gap):
        try:
            source = gap['source']
            lo, hi = [date.fromisoformat(gap[k]).toordinal()
                      for k in ('start_date', 'end_date')]
        except (KeyError, TypeError, ValueError):
            return False
        if (source, lo, hi) in self.protected or lo > hi or gap.get('staff_code'):
            return False
        # Adjacent, complete, non-overlapping parts must span exactly the
        # original window. Larger windows and partial overlaps are insufficient.
        starts = {lo}
        for name, a, b in sorted(self.windows):
            if name == source and a in starts and b <= hi:
                starts.add(b + 1)
        return hi + 1 in starts
