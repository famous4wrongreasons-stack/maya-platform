import json
import os
import re
import time
import logging
from threading import Lock
import requests
try:
    from requests.adapters import HTTPAdapter
except Exception:
    HTTPAdapter = None
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from config import YCLIENTS_BASE_URL, YCLIENTS_PARTNER_TOKEN, YCLIENTS_USER_TOKEN, YCLIENTS_COMPANY_ID, YCLIENTS_CASH_ACCOUNT_ID, YCLIENTS_CASHLESS_ACCOUNT_ID, ACTIVE_MASTER_IDS

logger = logging.getLogger("yclients")
MOSCOW_TZ = ZoneInfo("Europe/Moscow")

SCHEDULE_FILE = os.path.join(os.path.dirname(__file__), "schedule.json")


def get_schedule_from_file(master_name: str, days_ahead: int = 14) -> list[dict]:
    """
    Читает график мастера из schedule.json (формат weekly + overrides).
    Возвращает рабочие дни на ближайшие days_ahead дней.
    Поиск по имени — полному или частичному (регистр не важен).
    """
    RU_DAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]

    try:
        with open(SCHEDULE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        masters = data.get("masters", {})
        name_lower = master_name.lower().strip()

        # Ищем мастера по имени (частичное совпадение)
        found_key = None
        for key in masters:
            if name_lower in key.lower() or key.lower() in name_lower:
                found_key = key
                break

        if not found_key:
            return [{"error": f"Мастер '{master_name}' не найден в графике"}]

        master_data = masters[found_key]
        weekly   = master_data.get("weekly", {})
        overrides = master_data.get("overrides", {})  # {"2026-06-01": null | "10:00-18:00"}

        today  = datetime.now().date()
        result = []

        for i in range(days_ahead):
            day = today + timedelta(days=i)
            date_str = day.strftime("%Y-%m-%d")
            weekday  = RU_DAYS[day.weekday()]

            # Разовое исключение имеет приоритет над еженедельным шаблоном
            if date_str in overrides:
                hours = overrides[date_str]
            else:
                hours = weekly.get(weekday)

            if not hours:
                continue  # выходной

            if i == 0:
                label = "Сегодня"
            elif i == 1:
                label = "Завтра"
            else:
                label = day.strftime("%d.%m")

            result.append({
                "date": date_str,
                "label": f"{label} ({weekday})",
                "hours": hours,
            })

        if not result:
            return [{"message": f"У {found_key} нет рабочих дней в ближайшие {days_ahead} дней"}]
        return result

    except FileNotFoundError:
        return [{"error": "Файл расписания не найден. Добавь schedule.json"}]
    except Exception as e:
        return [{"error": str(e)}]


def get_schedule_reference(master_name: str, date_obj) -> dict:
    """Возвращает строку базового графика из ``schedule.json``.

    Файл не заменяет живой график YClients. Он нужен как независимый базовый
    шаблон, чтобы операционная сводка могла заметить расхождение и не выдать
    спорную смену за бесспорный факт.
    """
    RU_DAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
    try:
        with open(SCHEDULE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        masters = data.get("masters", {})
        name_lower = master_name.lower().strip()
        found_key = None
        for key in masters:
            if name_lower in key.lower() or key.lower() in name_lower:
                found_key = key
                break
        if not found_key:
            return {
                "configured": False,
                "hours": None,
                "is_working": None,
                "updated": data.get("updated"),
            }

        master_data = masters[found_key]
        overrides = master_data.get("overrides", {})
        date_str = date_obj.strftime("%Y-%m-%d")
        if date_str in overrides:
            hours = overrides[date_str]
        else:
            weekly = master_data.get("weekly", {})
            hours = weekly.get(RU_DAYS[date_obj.weekday()])
        return {
            "configured": True,
            "hours": hours or None,
            "is_working": bool(hours),
            "updated": data.get("updated"),
        }
    except Exception:
        return {
            "configured": False,
            "hours": None,
            "is_working": None,
            "updated": None,
        }


def get_day_hours(master_name: str, date_obj) -> str | None:
    """
    Возвращает часы работы мастера на конкретную дату ('10:00-21:00')
    или None, если выходной либо мастер не найден.
    date_obj — объект datetime.date.
    """
    reference = get_schedule_reference(master_name, date_obj)
    if not reference.get("configured"):
        return None
    return reference.get("hours")

# Кэш: {ключ: (данные, время_записи)}
_cache: dict = {}
CACHE_TTL = 1800  # 30 минут

# Отдельный короткий кэш для графика мастеров (меняется реже минут, но чаще,
# чем общий справочник; и сюда НЕ кладём ошибки — иначе сбой залипнет на TTL).
_sched_cache: dict = {}
_sched_versions: dict = {}
_sched_lock = Lock()
SCHED_TTL = 300  # 5 минут

# Короткий кэш записей мастера на конкретный день: нужен для защитной сверки
# свободных слотов с реальными record'ами YClients.
_day_records_cache: dict = {}
DAY_RECORDS_TTL = 60  # 1 минута


def _catalogue_hit(key):
    """An empty confirmed list is valid. None means a fresh request is needed."""
    entry = _cache.get(key)
    if entry and time.time() - entry[1] < CACHE_TTL:
        return entry[0]
    return None


def _cached(key: str, fn, *args, **kwargs):
    data = _catalogue_hit(key)
    if data is not None:
        return data
    result = fn(*args, **kwargs)
    # Both catalogues return an error row on a failed request. A short
    # outage must not poison subsequent prompts or appointment checks.
    if isinstance(result, list) and all(isinstance(r, dict) and "error" not in r for r in result):
        _cache[key] = (result, time.time())
    return result


def _digits10(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


def _clean_avatar(url: str) -> str:
    """Отсекаем generic-плейсхолдеры YClients (силуэт без фото), чтобы в журнале
    показывать букву-инициал, а не одинаковые серые силуэты. Реальное фото —
    возвращаем как есть (полный CDN-URL)."""
    u = (url or "").strip()
    if not u:
        return ""
    low = u.lower()
    if low.startswith("//"):
        u = "https:" + u
        low = u.lower()
    # типовые дефолтные аватары YClients
    if any(s in low for s in ("no-master", "nomaster", "no_avatar", "noavatar",
                              "default", "/general/", "placeholder", "anonymous")):
        return ""
    if not low.startswith("http"):
        return ""
    return u


class YClientsAPI:
    def __init__(self, company_id=None, user_token=None, partner_token=None,
                 cash_account_id=None, cashless_account_id=None, base_url=None):
        # Без аргументов — боевой салон из config (поведение 1:1, ничего не ломаем).
        # С аргументами — креды конкретного салона (мультитенант: company_id + user_token
        # салона; partner-токен платформенный). Все 11 мест `YClientsAPI()` остаются как есть.
        self.base_url = base_url or YCLIENTS_BASE_URL
        self.company_id = company_id or YCLIENTS_COMPANY_ID
        self.user_token = user_token or YCLIENTS_USER_TOKEN
        self.partner_token = partner_token or YCLIENTS_PARTNER_TOKEN
        self.cash_account_id = cash_account_id if cash_account_id is not None else YCLIENTS_CASH_ACCOUNT_ID
        self.cashless_account_id = cashless_account_id if cashless_account_id is not None else YCLIENTS_CASHLESS_ACCOUNT_ID
        self.headers = {
            "Authorization": f"Bearer {self.partner_token}, User {self.user_token}",
            "Accept": "application/vnd.yclients.v2+json",
            "Content-Type": "application/json",
        }
        if hasattr(requests, "Session"):
            self._session = requests.Session()
            if HTTPAdapter is not None:
                adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
                self._session.mount("https://", adapter)
                self._session.mount("http://", adapter)
            self._session.headers.update(self.headers)
        else:
            self._session = requests

    def _get(self, endpoint: str, params: dict = None) -> dict:
        url = f"{self.base_url}/{endpoint}"
        for attempt in range(3):
            try:
                resp = self._session.get(url, headers=self.headers, params=params, timeout=10)
                if resp.status_code in (502, 503, 504) and attempt < 2:
                    time.sleep(0.35 if attempt == 0 else 0.8)
                    continue
                resp.raise_for_status()
                return resp.json()
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
                if attempt >= 2:
                    raise
                logger.warning("YClients GET retry %s/%s for %s: %s", attempt + 1, 2, endpoint, exc)
                time.sleep(0.35 if attempt == 0 else 0.8)

    def _post(self, endpoint: str, data: dict, timeout: float = 10) -> dict:
        url = f"{self.base_url}/{endpoint}"
        resp = self._session.post(url, headers=self.headers, json=data, timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    def _put(self, endpoint: str, data: dict) -> dict:
        url = f"{self.base_url}/{endpoint}"
        resp = self._session.put(url, headers=self.headers, json=data, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def _delete(self, endpoint: str) -> dict:
        url = f"{self.base_url}/{endpoint}"
        resp = self._session.delete(url, headers=self.headers, timeout=10)
        resp.raise_for_status()
        # 204 No Content — успех без тела ответа
        if resp.status_code == 204 or not resp.text.strip():
            return {"success": True}
        return resp.json()

    # ─── Мастера ────────────────────────────────────────────────────────────

    def get_masters(self) -> list[dict]:
        """Возвращает список мастеров компании (с кэшем 30 мин)."""
        return _cached(f"{self.company_id}:masters", self._fetch_masters)

    def cached_master_names(self):
        """Public names available for chat redaction without a CRM request."""
        rows = _catalogue_hit(f"{self.company_id}:masters")
        return [r["name"] for r in rows or () if str(r.get("name") or "").strip()]

    def _fetch_masters(self) -> list[dict]:
        try:
            data = self._get(f"company/{self.company_id}/staff")
            if data.get("success") is False or data.get("error") or not isinstance(data.get("data"), list):
                return [{"error": "masters_unavailable"}]
            masters = []
            for m in data["data"]:
                if m["id"] in ACTIVE_MASTER_IDS:
                    if not str(m.get("name") or "").strip():
                        return [{"error": "masters_unavailable"}]
                    raw_spec = str(m.get("specialization") or "").strip()
                    norm_spec = "Мужской мастер" if (not raw_spec or re.search(r"(?i)барбер|мастер", raw_spec)) else raw_spec
                    masters.append({
                        "id": m["id"],
                        "name": m.get("name", ""),
                        "specialization": norm_spec,
                        # аватар мастера из YClients (полный URL CDN). Пустой default
                        # отсекаем, чтобы в журнале не показывать generic-силуэт.
                        "avatar": _clean_avatar(m.get("avatar_big") or m.get("avatar") or ""),
                    })
            return masters
        except Exception as e:
            return [{"error": str(e)}]

    # ─── Реальный график работы (из YClients) ──────────────────────────────

    def get_staff_schedule(
        self, staff_id: int, date_from: str, date_to: str, *, fresh: bool = False
    ) -> list[dict]:
        """
        Реальный график мастера из YClients (учёт отпусков, замен, изменений).
        Эндпоинт: schedule/{company}/{staff}/{from}/{to}.
        Возвращает [{date, is_working, slots:[{from,to}]}, ...].
        Успешный ответ кэшируется на SCHED_TTL; ошибки НЕ кэшируются.
        fresh=True повторно проверяет график на сервере перед отправкой напоминания.
        """
        staff = (self.company_id, int(staff_id))
        key = (staff, str(date_from), str(date_to))
        now = time.time()
        with _sched_lock:
            version = _sched_versions.get(staff, 0)
            hit = _sched_cache.get(key)
            if not fresh and hit and now - hit[1] < SCHED_TTL:
                return hit[0]
        try:
            data = self._get(
                f"schedule/{self.company_id}/{staff_id}/{date_from}/{date_to}"
            )
            if data.get("success") is False or not isinstance(data.get("data"), list):
                return [{"error": "schedule_unavailable"}]
            rows = data["data"]
            with _sched_lock:
                # A request started before a concurrent edit must not restore the old week.
                current = _sched_cache.get(key)
                if _sched_versions.get(staff, 0) != version or (current and current[1] > now):
                    if fresh:
                        return [{"error": "schedule_changed"}]
                else:
                    _sched_cache[key] = (rows, now)
            return rows
        except Exception as e:
            return [{"error": str(e)}]   # ошибку наверх, но в кэш НЕ кладём

    @staticmethod
    def _schedule_time_minutes(value: str) -> int:
        """Strict H:i parser used before any schedule mutation."""
        raw = str(value or "").strip()
        try:
            parsed = datetime.strptime(raw, "%H:%M")
        except ValueError as exc:
            raise ValueError(f"Некорректное время '{raw}'. Нужен формат ЧЧ:ММ.") from exc
        return parsed.hour * 60 + parsed.minute

    @classmethod
    def _normalise_schedule_slots(cls, slots: list[dict]) -> list[dict]:
        """Validate, sort and merge touching work intervals."""
        normalised = []
        for slot in slots or []:
            if not isinstance(slot, dict):
                raise ValueError("Интервал графика должен содержать время начала и конца.")
            start = str(slot.get("from") or "").strip()
            end = str(slot.get("to") or "").strip()
            start_min = cls._schedule_time_minutes(start)
            end_min = cls._schedule_time_minutes(end)
            if start_min >= end_min:
                raise ValueError(f"Начало {start} должно быть раньше окончания {end}.")
            normalised.append((start_min, end_min, start, end))

        normalised.sort(key=lambda item: item[0])
        result = []
        for start_min, end_min, start, end in normalised:
            if result:
                previous_end = cls._schedule_time_minutes(result[-1]["to"])
                if start_min < previous_end:
                    raise ValueError("Рабочие интервалы не должны пересекаться.")
                if start_min == previous_end:
                    result[-1]["to"] = end
                    continue
            result.append({"from": start, "to": end})
        return result

    def _clear_staff_day_caches(self, staff_id: int, date_str: str) -> None:
        staff = (self.company_id, int(staff_id))
        with _sched_lock:
            _sched_versions[staff] = _sched_versions.get(staff, 0) + 1
            for key in list(_sched_cache):
                owner, first, last = key
                if owner == staff and first <= date_str <= last:
                    _sched_cache.pop(key, None)
        _day_records_cache.pop(
            f"day_records:{self.company_id}:{int(staff_id)}:{date_str}", None
        )

    def _records_for_schedule_change(self, staff_id: int, date_str: str) -> list[dict]:
        """Fetch records without the fail-open behaviour used by report helpers."""
        records = []
        seen = set()
        page = 1
        while page <= 25:
            data = self._get(
                f"records/{self.company_id}",
                {
                    "staff_id": int(staff_id),
                    "start_date": date_str,
                    "end_date": date_str,
                    "count": 200,
                    "page": page,
                },
            )
            batch = data.get("data", []) or []
            for record in batch:
                if not isinstance(record, dict):
                    continue
                record_id = record.get("id")
                if record_id is not None and record_id in seen:
                    continue
                if record_id is not None:
                    seen.add(record_id)
                records.append(record)
            if len(batch) < 200:
                break
            page += 1
        return records

    @classmethod
    def _record_conflicts_with_slots(
        cls, record: dict, date_str: str, slots: list[dict]
    ) -> tuple[bool, str | None]:
        if record.get("deleted") or record.get("attendance") == -1:
            return False, None
        raw = str(record.get("datetime") or record.get("date") or "").strip()
        if not raw:
            raise ValueError("У существующей записи нет времени начала.")
        try:
            starts_at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Не удалось проверить время существующей записи.") from exc
        if starts_at.date().isoformat() != date_str:
            return False, None
        try:
            duration = int(record.get("length") or record.get("seance_length") or 3600)
        except (TypeError, ValueError):
            duration = 3600
        duration = max(duration, 60)
        ends_at = starts_at + timedelta(seconds=duration)
        now = datetime.now(starts_at.tzinfo) if starts_at.tzinfo else datetime.now(MOSCOW_TZ).replace(tzinfo=None)
        if ends_at <= now:
            return False, None

        start_min = starts_at.hour * 60 + starts_at.minute
        end_min = start_min + max(1, int((ends_at - starts_at).total_seconds() / 60))
        fits = any(
            cls._schedule_time_minutes(slot["from"]) <= start_min
            and end_min <= cls._schedule_time_minutes(slot["to"])
            for slot in slots
        )
        return (not fits), starts_at.strftime("%H:%M")

    def change_staff_day_schedule(
        self,
        staff_id: int,
        date_str: str,
        action: str,
        work_start: str = None,
        work_end: str = None,
        break_start: str = None,
        break_end: str = None,
        apply: bool = False,
    ) -> dict:
        """Preview or apply one safe schedule change for a staff member.

        Supported actions: close_day, set_hours and set_break. Existing future
        records are checked before the PUT and are never moved or deleted here.
        """
        try:
            target_date = datetime.strptime(str(date_str or ""), "%Y-%m-%d").date()
        except ValueError:
            return {"success": False, "error": "invalid_date", "message": "Нужна дата YYYY-MM-DD."}
        if target_date < datetime.now(MOSCOW_TZ).date():
            return {
                "success": False,
                "error": "past_date",
                "message": "График за прошедший день менять через MAYA нельзя.",
            }

        action = str(action or "").strip().lower()
        if action not in {"close_day", "set_hours", "set_break"}:
            return {"success": False, "error": "invalid_action", "message": "Неизвестное изменение графика."}

        # Preview and save must both use current hours and breaks from YClients.
        self._clear_staff_day_caches(int(staff_id), date_str)
        current_rows = self.get_staff_schedule(int(staff_id), date_str, date_str)
        if current_rows and isinstance(current_rows[0], dict) and current_rows[0].get("error"):
            return {
                "success": False,
                "error": "schedule_unavailable",
                "message": "Не удалось получить текущий график из YClients.",
            }
        current = next(
            (
                row for row in (current_rows or [])
                if isinstance(row, dict) and str(row.get("date") or "")[:10] == date_str
            ),
            {},
        )
        if current_rows and not current:
            return {
                "success": False,
                "error": "schedule_unavailable",
                "message": "YCLIENTS не вернул график на выбранную дату. График не изменён.",
            }
        try:
            current_slots = self._normalise_schedule_slots(current.get("slots") or [])
            if action == "close_day":
                proposed_slots = []
            elif action == "set_hours":
                if not work_start or not work_end:
                    return {
                        "success": False,
                        "error": "missing_hours",
                        "message": "Укажите новое начало и конец смены.",
                    }
                new_start = self._schedule_time_minutes(work_start)
                new_end = self._schedule_time_minutes(work_end)
                if new_start >= new_end:
                    raise ValueError("Начало смены должно быть раньше окончания.")
                # Build from the requested bounds, subtracting only actual breaks.
                # Intersecting with the old work intervals prevents extending a shift.
                proposed_slots = []
                cursor = work_start
                for left, right in zip(current_slots, current_slots[1:]):
                    gap_start = self._schedule_time_minutes(left["to"])
                    gap_end = self._schedule_time_minutes(right["from"])
                    if gap_end <= new_start or gap_start >= new_end:
                        continue
                    if gap_start <= new_start or new_end <= gap_end:
                        raise ValueError(
                            f"Граница смены попадает на перерыв {left['to']}–{right['from']}. "
                            "Выберите время вне перерыва."
                        )
                    proposed_slots.append({"from": cursor, "to": left["to"]})
                    cursor = right["from"]
                proposed_slots.append({"from": cursor, "to": work_end})
            else:
                if not break_start or not break_end:
                    return {
                        "success": False,
                        "error": "missing_break",
                        "message": "Укажите начало и конец перерыва.",
                    }
                if not current_slots:
                    if not work_start or not work_end:
                        return {
                            "success": False,
                            "error": "missing_workday",
                            "message": "У мастера нет рабочей смены на эту дату. Сначала укажите часы смены.",
                        }
                    current_slots = self._normalise_schedule_slots(
                        [{"from": work_start, "to": work_end}]
                    )
                pause_from = self._schedule_time_minutes(break_start)
                pause_to = self._schedule_time_minutes(break_end)
                if pause_from >= pause_to:
                    raise ValueError("Начало перерыва должно быть раньше окончания.")
                proposed_slots = []
                touched = False
                for slot in current_slots:
                    start = self._schedule_time_minutes(slot["from"])
                    end = self._schedule_time_minutes(slot["to"])
                    if pause_to <= start or pause_from >= end:
                        proposed_slots.append(slot)
                        continue
                    touched = True
                    if start < pause_from:
                        proposed_slots.append({"from": slot["from"], "to": break_start})
                    if pause_to < end:
                        proposed_slots.append({"from": break_end, "to": slot["to"]})
                if not touched:
                    return {
                        "success": False,
                        "error": "break_outside_shift",
                        "message": "Перерыв не попадает в текущую рабочую смену.",
                    }
            proposed_slots = self._normalise_schedule_slots(proposed_slots)
        except ValueError as exc:
            return {"success": False, "error": "invalid_time", "message": str(exc)}

        try:
            records = self._records_for_schedule_change(int(staff_id), date_str)
            conflicts = []
            conflict_records = []
            for record in records:
                conflicts_with_change, time_label = self._record_conflicts_with_slots(
                    record, date_str, proposed_slots
                )
                if conflicts_with_change and time_label:
                    conflicts.append(time_label)
                    try:
                        dur_s = max(60, int(record.get("length") or record.get("seance_length") or 3600))
                        raw_dt = str(record.get("datetime") or record.get("date") or "").strip()
                        st_dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
                        end_lbl = (st_dt + timedelta(seconds=dur_s)).strftime("%H:%M")
                    except Exception:
                        end_lbl = ""
                    c_obj = record.get("client") or {}
                    svcs = [
                        str(s.get("title") or "").strip()
                        for s in (record.get("services") or [])
                        if isinstance(s, dict) and s.get("title")
                    ]
                    conflict_records.append({
                        "record_id": record.get("id"),
                        "time": time_label,
                        "end_time": end_lbl,
                        "client_name": (c_obj.get("name") or "Гость").strip() or "Гость",
                        "services": svcs,
                    })
        except Exception as exc:
            logger.warning("schedule record check failed for staff %s on %s: %s", staff_id, date_str, exc)
            return {
                "success": False,
                "error": "record_check_failed",
                "message": "Не удалось безопасно проверить существующие записи. График не изменён.",
            }

        preview = {
            "success": True,
            "status": "preview",
            "confirmation_required": True,
            "staff_id": int(staff_id),
            "date": date_str,
            "action": action,
            "current_slots": current_slots,
            "proposed_slots": proposed_slots,
            "conflict_count": len(conflicts),
            "conflict_times": sorted(set(conflicts)),
            "conflict_records": conflict_records,
        }
        if conflicts:
            preview.update({
                "success": False,
                "status": "blocked",
                "confirmation_required": False,
                "error": "existing_records_conflict",
                "message": "В новое расписание не помещаются существующие записи. Они не изменены.",
            })
            return preview
        if not apply:
            return preview

        payload = {"schedules_to_set": [], "schedules_to_delete": []}
        if proposed_slots:
            payload["schedules_to_set"].append({
                "staff_id": int(staff_id),
                "dates": [date_str],
                "slots": proposed_slots,
            })
        else:
            payload["schedules_to_delete"].append({
                "staff_id": int(staff_id),
                "dates": [date_str],
            })
        try:
            response = self._put(f"company/{self.company_id}/staff/schedule", payload)
        except Exception as exc:
            self._clear_staff_day_caches(int(staff_id), date_str)
            logger.warning("schedule update failed for staff %s on %s: %s", staff_id, date_str, exc)
            return {
                "success": False,
                "error": "schedule_update_failed",
                "message": "Не удалось подтвердить сохранение в YCLIENTS. Обновите график перед повторной попыткой.",
            }
        if not isinstance(response, dict) or response.get("success") is False:
            return {
                "success": False,
                "error": "schedule_update_failed",
                "message": "YClients не подтвердил изменение графика.",
            }

        # YClients can briefly return the previous schedule after a successful PUT.
        # Retry only the read, never the mutation.
        for delay in (0, 0.3):
            if delay:
                time.sleep(delay)
            self._clear_staff_day_caches(int(staff_id), date_str)
            rows = self.get_staff_schedule(int(staff_id), date_str, date_str)
            if any(isinstance(row, dict) and row.get("error") for row in rows):
                break
            verified = next((
                row for row in rows
                if isinstance(row, dict) and str(row.get("date") or "")[:10] == date_str
            ), None)
            if verified is None or ("slots" not in verified and "is_working" not in verified):
                continue
            try:
                actual = self._normalise_schedule_slots(verified.get("slots") or [])
            except ValueError:
                continue
            working = verified.get("is_working", bool(actual))
            if actual == proposed_slots and working in ((True, "1") if proposed_slots else (False, "0")):
                return {
                    "success": True,
                    "status": "applied",
                    "staff_id": int(staff_id),
                    "date": date_str,
                    "is_working": bool(actual),
                    "slots": actual,
                    "verified": True,
                }
        self._clear_staff_day_caches(int(staff_id), date_str)
        return {
            "success": False,
            "status": "unconfirmed",
            "verified": False,
            "error": "schedule_update_failed",
            "message": "YCLIENTS пока не подтвердил новый график. Обновите график перед повторным сохранением.",
            "staff_id": int(staff_id),
            "date": date_str,
        }

    def who_works_on(self, date_str: str) -> dict:
        """
        Кто из мастеров работает в конкретный день. Тянет реальный график
        каждого активного мастера из YClients.
        Возвращает {date, working:[{name,hours}], off:[name], ...}.
        """
        working, off = [], []
        for m in self.get_masters():
            if not isinstance(m, dict) or "id" not in m:
                continue
            sid = m["id"]
            name = m.get("name", "")
            rows = self.get_staff_schedule(sid, date_str, date_str)
            row = rows[0] if rows and isinstance(rows[0], dict) else {}
            if row.get("is_working") and row.get("slots"):
                s = row["slots"][0]
                hours = f"{s.get('from','')}-{s.get('to','')}"
                # Если несколько интервалов — склеим
                if len(row["slots"]) > 1:
                    hours = ", ".join(
                        f"{x.get('from','')}-{x.get('to','')}" for x in row["slots"]
                    )
                working.append({"name": name, "hours": hours})
            else:
                off.append(name)
        return {
            "date": date_str,
            "working": working,
            "off": off,
            "working_count": len(working),
        }

    def get_working_masters(self, date_str: str) -> list[dict]:
        """Все активные мастера с признаком работы в конкретный день и рабочими
        часами по РЕАЛЬНОМУ графику YClients (учёт отпусков/замен).
        Возвращает [{id, name, is_working, schedule_unknown, work_start, work_end,
        work_slots}] в исходном порядке. Запросы графика идут параллельно.

        ⚠️ Сбой запроса графика (429/таймаут/5xx) НЕ выдаёт мастера за выходного:
        ставим schedule_unknown=True (мастер всё равно показывается, но как «график
        неизвестен», а не «выходной») — иначе работающий мастер мог бы исчезнуть."""
        masters = [m for m in self.get_masters()
                   if isinstance(m, dict) and m.get("id")]

        def _hm(v):
            return (v or "")[:5]   # '10:00:00' → '10:00'

        def _row_for_date(rows):
            valid = [row for row in (rows or []) if isinstance(row, dict)]
            exact = next((
                row for row in valid
                if str(row.get("date") or "")[:10] == date_str
            ), None)
            if exact is not None:
                return exact, False
            # Некоторые совместимые ответы на однодневный запрос не содержат
            # date. Единственную такую строку можно использовать безопасно.
            if len(valid) == 1 and not valid[0].get("date"):
                return valid[0], False
            mismatch = bool(valid)
            return {}, mismatch

        def _one(m):
            sid = m["id"]
            rows = self.get_staff_schedule(sid, date_str, date_str)
            first, date_mismatch = _row_for_date(rows)
            if first.get("error") or date_mismatch:
                rows = self.get_staff_schedule(sid, date_str, date_str)   # 1 ретрай
                first, date_mismatch = _row_for_date(rows)
            sched_err = bool(first.get("error") or date_mismatch)
            if sched_err:
                logger.warning(
                    "schedule fetch failed or returned another date for staff %s on %s: %s",
                    sid, date_str, first.get("error") or "date_mismatch",
                )
            slots = first.get("slots") or []
            is_working = bool(first.get("is_working") and slots)
            work_slots = ([{"from": _hm(s.get("from")), "to": _hm(s.get("to"))}
                           for s in slots] if is_working else [])
            return {
                "id": sid,
                "name": m.get("name", ""),
                "avatar": m.get("avatar", ""),
                "is_working": is_working,
                "schedule_unknown": sched_err,
                "work_start": (_hm(slots[0].get("from")) if is_working else ""),
                "work_end": (_hm(slots[-1].get("to")) if is_working else ""),
                "work_slots": work_slots,
            }

        if not masters:
            return []
        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(8, len(masters))) as ex:
                return list(ex.map(_one, masters))   # ex.map сохраняет порядок
        except Exception:
            return [_one(m) for m in masters]

    def get_master_schedule_api(
        self, staff_id: int, days_ahead: int = 14
    ) -> list[dict]:
        """
        График мастера на N дней вперёд из РЕАЛЬНОГО YClients-расписания.
        Замена старого get_master_schedule (который считал по слотам) и
        файлового get_schedule_from_file (статика).
        """
        RU = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
        today = datetime.now().date()
        date_from = today.strftime("%Y-%m-%d")
        date_to = (today + timedelta(days=days_ahead - 1)).strftime("%Y-%m-%d")
        rows = self.get_staff_schedule(staff_id, date_from, date_to)
        if rows and isinstance(rows[0], dict) and rows[0].get("error"):
            return rows
        out = []
        for row in rows:
            if not row.get("is_working") or not row.get("slots"):
                continue
            try:
                d = datetime.strptime(row["date"][:10], "%Y-%m-%d").date()
            except Exception:
                continue
            delta = (d - today).days
            if delta == 0:
                label = "Сегодня"
            elif delta == 1:
                label = "Завтра"
            else:
                label = d.strftime("%d.%m")
            s = row["slots"][0]
            out.append({
                "date": row["date"][:10],
                "label": f"{label} ({RU[d.weekday()]})",
                "hours": f"{s.get('from','')}-{s.get('to','')}",
            })
        if not out:
            return [{"message": "Нет рабочих дней в ближайшее время"}]
        return out

    # ─── Услуги ─────────────────────────────────────────────────────────────

    def get_services(self, staff_id: int = None) -> list[dict]:
        """Возвращает услуги мастера с ценами (с кэшем 30 мин)."""
        key = f"{self.company_id}:services_{staff_id or 'all'}"
        return _cached(key, self._fetch_services, staff_id)

    def _fetch_services(self, staff_id: int = None) -> list[dict]:
        try:
            params = {"staff_id": staff_id} if staff_id else {}
            data = self._get(f"book_services/{self.company_id}", params=params)
            rows = (data.get("data") or {}).get("services")
            if data.get("success") is False or data.get("error") or not isinstance(rows, list):
                return [{"error": "services_unavailable"}]
            services = []
            for s in rows:
                if not str(s.get("title") or "").strip():
                    return [{"error": "services_unavailable"}]
                dur = s.get("duration") or s.get("seance_length")
                if not dur and isinstance(s.get("staff"), list):
                    for st in s["staff"]:
                        if isinstance(st, dict) and st.get("seance_length"):
                            dur = st["seance_length"]
                            break
                services.append({
                    "id": s["id"],
                    "title": s.get("title", ""),
                    "price_min": s.get("price_min", 0),
                    "price_max": s.get("price_max", 0),
                    # Реальная длительность в секундах лежит в seance_length или staff[*].seance_length
                    # (поле duration у YClients без staff_id часто None)
                    "duration": int(dur or 0),
                    "comment": s.get("comment", ""),
                })
            return services
        except Exception as e:
            return [{"error": str(e)}]

    def _get_day_records_cached(self, staff_id: int, date: str) -> list[dict]:
        """Короткий кэш реальных записей мастера на день.

        Нужен как вторая линия обороны: если YClients book_times внезапно
        вернул занятый слот свободным, мы всё равно уберём его по фактическим
        record'ам этого мастера.
        """
        key = f"day_records:{self.company_id}:{staff_id}:{date}"
        now = time.time()
        hit = _day_records_cache.get(key)
        if hit and now - hit[1] < DAY_RECORDS_TTL:
            return hit[0]
        rows = self.get_records_for_master(staff_id, date, date) or []
        rows = rows if isinstance(rows, list) else []
        _day_records_cache[key] = (rows, now)
        return rows

    def _filter_slots_with_real_records(
        self, staff_id: int, date: str, slots: list[dict]
    ) -> list[dict]:
        """Вычищает из book_times слоты, которые пересекаются с реальными
        записями мастера на этот день.

        В норме book_times уже должен отдавать только свободные окна. Но если
        между эндпоинтами YClients случился рассинхрон, лучше убрать спорный
        слот у нас, чем пообещать его клиенту и упасть на финальном создании.
        """
        if not slots:
            return slots

        try:
            records = self._get_day_records_cached(staff_id, date)
        except Exception as e:
            logger.warning(
                "slot cross-check failed for staff %s on %s: %s",
                staff_id,
                date,
                e,
            )
            return slots

        intervals = []
        for rec in records:
            if not isinstance(rec, dict) or rec.get("deleted"):
                continue
            dt_raw = str(rec.get("datetime") or rec.get("date") or "").strip()
            if not dt_raw:
                continue
            try:
                start_dt = datetime.fromisoformat(dt_raw.replace("Z", "+00:00"))
            except Exception:
                continue
            try:
                length_sec = int(rec.get("length") or rec.get("seance_length") or 0)
            except (TypeError, ValueError):
                length_sec = 0
            if length_sec <= 0:
                length_sec = 3600
            intervals.append((start_dt, start_dt + timedelta(seconds=length_sec)))

        if not intervals:
            return slots

        filtered = []
        removed = []
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            dt_raw = str(slot.get("datetime") or "").strip()
            if not dt_raw:
                time_raw = str(slot.get("time") or "").strip()
                if not time_raw:
                    filtered.append(slot)
                    continue
                dt_raw = f"{date}T{time_raw}:00"
            try:
                slot_start = datetime.fromisoformat(dt_raw.replace("Z", "+00:00"))
            except Exception:
                filtered.append(slot)
                continue
            try:
                slot_len = int(slot.get("seance_length") or 0)
            except (TypeError, ValueError):
                slot_len = 0
            if slot_len <= 0:
                slot_len = 3600
            slot_end = slot_start + timedelta(seconds=slot_len)
            busy = any(slot_start < rec_end and rec_start < slot_end
                       for rec_start, rec_end in intervals)
            if busy:
                removed.append((slot.get("time") or dt_raw)[:5])
            else:
                filtered.append(slot)

        if removed:
            logger.warning(
                "filtered %s busy slot(s) for staff %s on %s via records cross-check: %s",
                len(removed),
                staff_id,
                date,
                ", ".join(removed[:8]),
            )
        return filtered

    # ─── Свободные слоты ────────────────────────────────────────────────────

    def get_available_slots(
        self, staff_id: int, date: str, service_ids: list[int] = None
    ) -> list[dict]:
        """
        Возвращает свободные слоты.
        date — строка вида 'YYYY-MM-DD'
        service_ids — список ID услуг. Если передан, YClients учитывает
        суммарное время комплекса и не вернёт слоты, которые не успеют
        завершиться до закрытия мастера.
        """
        try:
            params = {"date": date}
            if service_ids:
                params["service_ids[]"] = service_ids
            data = self._get(
                f"book_times/{self.company_id}/{staff_id}/{date}", params=params
            )
            slots = []
            for s in data.get("data", []):
                slots.append({
                    "time": s.get("time", ""),
                    "datetime": s.get("datetime", ""),
                    "seance_length": s.get("seance_length", 0),
                })
            return self._filter_slots_with_real_records(staff_id, date, slots)
        except Exception as e:
            return [{"error": str(e)}]

    # ─── Ближайшие слоты ────────────────────────────────────────────────────

    def find_nearest_slots(
        self, staff_id: int, service_ids: list[int] = None, days_ahead: int = 7
    ) -> list[dict]:
        """
        Ищет ближайшие свободные слоты на ближайшие days_ahead дней.
        Возвращает первые найденные дни со слотами.
        service_ids — список ID услуг для учёта суммарного времени комплекса.
        """
        try:
            results = []
            today = datetime.now()
            for i in range(days_ahead):
                date = (today + timedelta(days=i)).strftime("%Y-%m-%d")
                slots = self.get_available_slots(staff_id, date, service_ids)
                if slots and not slots[0].get("error"):
                    day_label = ["Сегодня", "Завтра"][i] if i < 2 else \
                        (today + timedelta(days=i)).strftime("%d.%m (%A)") \
                        .replace("Monday","пн").replace("Tuesday","вт") \
                        .replace("Wednesday","ср").replace("Thursday","чт") \
                        .replace("Friday","пт").replace("Saturday","сб") \
                        .replace("Sunday","вс")
                    results.append({
                        "date": date,
                        "label": day_label,
                        # Возвращаем ВСЕ свободные слоты дня, без среза —
                        # клиенту важно видеть и вечерние окна, не только утренние.
                        "slots": [s["time"] for s in slots if s.get("time")],
                    })
                    if len(results) >= 3:
                        break
            return results if results else [{"message": "Свободных окон на ближайшие 7 дней нет"}]
        except Exception as e:
            return [{"error": str(e)}]

    # ─── График работы мастера ──────────────────────────────────────────────

    def get_master_schedule(self, staff_id: int, days_ahead: int = 14) -> list[dict]:
        """
        Возвращает рабочие дни мастера на ближайшие days_ahead дней.
        Определяется по наличию свободных слотов.
        """
        try:
            RU_DAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
            today = datetime.now()
            working_days = []

            for i in range(days_ahead):
                date = today + timedelta(days=i)
                date_str = date.strftime("%Y-%m-%d")
                slots = self.get_available_slots(staff_id, date_str)

                if slots and not slots[0].get("error") and len(slots) > 0:
                    times = [s["time"][:5] for s in slots if s.get("time")]
                    if not times:
                        continue
                    if i == 0:
                        day_label = "Сегодня"
                    elif i == 1:
                        day_label = "Завтра"
                    else:
                        day_label = date.strftime("%d.%m")
                    weekday = RU_DAYS[date.weekday()]
                    working_days.append({
                        "date": date_str,
                        "label": f"{day_label} ({weekday})",
                        "start": times[0],
                        "end": times[-1],
                    })

            return working_days if working_days else [
                {"message": "Нет свободного времени на ближайшие 2 недели"}
            ]
        except Exception as e:
            return [{"error": str(e)}]

    # ─── Создание записи ────────────────────────────────────────────────────

    @staticmethod
    def _normalize_phone(phone: str) -> str:
        """Приводит телефон к формату +7XXXXXXXXXX."""
        digits = "".join(filter(str.isdigit, phone))
        if len(digits) == 11 and digits.startswith("8"):
            digits = "7" + digits[1:]
        if len(digits) == 10:
            digits = "7" + digits
        return "+" + digits if not digits.startswith("+") else digits

    @staticmethod
    def _booking_error_code(message: str, status_code: int | None = None) -> str:
        low = (message or "").lower()
        if status_code in (429,) or (status_code is not None and status_code >= 500):
            return "yclients_unavailable"
        if any(x in low for x in ("busy", "занят", "недоступ", "not available", "slot", "seance", "не работает", "время")):
            return "slot_taken"
        if any(x in low for x in ("phone", "телефон")):
            return "bad_phone"
        if any(x in low for x in ("name", "имя", "fullname")):
            return "bad_name"
        if any(x in low for x in ("service", "услуг")):
            return "bad_service"
        if any(x in low for x in ("staff", "master", "мастер")):
            return "bad_staff"
        if status_code in (409, 422):
            return "slot_taken"
        return "booking_failed"

    def create_booking(
        self,
        staff_id: int,
        service_ids: list[int],
        datetime_str: str,
        client_name: str,
        client_phone: str,
        client_comment: str = "",
        notify_by_sms: int = 3,
    ) -> dict:
        """
        Создаёт запись клиента на одну или несколько услуг.
        datetime_str — ISO формат, например '2026-06-01T14:00:00'
        notify_by_sms — за сколько ЧАСОВ до визита YClients шлёт SMS/WhatsApp-напоминание
                        (0 = не слать). Берётся из персональных настроек клиента.
        """
        try:
            client_phone = self._normalize_phone(client_phone)
            try:
                notify_by_sms = max(0, min(48, int(notify_by_sms)))
            except (TypeError, ValueError):
                notify_by_sms = 3
            payload = {
                "phone": client_phone,
                "fullname": client_name,
                "email": "",
                "comment": client_comment,
                "type": "mobile",
                "notify_by_sms": notify_by_sms,
                "notify_by_email": 0,
                "appointments": [
                    {
                        "id": 1,
                        "services": service_ids,
                        "staff_id": staff_id,
                        "datetime": datetime_str,
                    }
                ],
            }
            url = f"{self.base_url}/book_record/{self.company_id}"
            resp = requests.post(url, headers=self.headers, json=payload, timeout=(5, 20))
            try:
                data = resp.json()
            except ValueError:
                data = {}
            if data.get("success"):
                records = data.get("data", [])
                if records:
                    record = records[0]
                    return {
                        "success": True,
                        "record_id": record.get("record_id"),  # реальный ID, не индекс
                        "datetime": datetime_str,
                        "client": client_name,
                        "phone": client_phone,
                    }
            msg = (
                data.get("meta", {}).get("message")
                or data.get("message")
                or data.get("error")
                or ("YClients отклонил запись" if resp.status_code >= 400 else "Ошибка")
            )
            return {
                "success": False,
                "error": msg,
                "code": self._booking_error_code(msg, resp.status_code),
                "http_status": resp.status_code,
            }
        except requests.Timeout:
            return {
                "success": False,
                "error": "YClients timeout",
                "code": "yclients_unavailable",
            }
        except requests.RequestException as e:
            return {
                "success": False,
                "error": str(e),
                "code": "yclients_unavailable",
            }
        except Exception as e:
            return {"success": False, "error": str(e), "code": "booking_failed"}

    def create_record_admin(
        self,
        staff_id: int,
        service_ids: list[int],
        datetime_str: str,
        client_name: str,
        client_phone: str,
        seance_length: int = 0,
        comment: str = "",
    ) -> dict:
        """АДМИНСКОЕ создание записи: POST records/{company}. В отличие от
        create_booking (эндпоинт book_record — клиентский, проверяет онлайн-график
        и ОТКЛОНЯЕТ нерабочее время / выходного мастера, 422), этот путь позволяет
        владельцу поставить запись на ЛЮБОЙ день/время — как в самом календаре
        YClients. save_if_busy=False: занятый слот не перезаписываем (YClients
        вернёт 409 → отдаём «время занято»)."""
        try:
            phone = self._normalize_phone(client_phone)
            payload = {
                "staff_id": staff_id,
                "services": [{"id": sid, "amount": 1} for sid in service_ids],
                "client": {"phone": phone, "name": client_name},
                "datetime": datetime_str,
                "seance_length": int(seance_length) if seance_length else 3600,
                "save_if_busy": False,
                "send_sms": False,
                "comment": comment,
            }
            data = self._post(f"records/{self.company_id}", payload)
            rec = data.get("data")
            rid = None
            if isinstance(rec, list) and rec:
                rid = rec[0].get("id") or rec[0].get("record_id")
            elif isinstance(rec, dict):
                rid = rec.get("id") or rec.get("record_id")
            if data.get("success") and rid:
                return {"success": True, "record_id": rid, "datetime": datetime_str,
                        "client": client_name, "phone": phone}
            return {"success": False,
                    "error": data.get("meta", {}).get("message") or "YClients отклонил запись."}
        except Exception as e:
            msg = str(e)
            busy = "409" in msg
            return {"success": False,
                    "error": ("Выбранное время уже занято." if busy
                              else "Не удалось создать запись."),
                    "detail": msg}

    # ─── Записи клиента ─────────────────────────────────────────────────────

    def get_client_bookings(
        self, client_phone: str,
        days_back: int = 730, days_ahead: int = 90,
    ) -> list[dict]:
        """
        Возвращает записи клиента в окне [сегодня - days_back ... сегодня + days_ahead].

        По умолчанию смотрит 2 года назад и 3 месяца вперёд — чтобы получить
        и историю (для апсейла/лояльности/цикл-напоминания), и предстоящие.
        """
        try:
            start_date = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")
            end_date = (datetime.now() + timedelta(days=days_ahead)).strftime("%Y-%m-%d")
            target = _digits10(client_phone)

            def _append_booking(bookings: list[dict], record: dict):
                client = record.get("client") or {}
                staff = record.get("staff") or {}
                raw_services = record.get("services") or []
                bookings.append({
                    "id": record.get("id"),            # для loyalty (record_id)
                    "record_id": record.get("id"),
                    "date": record.get("date") or record.get("datetime", ""),
                    "datetime": record.get("datetime", ""),
                    "services": raw_services,          # list[dict] — не строки!
                    "service_titles": [s.get("title", "") for s in raw_services if isinstance(s, dict)],
                    "staff": staff,                    # для freed_slot
                    "master": staff.get("name", ""),
                    "client_name": client.get("name", ""),
                    "client_id": client.get("id"),
                    "attendance": record.get("attendance", 0),
                    "status": record.get("attendance", 0),
                })

            bookings = []
            seen = set()
            exact = self.find_client_by_phone(client_phone)

            # Главный путь: ищем точную карточку клиента и грузим записи по client_id.
            # Так история не ломается из-за мусорного имени в карточке или формата
            # телефона в общем списке records.
            if exact and exact.get("id"):
                count = 200
                page = 1
                while page <= 25:
                    data = self._get(
                        f"records/{self.company_id}",
                        {
                            "client_id": int(exact["id"]),
                            "start_date": start_date,
                            "end_date": end_date,
                            "count": count,
                            "page": page,
                        },
                    )
                    batch = data.get("data") or []
                    if not batch:
                        break
                    new_rows = 0
                    for r in batch:
                        try:
                            rid = r.get("id")
                            if rid in seen:
                                continue
                            seen.add(rid)
                            _append_booking(bookings, r)
                            new_rows += 1
                        except Exception:
                            continue
                    if len(batch) < count or new_rows == 0:
                        break
                    page += 1

            # Fallback: если точную карточку не нашли, оставляем старый путь по
            # телефону, чтобы не потерять совместимость на нестандартных данных.
            if not bookings:
                data = self._get(
                    f"records/{self.company_id}",
                    {
                        "start_date": start_date,
                        "end_date": end_date,
                        "count": 500,
                    },
                )
                for r in data.get("data", []):
                    try:
                        client = r.get("client") or {}
                        if _digits10(client.get("phone", "")) != target:
                            continue
                        _append_booking(bookings, r)
                    except Exception:
                        continue
            return bookings if bookings else [{"message": "Записей не найдено"}]
        except Exception as e:
            return [{"error": str(e)}]

    # ─── Обновление записи (добавление услуг) ───────────────────────────────

    def update_booking(self, record_id: int, service_ids: list[int]) -> dict:
        """Обновляет запись — заменяет список услуг на переданный."""
        try:
            # Получаем текущую запись
            data = self._get(f"record/{self.company_id}/{record_id}")
            rec = data.get("data", {})
            if not rec:
                return {"success": False, "error": "Запись не найдена"}

            client = rec.get("client", {})
            payload = {
                "staff_id": rec["staff"]["id"],
                "datetime": rec["datetime"],
                "seance_length": rec.get("seance_length", 3600),
                "save_if_busy": False,
                "send_sms": False,
                "client": {
                    "id": client.get("id"),
                    "phone": client.get("phone", ""),
                    "name": client.get("name", ""),
                },
                "services": [{"id": sid, "amount": 1} for sid in service_ids],
                "attendance": rec.get("attendance", 0),
                "comment": rec.get("comment", ""),
            }
            upd = self._put(f"record/{self.company_id}/{record_id}", payload)
            if upd.get("success") or upd.get("data"):
                services = [s["title"] for s in upd.get("data", {}).get("services", [])]
                return {"success": True, "record_id": record_id, "services": services}
            return {"success": False, "error": upd.get("meta", {}).get("message", "Ошибка")}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def set_record_attendance(self, record_id: int, attendance: int) -> dict:
        """Ставит статус визита (attendance): 1 пришёл, -1 не пришёл, 0 ожидание,
        2 подтвердил. Неразрушающий PUT record/{company}/{id} (остальные поля
        сохраняются)."""
        try:
            data = self._get(f"record/{self.company_id}/{record_id}")
            rec = data.get("data", {})
            if not rec:
                return {"success": False, "error": "Запись не найдена"}
            client = rec.get("client") or {}
            staff = rec.get("staff") or {}
            svc_ids = [s.get("id") for s in (rec.get("services") or [])
                       if isinstance(s, dict) and s.get("id")]
            payload = {
                "staff_id": staff.get("id"),
                "datetime": rec.get("datetime"),
                "seance_length": rec.get("seance_length", 3600),
                "save_if_busy": True,
                "send_sms": False,
                "client": {
                    "id": client.get("id"),
                    "phone": client.get("phone", ""),
                    "name": client.get("name", ""),
                },
                "services": [{"id": sid, "amount": 1} for sid in svc_ids],
                "attendance": int(attendance),
                "comment": rec.get("comment", ""),
            }
            upd = self._put(f"record/{self.company_id}/{record_id}", payload)
            if upd.get("success") or upd.get("data"):
                return {"success": True, "record_id": record_id, "attendance": int(attendance)}
            return {"success": False, "error": upd.get("meta", {}).get("message") or "Не удалось обновить статус"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ─── Перенос записи ─────────────────────────────────────────────────────

    def reschedule_booking(
        self,
        record_id: int,
        new_datetime_str: str,
        service_ids: list[int] | None = None,
        staff_id: int | None = None,
    ) -> dict:
        """
        Переносит запись на новое время (и при необходимости — к другому мастеру / с
        другим набором услуг) НЕРАЗРУШАЮЩИМ обновлением: PUT record/{company}/{id}.

        Почему PUT, а не delete+create:
        - record_id сохраняется (это та же запись);
        - слот НЕ освобождается → НЕ летит webhook record.delete, поэтому мастеру не
          уходит ложное «запись отменена», не возвращаются баллы и не рассылается
          «слот освободился» другим клиентам. Летит ровно один record.update →
          корректное уведомление «перенесена»;
        - если новое время недоступно, YClients просто отклоняет PUT, а исходная
          запись остаётся нетронутой — потеря записи невозможна (раньше delete шёл
          ПЕРВЫМ, и при сбое пересоздания запись пропадала навсегда).
        """
        try:
            # 1. Текущая запись — нужны клиент, длительность и услуги по умолчанию.
            data = self._get(f"record/{self.company_id}/{record_id}")
            rec = data.get("data", {})
            if not rec:
                return {"success": False, "error": "Запись не найдена"}

            client = rec.get("client") or {}
            staff  = rec.get("staff") or {}
            old_dt = rec.get("datetime", "")
            raw_services = [
                s for s in (rec.get("services") or [])
                if isinstance(s, dict) and s.get("id") is not None
            ]
            old_svc_ids = [s.get("id") for s in raw_services]
            final_staff_id = staff_id if staff_id else (rec.get("staff_id") or staff.get("id"))

            def _preserve_service_entry(src: dict) -> dict:
                entry = {
                    "id": src.get("id"),
                    "amount": src.get("amount") if src.get("amount") is not None else 1,
                }
                for key in ("title", "cost", "first_cost", "discount", "cost_to_pay", "manual_cost"):
                    if key in src and src.get(key) is not None:
                        entry[key] = src.get(key)
                if "cost" not in entry and src.get("price_min") is not None:
                    entry["cost"] = src.get("price_min")
                if "first_cost" not in entry and "cost" in entry:
                    entry["first_cost"] = entry["cost"]
                return entry

            if service_ids is None or list(service_ids) == list(old_svc_ids):
                services_payload = [_preserve_service_entry(s) for s in raw_services]
            else:
                # Если передан новый список услуг: для совпадающих берём исходные цены/скидки из записи,
                # для новых подтягиваем прайс мастера, чтобы YClients не сбросил услугу без cost.
                unused_by_id: dict = {}
                for s in raw_services:
                    unused_by_id.setdefault(s.get("id"), []).append(s)
                price_map = {}
                try:
                    for s in self.get_services(final_staff_id):
                        if isinstance(s, dict) and s.get("id") is not None:
                            price_map[s["id"]] = s.get("price_min") or s.get("price_max") or 0
                except Exception:
                    price_map = {}
                services_payload = []
                for sid in service_ids:
                    bucket = unused_by_id.get(sid) or []
                    if bucket:
                        services_payload.append(_preserve_service_entry(bucket.pop(0)))
                    else:
                        c_val = price_map.get(sid, 0)
                        services_payload.append({
                            "id": sid,
                            "amount": 1,
                            "cost": c_val,
                            "first_cost": c_val,
                            "discount": 0,
                        })

            client_payload = {
                "id":    client.get("id"),
                "phone": client.get("phone", ""),
                "name":  client.get("name", ""),
            }
            for c_key in ("surname", "patronymic", "email"):
                if client.get(c_key):
                    client_payload[c_key] = client.get(c_key)

            # 2. Обновляем запись НА МЕСТЕ (id не меняется).
            payload = {
                "staff_id":      final_staff_id,
                "datetime":      new_datetime_str,
                "seance_length": rec.get("seance_length") or rec.get("length") or 3600,
                "save_if_busy":  False,   # занятое время не перезаписываем
                "send_sms":      False,
                "client":        client_payload,
                "services":      services_payload,
                "attendance":    rec.get("attendance", 0),
                "comment":       rec.get("comment", ""),
            }
            for opt_key in ("notify_by_sms", "custom_color", "api_id", "activity_id"):
                if rec.get(opt_key) is not None:
                    payload[opt_key] = rec.get(opt_key)
            upd = self._put(f"record/{self.company_id}/{record_id}", payload)
            if upd.get("success") or upd.get("data"):
                return {
                    "success":      True,
                    "record_id":    record_id,        # запись та же — PUT не меняет id
                    "old_datetime": old_dt,
                    "new_datetime": new_datetime_str,
                    "client":       client.get("name", ""),
                    "phone":        client.get("phone", ""),
                }
            return {"success": False,
                    "error": upd.get("meta", {}).get("message") or "Новое время недоступно"}

        except Exception as e:
            # PUT отклонён (например, слот занят / вне графика) — исходная запись НЕ
            # изменена и НЕ удалена, восстанавливать нечего.
            return {"success": False,
                    "error": "Не удалось перенести — возможно, выбранное время недоступно.",
                    "detail": str(e)}

    # ─── Тайминг напоминания на записи (по настройке клиента) ───────────────

    def set_record_notify_by_sms(self, record_id: int, hours: int) -> dict:
        """
        Неразрушающе выставляет на существующей записи `notify_by_sms` — за сколько
        ЧАСОВ до визита YClients шлёт напоминание (0 = не напоминать вовсе).
        Меняет ТОЛЬКО это поле, сохраняя время/мастера/услуги/посещаемость/коммент
        тем же НЕРАЗРУШАЮЩИМ PUT record/{company}/{id}, что и перенос.

        Зачем: клиент в приложении («Настройки → Напоминание перед визитом») сам
        выбирает, получать ли напоминание и за сколько. Для записей, созданных
        ЧЕРЕЗ наше приложение, это уже задаётся в create_booking. Этот метод
        дотягивает выбор клиента до ЛЮБОЙ его записи — в т.ч. созданной админом,
        по телефону или через онлайн-виджет YClients.

        Идемпотентно: если на записи уже стоит нужное значение — PUT не делаем
        (не плодим лишних record.update-вебхуков).
        """
        try:
            try:
                hours = max(0, min(48, int(hours)))
            except (TypeError, ValueError):
                hours = 3

            data = self._get(f"record/{self.company_id}/{record_id}")
            rec = data.get("data", {})
            if not rec:
                return {"success": False, "error": "Запись не найдена"}

            cur = rec.get("notify_by_sms")
            if cur is not None:
                try:
                    if int(cur) == hours:
                        return {"success": True, "record_id": record_id,
                                "notify_by_sms": hours, "noop": True}
                except (TypeError, ValueError):
                    pass

            client = rec.get("client") or {}
            staff  = rec.get("staff") or {}
            svc_ids = [s.get("id") for s in (rec.get("services") or [])
                       if isinstance(s, dict) and s.get("id")]

            payload = {
                "staff_id":      staff.get("id"),
                "datetime":      rec.get("datetime", ""),   # время НЕ меняем
                "seance_length": rec.get("seance_length", 3600),
                "save_if_busy":  True,    # это собственный слот записи — не «занят»
                "send_sms":      False,
                "notify_by_sms": hours,
                "client": {
                    "id":    client.get("id"),
                    "phone": client.get("phone", ""),
                    "name":  client.get("name", ""),
                },
                "services":   [{"id": sid, "amount": 1} for sid in svc_ids],
                "attendance": rec.get("attendance", 0),
                "comment":    rec.get("comment", ""),
            }
            upd = self._put(f"record/{self.company_id}/{record_id}", payload)
            if upd.get("success") or upd.get("data"):
                return {"success": True, "record_id": record_id, "notify_by_sms": hours}
            return {"success": False,
                    "error": upd.get("meta", {}).get("message") or "PUT отклонён"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ─── Атмосфера визита в комментарии записи (неразрушающий PUT) ──────────

    _ATMOSPHERE_TAG_RE = re.compile(
        r"\s*\[Атмосфера:\s*(в тишине|открыт к беседе|по настроению)\]\s*",
        re.IGNORECASE,
    )

    @classmethod
    def parse_atmosphere_from_comment(cls, comment: str) -> str:
        m = cls._ATMOSPHERE_TAG_RE.search(str(comment or ""))
        if not m:
            return ""
        raw = m.group(1).strip().lower()
        if raw == "в тишине":
            return "quiet"
        if raw == "открыт к беседе":
            return "talk"
        if raw == "по настроению":
            return "normal"
        return ""

    @classmethod
    def apply_atmosphere_to_comment(cls, comment: str, atmosphere: str) -> str:
        stripped = cls._ATMOSPHERE_TAG_RE.sub(" ", str(comment or ""))
        base = re.sub(r"[ \t]{2,}", " ", stripped).strip()
        mood = str(atmosphere or "").strip().lower()
        tag = ""
        if mood == "quiet":
            tag = "[Атмосфера: в тишине]"
        elif mood == "talk":
            tag = "[Атмосфера: открыт к беседе]"
        if tag and base:
            return f"{tag} {base}"
        return tag or base

    def set_record_atmosphere(self, record_id: int, atmosphere: str) -> dict:
        """
        Неразрушающе обновляет метку `[Атмосфера: ...]` в комментарии записи YClients,
        сохраняя мастера, время, клиента, все услуги, их cost/first_cost/discount и
        исходный человеческий комментарий.
        """
        mood = str(atmosphere or "").strip().lower()
        if mood not in ("normal", "quiet", "talk"):
            return {"success": False, "error": "Некорректный выбор атмосферы"}
        try:
            data = self._get(f"record/{self.company_id}/{record_id}")
            rec = (data or {}).get("data") or {}
            if not rec:
                return {"success": False, "error": "Запись не найдена"}

            cur_comment = str(rec.get("comment") or "")
            new_comment = self.apply_atmosphere_to_comment(cur_comment, mood)
            if new_comment == cur_comment.strip():
                return {
                    "success": True,
                    "record_id": int(record_id),
                    "atmosphere": mood,
                    "comment": new_comment,
                    "noop": True,
                }

            client = rec.get("client") or {}
            staff = rec.get("staff") or {}
            final_staff_id = rec.get("staff_id") or staff.get("id")
            raw_services = [
                s for s in (rec.get("services") or [])
                if isinstance(s, dict) and s.get("id") is not None
            ]

            def _preserve_service_entry(src: dict) -> dict:
                entry = {
                    "id": src.get("id"),
                    "amount": src.get("amount") if src.get("amount") is not None else 1,
                }
                for key in ("title", "cost", "first_cost", "discount", "cost_to_pay", "manual_cost"):
                    if key in src and src.get(key) is not None:
                        entry[key] = src.get(key)
                if "cost" not in entry and src.get("price_min") is not None:
                    entry["cost"] = src.get("price_min")
                if "first_cost" not in entry and "cost" in entry:
                    entry["first_cost"] = entry["cost"]
                return entry

            client_payload = {
                "id": client.get("id"),
                "phone": client.get("phone", ""),
                "name": client.get("name", ""),
            }
            for c_key in ("surname", "patronymic", "email"):
                if client.get(c_key):
                    client_payload[c_key] = client.get(c_key)

            payload = {
                "staff_id": final_staff_id,
                "datetime": rec.get("datetime", ""),
                "seance_length": rec.get("seance_length") or rec.get("length") or 3600,
                "save_if_busy": True,
                "send_sms": False,
                "client": client_payload,
                "services": [_preserve_service_entry(s) for s in raw_services],
                "attendance": rec.get("attendance", 0),
                "comment": new_comment,
            }
            for opt_key in ("notify_by_sms", "custom_color", "api_id", "activity_id"):
                if rec.get(opt_key) is not None:
                    payload[opt_key] = rec.get(opt_key)

            upd = self._put(f"record/{self.company_id}/{record_id}", payload)
            if (upd or {}).get("success") or (upd or {}).get("data"):
                dt_raw = str(rec.get("datetime") or rec.get("date") or "")[:10]
                if final_staff_id and len(dt_raw) == 10:
                    try:
                        self._clear_staff_day_caches(int(final_staff_id), dt_raw)
                    except Exception:
                        pass
                return {
                    "success": True,
                    "record_id": int(record_id),
                    "atmosphere": mood,
                    "comment": new_comment,
                }
            return {
                "success": False,
                "error": ((upd or {}).get("meta") or {}).get("message") or "PUT отклонён",
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ─── Отмена записи ──────────────────────────────────────────────────────

    def cancel_booking(self, record_id: int) -> dict:
        """Отменяет запись по ID."""
        try:
            data = self._delete(f"record/{self.company_id}/{record_id}")
            if data.get("success"):
                return {"success": True, "record_id": record_id}
            return {"success": False, "error": data.get("meta", {}).get("message", "Ошибка")}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ─── Записи мастера + история клиента (для уведомлений мастерам) ────────

    def list_all_clients(self, page_size: int = 200) -> list[dict]:
        """
        Возвращает ВСЕХ клиентов салона из YClients постранично.
        Поля: id, name, phone, visits_count, sold_amount (LTV в ₽), last_visit_date.

        Используется в /migrate_help — найти топ-клиентов, которых пока нет
        у нас в боте, чтобы целенаправленно их переводить.
        """
        all_items: list[dict] = []
        page = 1
        while True:
            try:
                data = self._post(
                    f"company/{self.company_id}/clients/search",
                    {
                        "fields": [
                            "id", "name", "phone", "visits_count",
                            "sold_amount", "last_visit_date",
                        ],
                        "filters": [],
                        "page": page,
                        "page_size": page_size,
                    },
                )
            except Exception as e:
                print(f"YClients list_all_clients page={page} error: {e}")
                break
            items = data.get("data") or []
            if not items:
                break
            all_items.extend(items)
            if len(items) < page_size:
                break
            page += 1
            # Защита от бесконечного цикла на странных ответах
            if page > 200:
                break
        return all_items

    def search_clients(self, query: str, limit: int = 8) -> list[dict]:
        """Поиск клиентов по части телефона/имени (quick_search YClients) — для
        подсказок при ручной записи. Возвращает [{id, name, phone}].
        Пустой/короткий запрос НЕ ищем: иначе YClients вернёт случайных клиентов
        (та же утечка ПД, что чинили в кабинете)."""
        q = (query or "").strip()
        digits = "".join(ch for ch in q if ch.isdigit())
        if len(digits) < 4 and len(q) < 3:
            return []
        try:
            data = self._post(
                f"company/{self.company_id}/clients/search",
                {
                    "fields": ["id", "name", "phone"],
                    "filters": [{"type": "quick_search", "state": {"value": q}}],
                    "page": 1,
                    "page_size": max(1, min(int(limit) if limit else 8, 20)),
                },
            )
        except Exception as e:
            print(f"YClients search_clients error: {e}")
            return []
        out = []
        for c in (data.get("data") or []):
            if isinstance(c, dict) and c.get("phone"):
                out.append({"id": c.get("id"), "name": c.get("name") or "", "phone": c.get("phone")})
            if len(out) >= int(limit or 8):
                break
        return out

    def find_all_clients_by_phone(self, phone: str, limit: int = 20) -> list[dict]:
        """Возвращает ВСЕ карточки клиента в YClients с совпадающими последними 10 цифрами телефона
        (включая дубли карточек в базе салона). Сортирует по числу визитов и сумме оплат."""
        want = _digits10(phone)
        if len(want) < 10:
            return []
        down_until = getattr(self, "_clients_search_down_until", 0.0)
        if down_until and time.monotonic() < down_until:
            return []
        queries = [want]
        q7 = "7" + want
        if q7 not in queries:
            queries.append(q7)
        raw_q = (phone or "").strip()
        if raw_q and raw_q not in queries:
            queries.append(raw_q)

        by_id: dict[int, dict] = {}
        timed_out = False
        for q_str in queries:
            try:
                data = self._post(
                    f"company/{self.company_id}/clients/search",
                    {
                        "fields": [
                            "id",
                            "name",
                            "phone",
                            "visits_count",
                            "sold_amount",
                            "last_visit_date",
                        ],
                        "filters": [{"type": "quick_search", "state": {"value": q_str}}],
                        "page": 1,
                        "page_size": max(8, min(int(limit or 20), 25)),
                    },
                    timeout=4.5,
                )
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
                print(f"YClients find_all_clients_by_phone({q_str[-4:]}) timeout: {e}")
                self._clients_search_down_until = time.monotonic() + 25.0
                timed_out = True
                break
            except Exception as e:
                print(f"YClients find_all_clients_by_phone({q_str[-4:]}) error: {e}")
                continue
            for c in (data.get("data") or []):
                if not isinstance(c, dict) or not c.get("id"):
                    continue
                if _digits10(c.get("phone") or "") != want:
                    continue
                try:
                    cid = int(c["id"])
                except (TypeError, ValueError):
                    continue
                by_id[cid] = {
                    "id": cid,
                    "name": (c.get("name") or "").strip(),
                    "phone": c.get("phone") or "",
                    "visits_count": int(c.get("visits_count") or 0),
                    "sold_amount": float(c.get("sold_amount") or 0),
                    "last_visit_date": c.get("last_visit_date") or "",
                }
            if by_id:
                break

        if not by_id and not timed_out:
            for row in self.search_clients(phone, limit=max(8, min(int(limit or 20), 20))) or []:
                if _digits10(row.get("phone") or "") == want and row.get("id"):
                    cid = int(row["id"])
                    by_id[cid] = dict(row, id=cid)

        cards = list(by_id.values())
        cards.sort(
            key=lambda x: (
                int(x.get("visits_count") or 0),
                float(x.get("sold_amount") or 0),
                1 if (x.get("name") or "").strip() else 0,
                int(x.get("id") or 0),
            ),
            reverse=True,
        )
        return cards

    def find_client_by_phone(self, phone: str) -> dict | None:
        """Ищет основную карточку клиента в YClients по последним 10 цифрам телефона."""
        cards = self.find_all_clients_by_phone(phone, limit=20)
        return cards[0] if cards else None

    def get_client_loyalty_cards(self, client_id: int) -> list[dict]:
        """Возвращает карты лояльности клиента с актуальными балансами."""
        data = self._get(f"loyalty/client_cards/{int(client_id)}")
        cards = data.get("data") if isinstance(data, dict) else None
        if isinstance(cards, dict):
            cards = [cards]
        return [card for card in (cards or []) if isinstance(card, dict)]

    def get_records_for_master(
        self, staff_id: int, start_date: str, end_date: str, max_pages: int = 25
    ) -> list[dict]:
        """
        Все записи конкретного мастера в диапазоне дат (с пагинацией и дедупликацией).
        РАНЬШЕ был жёсткий count=200 без страниц — за 90 дней у активного мастера
        записи обрезались, и выручка/визиты в аналитике занижались. Теперь листаем
        все страницы, как в get_company_records.
        """
        out = []
        seen = set()
        page = 1
        count = 200
        try:
            while page <= max_pages:
                data = self._get(
                    f"records/{self.company_id}",
                    {
                        "staff_id": staff_id,
                        "start_date": start_date,
                        "end_date": end_date,
                        "count": count,
                        "page": page,
                    },
                )
                batch = data.get("data", []) or []
                if not batch:
                    break
                new = 0
                for r in batch:
                    rid = r.get("id") if isinstance(r, dict) else None
                    if rid is None:
                        out.append(r); new += 1
                    elif rid not in seen:
                        seen.add(rid); out.append(r); new += 1
                if len(batch) < count or new == 0:
                    break
                page += 1
        except Exception as e:
            print(f"YClients get_records_for_master error: {e}")
        return out

    # ─── Чаевые (ЮMoney-отчёт YClients) ──────────────────────────────────────
    def _iso_to_ddmmyyyy(self, iso: str) -> str:
        try:
            # Отрезаем время: понимает и "2026-06-05", и "2026-06-05T00:00:00", и "... 00:00:00"
            d = str(iso).replace("T", " ").split(" ")[0]
            p = d.split("-")
            if len(p) == 3:
                return f"{p[2]}.{p[1]}.{p[0]}"
        except Exception:
            pass
        return iso

    def get_tips_raw(self, from_ddmmyyyy: str, to_ddmmyyyy: str) -> dict:
        """Сырой отчёт чаевых. ВАЖНО: хост yclients.com (НЕ api.yclients.com!), путь
        companies/ (мн.ч.), даты в формате DD.MM.YYYY. Токен — наш обычный."""
        url = f"https://yclients.com/api/v1/companies/{self.company_id}/tips/history"
        try:
            resp = requests.get(url, headers=self.headers,
                                params={"from": from_ddmmyyyy, "to": to_ddmmyyyy}, timeout=15)
            resp.raise_for_status()
            return (resp.json() or {}).get("data") or {}
        except Exception as e:
            print(f"YClients get_tips_raw error: {e}")
            return {}

    def tips_by_master(self, from_iso: str = None, to_iso: str = None) -> list[dict]:
        """Чаевые по мастерам за период (даты ISO YYYY-MM-DD; без дат — всё время).
        Формат как database.tips_totals_by_master: [{master_id, master_name, master_slug, cnt, total}]."""
        f = self._iso_to_ddmmyyyy(from_iso) if from_iso else "01.01.2020"
        # `to` в YClients — исключительная граница (берутся чаевые < to). Панель уже
        # передаёт to_iso = конец периода + 1 день, поэтому просто конвертируем без сдвига.
        t = self._iso_to_ddmmyyyy(to_iso) if to_iso else "31.12.2099"
        data = self.get_tips_raw(f, t)
        agg = {}
        for it in (data.get("tips") or []):
            if not isinstance(it, dict):
                continue
            mt = it.get("master_tips") or {}
            staff = it.get("staff") or {}
            mid = mt.get("master_id") or staff.get("id")
            if mid is None:
                continue
            amt = mt.get("tips_amount")
            if amt is None:
                amt = (it.get("invoice") or {}).get("sum") or 0
            try:
                amt = int(amt)
            except (TypeError, ValueError):
                amt = 0
            mid = int(mid)
            if mid not in agg:
                agg[mid] = {"master_id": mid, "master_name": staff.get("name", ""),
                            "master_slug": "", "cnt": 0, "total": 0}
            agg[mid]["cnt"] += 1
            agg[mid]["total"] += amt
        return sorted(agg.values(), key=lambda x: -x["total"])

    def tips_for_master(self, master_id, from_iso: str = None, to_iso: str = None) -> dict:
        """Чаевые конкретного мастера за период. Формат: {count, total}."""
        try:
            mid = int(master_id)
        except (TypeError, ValueError):
            return {"count": 0, "total": 0}
        for m in self.tips_by_master(from_iso, to_iso):
            if m["master_id"] == mid:
                return {"count": m["cnt"], "total": m["total"]}
        return {"count": 0, "total": 0}

    def get_company_records(
        self, start_date: str, end_date: str, max_pages: int = 25, raise_on_error: bool = False
    ) -> list[dict]:
        """Все записи компании за период (с пагинацией и дедупликацией) — для салонной аналитики."""
        out = []
        seen = set()
        page = 1
        count = 200
        try:
            while page <= max_pages:
                data = self._get(
                    f"records/{self.company_id}",
                    {"start_date": start_date, "end_date": end_date,
                     "count": count, "page": page},
                )
                batch = data.get("data", []) or []
                if not batch:
                    break
                new = 0
                for r in batch:
                    rid = r.get("id") if isinstance(r, dict) else None
                    if rid is None:
                        out.append(r); new += 1
                    elif rid not in seen:
                        seen.add(rid); out.append(r); new += 1
                if len(batch) < count or new == 0:
                    break
                page += 1
        except Exception as e:
            print(f"YClients get_company_records error: {e}")
            if raise_on_error:
                raise
        return out

    def get_company_transactions(
        self, start_date: str, end_date: str, max_pages: int = 40, raise_on_error: bool = False
    ) -> list[dict]:
        """
        Финансовые операции (касса) компании за период — с пагинацией и дедупликацией.
        Это ровно то, из чего складывается «Выручка» в YClients: услуги + товары +
        абонементы + сертификаты. Используется для точной салонной выручки.
        Каждая операция: amount, sold_item_type (service/goods_transaction/
        loyalty_abonement/loyalty_certificate), expense.title, account, record_id…
        """
        if raise_on_error:
            from verified_ledger import transactions
            return transactions(self,start_date,end_date,max_pages)
        out = []
        seen = set()
        page = 1
        count = 200
        try:
            while page <= max_pages:
                data = self._get(
                    f"transactions/{self.company_id}",
                    {"start_date": start_date, "end_date": end_date,
                     "count": count, "page": page},
                )
                batch = (data or {}).get("data") or []
                if not batch:
                    break
                new = 0
                for r in batch:
                    rid = r.get("id") if isinstance(r, dict) else None
                    if rid is None:
                        out.append(r); new += 1
                    elif rid not in seen:
                        seen.add(rid); out.append(r); new += 1
                if len(batch) < count or new == 0:
                    break
                page += 1
        except Exception as e:
            print(f"YClients get_company_transactions error: {e}")
            if raise_on_error:
                raise
        return out

    def get_all_client_records(
        self, client_id: int, max_pages: int = 50, raise_on_error: bool = False
    ) -> list[dict]:
        """Загружает ВСЕ страницы истории и будущих записей клиента из YClients."""
        out = []
        seen = set()
        page = 1
        count = 200
        now_msk = datetime.now(ZoneInfo("Europe/Moscow"))
        start_date = "2018-01-01"
        end_date = (now_msk + timedelta(days=365)).strftime("%Y-%m-%d")
        try:
            while page <= max_pages:
                data = self._get(
                    f"records/{self.company_id}",
                    {
                        "client_id": int(client_id),
                        "start_date": start_date,
                        "end_date": end_date,
                        "count": count,
                        "page": page,
                    },
                )
                batch = (data or {}).get("data") or []
                if not batch:
                    break
                new = 0
                for r in batch:
                    if not isinstance(r, dict):
                        continue
                    rid = r.get("id")
                    if rid is None:
                        out.append(r)
                        new += 1
                    elif rid not in seen:
                        seen.add(rid)
                        out.append(r)
                        new += 1
                if len(batch) < count or new == 0:
                    break
                page += 1
        except Exception as e:
            print(f"YClients get_all_client_records error: {e}")
            if raise_on_error:
                raise
        out.sort(key=lambda r: str(r.get("datetime") or r.get("date") or ""), reverse=True)
        return out

    def get_client_history(
        self, client_id: int, count: int = 30
    ) -> list[dict]:
        """
        История визитов клиента (только реально пришёл, attendance=1).
        Используется для AI-совета по апсейлу — что клиент брал раньше.
        """
        try:
            data = self._get(
                f"records/{self.company_id}",
                {
                    "client_id": client_id,
                    "attendance": 1,
                    "count": count,
                },
            )
            return data.get("data", []) or []
        except Exception as e:
            print(f"YClients get_client_history error: {e}")
            return []

    def get_client_noshow_count(self, client_id: int) -> int:
        """Число неявок клиента (attendance=-1). Считаем на нашей стороне по
        записям клиента — серверный фильтр attendance на /records не применяется."""
        try:
            data = self._get(
                f"records/{self.company_id}",
                {"client_id": client_id, "count": 500},
            )
            recs = data.get("data") or []
            return sum(1 for r in recs if isinstance(r, dict) and r.get("attendance") == -1)
        except Exception:
            return 0

    def add_services_to_record(self, record_id: int, add_service_ids: list[int]) -> dict:
        """Добавляет услуги к записи (к существующим), не трогая остальное.
        Неразрушающий PUT: текущие услуги сохраняем с их ценой/скидкой, новые
        добавляем по дефолтной цене."""
        try:
            rec = self.get_record(record_id)
            if not rec:
                return {"success": False, "error": "Запись не найдена"}
            client = rec.get("client") or {}
            staff = rec.get("staff") or {}
            # Цены и длительности услуг мастера. YClients ДРОПАЕТ услугу без cost
            # при PUT, а длительность нужна, чтобы продлить визит на новые услуги.
            price_map = {}
            dur_map = {}
            try:
                for s in self.get_services(staff.get("id")):
                    if isinstance(s, dict) and s.get("id"):
                        price_map[s["id"]] = s.get("price_min") or s.get("price_max") or 0
                        try:
                            dur_map[s["id"]] = int(s.get("duration") or 0)
                        except Exception:
                            dur_map[s["id"]] = 0
            except Exception:
                price_map = {}
            services_payload = []
            have = set()
            for s in (rec.get("services") or []):
                sid = s.get("id")
                if sid is None:
                    continue
                have.add(sid)
                services_payload.append({
                    "id": sid,
                    "cost": s.get("cost"),
                    "discount": s.get("discount", 0),
                    "first_cost": s.get("first_cost") or s.get("cost"),
                })
            added_dur = 0   # суммарная длительность реально добавленных услуг (сек)
            for sid in add_service_ids:
                if sid and sid not in have:
                    cost = price_map.get(sid, 0)
                    services_payload.append({"id": sid, "cost": cost, "discount": 0, "first_cost": cost})
                    have.add(sid)
                    added_dur += int(dur_map.get(sid, 0) or 0)
            # Продлеваем визит на длительность добавленных услуг (тайминг растёт).
            try:
                orig_len = int(rec.get("seance_length") or 0)
            except Exception:
                orig_len = 0
            if orig_len <= 0:
                orig_len = 3600
            new_len = orig_len + added_dur
            payload = {
                "staff_id": staff.get("id"),
                "datetime": rec.get("datetime"),
                "seance_length": new_len,
                "save_if_busy": True,
                "send_sms": False,
                "client": {"id": client.get("id"), "phone": client.get("phone", ""),
                           "name": client.get("name", "")},
                "services": services_payload,
                "attendance": rec.get("attendance", 0),
                "comment": rec.get("comment", ""),
            }
            upd = self._put(f"record/{self.company_id}/{record_id}", payload)
            if upd.get("success") or upd.get("data"):
                return {"success": True, "record_id": record_id}
            return {"success": False, "error": upd.get("meta", {}).get("message") or "Не удалось добавить услугу"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def set_record_services(self, record_id: int, service_ids: list[int],
                            seance_length: int | None = None) -> dict:
        """Полностью задаёт список услуг визита (добавить / удалить / заменить).
        seance_length пересчитывается = сумме длительностей выбранных услуг
        (тайминг растёт/уменьшается по факту). Цены/скидки уже бывших услуг
        сохраняются, новым ставится дефолтная цена мастера.

        seance_length (сек) — ЯВНАЯ длительность визита: если передана, она
        побеждает сумму услуг (мастер вручную «стянул» или растянул запись)."""
        try:
            ids = []
            for x in (service_ids or []):
                try:
                    ids.append(int(x))
                except Exception:
                    pass
            seen = set()
            ids = [i for i in ids if not (i in seen or seen.add(i))]   # дедуп, порядок
            if not ids:
                return {"success": False, "error": "В визите должна остаться хотя бы одна услуга"}
            rec = self.get_record(record_id)
            if not rec:
                return {"success": False, "error": "Запись не найдена"}
            client = rec.get("client") or {}
            staff = rec.get("staff") or {}
            price_map = {}
            dur_map = {}
            try:
                for s in self.get_services(staff.get("id")):
                    if isinstance(s, dict) and s.get("id"):
                        price_map[s["id"]] = s.get("price_min") or s.get("price_max") or 0
                        try:
                            dur_map[s["id"]] = int(s.get("duration") or 0)
                        except Exception:
                            dur_map[s["id"]] = 0
            except Exception:
                price_map = {}
            existing = {}
            for s in (rec.get("services") or []):
                if isinstance(s, dict) and s.get("id") is not None:
                    existing[s["id"]] = s
            services_payload = []
            total_dur = 0
            for sid in ids:
                old = existing.get(sid)
                if old:
                    services_payload.append({
                        "id": sid,
                        "cost": old.get("cost"),
                        "discount": old.get("discount", 0),
                        "first_cost": old.get("first_cost") or old.get("cost"),
                    })
                else:
                    cost = price_map.get(sid, 0)
                    services_payload.append({"id": sid, "cost": cost, "discount": 0, "first_cost": cost})
                total_dur += int(dur_map.get(sid, 0) or 0)
            if total_dur <= 0:
                try:
                    total_dur = int(rec.get("seance_length") or 0)
                except Exception:
                    total_dur = 0
            if total_dur <= 0:
                total_dur = 3600
            # Явная длительность (мастер задал вручную) важнее суммы услуг
            if seance_length:
                try:
                    explicit = int(seance_length)
                    if explicit > 0:
                        total_dur = explicit
                except Exception:
                    pass
            payload = {
                "staff_id": staff.get("id"),
                "datetime": rec.get("datetime"),
                "seance_length": total_dur,
                "save_if_busy": True,
                "send_sms": False,
                "client": {"id": client.get("id"), "phone": client.get("phone", ""),
                           "name": client.get("name", "")},
                "services": services_payload,
                "attendance": rec.get("attendance", 0),
                "comment": rec.get("comment", ""),
            }
            upd = self._put(f"record/{self.company_id}/{record_id}", payload)
            if upd.get("success") or upd.get("data"):
                return {"success": True, "record_id": record_id}
            return {"success": False, "error": upd.get("meta", {}).get("message") or "Не удалось изменить услуги"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def set_record_duration(self, record_id: int, seance_length: int) -> dict:
        """Меняет ТОЛЬКО длительность визита (сек) — «стянуть»/растянуть запись
        в журнале. Услуги, цены, клиент, время начала и статус сохраняются:
        неразрушающий PUT record/{company}/{id} с текущими полями записи.
        save_if_busy=True — растянуть запись поверх соседнего окна разрешаем
        (в журнале решает мастер), но само время начала не двигаем."""
        try:
            try:
                length = int(seance_length or 0)
            except Exception:
                length = 0
            if length <= 0:
                return {"success": False, "error": "Некорректная длительность"}
            rec = self.get_record(record_id)
            if not rec:
                return {"success": False, "error": "Запись не найдена"}
            client = rec.get("client") or {}
            staff = rec.get("staff") or {}
            services_payload = []
            for s in (rec.get("services") or []):
                if isinstance(s, dict) and s.get("id") is not None:
                    services_payload.append({
                        "id": s["id"],
                        "cost": s.get("cost"),
                        "discount": s.get("discount", 0),
                        "first_cost": s.get("first_cost") or s.get("cost"),
                    })
            if not services_payload:
                return {"success": False, "error": "В записи нет услуг"}
            payload = {
                "staff_id": staff.get("id"),
                "datetime": rec.get("datetime"),
                "seance_length": length,
                "save_if_busy": True,
                "send_sms": False,
                "client": {"id": client.get("id"), "phone": client.get("phone", ""),
                           "name": client.get("name", "")},
                "services": services_payload,
                "attendance": rec.get("attendance", 0),
                "comment": rec.get("comment", ""),
            }
            upd = self._put(f"record/{self.company_id}/{record_id}", payload)
            if upd.get("success") or upd.get("data"):
                return {"success": True, "record_id": record_id, "seance_length": length}
            return {"success": False,
                    "error": upd.get("meta", {}).get("message") or "Не удалось изменить длительность"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def set_record_client_name(
        self,
        record_id: int,
        client_name: str | None = None,
        client_phone: str | None = None,
    ) -> dict:
        """Обновляет имя и/или телефон клиента в записи, сохраняя время,
        мастера, услуги, цены, статус визита и комментарий."""
        name_in = str(client_name or "").strip()
        phone_in = str(client_phone or "").strip()
        if not name_in and not phone_in:
            return {"success": False, "error": "Введите имя или телефон клиента"}
        try:
            rec = self.get_record(record_id)
            if not rec:
                return {"success": False, "error": "Запись не найдена"}
            client = rec.get("client") or {}
            staff = rec.get("staff") or {}
            name = name_in or str(client.get("name") or client.get("display_name") or "Клиент").strip()
            phone = str(client.get("phone") or "").strip()
            if phone_in:
                digits = "".join(ch for ch in phone_in if ch.isdigit())
                if len(digits) == 11 and digits.startswith("8"):
                    digits = "7" + digits[1:]
                if len(digits) == 10:
                    digits = "7" + digits
                if len(digits) != 11 or not digits.startswith("7"):
                    return {"success": False, "error": "Введите телефон в формате +7XXXXXXXXXX"}
                phone = "+" + digits
            services_payload = []
            for s in (rec.get("services") or []):
                if not isinstance(s, dict) or not s.get("id"):
                    continue
                item = {"id": s.get("id"), "amount": s.get("amount") or 1}
                for key in ("cost", "discount", "first_cost", "cost_to_pay", "manual_cost"):
                    if s.get(key) is not None:
                        item[key] = s.get(key)
                services_payload.append(item)
            if not services_payload:
                return {"success": False, "error": "В записи нет услуг"}
            payload = {
                "staff_id": staff.get("id"),
                "datetime": rec.get("datetime"),
                "seance_length": rec.get("seance_length", 3600),
                "save_if_busy": True,
                "send_sms": False,
                "client": {
                    "id": client.get("id"),
                    "phone": phone,
                    "name": name,
                    "surname": client.get("surname"),
                    "email": client.get("email"),
                },
                "services": services_payload,
                "attendance": rec.get("attendance", 0),
                "comment": rec.get("comment", ""),
            }
            upd = self._put(f"record/{self.company_id}/{record_id}", payload)
            if upd.get("success") or upd.get("data"):
                return {"success": True, "record_id": record_id, "client": name, "phone": phone}
            return {"success": False, "error": upd.get("meta", {}).get("message") or "Не удалось сохранить данные клиента"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_goods_catalog(self) -> list[dict]:
        """Каталог товаров салона (для продажи в карточке визита).
        Возвращает [{id, title, cost, amount(остаток), is_abonement, is_certificate}]."""
        try:
            data = self._get(f"goods/{self.company_id}")
            out = []
            for g in (data.get("data") or []):
                if not isinstance(g, dict):
                    continue
                gid = g.get("good_id") or g.get("id")
                if not gid:
                    continue
                amounts = g.get("actual_amounts") or []
                amount = 0
                try:
                    amount = sum(int(a.get("amount") or 0) for a in amounts if isinstance(a, dict))
                except Exception:
                    amount = 0
                out.append({
                    "id": gid,
                    "title": g.get("label") or g.get("title") or "Товар",
                    "cost": g.get("cost") or g.get("actual_cost") or 0,
                    "amount": amount,
                    "is_abonement": bool(g.get("loyalty_abonement_type_id")),
                    "is_certificate": bool(g.get("loyalty_certificate_type")),
                    "category": g.get("category") or "",
                })
            return out
        except Exception as e:
            return [{"error": str(e)}]

    def get_client(self, client_id: int) -> dict | None:
        """
        Полные данные клиента (имя, телефон, ДР, число визитов, сумма).
        В YClients API endpoint в единственном числе: `/client/{company}/{id}`.
        """
        try:
            data = self._get(f"client/{self.company_id}/{client_id}")
            return data.get("data") or None
        except Exception as e:
            # Fallback: некоторые филиалы возвращают данные через list-endpoint с фильтром
            try:
                data = self._get(
                    f"clients/{self.company_id}",
                    {"id": client_id, "count": 1},
                )
                items = data.get("data") or []
                return items[0] if items else None
            except Exception as e2:
                print(f"YClients get_client error: {e} / fallback: {e2}")
                return None

    def get_record(self, record_id: int) -> dict | None:
        """Одна конкретная запись со всеми деталями (клиент, услуги, мастер, время)."""
        try:
            data = self._get(f"record/{self.company_id}/{record_id}")
            return data.get("data") or None
        except Exception as e:
            print(f"YClients get_record error: {e}")
            return None

    def create_finance_transaction(
        self,
        record_id: int,
        amount: int,
        master_id: int,
        client_id: int | None,
        account_id: int,
        comment: str = "",
        visit_id: int | None = None,
        sold_item_id: int | None = None,
    ) -> dict:
        """
        Создаёт финансовую транзакцию (приход в кассу) — это «доход от услуг».

        В YClients у каждого филиала есть категории финансовых операций;
        expense_id=5 — стандартная категория «Оказание услуг» (приходная).
        Дата обязательно в формате "YYYY-MM-DD HH:MM:SS".

        Передаём record_id/visit_id/sold_item_type, чтобы операция могла
        привязаться к визиту. После вызова оплаты всё равно перечитываем запись:
        успехом считаем только реальный paid_full/payment_status/cost_to_pay.
        """
        from datetime import datetime
        try:
            payload = {
                "expense_id": 5,                  # «Оказание услуг» (приход)
                "amount": amount,
                "account_id": account_id,
                "client_id": client_id,
                "master_id": master_id,
                "record_id": record_id,
                "visit_id": visit_id,
                "sold_item_type": "service",
                "sold_item_id": sold_item_id,
                "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "comment": comment or f"Закрытие записи #{record_id} из бота",
            }
            data = self._post(f"finance_transactions/{self.company_id}", payload)
            if data.get("success"):
                return {"success": True, "transaction": data.get("data")}
            return {
                "success": False,
                "error": data.get("meta", {}).get("message", "Ошибка YClients"),
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def mark_record_loyalty_redemption(
        self,
        record_id: int,
        service_title: str,
        points: int,
    ) -> dict:
        """
        Помечает в YClients-записи, что одна из услуг оплачена баллами:
          1) добавляет к comment пометку «🪙 <услуга> оплачено баллами (N б)»
          2) обнуляет cost этой услуги в записи (YClients покажет 0₽ + первоначальную)

        Идемпотентно: если пометка уже есть в comment — не дублирует.
        Если услуга в записи не найдена — добавляет только comment.
        """
        try:
            current = self._get(f"record/{self.company_id}/{record_id}").get("data") or {}
            if not current:
                return {"success": False, "error": "record not found"}

            # 1) обновляем услуги: ищем нужную по title, обнуляем cost,
            # discount ставим 100% (визуально «бесплатно по программе лояльности»).
            services_payload = []
            target_lower = (service_title or "").strip().lower()
            matched = False
            for s in (current.get("services") or []):
                stitle = (s.get("title") or "").strip().lower()
                if stitle == target_lower and not matched:
                    services_payload.append({
                        "id": s.get("id"),
                        "cost": 0,
                        "discount": 100,
                        "first_cost": s.get("first_cost") or s.get("cost"),
                    })
                    matched = True
                else:
                    services_payload.append({
                        "id": s.get("id"),
                        "cost": s.get("cost"),
                        "discount": s.get("discount", 0),
                        "first_cost": s.get("first_cost") or s.get("cost"),
                    })

            # 2) комментарий — идемпотентно
            existing_comment = (current.get("comment") or "").strip()
            note = f"🪙 {service_title} оплачено баллами ({points} б)"
            if note in existing_comment:
                new_comment = existing_comment
            elif existing_comment:
                new_comment = f"{existing_comment} | {note}"
            else:
                new_comment = note

            # 3) клиент в payload — обязательное поле (если есть)
            client = current.get("client") or {}
            client_payload = {
                "phone": client.get("phone", ""),
                "name":  client.get("name",  ""),
                "email": client.get("email", ""),
            } if client.get("phone") else None

            payload = {
                "staff_id":      current.get("staff_id") or (current.get("staff") or {}).get("id"),
                "services":      services_payload,
                "client":        client_payload,
                "datetime":      current.get("datetime"),
                "seance_length": current.get("seance_length"),
                "save_if_busy":  True,
                "send_sms":      False,
                "comment":       new_comment,
                "attendance":    current.get("attendance", 0),
                "paid_full":     current.get("paid_full", 0),
                "confirmed":     current.get("confirmed", 1),
                "sms_before":    current.get("sms_before", 0),
                "sms_now":       current.get("sms_now", 0),
                "email_now":     current.get("email_now", 0),
                "notified":      current.get("notified", 0),
                "master_request": current.get("master_request", 0),
            }
            data = self._put(f"record/{self.company_id}/{record_id}", payload)
            if not data.get("success"):
                return {
                    "success": False,
                    "error": data.get("meta", {}).get("message", "Ошибка YClients"),
                    "matched_service": matched,
                }
            return {"success": True, "matched_service": matched}
        except Exception as e:
            return {"success": False, "error": str(e)}


    def append_record_comment(self, record_id: int, note: str, replace_markers=None) -> dict:
        """Идемпотентно дописывает короткую пометку к comment записи YClients,
        сохраняя услуги/клиента/статусы записи. Если пометка уже есть — не
        дублирует. Используется для «настроения визита» (🔴 тишина / 🔵 общение),
        чтобы барбер видел выбор клиента прямо в своём приложении YClients.

        replace_markers — список взаимоисключающих пометок (оба варианта
        настроения): перед добавлением прежний вариант удаляется, чтобы в
        комментарии остался РОВНО один (иначе при смене выбора получалось бы
        «🔴 … | 🔵 …» — противоречивая подсказка мастеру)."""
        try:
            note = (note or "").strip()
            if not note:
                return {"success": False, "error": "empty note"}
            current = self._get(f"record/{self.company_id}/{record_id}").get("data") or {}
            if not current:
                return {"success": False, "error": "record not found"}

            orig_comment = (current.get("comment") or "").strip()
            existing_comment = orig_comment
            if replace_markers:
                parts = [p.strip() for p in existing_comment.split("|")]
                parts = [p for p in parts if p and p not in replace_markers]
                existing_comment = " | ".join(parts)
            if note in existing_comment:
                new_comment = existing_comment
            else:
                new_comment = f"{existing_comment} | {note}" if existing_comment else note
            if new_comment == orig_comment:
                return {"success": True, "skipped": True}  # ничего не изменилось

            # услуги сохраняем как есть (cost/discount/first_cost), ничего не меняем
            services_payload = [{
                "id": s.get("id"),
                "cost": s.get("cost"),
                "discount": s.get("discount", 0),
                "first_cost": s.get("first_cost") or s.get("cost"),
            } for s in (current.get("services") or [])]

            client = current.get("client") or {}
            client_payload = {
                "phone": client.get("phone", ""),
                "name":  client.get("name",  ""),
                "email": client.get("email", ""),
            } if client.get("phone") else None

            payload = {
                "staff_id":      current.get("staff_id") or (current.get("staff") or {}).get("id"),
                "services":      services_payload,
                "client":        client_payload,
                "datetime":      current.get("datetime"),
                "seance_length": current.get("seance_length"),
                "save_if_busy":  True,
                "send_sms":      False,
                "comment":       new_comment,
                "attendance":    current.get("attendance", 0),
                "paid_full":     current.get("paid_full", 0),
                "confirmed":     current.get("confirmed", 1),
                "sms_before":    current.get("sms_before", 0),
                "sms_now":       current.get("sms_now", 0),
                "email_now":     current.get("email_now", 0),
                "notified":      current.get("notified", 0),
                "master_request": current.get("master_request", 0),
            }
            data = self._put(f"record/{self.company_id}/{record_id}", payload)
            if not data.get("success"):
                return {"success": False, "error": data.get("meta", {}).get("message", "Ошибка YClients")}
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}


    def set_record_paid(
        self, record_id: int, paid_full: bool = True, payment_method: str = "cash"
    ) -> dict:
        """
        Помечает запись оплаченной с указанным способом (cash / card).

        Делает проверяемое закрытие:
          1. PUT /record — выставляет attendance=1, paid_full/payment_status и
             обнуляет cost_to_pay у услуг.
          2. Если запись после PUT всё ещё не оплачена, пробует создать
             привязанную к record_id/visit_id кассовую операцию.
          3. Успех возвращает только когда повторное чтение записи показывает
             paid_full/payment_status или нулевой остаток к оплате.
        """
        try:
            current = self.get_record(record_id)
            if not current:
                return {"success": False, "error": f"Запись {record_id} не найдена"}

            def is_paid_record(rec: dict | None) -> bool:
                if not rec:
                    return False
                if rec.get("paid_full"):
                    return True
                try:
                    if int(rec.get("payment_status") or 0) > 0:
                        return True
                except Exception:
                    pass
                svcs = [s for s in (rec.get("services") or []) if isinstance(s, dict)]
                if not svcs:
                    return False
                total = sum(int(s.get("cost") or 0) for s in svcs)
                left = sum(int(s.get("cost_to_pay") or 0) for s in svcs)
                return total > 0 and left <= 0

            if paid_full and is_paid_record(current):
                return {"success": True, "record_id": record_id, "already_paid": True}

            # Сводим клиента к виду, который ждёт API на запись (id или phone+name)
            client = current.get("client") or {}
            client_payload = {
                "id": client.get("id"),
                "name": client.get("name"),
                "surname": client.get("surname"),
                "phone": client.get("phone"),
                "email": client.get("email"),
            }
            # Сервисы — id + cost + discount достаточно
            services_payload = []
            for s in (current.get("services") or []):
                item = {
                    "id": s.get("id"),
                    "amount": s.get("amount") or 1,
                    "cost": s.get("cost"),
                    "discount": s.get("discount", 0),
                    "first_cost": s.get("first_cost") or s.get("cost"),
                }
                if s.get("manual_cost") is not None:
                    item["manual_cost"] = s.get("manual_cost")
                if paid_full:
                    item["cost_to_pay"] = 0
                elif s.get("cost_to_pay") is not None:
                    item["cost_to_pay"] = s.get("cost_to_pay")
                services_payload.append(item)

            existing_comment = (current.get("comment") or "").strip()
            paid_note = f"Закрыто из бота: {payment_method}"
            # Идемпотентно: если такая пометка уже есть, не дублируем
            if paid_note in existing_comment:
                new_comment = existing_comment
            elif existing_comment:
                new_comment = f"{existing_comment} | {paid_note}"
            else:
                new_comment = paid_note

            total = sum(int(s.get("cost") or 0) for s in services_payload)
            account_id = (
                self.cash_account_id
                if payment_method == "cash"
                else self.cashless_account_id
            )
            tx_comment = f"Оплата записи #{record_id}: {payment_method}"
            payload = {
                "staff_id":      current.get("staff_id") or (current.get("staff") or {}).get("id"),
                "services":      services_payload,
                "client":        client_payload,
                "datetime":      current.get("datetime"),
                "seance_length": current.get("seance_length"),
                "save_if_busy":  True,
                "send_sms":      False,
                "comment":       new_comment,
                # attendance: 1 — клиент пришёл, визит состоялся. Это и есть
                # «закрыть запись» с точки зрения мастера.
                "attendance":    1 if paid_full else current.get("attendance", 0),
                "paid_full":     1 if paid_full else 0,  # может остаться 0,
                "payment_status": 1 if paid_full else current.get("payment_status", 0),
                "visit_id":      current.get("visit_id"),
                "confirmed":     current.get("confirmed", 1),
                "sms_before":    current.get("sms_before", 0),
                "sms_now":       current.get("sms_now", 0),
                "email_now":     current.get("email_now", 0),
                "notified":      current.get("notified", 0),
                "master_request": current.get("master_request", 0),
            }

            try:
                data = self._put(f"record/{self.company_id}/{record_id}", payload)
            except Exception:
                fallback_payload = dict(payload)
                fallback_payload.pop("payment_status", None)
                fallback_payload.pop("visit_id", None)
                try:
                    data = self._put(f"record/{self.company_id}/{record_id}", fallback_payload)
                except Exception:
                    fallback_payload = dict(fallback_payload)
                    fallback_payload["services"] = [
                        {k: v for k, v in s.items() if k != "cost_to_pay"}
                        for s in fallback_payload.get("services", [])
                        if isinstance(s, dict)
                    ]
                    data = self._put(f"record/{self.company_id}/{record_id}", fallback_payload)
            if not data.get("success"):
                return {
                    "success": False,
                    "error": data.get("meta", {}).get("message", "Ошибка YClients"),
                }

            after = self.get_record(record_id)
            tx_result = {"success": True, "skipped": True, "reason": "record_put"}
            if paid_full and not is_paid_record(after) and total > 0:
                tx_exists = False
                try:
                    start = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")
                    end = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
                    for tx in self.get_company_transactions(start, end, max_pages=5):
                        if not isinstance(tx, dict):
                            continue
                        if tx_comment in str(tx.get("comment") or "") and int(tx.get("record_id") or 0) == int(record_id):
                            tx_exists = True
                            tx_result = {"success": True, "already_exists": True, "transaction": tx}
                            break
                except Exception:
                    tx_exists = False
                if not tx_exists:
                    first_service_id = None
                    for s in services_payload:
                        if s.get("id"):
                            first_service_id = s.get("id")
                            break
                    tx_result = self.create_finance_transaction(
                        record_id=record_id,
                        amount=total,
                        master_id=current.get("staff_id") or (current.get("staff") or {}).get("id"),
                        client_id=(current.get("client") or {}).get("id"),
                        account_id=account_id,
                        comment=tx_comment,
                        visit_id=current.get("visit_id"),
                        sold_item_id=first_service_id,
                    )
                if not tx_result.get("success"):
                    return {
                        "success": False,
                        "error": tx_result.get("error") or "Кассовая операция не создана.",
                    }
                after = self.get_record(record_id)

            if paid_full and not is_paid_record(after):
                return {
                    "success": False,
                    "error": "YClients принял запрос, но запись осталась неоплаченной.",
                    "transaction": tx_result,
                }

            return {
                "success": True,
                "record_id": record_id,
                "amount": total,
                "payment_method": payment_method,
                "record": after or data.get("data"),
                "transaction": tx_result,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}
