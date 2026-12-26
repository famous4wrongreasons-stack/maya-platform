"""One-day, branch-scoped MAYA payroll estimate. Never posts an accrual or a payment."""
from datetime import date
from types import SimpleNamespace

import advisor_operations as ops
import business_rules as rules
import club_insights as ci
import owner_tools as tools


class Unavailable(ValueError):
    """The day cannot be calculated reliably. Never replace missing data with zero."""


def _admin_rows(api, yc, iso, now):
    # Keep names, contacts and payment notes out of the calculation.
    with api.database._db() as conn:
        rows = conn.execute(
            "SELECT yclients_staff_id, shift_rate_rub FROM salon_admin_contacts WHERE is_active=1"
        ).fetchall()
    rates = {}
    for sid, rate in rows:
        if rate is None:
            rate = rules.ADMIN_SHIFT_RATE_RUB
        if (type(sid) is not int or sid < 1 or sid in api.CLUB_MASTER_BY_ID
                or type(rate) is not int or rate < 1 or rates.get(sid, rate) != rate):
            raise Unavailable("Не удалось сверить состав и ставки администраторов.")
        rates[sid] = rate
    if not rates:
        raise Unavailable("Нет подтверждённого списка администраторов.")
    admins = []
    for sid, rate in sorted(rates.items()):
        calendar = ops._schedule_rows(yc, sid, [iso])
        if calendar is None:
            raise Unavailable("Не удалось подтвердить график администратора.")
        source = SimpleNamespace(get_staff_schedule=lambda *a, rows=calendar: rows)
        admins.append(api.calculate_admin_period_salary(
            source, sid, rate, iso, iso, now_dt=now, name="Администратор"))
    return admins


def _visits(fin, day, now):
    # Inspect the same journal as the cash calculation. Never fetch a second snapshot.
    visits = 0
    issues = set()
    served = set()
    for row in fin["records_in_window"]:
        if not ci.active(row):
            continue
        if not isinstance(row.get("services"), list) or not all(isinstance(s, dict) for s in row["services"]):
            raise Unavailable("Не удалось сверить услуги в журнале.")
        services = ci.real_services(row)
        if not services:
            continue
        stamp = ci.stamp(row)
        sid = tools._staff_id(row)
        if (not stamp or stamp.date() != day or sid not in fin["by_staff_id"]
                or ":" not in str(row.get("datetime") or row.get("date") or "")):
            raise Unavailable("Не удалось сверить дату или мастера в журнале.")
        if stamp > now or not ci.attended(row):
            issues.add("В журнале есть предстоящие или незакрытые визиты.")
            continue
        visits += 1
        served.add(sid)
        if row.get("paid_full") not in (1, "1"):
            issues.add("Есть визиты без подтверждения полной оплаты.")
        elif not fin["by_staff_id"][sid]["gross"] and ci.service_value_rub(services) > 0:
            issues.add("Не нашла оплату услуг мастера в кассе за этот день.")
    if any(m["gross"] and m["staff_id"] not in served for m in fin["masters"]):
        issues.add("Есть оплата услуг без подтверждённого визита у мастера за этот день.")
    return visits, sorted(issues)


def build(yc, day, now):
    """Recalculate on every preview and confirmation. Any issue prevents closing."""
    import club_api as api

    if str(yc.company_id) != str(ci.BRANCH) or type(day) is not date or now.utcoffset() is None:
        raise Unavailable("Не удалось проверить филиал или дату.")
    now = now.astimezone(ci.TZ)
    if day > now.date():
        raise Unavailable("Расчёт доступен только за сегодня и прошедшие дни.")
    iso = day.isoformat()
    try:
        fin = tools._ledger(ops._LedgerSource(yc), SimpleNamespace(now=now), day, day)
        if (fin["unassigned_service_gross"] or set(fin["by_staff_id"]) != set(api.CLUB_MASTER_IDS)
                or len(fin["masters"]) != len(fin["by_staff_id"])):
            raise Unavailable("Не все оплаты удалось связать с мастерами.")
        visits, issues = _visits(fin, day, now)
        admins = _admin_rows(api, yc, iso, now)
        if api.owner_income(fin, admins, now.date().isoformat())["status"] != "ok":
            raise Unavailable("Суммы услуг и начислений не сошлись.")
        staff = [dict(staff_id=m["staff_id"], name=m["name"], role="master",
                      amount=m["salary"], base=m["gross"], rate=m["percent"])
                 for m in fin["masters"] if not m["is_owner"]]
        for n, admin in enumerate(admins, 1):
            label = "Администратор" if len(admins) == 1 else f"Администратор {n}"
            staff.append(dict(staff_id=admin["staff_id"], name=label, role="admin",
                              amount=admin["salary"], base=admin["shifts_worked"], rate=admin["shift_rate_rub"]))
        total = sum(item["amount"] for item in staff)
        if total != fin["hired_salary_total"] + sum(a["salary"] for a in admins):
            raise Unavailable("Начисления по сотрудникам не сошлись с итогом.")
        return dict(day=iso, staff=staff, total=total, issues=issues, visits=visits)
    except Unavailable:
        raise
    except Exception:
        raise Unavailable("Не удалось полностью сверить кассу, журнал и смены за день.") from None
