"""Read-only availability. Never infer a continuous window from the first/last start."""
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import re
from zoneinfo import ZoneInfo

MSK = ZoneInfo('Europe/Moscow')

def rows(yc, path, params=None):
    response = yc._get(path, params=params)
    if response.get("success") is False or not isinstance(response.get("data"), list):
        raise ValueError("Не удалось сверить календарь.")
    return response["data"]


def stamp(value):
    instant = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    return instant.astimezone(MSK) if instant.tzinfo else instant.replace(tzinfo=MSK)


def clock(day, hm):
    return stamp(day + "T" + hm)


def starts(yc, sid, day, svc, records, now):
    """Intersect YCLIENTS starts with shifts, breaks, duration and live bookings."""
    path = f"{yc.company_id}/{sid}/{day}"
    shifts = rows(yc, f"schedule/{path}/{day}")
    shift = next(x for x in shifts if x["date"][:10] == day)
    if str(shift["is_working"]) in ("0", "False"):
        return []
    if str(shift["is_working"]) not in ("1", "True"):
        raise ValueError
    bounds = [(clock(day, x["from"]), clock(day, x["to"])) for x in shift["slots"]]
    if not bounds or any(left >= right for left, right in bounds):
        raise ValueError
    busy = []
    for record in records:
        if record.get("deleted") in (1, True, "1") or int(record["staff_id"]) != sid:
            continue
        left = stamp(record.get("datetime") or record["date"])
        length = int(record.get("length") or record["seance_length"])
        if length <= 0:
            raise ValueError
        busy.append((left, left + dt.timedelta(seconds=length)))
    times = rows(yc, "book_times/" + path, {"date": day, "service_ids[]": svc.get("ids") or [svc["id"]]})
    result = set()
    for slot in times:
        start = clock(day, slot["time"])
        if start.second or start.microsecond or slot.get("datetime") and start != stamp(slot["datetime"]):
            raise ValueError
        length = max(int(svc["duration"]), int(slot.get("seance_length") or 0))
        if length <= 0:
            raise ValueError
        end = start + dt.timedelta(seconds=length)
        if start <= now or not any(a <= start and end <= b for a, b in bounds):
            continue
        if any(start < b and end > a for a, b in busy):
            continue
        result.add(start.strftime("%H:%M"))
    return sorted(result)


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Нужна дата YYYY-MM-DD.")
    return dt.date.fromisoformat(value)


def _masters(yc, staff_id):
    if str(yc.company_id) != "503759":
        raise ValueError("Филиал не подтверждён.")
    result = [m for m in yc.get_masters()
              if m.get("id") and m.get("name") and (not staff_id or int(m["id"]) == int(staff_id))]
    if not result:
        raise ValueError("Не удалось проверить мастеров.")
    return result


def live_shifts(yc, *, date=None, dates=None, date_from=None, date_to=None, staff_id=None):
    """One fresh range read per master, preserving exceptions, days off and breaks."""
    if sum((date is not None, dates is not None, date_from is not None or date_to is not None)) != 1:
        raise ValueError("Передайте одну дату, список дат или границы периода.")
    if date_from is not None or date_to is not None:
        start, end = _day(date_from), _day(date_to)
        count = (end - start).days + 1
        if not 1 <= count <= 14:
            raise ValueError("Период от 1 до 14 дней.")
        targets = [start + dt.timedelta(days=i) for i in range(count)]
    elif dates is not None:
        if not isinstance(dates, list) or not 1 <= len(dates) <= 14:
            raise ValueError("Укажите от 1 до 14 дат.")
        targets = sorted(set(map(_day, dates)))
        if (targets[-1] - targets[0]).days >= 14:
            raise ValueError("Разбейте запрос на периоды по 14 дней.")
    else:
        targets = [_day(date)]
    days = [{"date": d.isoformat(), "weekday": "пн вт ср чт пт сб вс".split()[d.weekday()],
             "working": [], "off": [], "unknown": []} for d in targets]
    masters_list = _masters(yc, staff_id)
    d_start, d_end = days[0]["date"], days[-1]["date"]

    def _fetch_sched(master):
        try:
            schedule = yc.get_staff_schedule(int(master["id"]), d_start, d_end, fresh=True)
            return master["name"], {r["date"][:10]: r for r in schedule if not r.get("error")}
        except Exception:
            return master["name"], {}

    if len(masters_list) > 1:
        with ThreadPoolExecutor(max_workers=min(5, len(masters_list))) as pool:
            sched_pairs = list(pool.map(_fetch_sched, masters_list))
    else:
        sched_pairs = [_fetch_sched(m) for m in masters_list]

    for name, calendar in sched_pairs:
        for item in days:
            day = item["date"]
            row = calendar.get(day) or {}
            if str(row.get("is_working")) in ("0", "False"):
                item["off"].append(name)
                continue
            try:
                if str(row.get("is_working")) not in ("1", "True") or not row.get("slots"):
                    raise ValueError
                intervals = [(clock(day, s["from"]), clock(day, s["to"])) for s in row["slots"]]
                if any(a >= b for a, b in intervals):
                    raise ValueError
                hours = ", ".join(f"{a:%H:%M}–{b:%H:%M}" for a, b in intervals)
                item["working"].append({"name": name, "hours": hours})
            except (KeyError, ValueError, TypeError):
                item["unknown"].append(name)
    if not any(day["working"] or day["off"] for day in days):
        return {"error": "Не удалось получить график из YCLIENTS."}
    return {"days": days}


_SERVICE_ALIASES = {
    "стрижка": "мужская стрижка",
    "мужская": "мужская стрижка",
    "обычная стрижка": "мужская стрижка",
    "классическая стрижка": "мужская стрижка",
    "удлиненная": "удлиненная стрижка ножницами",
    "удлиненная стрижка": "удлиненная стрижка ножницами",
    "стрижка ножницами": "удлиненная стрижка ножницами",
    "детская": "детская стрижка",
    "фейд": "стрижка машинкой + фейд",
    "стрижка машинкой": "стрижка машинкой + фейд",
    "машинкой": "стрижка машинкой + фейд",
    "насадка": "стрижка под насадку",
    "под насадку": "стрижка под насадку",
    "борода": "моделирование бороды",
    "оформление бороды": "моделирование бороды",
    "стрижка бороды": "моделирование бороды",
    "коррекция бороды": "моделирование бороды",
    "бритье": "гладкое бритье лица",
    "гладкое бритье": "гладкое бритье лица",
    "бритье лица": "гладкое бритье лица",
    "воск": "восковая эпиляция (нос + уши)",
    "восковая эпиляция": "восковая эпиляция (нос + уши)",
    "коррекция воском": "восковая эпиляция (нос + уши)",
    "удаление волос воском": "восковая эпиляция (нос + уши)",
    "черная маска": "скраб+черная маска",
    "скраб": "скраб+черная маска",
    "спа": "spa для лица",
    "spa": "spa для лица",
    "спа для лица": "spa для лица",
    "уход за головой": "уход за кожей головы",
    "тонирование": "тонирование головы",
    "камуфляж седины": "тонирование головы",
    "камуфляж": "тонирование головы",
    "камуфляж бороды": "тонирование бороды",
}


def service_set(yc, staff_id, names):
    """Use the full duration. Never silently drop an unrecognised service."""
    if not isinstance(names, list) or not 1 <= len(names) <= 12:
        raise ValueError("Уточните услуги.")
    def key(title):
        return " ".join(str(title or "").lower().replace("ё", "е").split())
    catalog = yc.get_services(staff_id)
    result = []
    for name in names:
        norm = key(name)
        choices = [s for s in catalog if s.get("title") and key(s["title"]) == norm]
        if len(choices) != 1 and norm in _SERVICE_ALIASES:
            alias_target = _SERVICE_ALIASES[norm]
            choices = [s for s in catalog if s.get("title") and key(s["title"]) == alias_target]
        if len(choices) != 1 or int(choices[0].get("duration") or 0) <= 0:
            raise ValueError("Проверьте услугу по списку мастера.")
        result.append(choices[0])
    ids = [s["id"] for s in result]
    if len(ids) != len(set(ids)):
        raise ValueError("Повтор услуги.")
    return {"ids": ids, "duration": sum(int(s["duration"]) for s in result),
            "titles": [s["title"] for s in result]}


def live_windows(yc, day, staff_id=None, service_names=None):
    today = dt.datetime.now(MSK).date()
    if _day(day) < today:
        return {"error": "День уже прошёл."}
    staff = _masters(yc, staff_id)
    names = service_names or ["Мужская стрижка"]
    records = yc.get_company_records(day, day, raise_on_error=True)
    if not isinstance(records, list):
        return {"error": "Нет доступа к журналу."}
    answer = {"date": day, "services": names, "masters": [], "unknown": []}
    now_msk = dt.datetime.now(MSK)

    def _check_master(master):
        sid = int(master["id"])
        try:
            svc = service_set(yc, sid, names)
            times = starts(yc, sid, day, svc, records, now_msk)
            return ("ok", {"master": master["name"], "minutes": svc["duration"] // 60,
                           "slots": [t for t in times if clock(day, t) > now_msk]})
        except Exception:
            return ("unknown", master["name"])

    if len(staff) > 1:
        with ThreadPoolExecutor(max_workers=min(5, len(staff))) as pool:
            checked = list(pool.map(_check_master, staff))
    else:
        checked = [_check_master(m) for m in staff]

    for kind, val in checked:
        if kind == "ok":
            answer["masters"].append(val)
        else:
            answer["unknown"].append(val)
    if not answer["masters"]:
        return {"error": "Не удалось проверить свободное время на эти услуги. Уточните услуги по каталогу."}
    return answer


def nearest(yc, staff_id=None, service_names=None, days_ahead=3):
    if type(days_ahead) is not int or not 1 <= days_ahead <= 14:
        raise ValueError("Период от 1 до 14 дней.")
    day = dt.datetime.now(MSK).date()
    checked = []
    for i in range(days_ahead):
        current = (day + dt.timedelta(days=i)).isoformat()
        checked.append(current)
        result = live_windows(yc, current, staff_id, service_names)
        result["days_checked"] = checked
        if result.get("error") or any(m["slots"] for m in result["masters"]):
            return result
        if result.get("unknown"):
            return {"error": "Не удалось сверить все окна."}
    return {"days_checked": checked, "slots": []}

def booking_slot(yc, staff_id, names, timestamp):
    """Return a canonical selection only after full live verification."""
    from client_record_actions import parse_new_datetime
    when = parse_new_datetime({"datetime": timestamp})
    if not when.endswith(":00"):
        raise ValueError("Нужны часы и минуты.")
    svc = service_set(yc, staff_id, names)
    options = live_windows(yc, when[:10], staff_id, svc["titles"])
    master = options["masters"][0]
    if when[11:16] not in master["slots"]:
        raise ValueError("Это время недоступно.")
    return {"staff_id": staff_id, "staff_name": master["master"], "service_ids": svc["ids"],
            "service_names": svc["titles"], "datetime_str": when}

