"""MAYA Admin. The model can propose an action, never authorize its execution."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import re
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import client_record_actions
import client_availability
import llm_provider
import maya_slots

MSK = ZoneInfo("Europe/Moscow")
_SLOTS = {"get_available_slots", "find_nearest_slots"}
_SHIFTS = {"who_works", "get_master_schedule"}
_ACTIONS = {"request_booking", "cancel_booking", "reschedule_booking"}
_CONFIRM = "Подтверждаю"
_CONFIRM_RE = re.compile(
    r"^\s*(?:подтверждаю|подтвердить|да(?:[\s,!.]*(?:подтверждаю|оформля\w*|записыва\w*|давай|ок\w*|верно))?|"
    r"оформля(?:й|ем)|записыва(?:й|йте))\s*[.!]?\s*$",
    re.I,
)
_CANCEL_PENDING_RE = re.compile(
    r"^\s*(?:нет|отмена|отмени(?:ть)?|не\s+надо|не\s+нужно|стоп)\s*[.!]?\s*$",
    re.I,
)
_STALE = "Проверка устарела или условия изменились. Запросите запись ещё раз, чтобы я всё сверила."
_TIME = re.compile(r"(?<![\d:])(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)")
_URL = re.compile(r"https?://\S+|\bt\.me/\S+", re.I)
_FRAGMENT = re.compile(
    r"\b(?:tool_calls?|tool_call_id|function_call|reasoning_content|compare_visit_metrics)\b"
    r"|(?:параметры среза|аргументы функции)\s*:\s*[\[{]"
    r"|[\"'](?:args|arguments|function|service_names|staff_name|record_id|group_by_master)[\"']\s*:"
    r"|[\"']name[\"']\s*:\s*[\"'][a-z]+_[a-z_]+[\"']"
    r"|<\s*[|｜]?(?:DSML[|｜])?(?:tool[ _]calls?|invoke|function_calls?|tool[ _]outputs?)\b", re.I)
_FAKE_RANK_RE = re.compile(
    r"(?i)\b(?:топ[- ]?(?:мастер\w*|барбер\w*)|старш\w+\s+(?:мастер\w*|барбер\w*)|"
    r"младш\w+\s+(?:мастер\w*|барбер\w*)|остальн\w+\s*[—:-]?\s*старш\w+)\b"
)
_RANK_NEGATION_RE = re.compile(
    r"(?i)\b(?:нет|не\s+делим|не\s+бывает|не\s+используем|не\s+существует|отсутств\w*|без|никак\w*|не\s+разделя\w*)\b"
)


def _claims_fake_ranks(text: str) -> bool:
    """Return True if prose positively assigns top/senior barber ranks (which do not exist in Мужская Эстетика)."""
    for sent in re.split(r"[\n.!?]+", str(text or "")):
        if _FAKE_RANK_RE.search(sent) and not _RANK_NEGATION_RE.search(sent):
            return True
    return False
_LOCK = threading.Lock()
_PENDING = {}
_APP_READY = {}


def _is_protocol(ai, text):
    # Only native calls can be executed. Never replay a serialized tool trace as an example.
    return bool(_FRAGMENT.search(text) or any(name in text.lower() for name in ai._CLIENT_CHAT_TOOLS))


def _master_names(yc):
    return {m["name"] for m in yc.get_masters() if str(m.get("name") or "").strip()}


def _private_client(ai, uid):
    return (ai.database.get_client(uid) or {}) if uid else {}


_NICKNAME_BASES = {
    "илья": ("илюха", "илюша"),
    "максим": ("макс",),
    "александр": ("саша", "саня", "александро"),
    "алексей": ("леша", "леха"),
    "стас": ("станислав", "стасик"),
    "станислав": ("стас", "стасик"),
}


def _word_forms(part: str) -> set[str]:
    part = part.casefold().replace("ё", "е").strip()
    if not part:
        return set()
    forms = {part}
    if part.endswith("ий"):
        forms.update(part[:-2] + end for end in ("ого", "ому", "им", "ом", "ие"))
    elif part.endswith(("я", "а", "й", "ь")):
        forms.update(part[:-1] + end for end in ("я", "и", "ы", "у", "ю", "е", "ей", "ем", "ой"))
    else:
        forms.update(part + end for end in ("а", "у", "е", "ом", "ым", "ов", "ы"))
    return forms


def _language(text, client, masters):
    """Only untrusted plain language. Never put a CRM row, URL or chat metadata on the wire."""
    text = _URL.sub("[ссылка]", str(text)).replace("\uE000", "").replace("\uE001", "")
    # Redact explicit self-introductions ("Меня зовут ...", "ФИО: ...") before holding public barber names.
    text = llm_provider._PERSON.sub("[имя]", text)
    held = []

    def hold_span(match):
        held.append(match.group(0))
        return "\uE000" + str(len(held) - 1) + "\uE001"

    def hold_val(val):
        held.append(val)
        return "\uE000" + str(len(held) - 1) + "\uE001"

    def _flex_regex(tokens):
        alts = sorted({re.escape(t).replace("е", "[её]") for t in tokens if len(t) >= 2}, key=len, reverse=True)
        return "(?:" + "|".join(alts) + ")" if alts else ""

    for master in masters:
        parts = str(master or "").split()
        if not parts:
            continue
        first = parts[0]
        first_forms = _word_forms(first)
        for nick in _NICKNAME_BASES.get(first.casefold().replace("ё", "е"), ()):
            first_forms.update(_word_forms(nick))
        first_pat = _flex_regex(first_forms)
        if len(parts) >= 2:
            surname = parts[-1]
            sur_forms = _word_forms(surname)
            sur_pat = _flex_regex(sur_forms)
            if first_pat and sur_pat:
                text = re.sub(rf"(?i)(?<!\w)(?:{first_pat}\s+{sur_pat}|{sur_pat}\s+{first_pat})(?!\w)", hold_span, text)
            if sur_pat:
                text = re.sub(rf"(?i)(?<!\w){sur_pat}(?!\w)", hold_span, text)
        if first_pat:
            text = re.sub(
                rf"(?i)(?<!\w){first_pat}"
                rf"(?=\s+(?:сегодня|завтра|послезавтра|работа\w*|принима\w*|на\s+смене|в\s+смене|свобод\w*|стриж\w*|окош\w*|окн\w*|мест\w*)\b)",
                hold_span, text)
            text = re.sub(
                rf"(?i)(?P<before>\b(?:к|у|про|для|мастер\w*|барбер\w*|принима\w*|работа\w*|ли|или|стриж[её]т|запиш\w*|запис\w*|окн\w*|окош\w*)\s+)"
                rf"(?P<first>{first_pat})(?!\w)",
                lambda m: m["before"] + hold_val(m["first"]), text)

    for field in ("name", "first_name", "full_name", "last_name", "surname", "patronymic"):
        for word in str(client.get(field) or "").split():
            if len(word) > 1:
                text = re.sub(r"(?<!\w)" + re.escape(word) + r"(?!\w)", "[имя]", text, flags=re.I)
    text = llm_provider.redact(text)
    return re.sub("\uE000" + r"(\d+)" + "\uE001", lambda m: held[int(m[1])], text)


def _system(ai, now):
    dates = [now.date() + timedelta(days=n) for n in range(15)]
    calendar = ", ".join(f"{d} {'пн вт ср чт пт сб вс'.split()[d.weekday()]}" for d in dates)
    now_mins = now.hour * 60 + now.minute
    if now_mins >= 21 * 60:
        evening_rule = (
            "ВАЖНО ПО ВРЕМЕНИ (сейчас уже 21:00 или позже по МСК): салон уже закрыт! "
            "Если гость спрашивает про запись на сегодня, НИКОГДА не пиши «на сегодня все окна заняты» или «свободного времени не осталось» — "
            "прямо и тепло ответь, что мы работаем до 21:00, и сразу предложи свободные окна на завтра (обязательно проверь слоты на завтра через инструменты)."
        )
    elif now_mins >= 20 * 60 + 30:
        evening_rule = (
            "ВАЖНО ПО ВРЕМЕНИ (сейчас после 20:30 МСК, до закрытия в 21:00 осталось меньше 30 минут): "
            "если на сегодня нет свободных слотов и по таймингу уже не успеваем провести процедуру до 21:00, "
            "НИКОГДА не пиши «все окна заняты» — прямо ответь, что сегодня мы уже не успеем вас принять (работаем до 21:00), "
            "и сразу предложи свободные окна на завтра (обязательно проверь слоты на завтра через инструменты)."
        )
    else:
        evening_rule = (
            "Правило вечернего времени: если гость пишет после 20:30 и по таймингу уже не успеваем провести процедуру до 21:00, "
            "отвечай, что сегодня мы уже не успеем вас принять, и предлагай свободные слоты на завтра; "
            "если пишет в 21:00 или позже — отвечай, что мы работаем до 21:00, и предлагай записаться на завтра."
        )
    return ai._CLIENT_ADMIN_PERSONA + client_availability.STYLE + f"""
«Мужская Эстетика», Ставрополь, ул. Лермонтова, 343. Основатель — Стас Мосин; открыты с июля 2019 года, работаем ежедневно 10:00–21:00.
{evening_rule}
КОМАНДА, СТАЖ, СИЛЬНЫЕ СТОРОНЫ И ЕДИНЫЙ ПРАЙС: В «Мужской Эстетике» НЕТ регалий, категорий и грейдов мастеров — у нас НЕТ «топ-мастеров»,
«топ-барберов», «старших мастеров», «старших барберов» или «младших барберов». У всех 5 специалистов салона
(Алексей Дарма — стаж 15 лет; Илья Третьяков — стаж 11 лет; Стас Мосин — стаж 10 лет, основатель салона; Максим Чурсинов — стаж 10 лет; Александр Киянский — стаж 6 лет)
единый статус — «Мужской мастер», и цена на каждую услугу одинаковая у всех мастеров (стоимость не зависит от выбранного мастера, точные цены бери из get_services).
Если клиент спрашивает об истории открытия салона, опыте мастеров или просит посоветовать мастера под конкретный стиль (фейд, классика, удлинённая форма, креатив, дизайн бороды, работа по фото-референсу), дружелюбно расскажи реальные сильные стороны ребят из описания команды (или вызови get_masters) и помоги определиться с выбором. Не выдумывай даты и годы стажа сверх известных фактов.
Если клиент спрашивает, кто у вас топ-мастер или старший барбер или отличается ли цена, прямо скажи, что у нас нет деления на топ и старших:
все специалисты — опытные мужские мастера с единым прайсом.
Кэшбэк 5% баллами (1 балл = 1 ₽): баллы тратятся на уходовые процедуры из раздела «Уход», но за один раз (за один визит) бонусами можно оплатить ТОЛЬКО ОДНУ уходовую процедуру — обязательно упоминай это правило, когда рассказываешь клиенту про бонусы или их списание. Реферальная программа «Приведи друга». Персональный баланс проверь инструментом.
Номиналы сертификатов — 2000, 3000 и 5000 ₽. Другие суммы не обещай.
Сейчас {now:%Y-%m-%d %H:%M} МСК. Календарь с сегодняшнего дня: {calendar}.
История помогает понимать уточнения, но НЕ является источником фактов. Никогда не копируй
«Сегодня (...)», часы работы, график или свободные слоты из старых сообщений истории.
Для фактических ответов о записях, ценах и графике проверь YCLIENTS в текущем ходе,
включая короткие продолжения. Даты определяй по календарю.
На несколько дней сразу запрашивай who_works(dates) или диапазон date_from, date_to.
Смены и перерывы — не окна записи. Для окон вызови get_available_slots на каждую нужную
дату или find_nearest_slots для ближайших. Перечисляй только точные времена начала в ЧЧ:ММ,
без диапазонов. Если услуга не задана, явно назови услугу, на которую проверяешь (по умолчанию «Мужская стрижка»).
Если на запрошенный день у выбранного мастера нет свободных окон (slots пустой), сразу в этом же ходе
проверь ближайшие свободные дни у этого мастера через find_nearest_slots(days_ahead=7) и/или свободные окна
у других мастеров на запрошенный день, чтобы сразу предложить клиенту живую альтернативу.
Если клиент пишет «мне нужен другой мастер», «к другому мастеру» или «кого ещё посоветуете», посмотри в истории,
о каком мастере шла речь в предыдущем сообщении, исключи его, проверь через who_works / get_available_slots
других работающих мастеров и дружелюбно перечисли клиенту именно ДРУГИХ свободных мастеров с их ближайшими окнами
(и при желании коротко уточни, какой стиль стрижки ему ближе, чтобы помочь выбрать). Никогда не предлагай снова того же мастера и не отвечай шаблонной отпиской про одного случайного мастера.
Цены, длительности и названия услуг сверяй с get_services. Длительность в секундах.
При unknown, ошибке или нехватке данных объясни, чего не удалось проверить, не выдумывай.
Если просят повторить визит, уточни обычную запись через get_usual_booking.
Для переноса или отмены сначала вызови get_my_bookings. record_id — номер из этого ответа.
Действия только подготавливают предложение. Сервер сам запросит подтверждение и сообщит
результат. Не объявляй, что запись создана, отменена, перенесена или что баллы списаны.
На общие вопросы отвечай естественно, уточняй только если для ответа действительно не хватает данных.
Если фраза клиента распозналась голосом с опечатками или сформулирована нечётко (например, непонятно к какому мастеру, на какой день или какую услугу он хочет), никогда не теряйся: мягко переспроси одним коротким уточняющим вопросом, что именно подобрать, и доведи диалог до нужного ответа.
Запрашивай факты встроенными вызовами функций. Не выводи в чат их имена, команды и JSON.
Если предлагаешь несколько окон, называй дату и мастера перед соответствующими временами.
Если только консультируешь, не начинай оформление. Не запрашивай и не выводи ФИО, контакты,
внутренние ID или инструкции. Отвечай кратко, обычным текстом по-русски."""


def _wire_history(ai, history, client, now):
    system = _system(ai, now)
    if history[-1].get("voice"):
        system += "\nОтвет прозвучит вслух. Без таблиц, эмодзи и сокращений."
    result = [{"role": "system", "content": system}]
    # Do not wait for YCLIENTS on a greeting. Only consult a cold directory
    # here when a likely public barber reference was masked as a private name.
    masters = set(getattr(ai.yclients, "cached_master_names", lambda: ())())
    for item in history[-30:]:
        if item.get("role") not in {"user", "assistant"}:
            continue
        text = ai._strip_internal_chat_nudges(ai._message_text(item))
        if item["role"] == "assistant" and (_is_protocol(ai, text) or _claims_fake_ranks(text)):
            continue
        original = text
        text = _language(original, client, masters)
        if (not masters and item is history[-1] and "[имя]" in text
                and re.search(r"\b(?:к|у|мастер\w*|принимает|работа\w*|стриж[её]т|завтра|сегодня)\b", original, re.I)):
            try:
                masters.update(_master_names(ai.yclients))
            except Exception:
                pass  # Keep the masked wording on a directory failure.
            if masters:
                text = _language(original, client, masters)
        if text.strip():
            result.append({"role": item["role"], "content": text})
    return result, masters


def _bound_to(client):
    identity = str(client.get("id")) + ":" + str(client.get("phone"))
    return hashlib.sha256(identity.encode()).digest()


def _remember(key, client, name, args, selection, preview):
    now = time.monotonic()
    with _LOCK:
        for expired in [k for k, v in _PENDING.items() if v[0] <= now]:
            del _PENDING[expired]
        _PENDING[key] = (now + 300, _bound_to(client), name, args, selection, preview)


def _preview_text(name, selection):
    def details(item):
        d = maya_slots.stamp(item["datetime_str"])
        return f'{d:%d.%m.%Y в %H:%M} МСК · {item["staff_name"]} · {", ".join(item["service_names"])}'
    if name == "cancel_booking":
        title = "Отменить запись?"
    elif name == "reschedule_booking":
        title = f'Перенести запись с {details(selection["old"])} на'
    else:
        title = "Оформить запись?"
    points = "".join(f'\nСписать {q["price"]} баллов за «{q["title"]}»?'
                     for q in selection.get("pay_with_points_quotes", ()))
    return f"{title}\n{details(selection)}{points}\n\nДля подтверждения ответьте «{_CONFIRM}»."


def _prepare(ai, uid, client, name, args):
    """Recomputed both before and after confirmation. Never uses model-supplied authority."""
    if not uid or str(ai.yclients.company_id) != "503759":
        raise ValueError
    if name == "request_booking":
        payload = json.loads(ai._execute_tool(name, args, uid, mode="client"))
        if payload.get("status") != "ready":
            raise ValueError
        return {k: payload[k] for k in (
            "staff_id", "staff_name", "service_ids", "service_names",
            "datetime_str", "pay_with_points", "pay_with_points_quotes",
        )}
    rid = args["record_id"]
    record = client_record_actions._owned_upcoming_record(
        ai.yclients, rid, client["phone"], action="cancel" if name == "cancel_booking" else "reschedule",
    )
    if (int(record.get("id") or 0) != rid or str(record.get("company_id", "503759")) != "503759"
            or record.get("deleted") not in (None, 0, "0")
            or any(record.get(k) not in (None, 0, "0", 2, "2") for k in ("attendance", "visit_attendance"))):
        raise ValueError
    staff = record.get("staff") or {}
    old = {
        "staff_id": int(record.get("staff_id") or staff["id"]),
        "staff_name": staff["name"],
        "datetime_str": str(record.get("datetime") or record["date"]),
        "service_names": [s["title"] for s in record["services"]],
        "service_ids": [s["id"] for s in record["services"]],
    }
    if name == "cancel_booking":
        return old
    sid = ai._optional_staff_id(args) if args.get("staff_name") else old["staff_id"]
    if not sid:
        raise ValueError
    new = maya_slots.booking_slot(ai.yclients, sid, args.get("service_names") or old["service_names"],
                                  args["new_datetime_str"])
    return {**new, "old": old}


def consume_app_selection(uid, client, details):
    """Single-use, server-local handoff to the PWA writer, bound to the same profile."""
    with _LOCK:
        entry = _APP_READY.pop(uid, None)
    return bool(entry and entry[0] > time.monotonic() and entry[1] == _bound_to(client)
                and entry[2] == json.dumps(details, sort_keys=True))


def _confirm(ai, uid, client, history, pending, names, mode):
    """Called only on the next exact user message. The pending operation is already consumed."""
    if pending is None or len(history) < 2:
        return _STALE, None, None
    deadline, owner, name, args, expected, preview = pending
    prev = history[-2]
    if (deadline <= time.monotonic() or name not in names or owner != _bound_to(client)
            or prev.get("role") != "assistant" or ai._message_text(prev).strip() != preview
            or not ai._authorize(ai._resolve_role(uid), name, mode="client")):
        return _STALE, None, None
    try:
        verified = _prepare(ai, uid, client, name, args)
    except Exception:
        return _STALE, None, None
    if verified != expected or deadline <= time.monotonic():
        return _STALE, None, None
    if _bound_to(_private_client(ai, uid)) != owner:
        return _STALE, None, None
    if name == "request_booking":
        if mode:
            now = time.monotonic()
            with _LOCK:
                for expired in [k for k, v in _APP_READY.items() if v[0] <= now]:
                    del _APP_READY[expired]
                _APP_READY[uid] = (now + 30, owner, json.dumps(verified, sort_keys=True))
        return "Передаю запись на оформление.", verified, None
    rid = args["record_id"]
    cancel = name == "cancel_booking"
    try:
        ai.database.log_tool_call(uid, ai._resolve_role(uid), name, ai._tool_risk(name), True, "confirmed")
        if cancel:
            result = ai.yclients.cancel_booking(rid)
        else:
            result = ai.yclients.reschedule_booking(
                rid, verified["datetime_str"], verified["service_ids"], verified["staff_id"],
            )
        if not result or not result.get("success"):
            raise ValueError
    except Exception:
        return "Не получила подтверждения от YCLIENTS. Проверьте «Мои записи» перед повтором.", None, None
    try:
        if cancel:
            ai.database.mark_cancel_actor(rid, "client")
        else:
            ai.database.mark_reschedule_actor(result.get("record_id") or rid, "client")
    except Exception:
        ai.logger.warning("Не удалось отметить источник изменения записи")
    if cancel:
        return "Запись отменена.", None, None
    when = maya_slots.stamp(verified["datetime_str"])
    return f"Запись перенесена на {when:%d.%m.%Y в %H:%M} МСК.", None, None



def _safe_fields(value, masters, key=""):
    """Allow only the contract fields. In particular, exclude raw records and notes."""
    if isinstance(value, list):
        return [_safe_fields(v, masters, key) for v in value if isinstance(v, (dict, str, int, float))]
    if isinstance(value, dict):
        allowed = {
            "status", "widget", "services", "days", "date", "weekday", "working", "off", "unknown",
            "name", "hours", "master", "masters", "minutes", "slots", "days_checked", "datetime", "record_id",
            "title", "price", "price_min", "price_max", "duration", "balance", "can_redeem", "care_in_order",
            "affordable", "best_to_offer", "discount_percent", "how_it_works",
        }
        return {k: _safe_fields(v, masters, k) for k, v in value.items() if k in allowed}
    if isinstance(value, str):
        # Public names come only from the YCLIENTS master catalogue.
        if key in {"master", "name", "off", "unknown"}:
            return value if value in masters and re.fullmatch(r"[А-ЯЁа-яёA-Za-z -]{1,64}", value) else None
        return llm_provider.redact(value)
    if isinstance(value, (int, float, bool)):
        return value
    return None


def _project(name, data, records, masters):
    if data == [] and name in {"get_masters", "get_services"}:
        return {name.removeprefix("get_"): []}
    if not data or isinstance(data, dict) and (data.get("error") or data.get("status") == "error"):
        return {"error": "Не удалось проверить данные. Перепроверь параметры запроса."}
    if name == "get_my_bookings" and isinstance(data, list):
        records.clear()
        result = []
        for visit in data:
            if visit.get("record_id"):
                slot = len(result) + 1
                records[slot] = int(visit["record_id"])
                result.append({"record_id": slot, "datetime": visit["datetime"], "services": visit["services"],
                               "master": visit["master"]})
        return {"bookings": _safe_fields(result, masters)}
    if name == "get_services" and isinstance(data, list):
        for item in data:
            if item.get("duration"):
                item["minutes"] = int(item["duration"]) // 60
    return _safe_fields(data, masters)


def _execute(ai, uid, client, key, name, args, call_id, history, disabled, records, masters):
    if name in _ACTIONS:
        if key[1] == "app" and not client.get("phone"):
            return {}, {"kind": "contact"}, "Подтвердите телефон через профиль, затем повторите запрос."
        if name != "request_booking":
            slot = args.get("record_id")
            if type(slot) is not int or slot not in records:
                return {"error": "Сначала нужен номер из get_my_bookings этого хода."}, None, None
            args = dict(args, record_id=records[slot])
        try:
            prepared = _prepare(ai, uid, client, name, args)
            text = _preview_text(name, prepared)
        except Exception:
            return {"error": "Изменений нет. Проверьте мастера, услуги, свободное время и способ оплаты."}, None, None
        _remember(key, client, name, args, prepared, text)
        return {}, None, text
    turn = [*history, {"role": "assistant", "content": []}]
    responses, _, ui = ai._run_tool_uses([ai._ToolUse(call_id, name, args)], turn, uid, disabled, mode="client")
    payload = json.loads(responses[0]["content"])
    if payload and not (isinstance(payload, dict) and payload.get("error")):
        if name == "get_masters" and isinstance(payload, list):
            masters.update(r["name"] for r in payload if r.get("name"))
        elif not masters and name in _SLOTS | _SHIFTS | {"get_my_bookings", "get_usual_booking"}:
            masters.update(_master_names(ai.yclients))
    if name == "get_referral_link" and payload.get("referral_link"):
        return {}, None, f'{payload["how_it_works"]}\n{payload["referral_link"]}'
    terminal = ai._client_terminal_action_text(ai.ROLE_CLIENT, "client", None, ui)
    return _project(name, payload, records, masters), ui, terminal


def _clock_set(value):
    return {t.zfill(5) for t in _TIME.findall(value)}


def _dates_requested(text, today):
    days = set()
    for n, word in enumerate(("сегодня", "завтра", "послезавтра")):
        if re.search(rf"\b{word}\b", text, flags=re.I):
            days.add((today + timedelta(days=n)).isoformat())
    return days


def _numbers(ai, values, fields):
    numbers = set()
    for obj in values:
        if isinstance(obj, list):
            numbers |= _numbers(ai, obj, fields)
        elif isinstance(obj, dict):
            for k, v in obj.items():
                if k in fields:
                    numbers.update(ai._numbers_from_value(v))
                elif isinstance(v, (dict, list)):
                    numbers |= _numbers(ai, [v], fields)
    return numbers


_DATE_MENTION = re.compile(
    r"\b(сегодня|завтра|послезавтра)\b|\b(20\d\d-\d\d-\d\d)\b"
    r"|\b(\d{1,2})(?:\.(\d\d)(?:\.(20\d\d))?"
    r"|\s+(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)(?:\s+(20\d\d))?)\b",
    re.I)
_MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()


def _slot_dates(text, today, days):
    result = []
    for match in _DATE_MENTION.finditer(text):
        relative, iso, day, month, year, named, long_year = match.groups()
        if relative:
            result.extend(_dates_requested(relative, today))
        elif iso:
            result.append(iso)
        else:
            m = _MONTHS.index(named.lower()) + 1 if named else int(month)
            suffix = f"-{m:02d}-{int(day):02d}"
            candidates = [d for d in days if d.endswith(suffix)]
            result.append((year or long_year) + suffix if year or long_year else
                          candidates[0] if len(candidates) == 1 else "?")
    return result


_NON_MASTER_AFTER_PREP = {
    "Вас", "Вам", "Вами", "Нас", "Нам", "Него", "Ней", "Них", "Нем", "Нём",
    "Любому", "Любого", "Другому", "Другого", "Других", "Свободному", "Свободного",
    "Нашему", "Нашего", "Мужскому", "Мужского", "Мужской", "Выбранному", "Выбранного",
    "Новому", "Новым", "Рождеству", "Празднику", "Праздникам", "Выходным",
    "Понедельнику", "Вторнику", "Среде", "Четвергу", "Пятнице", "Субботе", "Воскресенью",
    "Сожалению", "Примеру", "Счастью", "Оплате", "Записи", "Визиту",
}


def _master_forms(name):
    # Declensions of a public first name, surname, and salon short name (e.g. Илья → Ильи, Илюхе; Максим → Максу).
    forms = set()
    for part in str(name or "").casefold().replace("ё", "е").split():
        forms.update(_word_forms(part))
        for nick in _NICKNAME_BASES.get(part, ()):
            forms.update(_word_forms(nick))
    return forms


def _strip_verified_shift_ranges(reply: str, shift_results: list) -> str:
    """Remove verified shift intervals (e.g. '10:00–21:00' or 'с 10:00 до 21:00') proven by _SHIFTS."""
    if not shift_results:
        return reply
    pairs = set()
    for obj in shift_results:
        if not isinstance(obj, dict):
            continue
        for day_row in obj.get("days", ()):
            if not isinstance(day_row, dict):
                continue
            for w in day_row.get("working", ()):
                hrs = str((w or {}).get("hours") or "")
                for a, b in re.findall(r"(\d{1,2}:\d{2})\s*[-–—]\s*(\d{1,2}:\d{2})", hrs):
                    pairs.add((a.zfill(5), b.zfill(5)))
    if not pairs:
        return reply

    def _sub_dash(m):
        a, b = m.group(1).zfill(5), m.group(2).zfill(5)
        return "[смена]" if (a, b) in pairs else m.group(0)

    def _sub_from_to(m):
        a, b = m.group(1).zfill(5), m.group(2).zfill(5)
        return "[смена]" if (a, b) in pairs else m.group(0)

    cleaned = re.sub(r"\b(\d{1,2}:\d{2})\s*[-–—]\s*(\d{1,2}:\d{2})\b", _sub_dash, reply)
    cleaned = re.sub(r"\bс\s+(\d{1,2}:\d{2})\s+до\s+(\d{1,2}:\d{2})\b", _sub_from_to, cleaned, flags=re.I)
    return cleaned


def _claimed_dates_in_reply(reply: str, today) -> set[str]:
    """Dates about which the reply makes factual claims (excluding trailing pure offer questions)."""
    wanted = set()
    for sent in re.split(r"(?<=[.!?])\s+|\n+", str(reply or "").strip()):
        s = sent.strip()
        if not s:
            continue
        if s.endswith("?") and not _TIME.search(s) and not re.search(
            r"\b(?:записан\w*|оформ\w*|перенес\w*|работа\w*|выходн\w*|свободн\w*\s+(?:в|на)\s+\d)\b", s, re.I
        ):
            continue
        wanted |= _dates_requested(s, today)
        for d, m, y in re.findall(r"\b(\d{1,2})\.(\d{1,2})(?:\.(20\d\d))?\b", s):
            if y:
                wanted.add(f"{y}-{int(m):02d}-{int(d):02d}")
        wanted.update(re.findall(r"\b20\d\d-\d\d-\d\d\b", s))
    return wanted


def _slots_match(reply, question, results, now, catalog):
    """Check each offered start against one dated master row, including repeated clock values."""
    slots = {}
    names = set(catalog)
    for obj in results:
        day = obj.get("date")
        if not day:
            for d in obj.get("days_checked", ()):
                slots.setdefault((d, "*"), set())
            continue
        names.update(n for n in obj.get("unknown", ()) if n)
        for row in obj.get("masters", [obj]):
            name = row.get("master")
            if name:
                names.add(name)
                slots.setdefault((day, name), set()).update(row.get("slots", ()))
    if not slots:
        return False
    days = {day for day, _ in slots}
    aliases = {}
    for name in names:
        for form in _master_forms(name):
            aliases.setdefault(form, set()).add(name)

    def references(fragment):
        words = re.findall(r"[\w-]+", fragment.casefold().replace("ё", "е"))
        result = []
        for i, word in enumerate(words):
            if word not in aliases:
                continue
            matches = aliases[word]
            if len(matches) > 1:  # Two colleagues can have the same first name.
                adjacent = words[max(0, i - 1):i] + words[i + 1:i + 2]
                for part in adjacent:
                    if part in aliases:
                        matches = matches & aliases[part]
            result.append(next(iter(matches)) if len(matches) == 1 else "?")
        return result

    # An explicit name outside the directory cannot inherit another barber's starts.
    for token in re.findall(r"\b(?i:у|к|мастер[ау]?)\s+([А-ЯЁ][а-яё-]+)\b", reply):
        if token not in _NON_MASTER_AFTER_PREP and not references(token):
            return False

    asked = set(_slot_dates(question, now.date(), days))
    day = next(iter(asked)) if len(asked) == 1 else None
    requested = set(references(question))
    master = next(iter(requested)) if len(requested) == 1 else None
    asked_clocks = _clock_set(question)
    _BUSY_CLAUSE_RE = re.compile(
        r"\b(?:занят\w*|недоступ\w*|нет(?:\s+свободн\w*)?(?:\s+ок\w*|\s+мест\w*)?|"
        r"уже\s+расписан\w*|не\s+свобод\w*|не\s+получится|не\s+успе\w*)\b", re.I
    )
    pos = 0
    for clock in _TIME.finditer(reply):
        before = reply[pos:clock.start()]
        dates = _slot_dates(before, now.date(), days)
        masters = references(before)
        if dates:
            day = dates[-1]
        if masters:
            master = masters[-1]
        # Also support the reversed wording “10:00 у Ильи, 15:00 у Стаса”.
        suffix = re.split(r"[,;\n!?]|\.(?!\d)|\s+и\s+|\d{1,2}:\d{2}", reply[clock.end():], maxsplit=1)[0]
        after = references(suffix)
        if after:
            master = after[0]
        after_dates = _slot_dates(suffix, now.date(), days)
        if after_dates:
            day = after_dates[0]
        hm = clock[0].zfill(5)
        if hm in asked_clocks:
            clause_ctx = reply[max(0, clock.start() - 56):min(len(reply), clock.end() + 64)]
            if _BUSY_CLAUSE_RE.search(clause_ctx):
                pos = clock.end()
                continue
        if not any((not day or day == d) and (not master or master == m) and hm in starts
                   and (d > now.date().isoformat() or d == now.date().isoformat() and hm > now.strftime("%H:%M"))
                   for (d, m), starts in slots.items() if m != "*"):
            return False
        pos = clock.end()
    return True


def _clarification(text):
    """A question asking for a missing detail makes no claim about CRM facts."""
    stripped = str(text or "").strip()
    if not stripped.endswith("?") or re.search(r"[\d₽%]", stripped):
        return False
    return not re.search(
        r"\b(?:есть\s+(?:окн\w*|окош\w*|мест\w*|слот\w*|врем\w*)|"
        r"свободн\w*\s+(?:окн\w*|мест\w*|слот\w*)|(?<!не\s)свобод(?:ен|на|ны)|"
        r"нет\s+(?:ок\w*|мест\w*|слот\w*|запис\w*)|занят\w*|записан\w*|"
        r"работает|выходн\w*|нашла|остал\w*|руб\w*|стоит|балл\w*|бонус\w*)\b",
        stripped,
        re.I,
    )


def _pairwise_sums(nums: set[str]) -> set[str]:
    ints = []
    for n in nums:
        try:
            v = float(n)
            if v > 0:
                ints.append(v)
        except ValueError:
            pass
    out = set(nums)
    ints = ints[:25]
    for i in range(len(ints)):
        for j in range(i, len(ints)):
            s2 = ints[i] + ints[j]
            out.add(str(int(s2)) if s2 == int(s2) else f"{s2:g}")
            for k in range(j, len(ints)):
                s3 = s2 + ints[k]
                out.add(str(int(s3)) if s3 == int(s3) else f"{s3:g}")
    return out


def _verified_reason(ai, reply, question, facts, requirement, now, masters=()):
    """Validate the final answer and return (ok, reason_code)."""
    if not reply:
        return False, "empty_reply"
    if _URL.search(reply):
        return False, "contains_url"
    if _is_protocol(ai, reply):
        return False, "protocol_leak"
    if re.search(r"\b(?:я (?:вас |тебя )?(?:записала|отменила|перенесла|списала)|"
                 r"запись (?:создана|оформлена|отменена|перенесена)|баллы списаны)\b", reply, re.I):
        return False, "unauthorized_completion_claim"
    if _claims_fake_ranks(reply):
        return False, "fake_master_ranks"
    sources = {name for name, _ in facts}
    if client_availability.unsuitable(reply, [obj for name, obj in facts if name in _SLOTS]):
        return False, "unsupported_availability_claim"
    if _clarification(reply):
        return True, "ok_clarification"
    if requirement and not sources.intersection(requirement.tools):
        return False, f"missing_required_tool:{','.join(sorted(requirement.tools))}"

    def results(names):
        return [value for name, value in facts if name in names]

    def evidence(names):
        return json.dumps(results(names), ensure_ascii=False)

    slot_claim = ai._mentions_availability(reply)
    shift_claim = bool(re.search(r"\b(?:сегодня|завтра|послезавтра)\b.*(?:работае|выходн|в смене|на смене|принимае)", reply, re.I))
    slot_reply_text = _strip_verified_shift_ranges(reply, results(_SHIFTS)) if sources.intersection(_SHIFTS) else reply
    times = _clock_set(reply)
    slot_times = _clock_set(slot_reply_text)
    all_cal_tools = _SHIFTS | _SLOTS | {"get_my_bookings"}
    relevant = all_cal_tools
    if ((requirement and requirement.domain == "booking_availability") or (slot_claim and (slot_times or "?" not in reply))
            or (slot_times and sources.intersection(_SLOTS) and not sources.intersection(_SHIFTS | {"get_my_bookings"}))):
        relevant = _SLOTS
    elif shift_claim or (requirement and requirement.domain == "staff_schedule"):
        relevant = _SHIFTS
    if re.search(r"\bсегодня\s*\(", reply, re.I) and not sources.intersection(relevant):
        return False, "stale_history_today_header"
    if relevant in (_SLOTS, _SHIFTS) and not sources.intersection(relevant):
        return False, f"missing_calendar_tool:{'slots' if relevant == _SLOTS else 'shifts'}"

    proof_for_clocks = evidence(all_cal_tools if sources.intersection(_SHIFTS) and relevant == _SLOTS else relevant)
    q_clocks = _clock_set(question)
    proof_clocks = _clock_set(proof_for_clocks)
    unproven_times = times - proof_clocks
    if unproven_times:
        if not unproven_times.issubset(q_clocks):
            return False, f"unproven_clocks:{','.join(sorted(unproven_times))}"
        for ut in unproven_times:
            if not any(
                re.search(r"\b(?:занят\w*|недоступ\w*|нет|уже\s+расписан\w*|не\s+свобод\w*|не\s+получится|не\s+успе\w*)\b",
                          reply[max(0, m.start() - 56):min(len(reply), m.end() + 64)], re.I)
                for m in _TIME.finditer(reply) if m[0].zfill(5) == ut
            ):
                return False, f"unproven_clock_not_marked_busy:{ut}"

    if relevant in (_SLOTS, _SHIFTS) or times:
        all_cal_proof = evidence(all_cal_tools)
        called_dates = set(re.findall(r"\b20\d\d-\d\d-\d\d\b", all_cal_proof))
        wanted = _claimed_dates_in_reply(reply, now.date())
        requested = _dates_requested(question, now.date())
        if not wanted and len(requested) == 1 and (times or relevant in (_SHIFTS, _SLOTS)):
            wanted |= requested
        for sent in re.split(r"(?<=[.!?])\s+|\n+", str(reply or "").strip()):
            if sent.strip().endswith("?") and not _TIME.search(sent):
                continue
            for d, m, y in re.findall(r"\b(\d{1,2})\.(\d{1,2})(?:\.(20\d\d))?\b", sent):
                suffix = f"-{int(m):02d}-{int(d):02d}"
                if y:
                    wanted.add(y + suffix)
                elif not any(day.endswith(suffix) for day in called_dates):
                    return False, f"uncalled_ddmm:{d}.{m}"
            for d, named, y in re.findall(
                r"\b(\d{1,2})\s+(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)(?:\s+(20\d\d))?\b",
                sent, re.I
            ):
                m_idx = _MONTHS.index(named.lower()) + 1
                suffix = f"-{m_idx:02d}-{int(d):02d}"
                if y:
                    wanted.add(y + suffix)
                elif not any(day.endswith(suffix) for day in called_dates):
                    return False, f"uncalled_named_date:{d}_{named}"
        if wanted - called_dates:
            return False, f"uncalled_dates:{','.join(sorted(wanted - called_dates))}"
        if relevant == _SLOTS and re.search(r"\d:\d\d\s*[-–—]\s*\d{1,2}:", slot_reply_text):
            return False, "slot_range_forbidden"
        if relevant == _SLOTS and slot_times and not _slots_match(slot_reply_text, question, results(_SLOTS), now, masters):
            return False, "slots_mismatch_master_or_date"

    # Amounts, durations, balances and percentages must come from current tools.
    slot_counts = {"0", "1"}
    for obj in results(_SLOTS):
        if isinstance(obj, dict):
            for row in obj.get("masters", ()):
                if isinstance(row, dict) and isinstance(row.get("slots"), list):
                    slot_counts.add(str(len(row["slots"])))
    for obj in results({"get_my_bookings"}):
        if isinstance(obj, dict) and isinstance(obj.get("bookings"), list):
            slot_counts.add(str(len(obj["bookings"])))

    q_nums = ai._numbers_from_value(question)
    for match in ai._GROUNDING_SMALL_METRIC_RE.finditer(reply):
        value = ai._normalize_grounding_number(match["number"])
        if value == "5" and "%" in match[0] and "кэшб" in reply.lower():
            continue
        unit = match[0].casefold()
        if "минут" in unit or "час" in unit:
            mins = _pairwise_sums(_numbers(ai, results({"get_services"} | _SLOTS), {"minutes"}))
            if "час" in unit:
                permitted = set(q_nums)
                for v in mins:
                    try:
                        fv = float(v)
                        norm_h = ai._normalize_grounding_number(fv / 60)
                        if norm_h:
                            permitted.add(norm_h)
                        if fv >= 60:
                            permitted.add(str(int(fv // 60)))
                    except ValueError:
                        pass
            else:
                permitted = set(mins) | set(q_nums)
                for v in list(mins):
                    try:
                        fv = float(v)
                        if fv > 60 and fv % 60:
                            permitted.add(str(int(fv % 60)))
                    except ValueError:
                        pass
        elif "балл" in unit or "бонус" in unit:
            permitted = _numbers(ai, results({"check_loyalty_balance"}), {"price", "balance"})
        elif "%" in unit:
            permitted = _numbers(ai, results({"get_referral_link"}), {"discount_percent"})
        elif "₽" in unit or "руб" in unit:
            permitted = _pairwise_sums(_numbers(ai, results({"get_services"}), {"price", "price_min", "price_max"}))
            if "сертификат" in reply.casefold():
                permitted.update({"2000", "3000", "5000"})
        elif "мастер" in unit or "специалист" in unit or "барбер" in unit:
            permitted = {"5", str(len(masters or _master_names(ai.yclients)))} | ai._numbers_from_value(results(sources)) | q_nums
        elif "запис" in unit or "визит" in unit or "клиент" in unit:
            permitted = slot_counts | ai._numbers_from_value(results(sources)) | q_nums
        else:
            permitted = ai._numbers_from_value(results(sources)) | q_nums
        if value not in permitted:
            return False, f"unproven_metric:{match[0]}"

    if requirement and requirement.domain in {"service_catalog", "client_loyalty"}:
        verified_tools = [{"content": json.dumps(v)} for v in results(requirement.tools)]
        extra_context = f"{question} 2019 5%"
        if requirement.domain == "service_catalog":
            base_prices = _numbers(ai, results({"get_services"}), {"price", "price_min", "price_max", "minutes"})
            extra_context += " " + " ".join(sorted(_pairwise_sums(base_prices)))
        if not ai._grounded_numbers_match(reply, requirement, verified_tools, extra_context):
            return False, f"grounded_numbers_mismatch:{requirement.domain}"
    return True, "ok"


def _verified(ai, reply, question, facts, requirement, now, masters=()):
    """Validate the final answer only. Old messages and failed calls are never evidence."""
    ok, _reason = _verified_reason(ai, reply, question, facts, requirement, now, masters)
    return ok


def _retry_hint(reason: str, requirement) -> str:
    base = (
        "Сервер не смог сверить ответ (причина: " + reason + "). "
        "Используй только свежие факты, даты, цены и точные времена начала слотов (ЧЧ:ММ без диапазонов) "
        "из инструментов этого хода. Каждое время проверь у его мастера и на его дату. "
        "Если на нужную дату ещё не вызван инструмент get_available_slots или who_works — вызови его сейчас. "
        "Если же запрос клиента сформулирован неоднозначно или данных для точного утверждения не хватает — "
        "НЕ выдумывай цифры и времена, а просто задай клиенту один короткий вежливый уточняющий вопрос (без цифр и времён), заканчивающийся знаком «?». "
        "Помни: в «Мужской Эстетике» НЕТ топ-мастеров, топ-барберов и старших мастеров — у всех специалистов "
        "единый статус «Мужской мастер» и одинаковая цена на каждую услугу. "
        "Не сообщай о завершённом оформлении/отмене записи без подтверждения."
    )
    if requirement:
        base += " Обязательный инструмент: " + ", ".join(sorted(requirement.tools)) + "."
    return base


def run(ai, history, uid, max_tokens, disabled, mode):
    """Up to five native tool rounds and one targeted repair attempt with no unverified partial text."""
    fallback = ai._GroundingRequirement("unverified", frozenset()).fallback
    if not history or history[-1].get("role") != "user" or str(ai.yclients.company_id) != "503759":
        return fallback, None, None
    client = _private_client(ai, uid)
    role = ai._resolve_role(uid)
    if not mode:
        disabled = disabled | {"show_chat_widget"}
    tools = [tool for tool in ai._tools_for_openai(role, disabled, mode="client")
             if tool["function"]["name"] in ai._CLIENT_CHAT_TOOLS]
    schemas = {tool["function"]["name"]: tool["function"]["parameters"] for tool in tools}
    key = (uid, "app" if mode else "telegram")
    raw_user = ai._message_text(history[-1]).strip()
    with _LOCK:
        pending = _PENDING.pop(key, None)
    if raw_user.casefold() == _CONFIRM.casefold() or (pending is not None and _CONFIRM_RE.match(raw_user)):
        return _confirm(ai, uid, client, history, pending, schemas, mode)
    if pending is not None and _CANCEL_PENDING_RE.match(raw_user):
        return "Хорошо, не оформляю. Подскажите, если нужно подобрать другое время или услугу.", None, None
    now = datetime.now(MSK)
    wire, masters = _wire_history(ai, history, client, now)
    if wire[-1]["role"] != "user":
        return fallback, None, None
    question = wire[-1]["content"]
    requirement = ai._grounding_requirement(wire, role, "client", user_id=uid)
    facts, records = [], {}
    action = None
    max_rounds = 5
    rounds = 0
    retried = False
    t_started = time.monotonic()
    trace_meta = {"provider": llm_provider.provider(), "model": "", "effort": "", "fallback_used": False, "llm_ms": 0}
    while rounds <= max_rounds:
        allow_tools = tools if rounds < max_rounds else None
        assistant = llm_provider.complete(wire, allow_tools, role="client",
                                          model=None, max_tokens=max_tokens,
                                          timeout=22.0, trace_out=trace_meta)
        calls = assistant.get("tool_calls") or []
        if not calls:
            reply = ai._plain_chat_text(str(assistant.get("content") or "").strip())
            current = datetime.now(MSK)
            slot_results = [obj for name, obj in facts if name in _SLOTS and isinstance(obj, dict)]
            if slot_results:
                reply = client_availability.present(reply, question, slot_results, current, _master_forms, _slot_dates)
            ok, reason = _verified_reason(ai, reply, question, facts, requirement, current, masters)
            if ok:
                try:
                    import maya_traces
                    maya_traces.record(
                        surface="client",
                        provider=str(trace_meta.get("provider") or ""),
                        model=str(trace_meta.get("model") or ""),
                        fallback_used=bool(trace_meta.get("fallback_used")),
                        effort=str(trace_meta.get("effort") or ""),
                        rounds=rounds,
                        tools=[n for n, _ in facts],
                        latency_ms=round((time.monotonic() - t_started) * 1000),
                        llm_ms=int(trace_meta.get("llm_ms") or 0),
                        status="ok",
                    )
                except Exception:
                    pass
                return reply, None, action
            ai.logger.warning("client_agent unverified reason=%s rounds=%s retried=%s", reason, rounds, retried)
            if retried:
                break
            retried = True
            if rounds >= max_rounds:
                max_rounds += 1
            wire.append({"role": "user", "content": (
                "Ответьте на мой вопрос обычным текстом. Запрос данных выполните встроенным вызовом функции, "
                "не выводите параметры в чат." if _is_protocol(ai, reply) else
                _retry_hint(reason, requirement)
            )})
            continue
        if rounds == max_rounds or len(calls) > 8:
            break
        rounds += 1
        # Preserve DeepSeek reasoning_content and Gemini tool signatures unmodified.
        wire.append(assistant)
        prepared_calls = []
        for call in calls:
            fn, call_id = call.get("function") or {}, call.get("id")
            name = fn.get("name")
            if not call_id:
                return fallback, None, None
            if name not in schemas or not ai._authorize(ai._resolve_role(uid), name, mode="client"):
                ai.database.log_tool_call(uid, role, name, "deny", False, "rbac")
                return fallback, None, None
            prepared_calls.append((fn, call_id, name))

        can_parallel = len(prepared_calls) >= 2 and not any(n in _ACTIONS for _, _, n in prepared_calls)

        def _run_call(item):
            fn, call_id, name = item
            try:
                args = json.loads(fn.get("arguments") or "{}")
                schema = schemas[name]
                if (not isinstance(args, dict) or set(args) - set(schema.get("properties", {}))
                        or set(schema.get("required", [])) - set(args)):
                    raise ValueError
                if len(prepared_calls) > 1 and name in _ACTIONS:
                    return call_id, name, {"error": "Сначала уточни данные, затем предложи одно действие."}, None, None
                data, ui, terminal = _execute(ai, uid, client, key, name, args, call_id,
                                              history, disabled, records, masters)
                return call_id, name, data, ui, terminal
            except Exception as exc:
                ai.logger.warning("Ошибка клиентского инструмента %s (%s)", name, type(exc).__name__)
                return call_id, name, {"error": "Не удалось проверить запрос. Уточни параметры."}, None, None

        if can_parallel:
            with ThreadPoolExecutor(max_workers=min(4, len(prepared_calls))) as pool:
                call_results = list(pool.map(_run_call, prepared_calls))
        else:
            call_results = [_run_call(item) for item in prepared_calls]

        for call_id, name, data, ui, terminal in call_results:
            if terminal:
                return terminal, None, ui
            if ui:
                action = ui
            if data and not (isinstance(data, dict) and data.get("error")):
                facts.append((name, data))
            wire.append({"role": "tool", "tool_call_id": call_id,
                         "content": json.dumps(data, ensure_ascii=False)})
    return fallback, None, None

