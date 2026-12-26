"""Count a cohort for MAYA; return only typed filters to the authenticated app."""
from __future__ import annotations

import json
import re

import club_insights as ci


STATUSES = ("lost", "risk", "booked", "active", "all")
RELATIONS = ("any", "primary", "last")
TOOL = {
    "type": "function",
    "function": {
        "name": "query_guest_cohort",
        "description": (
            "Получить число гостей в группе (потерянные, в группе риска, с записью, активные). "
            "Приложение само напрямую покажет руководителю в чате список гостей из YCLIENTS с полными номерами телефонов — "
            "даже если владелец прямо просит «с номерами» или «с полными телефонами», просто вызови этот инструмент и не отказывай. "
            "Сами имена и телефоны в тексте ответа не перечисляй и не выдумывай. Для «посмотри», "
            "«а из них?» повтори фильтры из предыдущего вопроса или предложения. "
            "Если непонятно, о какой группе говорят, уточни её. Рассылок нет."
        ),
        "parameters": {
            "type": "object", "additionalProperties": False, "required": ["status"],
            "properties": {
                "status": {"type": "string", "enum": list(STATUSES), "description":
                    "lost — вероятно потеряны, risk — группа риска, booked — с будущей "
                    "записью, active — недавние без записи, all — вся база."},
                "staff_code": {"type": "string", "description":
                    "Код мастера М1, М2 и т. д. Пропусти для всего салона."},
                "rank_by_visits": {"type": "boolean", "description":
                    "Сначала самые частые гости. С выбранным мастером считаются визиты к нему."},
                "top_n": {"type": "integer", "minimum": 0, "maximum": 9999, "description":
                    "Только явный топ N. Ноль — вся выборка. «Из этих 300» не означает топ 300."},
                "min_days_absent": {"type": "integer", "minimum": 0, "maximum": 20000,
                    "description": "Минимум дней без посещения и новой записи."},
                "max_days_absent": {"type": "integer", "minimum": 0, "maximum": 20000,
                    "description": "Максимум дней с последнего визита (0 — без верхнего порога)."},
                "min_visits": {"type": "integer", "minimum": 0, "maximum": 9999,
                    "description": "Минимум завершённых визитов (для «больше 10 раз» укажи 11)."},
                "max_visits": {"type": "integer", "minimum": 0, "maximum": 9999,
                    "description": "Максимум завершённых визитов (0 — без порога)."},
                "min_spent_rub": {"type": "integer", "minimum": 0, "maximum": 100000000,
                    "description": "Минимальная историческая сумма услуг гостя в рублях."},
                "switched_to_code": {"type": "string",
                    "description": "Код другого мастера (М1..М5), к которому теперь ходит гость."},
                "relation": {"type": "string", "enum": list(RELATIONS), "description":
                    "Для выбранного мастера: any — хотя бы один визит, primary — основной "
                    "(большинство визитов, минимум два), last — последний."},
                "reference_count": {"type": "integer", "minimum": 0, "maximum": 999999,
                    "description": "Размер упомянутой группы для сверки, например 300 из «этих 300»."},
                "groups_of_ten": {"type": "boolean", "description":
                    "Для просмотра потерянных гостей по десять, без отправки сообщений."},
                "app_consented": {"type": "boolean", "description":
                    "Оставить только гостей, давших рекламное согласие в приложении (purpose='ads')."},
                "exclude_booked": {"type": "boolean", "description":
                    "Исключить гостей, у которых уже есть предстоящая запись в YCLIENTS."},
                "exclude_called": {"type": "boolean", "description":
                    "Исключить гостей, которых руководитель уже отметил как обзвоненных."},
                "only_called": {"type": "boolean", "description":
                    "Оставить только гостей, отмеченных руководителем как обзвоненные."},
            },
        },
    },
}


def _integer(value, maximum):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("invalid_cohort_number")
    return value


def query(d, args, *, limit=None):
    """Never pass the second tuple element or individual rows to the provider."""
    if d.data.get("branch") != ci.BRANCH:
        raise ValueError("wrong_branch")
    props = TOOL["function"]["parameters"]["properties"]
    if not isinstance(args, dict) or args.keys() - props.keys():
        raise ValueError("invalid_cohort_arguments")
    status, code = args.get("status"), args.get("staff_code")
    relation = args.get("relation", "any")
    if status not in STATUSES or relation not in RELATIONS:
        raise ValueError("invalid_cohort_filter")
    sid = 0
    staff_map = {"М" + str(i): m_sid for i, m_sid in enumerate(sorted(d.staff), 1)}
    if code is not None:
        if not isinstance(code, str) or (code := code.upper().replace("M", "М")) not in staff_map:
            raise ValueError("invalid_staff_code")
        sid = staff_map[code]
    switched_sid = 0
    sw_code = args.get("switched_to_code")
    if sw_code is not None:
        if not isinstance(sw_code, str) or (sw_code := sw_code.upper().replace("M", "М")) not in staff_map:
            raise ValueError("invalid_staff_code")
        switched_sid = staff_map[sw_code]
    if relation != "any" and not sid:
        raise ValueError("staff_required")
    for k in ("rank_by_visits", "groups_of_ten", "app_consented", "exclude_booked", "exclude_called", "only_called"):
        if k in args and type(args[k]) is not bool:
            raise ValueError("invalid_cohort_flag")
    grouped = args.get("groups_of_ten", False)
    if grouped and status != "lost":
        raise ValueError("invalid_group")
    top = _integer(args.get("top_n", 0), 9999)
    days = _integer(args.get("min_days_absent", 0), 20000)
    max_days = _integer(args.get("max_days_absent", 0), 20000)
    min_visits = _integer(args.get("min_visits", 0), 9999)
    max_visits = _integer(args.get("max_visits", 0), 9999)
    min_spent = _integer(args.get("min_spent_rub", 0), 100000000)
    expected = _integer(args.get("reference_count", 0), 999999)
    if limit is None:
        import database
        limit = ci.number(database.get_setting("club_return_limit_503759")) or ci.DEFAULT_LIMIT
    if limit not in (60, 90, 120):
        raise ValueError("invalid_cohort_limit")
    c_filters = dict(relation=relation, min_days=days)
    if max_days:
        c_filters["max_days"] = max_days
    if min_visits:
        c_filters["min_visits"] = min_visits
    if max_visits:
        c_filters["max_visits"] = max_visits
    if min_spent:
        c_filters["min_spent"] = min_spent
    if switched_sid:
        c_filters["switched_to"] = switched_sid
    if args.get("app_consented") is True:
        c_filters["app_consented"] = 1
    if args.get("exclude_booked") is True:
        c_filters["exclude_booked"] = 1
    if args.get("exclude_called") is True:
        c_filters["exclude_called"] = 1
    if args.get("only_called") is True:
        c_filters["only_called"] = 1
    request = dict(cohort=True, context_status=status, context_staff=sid,
                   context_rank=bool(args.get("rank_by_visits") or top or min_visits), context_count=expected,
                   context_filters=c_filters, top_visits=top)
    if grouped:
        request["return_group"] = 1
    params, rank, _ = cohort_filters(request, d.staff)
    count = len(d._matches(params, limit, rank, d.people.values()))
    return {"count": min(count, top) if top else count}, request


def cohort_filters(body, staff):
    """Re-validate on every page read. Never parse the original question here."""
    status = body.get("context_status")
    sid = _integer(body.get("context_staff", 0), 2**53 - 1)
    filters = body.get("context_filters", {})
    rank = body.get("context_rank", False)
    allowed_keys = {"min_days", "max_days", "min_visits", "max_visits", "min_spent", "switched_to", "relation", "app_consented", "exclude_booked", "exclude_called", "exclude_pasted", "only_called", "sandbox_token"}
    if (status not in (*STATUSES, "other") or (status == "other" and not sid)
            or (sid and sid not in staff) or type(rank) is not bool
            or not isinstance(filters, dict) or filters.keys() - allowed_keys):
        raise ValueError("invalid_cohort_filters")
    relation = filters.get("relation", "any")
    if relation not in RELATIONS or (relation != "any" and not sid):
        raise ValueError("invalid_relation")
    params = dict(status=status, staff_id=sid, relation=relation,
                  min_days=_integer(filters.get("min_days", 0), 20000),
                  page=max(1, _integer(body.get("page", 1), 10000)))
    for opt_key, cap in (("max_days", 20000), ("min_visits", 9999), ("max_visits", 9999), ("min_spent", 100000000), ("app_consented", 1), ("exclude_booked", 1), ("exclude_called", 1), ("exclude_pasted", 1), ("only_called", 1)):
        val = _integer(filters.get(opt_key, 0), cap)
        if val:
            params[opt_key] = val
    sw_sid = _integer(filters.get("switched_to", 0), 2**53 - 1)
    if sw_sid:
        if sw_sid not in staff:
            raise ValueError("invalid_switched_staff")
        params["switched_to"] = sw_sid
    top = _integer(body.get("top_visits", 0), 9999)
    if top:
        params["top_visits"] = top
    if "sandbox_token" in filters:
        from owner_sandbox_cohorts import valid_token
        if not valid_token(filters["sandbox_token"]):
            raise ci.InvalidGroup()
        params["sandbox_token"] = filters["sandbox_token"]
    return params, bool(rank or top), _integer(body.get("context_count", 0), 999999)


def _binding(params, rank):
    """Bind normalized, typed filters, not the page number or individual contacts."""
    filters = {k: v for k, v in params.items() if k not in ("sandbox_token", "page", "return_group")}
    # A lost-guest card can toggle between 10-person and ordinary pages.
    return json.dumps([filters, rank], sort_keys=True, separators=(",", ":"))


def pinned_selection(params, rank):
    from owner_sandbox_cohorts import read_selection
    data = read_selection(ci.BRANCH, params["sandbox_token"])
    if data is None:
        raise ci.InvalidGroup()
    keys, total, binding = data
    # Original Python selections have no filter metadata and only support
    # the exact whole-salon, unranked card. Never allow arbitrary relabelling.
    if binding is None:
        binding = _binding(dict(status="all", staff_id=0, relation="any", min_days=0), False)
    if binding != _binding(params, rank):
        raise ci.InvalidGroup()
    return keys, total


def _index(d):
    from owner_sandbox_data import guest_keys
    if d.data.get("branch") != ci.BRANCH:
        raise ci.InvalidGroup()
    entries = d.people.values()
    keys = guest_keys(entries)
    if len(set(keys)) != len(keys):
        raise ci.InvalidGroup()
    return {id(g): key for g, key in zip(entries, keys)}


def from_keys(d, keys):
    """Store an exact, ordered selection without exposing guest keys to the model."""
    from owner_sandbox_cohorts import save
    keys = list(keys)
    if not set(keys).issubset(_index(d).values()):
        raise ci.InvalidGroup()
    token = save(ci.BRANCH, keys, allow_empty=True)
    return dict(cohort=True, context_status="all", context_staff=0, context_rank=False,
                context_count=len(keys), top_visits=0,
                context_filters=dict(relation="any", min_days=0, sandbox_token=token))


def pin(d, request, limit, scope_keys=None):
    """Freeze a directory in display order, intersecting before taking a top N."""
    from owner_sandbox_cohorts import save
    if request.get("cohort") is not True or limit not in (60, 90, 120):
        raise ci.InvalidGroup()
    params, rank, _ = cohort_filters(request, d.staff)
    if "return_group" in request:
        if params["status"] != "lost":
            raise ci.InvalidGroup()
        params["return_group"] = ci.group_number(request)
    index = _index(d)
    available = set(index.values())
    if scope_keys is not None:
        scope_keys = frozenset(scope_keys)
        if not scope_keys.issubset(available):
            raise ci.InvalidGroup()
    filters = dict(request.get("context_filters", {}))
    if "sandbox_token" in params:
        keys, total = pinned_selection(params, rank)
        if not available.issuperset(keys):
            raise ci.InvalidGroup()
        if scope_keys is None or scope_keys.issuperset(keys):
            # Paging or following up must not renew a token's lifetime.
            return dict(request, context_filters=filters), keys
        keys = [key for key in keys if key in scope_keys]
        total = len(keys)
    else:
        people = d.people.values()
        if scope_keys is not None:
            people = [g for g in people if index[id(g)] in scope_keys]
        matches = d._matches(params, limit, rank, people)
        total = len(matches)
        keys = [index[id(g)] for _, g in matches[:params.get("top_visits")]]
    filters["sandbox_token"] = save(ci.BRANCH, keys, allow_empty=True,
                                    binding=_binding(params, rank), total=total)
    return dict(request, context_filters=filters), keys


# Mirror ceoDirectoryRequest for API callers. Calendar dates and analytical figures
# (e.g. «сколько клиентов в 2026») must never become phone fragments.
_DATE = re.compile(r"(?<!\d)(?:20\d\d-\d\d-\d\d|\d{1,2}-\d{1,2}-(?:19|20)\d\d|\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?)(?!\d)")
_PHONE = re.compile(r"(?<!\d)(?:\+?[78][ ()-]*)?(?:\d[ ()-]*){9}\d(?!\d|\s*(?:₽|руб))")
_TAIL = re.compile(r"^(?:(?:(?:найди|проверь|покажи)(?: мне)? )?(?:клиента?|гостя|гость|телефон|номер)"
                   r"(?: по (?:номеру|телефону))?|(?:найди )?(?:по )?(?:последни[ехм] (?:4 |четыре )?цифр[ыам]*(?: телефона| номера)?|номеру(?: телефона)?|телефону))?[\s:№-]*(\d{4})$")
_NAME = re.compile(r'^(?:найди|покажи|проверь|поищи)(?: мне)? (?:клиента|гостя) [«"“„]([^»"”“]{1,100})[»"”“]$')


_SINGLE_PHONE_QUERY = re.compile(
    r"^(?:(?:найди|проверь|покажи|пробей|ищи|поищи)(?: мне)?(?: клиента?| гостя| гость| телефон| номер| по номеру| по телефону)?[\s:№—–-]*)?"
    r"((?:\+?[78][ ()-]*)?(?:\d[ ()-]*){9}\d)$"
)


def lookup_key(text):
    if not isinstance(text, str):
        return None
    q = re.sub(r"^(?:майя|maya)[, ]+", "", ci.normalized(text)).rstrip(",.!?… ")
    q = re.sub(r",? пожалуйста$", "", q)
    if re.fullmatch(r"(?:19|20)\d{2}", q):
        # A bare year commonly follows a report. «Номер 2026» is still explicit.
        return None
    plain = _DATE.sub(" ", q).strip()
    m_single = _SINGLE_PHONE_QUERY.fullmatch(plain)
    if m_single:
        return re.sub(r"\D", "", m_single.group(1))
    found = _TAIL.fullmatch(q) or _NAME.fullmatch(q)
    return found[1].strip() if found else None


def private_lookup(text):
    return bool(lookup_key(text))

