"""Universal YCLIENTS CRM reader & owner-confirmed mutation engine for MAYA CEO (salon 503759)."""
from __future__ import annotations

import json
import logging
import re
from datetime import date as _date_cls
from typing import Any

import requests

log = logging.getLogger(__name__)

COMPANY_ID = "503759"
DEFAULT_MASTER_POSITION_ID = 171257
DEFAULT_ADMIN_POSITION_ID = 171256
ADMIN_STAFF_ID = 6047940
UNIFIED_MASTER_TITLE = "Мужской мастер"

# Server-side PII vault placeholders so owner can pass phone/email/new-staff-name
# in YCLIENTS admin commands without sending raw PII to the external LLM.
_ADMIN_INTENT_RE = re.compile(
    r"(?i)\b(?:yclients|услуг\w*|прайс\w*|цен[ауые]\w*|категори\w*|сотрудник\w*|мастер\w*|админ\w*|"
    r"найм\w*|наня\w*|приня\w*|оформ\w*|увол\w*|восстанов\w*|скро[ййте]|скрыт\w*|удал\w*|добав\w*|"
    r"созд\w*|измен\w*|поменя\w*|обнов\w*|настро\w*|заполн\w*|впиш\w*|постав\w*|переимен\w*|"
    r"запиш\w*|запис\w*|отмен\w*|перенес\w*|"
    r"товар\w*|склад\w*|касс\w*|должност\w*|специализаци\w*|график\w*|смен[ауые]\w*|филиал\w*|компан\w*)\b"
)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+7|8)[\s().-]*\d{3}[\s().-]*\d{3}[\s().-]*\d{2}[\s().-]*\d{2}(?!\d)")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_QUOTED_NAME_RE = re.compile(r"[«\"]((?-i:[А-ЯЁ][а-яё-]{1,})(?:\s+(?-i:[А-ЯЁ][а-яё-]{1,})){0,2})[»\"]")
_SECRET_KEY_RE = re.compile(r"(?i)token|secret|password|api_key|apikey|authorization|cookie|hash")


_ADMIN_MUTATION_VERB_RE = re.compile(
    r"(?i)\b(?:yclients|найм\w*|наня\w*|приня\w*|оформ\w*|увол\w*|восстанов\w*|скро[ййте]|скрыт\w*|удал\w*|добав\w*|"
    r"созд\w*|измен\w*|поменя\w*|обнов\w*|настро\w*|заполн\w*|впиш\w*|постав\w*|переимен\w*|"
    r"запиш\w*|запис\w*|отмен\w*|перенес\w*)\b"
)


def has_admin_mutation_intent(question: str) -> bool:
    if not isinstance(question, str) or not question.strip():
        return False
    if re.search(r"(?i)^\s*(?:найди|покажи|проверь|поищи)\s+(?:мне\s+)?(?:гост|клиент)", question):
        return False
    return bool(_ADMIN_MUTATION_VERB_RE.search(question))


def vault_admin_inputs(question: str) -> tuple[str, dict[str, str]]:
    """Replace phone/email/quoted-new-staff-name with safe placeholders before scrubbing for LLM."""
    if not has_admin_mutation_intent(question):
        return question, {}
    vault: dict[str, str] = {}
    out = question

    def _put(prefix: str, val: str) -> str:
        idx = sum(1 for k in vault if k.startswith(prefix)) + 1
        token = f"{prefix}_{idx}"
        vault[token] = val.strip()
        return token

    out = _EMAIL_RE.sub(lambda m: _put("ПЕРЕМЕННАЯ_ПОЧТА", m.group(0)), out)
    out = _PHONE_RE.sub(lambda m: _put("ПЕРЕМЕННАЯ_ТЕЛЕФОН", m.group(0)), out)
    out = _QUOTED_NAME_RE.sub(lambda m: _put("ПЕРЕМЕННАЯ_ИМЯ", m.group(1)), out)
    return out, vault


def _restore_vault(obj: Any, vault: dict[str, str]) -> Any:
    if not vault:
        return obj
    if isinstance(obj, str):
        res = obj
        for token, real_val in vault.items():
            if token in res:
                res = res.replace(token, real_val)
        return res
    if isinstance(obj, dict):
        return {k: _restore_vault(v, vault) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_restore_vault(v, vault) for v in obj]
    return obj


def _validate_endpoint(endpoint: str) -> tuple[str, bool]:
    """Validate and normalize a YCLIENTS API path, strictly locked to company 503759.
    Returns (clean_path, is_v2_url)."""
    raw = str(endpoint or "").strip().lstrip("/")
    raw = raw.replace("{company_id}", COMPANY_ID).replace("{salon_id}", COMPANY_ID)
    if raw.startswith("api/v1/"):
        raw = raw[len("api/v1/"):]
    is_v2 = False
    if raw.startswith("api/v2/"):
        raw = raw[len("api/v2/"):]
        is_v2 = True
    elif raw.startswith("v2/"):
        raw = raw[len("v2/"):]
        is_v2 = True
    if (
        not raw
        or len(raw) > 220
        or ".." in raw
        or "://" in raw
        or any(ch in raw for ch in ("?", "#", "@", " ", "\t", "\n", "\r", "\\"))
        or not re.fullmatch(r"[A-Za-z0-9_/-]+", raw)
    ):
        raise ValueError("Некорректный путь YCLIENTS API. Укажи относительный путь для филиала 503759 без query-строки.")
    segments = [seg for seg in raw.split("/") if seg]
    if COMPANY_ID not in segments:
        raise ValueError("Доступ разрешён только к ресурсам нашего филиала 503759.")
    return "/".join(segments), is_v2


def _yc_request(yc, method: str, endpoint: str, *, params: dict | None = None, json_body: Any = None, timeout: int = 18) -> Any:
    clean_ep, is_v2 = _validate_endpoint(endpoint)
    base = str(yc.base_url or "https://api.yclients.com/api/v1").rstrip("/")
    if is_v2:
        base = re.sub(r"/api/v1$", "/api/v2", base)
    url = f"{base}/{clean_ep}"
    resp = requests.request(
        method.upper(),
        url,
        headers=yc.headers,
        params=params,
        json=json_body,
        timeout=timeout,
    )
    if resp.status_code >= 400:
        detail = ""
        try:
            err_json = resp.json()
            meta = err_json.get("meta") or {}
            detail = str(meta.get("message") or err_json.get("message") or err_json.get("errors") or "")[:240]
        except Exception:
            detail = (resp.text or "")[:200]
        raise RuntimeError(f"YCLIENTS HTTP {resp.status_code}: {detail or 'ошибка запроса'}")
    if resp.status_code == 204 or not (resp.text or "").strip():
        return {"success": True}
    return resp.json()


def _invalidate_yc_caches() -> None:
    try:
        import yclients as yc_mod
        yc_mod._cache.clear()
        with yc_mod._sched_lock:
            yc_mod._sched_cache.clear()
            for k in list(yc_mod._sched_versions):
                yc_mod._sched_versions[k] = yc_mod._sched_versions.get(k, 0) + 1
        if hasattr(yc_mod, "_day_records_cache"):
            yc_mod._day_records_cache.clear()
    except Exception as exc:
        log.warning("YCLIENTS cache clear warning: %s", type(exc).__name__)


def _staff_Maps(labels: dict[int, str]) -> tuple[dict[int, str], dict[str, int]]:
    id_to_code = {int(sid): str(code) for sid, code in (labels or {}).items()}
    id_to_code.setdefault(ADMIN_STAFF_ID, "А1")
    code_to_id = {v.upper().replace("M", "М").replace("A", "А"): k for k, v in id_to_code.items()}
    return id_to_code, code_to_id


def _resolve_staff_id(staff_code: str | None, staff_id: int | None, code_to_id: dict[str, int]) -> int:
    if isinstance(staff_id, int) and staff_id > 0:
        return staff_id
    if isinstance(staff_code, str) and staff_code.strip():
        norm = staff_code.strip().upper().replace("M", "М").replace("A", "А")
        if norm in code_to_id:
            return code_to_id[norm]
        if norm.isdigit():
            return int(norm)
    raise ValueError("Укажи код сотрудника (М1..М5, А1) или числовой staff_id из YCLIENTS.")


def _sanitize_for_llm(obj: Any, id_to_code: dict[int, str], *, depth: int = 0) -> Any:
    """Strip PII (phones, emails, tokens, guest names, URLs) before returning YCLIENTS data to LLM."""
    if depth > 7:
        return "…"
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, str):
        s = obj
        s = _EMAIL_RE.sub("[email-скрыт]", s)
        s = _PHONE_RE.sub("[телефон-скрыт]", s)
        s = re.sub(r"https?://\S+", "[url]", s)
        if len(s) > 420:
            s = s[:420] + "…"
        return s
    if isinstance(obj, list):
        limit = 60 if depth <= 2 else 25
        return [_sanitize_for_llm(item, id_to_code, depth=depth + 1) for item in obj[:limit]]
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        is_staff_obj = ("fired" in obj or "specialization" in obj) and isinstance(obj.get("id"), int)
        is_client_obj = ("phone" in obj and ("visits" in obj or "spent" in obj or "importance_id" in obj))
        sid = obj.get("id") if isinstance(obj.get("id"), int) else None
        for k, v in obj.items():
            kl = str(k).lower()
            if _SECRET_KEY_RE.search(kl):
                continue
            if kl in ("phone", "phones", "email", "emails", "user", "avatar", "avatar_big", "image_group", "logo", "client"):
                if kl in ("phone", "email") and isinstance(v, str) and v.strip():
                    out[f"has_{kl}"] = True
                continue
            if is_client_obj and kl in ("name", "surname", "patronymic", "display_name", "card"):
                continue
            if is_staff_obj and kl == "name":
                if sid in id_to_code:
                    out["staff_code"] = id_to_code[sid]
                else:
                    out["staff_label"] = f"Сотрудник #{sid}" + (" (уволен)" if obj.get("fired") or obj.get("is_fired") else "")
                continue
            out[k] = _sanitize_for_llm(v, id_to_code, depth=depth + 1)
        if sid in id_to_code and "staff_code" not in out:
            out["staff_code"] = id_to_code[sid]
        return out
    return str(obj)[:200]


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "yclients_admin_read",
            "description": (
                "Прочитать любые настройки, справочники и карточки YCLIENTS филиала 503759 напрямую через API: "
                "всех сотрудников (активных, скрытых и уволенных), должности, полный каталог услуг с ID/ценами/длительностью/категориями, "
                "категории услуг, товары, склады, кассы/счета, график смен, карточку компании или любой другой GET-путь YCLIENTS API."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["section"],
                "properties": {
                    "section": {
                        "type": "string",
                        "enum": [
                            "staff",
                            "staff_detail",
                            "positions",
                            "services",
                            "service_detail",
                            "service_categories",
                            "goods",
                            "storages",
                            "accounts",
                            "company",
                            "schedule",
                            "raw_get",
                        ],
                    },
                    "entity_id": {"type": "integer", "minimum": 1, "maximum": 999999999},
                    "staff_code": {"type": "string", "maxLength": 12},
                    "include_fired": {"type": "boolean"},
                    "start_date": {"type": "string", "maxLength": 10},
                    "end_date": {"type": "string", "maxLength": 10},
                    "endpoint": {"type": "string", "maxLength": 200},
                    "params_json": {"type": "string", "maxLength": 1000},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "yclients_propose_change",
            "description": (
                "Подготовить любое изменение, создание/отмену записи в расписании, настройку, смену цен, найм/увольнение сотрудника, редактирование графика, "
                "товаров, категорий, данных филиала или произвольный POST/PUT/PATCH/DELETE вызов YCLIENTS API для подтверждения руководителем одной кнопкой в чате. "
                "Помни: в «Мужской Эстетике» нет топ-барберов и старших барберов — у всех мастеров единый статус «Мужской мастер» и одинаковая цена на каждую услугу."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["operation"],
                "properties": {
                    "operation": {
                        "type": "string",
                        "enum": [
                            "create_record",
                            "cancel_record",
                            "update_service",
                            "batch_update_services",
                            "create_service",
                            "delete_service",
                            "create_service_category",
                            "update_service_category",
                            "delete_service_category",
                            "hire_staff",
                            "update_staff",
                            "fire_staff",
                            "restore_staff",
                            "delete_staff",
                            "set_staff_schedule",
                            "update_company",
                            "create_good",
                            "update_good",
                            "delete_good",
                            "raw_api",
                        ],
                    },
                    "record_id": {"type": "integer", "minimum": 1, "maximum": 999999999},
                    "record_date": {"type": "string", "maxLength": 10, "description": "Дата записи YYYY-MM-DD (по умолчанию сегодня по МСК)"},
                    "record_time": {"type": "string", "maxLength": 5, "description": "Время записи HH:MM по МСК"},
                    "client_name": {"type": "string", "maxLength": 120, "description": "Имя клиента или маркер ПЕРЕМЕННАЯ_ИМЯ_1; если владелец просит записать себя — оставь пустым"},
                    "service_id": {"type": "integer", "minimum": 1, "maximum": 999999999},
                    "category_id": {"type": "integer", "minimum": 1, "maximum": 999999999},
                    "staff_id": {"type": "integer", "minimum": 1, "maximum": 999999999},
                    "staff_code": {"type": "string", "maxLength": 80, "description": "Код сотрудника (М1..М5, А1), список через запятую или ALL для всех мастеров"},
                    "apply_to_all_masters": {"type": "boolean", "description": "true — применить сразу ко всем активным мужским мастерам одним действием"},
                    "good_id": {"type": "integer", "minimum": 1, "maximum": 999999999},
                    "position_id": {"type": "integer", "minimum": 1, "maximum": 999999999},
                    "role_kind": {"type": "string", "enum": ["master", "admin"]},
                    "title_match": {"type": "string", "maxLength": 140},
                    "new_title": {"type": "string", "maxLength": 140},
                    "booking_title": {"type": "string", "maxLength": 140},
                    "staff_name": {"type": "string", "maxLength": 120},
                    "specialization": {"type": "string", "maxLength": 120},
                    "phone": {"type": "string", "maxLength": 60},
                    "email": {"type": "string", "maxLength": 120},
                    "information": {"type": "string", "maxLength": 1000},
                    "comment": {"type": "string", "maxLength": 1000},
                    "dismissal_reason": {"type": "string", "maxLength": 240},
                    "price_rub": {"type": "integer", "minimum": 0, "maximum": 500000},
                    "cost_rub": {"type": "integer", "minimum": 0, "maximum": 500000},
                    "duration_minutes": {"type": "integer", "minimum": 5, "maximum": 480},
                    "weight": {"type": "integer", "minimum": 0, "maximum": 10000},
                    "seance_step": {"type": "integer", "minimum": 300, "maximum": 7200},
                    "active": {"type": "boolean"},
                    "is_online": {"type": "boolean"},
                    "hidden": {"type": "boolean"},
                    "is_bookable": {"type": "boolean"},
                    "attach_all_services": {"type": "boolean"},
                    "dates": {
                        "type": "array",
                        "items": {"type": "string", "maxLength": 10},
                    },
                    "is_working": {"type": "boolean"},
                    "hours_from": {"type": "string", "maxLength": 5},
                    "hours_to": {"type": "string", "maxLength": 5},
                    "public_title": {"type": "string", "maxLength": 140},
                    "short_descr": {"type": "string", "maxLength": 1000},
                    "address": {"type": "string", "maxLength": 240},
                    "updates_json": {"type": "string", "maxLength": 2400},
                    "extra_json": {"type": "string", "maxLength": 2400},
                    "http_method": {"type": "string", "enum": ["POST", "PUT", "PATCH", "DELETE"]},
                    "endpoint": {"type": "string", "maxLength": 200},
                    "merge_get_endpoint": {"type": "string", "maxLength": 200},
                    "payload_json": {"type": "string", "maxLength": 2600},
                    "summary_ru": {"type": "string", "maxLength": 280},
                },
            },
        },
    },
]


def read_resource(yc, labels: dict[int, str], args: dict[str, Any]) -> dict[str, Any]:
    if str(getattr(yc, "company_id", "")) != COMPANY_ID:
        raise ValueError("Недоступный филиал.")
    id_to_code, code_to_id = _staff_Maps(labels)
    sec = args["section"]

    if sec == "staff":
        include_fired = bool(args.get("include_fired", True))
        raw = _yc_request(yc, "GET", f"company/{COMPANY_ID}/staff").get("data") or []
        rows = []
        for s in raw:
            if not isinstance(s, dict):
                continue
            fired = bool(s.get("fired") or s.get("is_fired"))
            if fired and not include_fired:
                continue
            sid = s.get("id")
            pos = s.get("position") if isinstance(s.get("position"), dict) else {}
            entry: dict[str, Any] = {
                "staff_id": sid,
                "fired": fired,
                "hidden": bool(s.get("hidden")),
                "is_bookable": bool(s.get("is_bookable", not s.get("hidden"))),
                "crm_specialization": str(s.get("specialization") or ""),
                "position_id": pos.get("id"),
                "position_title": str(pos.get("title") or ""),
                "weight": s.get("weight", 0),
                "has_future_records": bool(s.get("has_future_records")),
            }
            if sid in id_to_code:
                entry["staff_code"] = id_to_code[sid]
            else:
                entry["staff_label"] = f"Сотрудник #{sid}" + (" (уволен)" if fired else "")
            rows.append(entry)
        return {
            "company_id": int(COMPANY_ID),
            "salon_policy": "В «Мужской Эстетике» у всех активных мастеров единый статус «Мужской мастер» и одинаковая цена на все услуги.",
            "staff_count": len(rows),
            "active_count": sum(1 for r in rows if not r["fired"]),
            "fired_count": sum(1 for r in rows if r["fired"]),
            "staff": rows,
        }

    if sec == "staff_detail":
        sid = _resolve_staff_id(args.get("staff_code"), args.get("entity_id"), code_to_id)
        raw = _yc_request(yc, "GET", f"company/{COMPANY_ID}/staff/{sid}").get("data") or {}
        return {"staff_id": sid, "staff": _sanitize_for_llm(raw, id_to_code)}

    if sec == "positions":
        raw = _yc_request(yc, "GET", f"company/{COMPANY_ID}/staff/positions").get("data") or []
        return {"positions": _sanitize_for_llm(raw, id_to_code)}

    if sec == "services":
        raw = _yc_request(yc, "GET", f"company/{COMPANY_ID}/services").get("data") or []
        cats = _yc_request(yc, "GET", f"service_categories/{COMPANY_ID}").get("data") or []
        cat_map = {c.get("id"): c.get("title") for c in cats if isinstance(c, dict)}
        items = []
        for s in raw:
            if not isinstance(s, dict):
                continue
            dur_sec = int(s.get("duration") or s.get("seance_length") or 0)
            st_list = [
                id_to_code.get(st.get("id"), f"#{st.get('id')}")
                for st in (s.get("staff") or [])
                if isinstance(st, dict) and st.get("id") in id_to_code
            ]
            items.append({
                "service_id": s.get("id"),
                "title": s.get("title"),
                "category_id": s.get("category_id"),
                "category_title": cat_map.get(s.get("category_id"), ""),
                "price_min": s.get("price_min"),
                "price_max": s.get("price_max"),
                "duration_minutes": round(dur_sec / 60) if dur_sec else 0,
                "active": bool(s.get("active", 1)),
                "is_online": bool(s.get("is_online", True)),
                "weight": s.get("weight", 0),
                "active_masters": st_list,
                "comment": str(s.get("comment") or "")[:180],
            })
        return {
            "services_count": len(items),
            "uniform_pricing_rule": "Цены едины и одинаковы для всех мужских мастеров.",
            "categories": [{"category_id": c.get("id"), "title": c.get("title"), "weight": c.get("weight", 0)} for c in cats if isinstance(c, dict)],
            "services": items,
        }

    if sec == "service_detail":
        svid = int(args.get("entity_id") or 0)
        if svid <= 0:
            raise ValueError("Передай entity_id (ID услуги из YCLIENTS).")
        base_sv = _yc_request(yc, "GET", f"services/{COMPANY_ID}/{svid}").get("data") or {}
        ext_sv = _yc_request(yc, "GET", f"company/{COMPANY_ID}/services/{svid}").get("data") or {}
        merged = {**base_sv, **ext_sv}
        return {"service_id": svid, "service": _sanitize_for_llm(merged, id_to_code)}

    if sec == "service_categories":
        cats = _yc_request(yc, "GET", f"service_categories/{COMPANY_ID}").get("data") or []
        return {"categories": _sanitize_for_llm(cats, id_to_code)}

    if sec == "goods":
        goods = _yc_request(yc, "GET", f"goods/{COMPANY_ID}").get("data") or []
        return {"goods_count": len(goods) if isinstance(goods, list) else 0, "goods": _sanitize_for_llm(goods, id_to_code)}

    if sec == "storages":
        st = _yc_request(yc, "GET", f"storages/{COMPANY_ID}").get("data") or []
        return {"storages": _sanitize_for_llm(st, id_to_code)}

    if sec == "accounts":
        acc = _yc_request(yc, "GET", f"accounts/{COMPANY_ID}").get("data") or []
        return {"accounts": _sanitize_for_llm(acc, id_to_code)}

    if sec == "company":
        comp = _yc_request(yc, "GET", f"company/{COMPANY_ID}").get("data") or {}
        keep = {
            k: comp.get(k)
            for k in (
                "id", "title", "public_title", "short_descr", "city", "address",
                "coordinate_lat", "coordinate_lon", "schedule", "active",
                "business_type_id", "print_bill_on", "auto_pay_account_id",
            )
            if k in comp
        }
        return {"company": _sanitize_for_llm(keep, id_to_code)}

    if sec == "schedule":
        sid = _resolve_staff_id(args.get("staff_code"), args.get("entity_id"), code_to_id)
        d_from = str(args.get("start_date") or _date_cls.today().isoformat())
        d_to = str(args.get("end_date") or d_from)
        _date_cls.fromisoformat(d_from)
        _date_cls.fromisoformat(d_to)
        sched = yc.get_staff_schedule(sid, d_from, d_to, fresh=True)
        return {
            "staff_id": sid,
            "staff_code": id_to_code.get(sid, f"#{sid}"),
            "start_date": d_from,
            "end_date": d_to,
            "schedule": sched,
        }

    if sec == "raw_get":
        ep = str(args.get("endpoint") or "").strip()
        if not ep:
            raise ValueError("Для raw_get укажи endpoint (например, company/503759/services).")
        params = json.loads(args["params_json"]) if args.get("params_json") else None
        if params is not None and not isinstance(params, dict):
            raise ValueError("params_json должен быть JSON-объектом.")
        data = _yc_request(yc, "GET", ep, params=params)
        return {"endpoint": ep, "result": _sanitize_for_llm(data, id_to_code)}

    raise ValueError(f"Неизвестный раздел: {sec}")


def _find_service_by_id_or_title(yc, service_id: int | None, title_match: str | None) -> dict[str, Any]:
    if isinstance(service_id, int) and service_id > 0:
        return _yc_request(yc, "GET", f"services/{COMPANY_ID}/{service_id}").get("data") or {}
    needle = str(title_match or "").strip().lower()
    if not needle:
        raise ValueError("Укажи service_id или название услуги title_match.")
    all_sv = _yc_request(yc, "GET", f"company/{COMPANY_ID}/services").get("data") or []
    exact = [s for s in all_sv if isinstance(s, dict) and str(s.get("title") or "").strip().lower() == needle]
    if len(exact) == 1:
        return _yc_request(yc, "GET", f"services/{COMPANY_ID}/{exact[0]['id']}").get("data") or exact[0]
    partial = [s for s in all_sv if isinstance(s, dict) and needle in str(s.get("title") or "").strip().lower()]
    if len(partial) == 1:
        return _yc_request(yc, "GET", f"services/{COMPANY_ID}/{partial[0]['id']}").get("data") or partial[0]
    if len(partial) > 1:
        names = ", ".join(f"«{s.get('title')}» (#{s.get('id')})" for s in partial[:6])
        raise ValueError(f"Найдено несколько услуг: {names}. Уточни конкретный service_id.")
    raise ValueError(f"Услуга «{title_match}» не найдена в YCLIENTS.")


def prepare_change(
    yc,
    labels: dict[int, str],
    args: dict[str, Any],
    *,
    vault: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build a server-verified YCLIENTS mutation plan WITHOUT executing it yet.
    Returns (llm_safe_preview_dict, encrypted_server_action_plan)."""
    if str(getattr(yc, "company_id", "")) != COMPANY_ID:
        raise ValueError("Недоступный филиал.")
    id_to_code, code_to_id = _staff_Maps(labels)
    real_args = _restore_vault(dict(args), vault or {})
    op = real_args["operation"]

    active_master_ids = sorted(int(sid) for sid in (labels or {}).keys())

    if op == "update_service":
        cur = _find_service_by_id_or_title(yc, real_args.get("service_id"), real_args.get("title_match"))
        svid = int(cur["id"])
        patch_fields: dict[str, Any] = {}
        bullets: list[str] = []
        old_title = str(cur.get("title") or f"#{svid}")
        if "new_title" in real_args and str(real_args["new_title"]).strip():
            nt = str(real_args["new_title"]).strip()
            patch_fields["title"] = nt
            patch_fields["booking_title"] = str(real_args.get("booking_title") or nt).strip()
            bullets.append(f"Название: «{old_title}» → «{nt}»")
        elif "booking_title" in real_args and str(real_args["booking_title"]).strip():
            bt = str(real_args["booking_title"]).strip()
            patch_fields["booking_title"] = bt
            bullets.append(f"Название для онлайн-записи: «{bt}»")
        if "price_rub" in real_args:
            pr = int(real_args["price_rub"])
            patch_fields["price_min"] = pr
            patch_fields["price_max"] = pr
            bullets.append(f"Единая цена для всех мастеров: {cur.get('price_min')} ₽ → {pr} ₽")
        if "duration_minutes" in real_args:
            dur_sec = int(real_args["duration_minutes"]) * 60
            patch_fields["duration"] = dur_sec
            cur_staff = cur.get("staff") if isinstance(cur.get("staff"), list) else []
            if cur_staff:
                patch_fields["staff"] = [{"id": int(st["id"]), "seance_length": dur_sec} for st in cur_staff if isinstance(st, dict) and st.get("id")]
            bullets.append(f"Длительность: {round(int(cur.get('duration') or 3600)/60)} мин → {int(real_args['duration_minutes'])} мин")
        if "category_id" in real_args:
            patch_fields["category_id"] = int(real_args["category_id"])
            bullets.append(f"Категория ID: {patch_fields['category_id']}")
        if "comment" in real_args:
            patch_fields["comment"] = str(real_args["comment"])
            bullets.append("Обновить описание услуги")
        if "active" in real_args:
            patch_fields["active"] = 1 if real_args["active"] else 0
            bullets.append("Статус услуги: " + ("активна" if real_args["active"] else "отключена"))
        if "is_online" in real_args:
            patch_fields["is_online"] = bool(real_args["is_online"])
            bullets.append("Онлайн-запись: " + ("включена" if real_args["is_online"] else "скрыта"))
        if "weight" in real_args:
            patch_fields["weight"] = int(real_args["weight"])
            bullets.append(f"Вес сортировки: {patch_fields['weight']}")
        if real_args.get("extra_json"):
            ex = json.loads(real_args["extra_json"])
            if not isinstance(ex, dict):
                raise ValueError("extra_json должен быть JSON-объектом.")
            patch_fields.update(ex)
            bullets.append("Доп. поля YCLIENTS: " + ", ".join(sorted(ex.keys())[:8]))
        if not patch_fields:
            raise ValueError("Укажи хотя бы одно поле для изменения услуги (например price_rub, new_title, duration_minutes, comment, active).")
        plan = {
            "kind": "service_update",
            "title": f"Изменение услуги «{old_title}» (#{svid})",
            "bullets": bullets,
            "steps": [{"kind": "update_service", "service_id": svid, "fields": patch_fields}],
        }
        return {
            "status": "awaiting_owner_confirmation",
            "service_id": svid,
            "current_price_rub": cur.get("price_min"),
            "proposed_changes": bullets,
            "note": "Изменение подготовлено. Попроси руководителя нажать кнопку «Подтвердить в YCLIENTS» под сообщением.",
        }, plan

    if op == "batch_update_services":
        raw_updates = json.loads(real_args.get("updates_json") or "[]")
        if not isinstance(raw_updates, list) or not (1 <= len(raw_updates) <= 30):
            raise ValueError("Передай в updates_json JSON-массив из 1..30 объектов [{service_id, price_rub, ...}].")
        steps = []
        bullets = []
        for item in raw_updates:
            if not isinstance(item, dict):
                raise ValueError("Каждый элемент updates_json должен быть объектом.")
            cur = _find_service_by_id_or_title(yc, item.get("service_id"), item.get("title_match") or item.get("title"))
            svid = int(cur["id"])
            fields: dict[str, Any] = {}
            parts = []
            if "price_rub" in item:
                pr = int(item["price_rub"])
                fields["price_min"] = pr
                fields["price_max"] = pr
                parts.append(f"{cur.get('price_min')} → {pr} ₽")
            if "duration_minutes" in item:
                dsec = int(item["duration_minutes"]) * 60
                fields["duration"] = dsec
                parts.append(f"{int(item['duration_minutes'])} мин")
            if "new_title" in item and str(item["new_title"]).strip():
                fields["title"] = str(item["new_title"]).strip()
                fields["booking_title"] = fields["title"]
                parts.append(f"«{fields['title']}»")
            if "active" in item:
                fields["active"] = 1 if item["active"] else 0
                parts.append("активна" if item["active"] else "откл.")
            if not fields:
                continue
            steps.append({"kind": "update_service", "service_id": svid, "fields": fields})
            bullets.append(f"«{cur.get('title')}» (#{svid}): " + ", ".join(parts))
        if not steps:
            raise ValueError("Нет изменений для пакетного обновления услуг.")
        plan = {
            "kind": "batch_services",
            "title": f"Пакетное обновление услуг в YCLIENTS ({len(steps)} шт.)",
            "bullets": bullets,
            "steps": steps,
        }
        return {
            "status": "awaiting_owner_confirmation",
            "updated_count": len(steps),
            "proposed_changes": bullets[:15],
            "note": "Пакет подготовлен. Попроси руководителя нажать кнопку подтверждения под сообщением.",
        }, plan

    if op == "create_service":
        title = str(real_args.get("new_title") or "").strip()
        if not title:
            raise ValueError("Для create_service укажи new_title (название новой услуги).")
        cat_id = real_args.get("category_id")
        if not cat_id:
            cats = _yc_request(yc, "GET", f"service_categories/{COMPANY_ID}").get("data") or []
            if not cats or not isinstance(cats[0], dict):
                raise ValueError("Не найдено категорий услуг. Сначала создай категорию или укажи category_id.")
            cat_id = int(cats[0]["id"])
        price = int(real_args.get("price_rub", 2000))
        dur_min = int(real_args.get("duration_minutes", 60))
        dur_sec = dur_min * 60
        staff_arr = [{"id": mid, "seance_length": dur_sec} for mid in active_master_ids]
        payload = {
            "title": title,
            "booking_title": str(real_args.get("booking_title") or title).strip(),
            "category_id": int(cat_id),
            "price_min": price,
            "price_max": price,
            "duration": dur_sec,
            "seance_length": dur_sec,
            "active": 1 if real_args.get("active", True) else 0,
            "is_online": bool(real_args.get("is_online", True)),
            "comment": str(real_args.get("comment") or ""),
            "discount": 0,
            "staff": staff_arr,
        }
        bullets = [
            f"Новая услуга: «{title}» (категория #{cat_id})",
            f"Единая цена у всех мастеров: {price} ₽ · {dur_min} мин",
            f"Привязка мастеров: {len(staff_arr)} мужских мастеров",
        ]
        plan = {
            "kind": "create_service",
            "title": f"Создание услуги «{title}»",
            "bullets": bullets,
            "steps": [{"kind": "create_service", "payload": payload}],
        }
        return {
            "status": "awaiting_owner_confirmation",
            "price_rub": price,
            "duration_minutes": dur_min,
            "proposed_changes": bullets,
        }, plan

    if op == "delete_service":
        cur = _find_service_by_id_or_title(yc, real_args.get("service_id"), real_args.get("title_match"))
        svid = int(cur["id"])
        stitle = str(cur.get("title") or f"#{svid}")
        bullets = [f"Удаление услуги «{stitle}» (ID #{svid}, текущая цена {cur.get('price_min')} ₽)"]
        plan = {
            "kind": "delete_service",
            "title": f"Удаление услуги «{stitle}» (#{svid})",
            "bullets": bullets,
            "steps": [{"kind": "delete_service", "service_id": svid}],
        }
        return {"status": "awaiting_owner_confirmation", "service_id": svid, "proposed_changes": bullets}, plan

    if op in ("create_service_category", "update_service_category", "delete_service_category"):
        if op == "create_service_category":
            nt = str(real_args.get("new_title") or "").strip()
            if not nt:
                raise ValueError("Укажи new_title для новой категории услуг.")
            payload = {"title": nt, "booking_title": nt, "weight": int(real_args.get("weight", 1))}
            bullets = [f"Создать категорию услуг «{nt}»"]
            plan = {"kind": op, "title": f"Новая категория «{nt}»", "bullets": bullets,
                    "steps": [{"kind": "raw", "method": "POST", "endpoint": f"service_categories/{COMPANY_ID}", "payload": payload}]}
            return {"status": "awaiting_owner_confirmation", "proposed_changes": bullets}, plan
        cid = int(real_args.get("category_id") or 0)
        if cid <= 0:
            raise ValueError("Укажи category_id.")
        if op == "delete_service_category":
            bullets = [f"Удалить категорию услуг #{cid}"]
            plan = {"kind": op, "title": f"Удаление категории #{cid}", "bullets": bullets,
                    "steps": [{"kind": "raw", "method": "DELETE", "endpoint": f"service_categories/{COMPANY_ID}/{cid}", "payload": None}]}
            return {"status": "awaiting_owner_confirmation", "category_id": cid, "proposed_changes": bullets}, plan
        nt = str(real_args.get("new_title") or "").strip()
        payload = {}
        if nt:
            payload["title"] = nt
            payload["booking_title"] = nt
        if "weight" in real_args:
            payload["weight"] = int(real_args["weight"])
        bullets = [f"Обновить категорию #{cid}: {payload}"]
        plan = {"kind": op, "title": f"Изменение категории #{cid}", "bullets": bullets,
                "steps": [{"kind": "raw", "method": "PUT", "endpoint": f"service_categories/{COMPANY_ID}/{cid}",
                           "merge_get": f"service_categories/{COMPANY_ID}/{cid}", "payload": payload}]}
        return {"status": "awaiting_owner_confirmation", "category_id": cid, "proposed_changes": bullets}, plan

    if op == "hire_staff":
        sname = str(real_args.get("staff_name") or "").strip()
        if not sname or "ПЕРЕМЕННАЯ_" in sname:
            raise ValueError("Укажи имя нового сотрудника (в чате имя нового сотрудника можно написать в кавычках «Имя Фамилия»).")
        role_kind = real_args.get("role_kind") or "master"
        pos_id = int(real_args.get("position_id") or (DEFAULT_ADMIN_POSITION_ID if role_kind == "admin" else DEFAULT_MASTER_POSITION_ID))
        spec = str(real_args.get("specialization") or ("Администратор" if role_kind == "admin" else UNIFIED_MASTER_TITLE)).strip()
        if role_kind == "master" and re.search(r"(?i)топ|старш|младш", spec):
            spec = UNIFIED_MASTER_TITLE
        hidden = bool(real_args.get("hidden", role_kind == "admin"))
        bookable = bool(real_args.get("is_bookable", role_kind != "admin" and not hidden))
        payload: dict[str, Any] = {
            "name": sname,
            "specialization": spec,
            "position_id": pos_id,
            "hidden": 1 if hidden else 0,
            "is_bookable": bookable,
            "fired": 0,
            "information": str(real_args.get("information") or ""),
        }
        if real_args.get("phone"):
            digits = re.sub(r"\D", "", str(real_args["phone"]))
            if digits.startswith("8") and len(digits) == 11:
                digits = "7" + digits[1:]
            payload["phone_number"] = digits
            payload["phone"] = digits
        if real_args.get("email"):
            payload["user_email"] = str(real_args["email"]).strip()
            payload["email"] = str(real_args["email"]).strip()
        attach_sv = bool(real_args.get("attach_all_services", role_kind == "master"))
        bullets = [
            f"Нанять сотрудника: {sname}",
            f"Должность / статус: {spec} (position #{pos_id})",
            "Онлайн-запись: " + ("открыта" if bookable and not hidden else "скрыт"),
        ]
        if attach_sv and role_kind == "master":
            bullets.append("Привязать действующий прайс услуг салона с единой ценой")
        plan = {
            "kind": "hire_staff",
            "title": f"Найм сотрудника в YCLIENTS · {sname}",
            "bullets": bullets,
            "steps": [{"kind": "hire_staff", "payload": payload, "attach_all_services": attach_sv and role_kind == "master"}],
        }
        return {
            "status": "awaiting_owner_confirmation",
            "specialization": spec,
            "attach_all_services": attach_sv and role_kind == "master",
            "note": "Карточка нового сотрудника подготовлена. Попроси руководителя подтвердить кнопкой под сообщением.",
        }, plan

    if op == "update_staff":
        raw_sc = str(real_args.get("staff_code") or "").strip()
        apply_all = bool(real_args.get("apply_to_all_masters")) or raw_sc.upper() in ("ALL", "ВСЕ", "*")
        if apply_all:
            target_ids = list(active_master_ids)
        elif "," in raw_sc:
            target_ids = [_resolve_staff_id(part.strip(), None, code_to_id) for part in raw_sc.split(",") if part.strip()]
        else:
            target_ids = [_resolve_staff_id(real_args.get("staff_code"), real_args.get("staff_id"), code_to_id)]
        fields: dict[str, Any] = {}
        bullets: list[str] = []
        if "specialization" in real_args and str(real_args["specialization"]).strip():
            sp = str(real_args["specialization"]).strip()
            fields["specialization"] = sp
            bullets.append(f"Специализация: «{sp}»")
        if not apply_all and "staff_name" in real_args and str(real_args["staff_name"]).strip():
            fields["name"] = str(real_args["staff_name"]).strip()
            bullets.append(f"Имя: «{fields['name']}»")
        if "information" in real_args:
            fields["information"] = str(real_args["information"])
            bullets.append("Обновить описание мастера")
        if "position_id" in real_args:
            fields["position_id"] = int(real_args["position_id"])
            bullets.append(f"Должность ID: {fields['position_id']}")
        if "hidden" in real_args:
            fields["hidden"] = 1 if real_args["hidden"] else 0
            bullets.append("Скрытие: " + ("скрыт" if real_args["hidden"] else "виден"))
        if "is_bookable" in real_args:
            fields["is_bookable"] = bool(real_args["is_bookable"])
            bullets.append("Онлайн-запись: " + ("доступен" if real_args["is_bookable"] else "отключена"))
        if "weight" in real_args:
            fields["weight"] = int(real_args["weight"])
            bullets.append(f"Вес сортировки: {fields['weight']}")
        if "seance_step" in real_args:
            fields["seance_step"] = int(real_args["seance_step"])
            bullets.append(f"Шаг сетки: {fields['seance_step']} сек")
        if not apply_all and real_args.get("phone"):
            digits = re.sub(r"\D", "", str(real_args["phone"]))
            if digits.startswith("8") and len(digits) == 11:
                digits = "7" + digits[1:]
            fields["phone"] = digits
            bullets.append("Обновить телефон сотрудника")
        if real_args.get("extra_json"):
            ex = json.loads(real_args["extra_json"])
            if not isinstance(ex, dict):
                raise ValueError("extra_json должен быть JSON-объектом.")
            fields.update(ex)
            bullets.append("Доп. поля: " + ", ".join(sorted(ex.keys())[:8]))
        if not fields:
            raise ValueError("Укажи поля для обновления сотрудника (например specialization, hidden, is_bookable, information, weight).")
        who_title = f"всех {len(target_ids)} активных мастеров" if apply_all else id_to_code.get(target_ids[0], f"сотрудника #{target_ids[0]}")
        steps = [{"kind": "update_staff", "staff_id": tid, "fields": fields} for tid in target_ids]
        plan = {
            "kind": "update_staff",
            "title": f"Обновление в YCLIENTS · {who_title}",
            "bullets": bullets,
            "steps": steps,
        }
        return {
            "status": "awaiting_owner_confirmation",
            "targets_count": len(target_ids),
            "proposed_changes": bullets,
            "note": "Изменение карточек сотрудников подготовлено. Попроси руководителя подтвердить кнопкой.",
        }, plan

    if op in ("fire_staff", "restore_staff", "delete_staff"):
        sid = _resolve_staff_id(real_args.get("staff_code"), real_args.get("staff_id"), code_to_id)
        cur = _yc_request(yc, "GET", f"company/{COMPANY_ID}/staff/{sid}").get("data") or {}
        real_name = str(cur.get("name") or f"#{sid}")
        code_lbl = id_to_code.get(sid, f"#{sid}")
        if op == "fire_staff":
            reason = str(real_args.get("dismissal_reason") or "").strip()
            today_iso = _date_cls.today().isoformat()
            fields = {"fired": 1, "is_fired": True, "hidden": 1, "is_bookable": False, "dismissal_date": today_iso}
            if reason:
                fields["dismissal_reason"] = reason
            bullets = [f"Уволить сотрудника {real_name} (ID #{sid}) в YCLIENTS и скрыть из онлайн-записи"]
            if cur.get("has_future_records"):
                bullets.append("⚠️ Внимание: у сотрудника есть будущие записи в журнале YCLIENTS")
            plan = {"kind": op, "title": f"Увольнение сотрудника · {real_name}", "bullets": bullets,
                    "steps": [{"kind": "update_staff", "staff_id": sid, "fields": fields}]}
            return {"status": "awaiting_owner_confirmation", "staff_id": sid, "staff_ref": code_lbl,
                    "has_future_records": bool(cur.get("has_future_records")), "note": "Увольнение подготовлено, требуется нажатие кнопки подтверждения."}, plan
        if op == "restore_staff":
            fields = {"fired": 0, "is_fired": False}
            if "hidden" in real_args:
                fields["hidden"] = 1 if real_args["hidden"] else 0
            bullets = [f"Восстановить сотрудника {real_name} (ID #{sid}) в штате YCLIENTS"]
            plan = {"kind": op, "title": f"Восстановление сотрудника · {real_name}", "bullets": bullets,
                    "steps": [{"kind": "update_staff", "staff_id": sid, "fields": fields}]}
            return {"status": "awaiting_owner_confirmation", "staff_id": sid, "note": "Восстановление подготовлено."}, plan
        bullets = [f"Полное удаление карточки сотрудника {real_name} (ID #{sid}) из YCLIENTS"]
        plan = {"kind": op, "title": f"Удаление карточки · {real_name} (#{sid})", "bullets": bullets,
                "steps": [{"kind": "delete_staff", "staff_id": sid}]}
        return {"status": "awaiting_owner_confirmation", "staff_id": sid, "note": "Удаление подготовлено."}, plan

    if op == "set_staff_schedule":
        sid = _resolve_staff_id(real_args.get("staff_code"), real_args.get("staff_id"), code_to_id)
        dates_list = list(real_args.get("dates") or [])
        if not dates_list or len(dates_list) > 31:
            raise ValueError("Передай список dates (1..31 дата в формате YYYY-MM-DD).")
        for ds in dates_list:
            _date_cls.fromisoformat(str(ds))
        is_work = bool(real_args.get("is_working", True))
        h_from = str(real_args.get("hours_from") or "10:00")
        h_to = str(real_args.get("hours_to") or "21:00")
        slots = [{"from": h_from, "to": h_to}] if is_work else []
        code_lbl = id_to_code.get(sid, f"#{sid}")
        bullets = [
            f"Сотрудник: {code_lbl} (#{sid})",
            f"Даты ({len(dates_list)}): {', '.join(dates_list[:6])}{'…' if len(dates_list) > 6 else ''}",
            f"Режим: {'рабочая смена ' + h_from + '–' + h_to if is_work else 'выходной'}",
        ]
        steps = [{"kind": "schedule_day", "staff_id": sid, "date": ds, "is_working": is_work, "slots": slots} for ds in dates_list]
        plan = {"kind": op, "title": f"Изменение графика в YCLIENTS · {code_lbl}", "bullets": bullets, "steps": steps}
        return {"status": "awaiting_owner_confirmation", "staff_ref": code_lbl, "dates_count": len(dates_list), "proposed_changes": bullets}, plan

    if op == "update_company":
        fields = {}
        bullets = []
        for k, label in (("new_title", "Название"), ("public_title", "Публичное название"), ("short_descr", "Описание"), ("address", "Адрес"), ("phone", "Телефон")):
            if k in real_args and str(real_args[k]).strip():
                target_k = "title" if k == "new_title" else k
                fields[target_k] = str(real_args[k]).strip()
                bullets.append(f"{label}: «{fields[target_k][:80]}»")
        if real_args.get("extra_json"):
            ex = json.loads(real_args["extra_json"])
            if not isinstance(ex, dict):
                raise ValueError("extra_json должен быть JSON-объектом.")
            fields.update(ex)
            bullets.append("Доп. параметры филиала: " + ", ".join(sorted(ex.keys())[:8]))
        if not fields:
            raise ValueError("Укажи поля для обновления филиала (new_title, public_title, short_descr, address, phone или extra_json).")
        plan = {"kind": op, "title": "Обновление настроек филиала 503759 в YCLIENTS", "bullets": bullets,
                "steps": [{"kind": "raw", "method": "PUT", "endpoint": f"company/{COMPANY_ID}", "merge_get": f"company/{COMPANY_ID}", "payload": fields}]}
        return {"status": "awaiting_owner_confirmation", "proposed_changes": bullets}, plan

    if op in ("create_good", "update_good", "delete_good"):
        if op == "delete_good":
            gid = int(real_args.get("good_id") or 0)
            if gid <= 0:
                raise ValueError("Укажи good_id.")
            bullets = [f"Удалить товар #{gid} из YCLIENTS"]
            plan = {"kind": op, "title": f"Удаление товара #{gid}", "bullets": bullets,
                    "steps": [{"kind": "raw", "method": "DELETE", "endpoint": f"goods/{COMPANY_ID}/{gid}", "payload": None}]}
            return {"status": "awaiting_owner_confirmation", "good_id": gid, "proposed_changes": bullets}, plan
        extra = json.loads(real_args["extra_json"]) if real_args.get("extra_json") else {}
        if not isinstance(extra, dict):
            raise ValueError("extra_json должен быть JSON-объектом.")
        payload = dict(extra)
        if real_args.get("new_title"):
            payload["title"] = str(real_args["new_title"]).strip()
            payload.setdefault("print_title", payload["title"])
        if "price_rub" in real_args:
            payload["cost"] = int(real_args["price_rub"])
        if "cost_rub" in real_args:
            payload["actual_cost"] = int(real_args["cost_rub"])
        if "category_id" in real_args:
            payload["category_id"] = int(real_args["category_id"])
        if op == "create_good":
            if not payload.get("title"):
                raise ValueError("Для create_good укажи new_title.")
            bullets = [f"Создать товар «{payload['title']}»" + (f" · {payload['cost']} ₽" if "cost" in payload else "")]
            plan = {"kind": op, "title": f"Создание товара «{payload['title']}»", "bullets": bullets,
                    "steps": [{"kind": "raw", "method": "POST", "endpoint": f"goods/{COMPANY_ID}", "payload": payload}]}
            return {"status": "awaiting_owner_confirmation", "proposed_changes": bullets}, plan
        gid = int(real_args.get("good_id") or 0)
        if gid <= 0:
            raise ValueError("Для update_good укажи good_id.")
        bullets = [f"Обновить товар #{gid}: " + ", ".join(f"{k}={v}" for k, v in list(payload.items())[:6])]
        plan = {"kind": op, "title": f"Обновление товара #{gid}", "bullets": bullets,
                "steps": [{"kind": "raw", "method": "PUT", "endpoint": f"goods/{COMPANY_ID}/{gid}", "merge_get": f"goods/{COMPANY_ID}/{gid}", "payload": payload}]}
        return {"status": "awaiting_owner_confirmation", "good_id": gid, "proposed_changes": bullets}, plan

    if op == "create_record":
        from datetime import datetime, timezone, timedelta
        sid = _resolve_staff_id(real_args.get("staff_code"), real_args.get("staff_id"), code_to_id)
        st_cur = _yc_request(yc, "GET", f"company/{COMPANY_ID}/staff/{sid}").get("data") or {}
        st_name = str(st_cur.get("name") or f"Мастер #{sid}").strip()
        st_code = id_to_code.get(sid, f"#{sid}")

        msk_today = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d")
        r_date = str(real_args.get("record_date") or msk_today).strip()
        if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", r_date):
            raise ValueError("Укажи дату записи record_date в формате YYYY-MM-DD.")
        raw_time = str(real_args.get("record_time") or real_args.get("hours_from") or "").strip()
        tm = re.fullmatch(r"(\d{1,2}):(\d{2})", raw_time)
        if not tm or not (0 <= int(tm.group(1)) <= 23 and 0 <= int(tm.group(2)) <= 59):
            raise ValueError("Укажи время записи record_time в формате HH:MM (например, 17:45).")
        r_time = f"{int(tm.group(1)):02d}:{tm.group(2)}"

        all_sv = _yc_request(yc, "GET", f"company/{COMPANY_ID}/services").get("data") or []
        chosen_sv = None
        if int(real_args.get("service_id") or 0) > 0:
            target_svid = int(real_args["service_id"])
            chosen_sv = next((s for s in all_sv if isinstance(s, dict) and int(s.get("id") or 0) == target_svid), None)
        if not chosen_sv:
            needle = str(real_args.get("title_match") or real_args.get("new_title") or "Мужская стрижка").strip().lower()
            chosen_sv = next(
                (s for s in all_sv if isinstance(s, dict) and s.get("active", 1) and needle in str(s.get("title") or "").lower()),
                None,
            )
        if not chosen_sv:
            chosen_sv = next(
                (s for s in all_sv if isinstance(s, dict) and s.get("active", 1) and "мужская стрижка" in str(s.get("title") or "").lower()),
                None,
            )
        if not chosen_sv or not chosen_sv.get("id"):
            raise ValueError("Не удалось определить услугу в YCLIENTS. Укажи title_match или service_id.")

        sv_id = int(chosen_sv["id"])
        sv_title = str(chosen_sv.get("title") or "Мужская стрижка").strip()
        sv_price = int(chosen_sv.get("price_min") or 0)
        sv_dur = int(chosen_sv.get("duration") or chosen_sv.get("seance_length") or 3600)

        cli_phone = str(real_args.get("phone") or "").strip()
        cli_name = str(real_args.get("client_name") or real_args.get("staff_name") or "").strip()
        if cli_name.lower() in ("меня", "мне", "я", "себя", "руководитель", "владелец") or "ПЕРЕМЕННАЯ_" in cli_name:
            cli_name = ""
        if "ПЕРЕМЕННАЯ_" in cli_phone:
            cli_phone = ""

        if not cli_phone:
            owner_phone = ""
            owner_name = ""
            try:
                import config as _cfg
                import database as _db
                owner_cid = int(getattr(_cfg, "OWNER_ID", 0) or getattr(_cfg, "FOUNDER_CHAT_ID", 0) or 948205934)
                cli_row = _db.get_client(owner_cid) or {}
                owner_phone = str(cli_row.get("phone") or "").strip()
                owner_name = str(cli_row.get("name") or "").strip()
                if not owner_phone:
                    owner_phone = str(getattr(_cfg, "OWNER_PHONE", "") or getattr(_cfg, "SALON_PHONE", "") or "+79624476747").strip()
            except Exception:
                owner_phone = "+79624476747"
            cli_phone = owner_phone or "+79624476747"
            if not cli_name:
                cli_name = owner_name or "Станислав Мосин"
        elif not cli_name:
            cli_name = "Гость"

        d_parts = r_date.split("-")
        d_human = f"{d_parts[2]}.{d_parts[1]}.{d_parts[0]}"
        bullets = [
            f"Дата и время: {d_human} в {r_time} МСК",
            f"Мастер: {st_name}",
            f"Услуга: «{sv_title}» ({sv_price} ₽ · {max(5, round(sv_dur / 60))} мин)",
            f"Клиент: {cli_name}",
        ]
        plan = {
            "kind": "create_record",
            "title": f"Запись в YCLIENTS · {d_human} в {r_time}",
            "bullets": bullets,
            "steps": [{
                "kind": "create_record",
                "staff_id": sid,
                "staff_name": st_name,
                "service_ids": [sv_id],
                "service_title": sv_title,
                "datetime": f"{r_date}T{r_time}:00",
                "seance_length": sv_dur,
                "client_name": cli_name,
                "client_phone": cli_phone,
                "comment": str(real_args.get("comment") or "").strip()[:300],
            }],
        }
        return {
            "status": "awaiting_owner_confirmation",
            "operation": "create_record",
            "staff_code": st_code,
            "date": r_date,
            "time": r_time,
            "service_title": sv_title,
            "price_rub": sv_price,
            "note": "Карточка записи подготовлена — подтвердите кнопкой в чате.",
        }, plan

    if op == "cancel_record":
        rid = int(real_args.get("record_id") or 0)
        if rid <= 0:
            from datetime import datetime, timezone, timedelta
            msk_today = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d")
            r_date = str(real_args.get("record_date") or msk_today).strip()
            raw_time = str(real_args.get("record_time") or real_args.get("hours_from") or "").strip()
            sid = _resolve_staff_id(real_args.get("staff_code"), real_args.get("staff_id"), code_to_id) if (real_args.get("staff_code") or real_args.get("staff_id")) else 0
            recs = yc.get_records_for_master(sid, r_date, r_date) if sid else yc.get_company_records(r_date, r_date)
            for r in (recs or []):
                if not isinstance(r, dict) or r.get("deleted"):
                    continue
                dt_str = str(r.get("datetime") or r.get("date") or "")
                if raw_time and raw_time not in dt_str:
                    continue
                rid = int(r.get("id") or 0)
                if rid > 0:
                    break
        if rid <= 0:
            raise ValueError("Не найдена запись для отмены. Укажи record_id или дату, время и мастера.")
        rec_info = yc.get_record(rid) or {}
        dt_disp = str(rec_info.get("datetime") or rec_info.get("date") or "")[:16].replace("T", " ")
        st_disp = str((rec_info.get("staff") or {}).get("name") or "").strip()
        bullets = [f"Отменить запись #{rid}" + (f" ({dt_disp} · {st_disp})" if dt_disp else "")]
        plan = {
            "kind": "cancel_record",
            "title": f"Отмена записи #{rid} в YCLIENTS",
            "bullets": bullets,
            "steps": [{"kind": "cancel_record", "record_id": rid, "summary": bullets[0]}],
        }
        return {
            "status": "awaiting_owner_confirmation",
            "operation": "cancel_record",
            "record_id": rid,
            "note": "Отмена записи подготовлена — подтвердите кнопкой в чате.",
        }, plan

    if op == "raw_api":
        method = str(real_args.get("http_method") or "").upper()
        if method not in ("POST", "PUT", "PATCH", "DELETE"):
            raise ValueError("Для raw_api укажи http_method: POST, PUT, PATCH или DELETE.")
        ep, _ = _validate_endpoint(real_args.get("endpoint") or "")
        merge_ep = ""
        if real_args.get("merge_get_endpoint"):
            merge_ep, _ = _validate_endpoint(real_args["merge_get_endpoint"])
        payload = json.loads(real_args["payload_json"]) if real_args.get("payload_json") else None
        summary = str(real_args.get("summary_ru") or f"{method} /{ep}").strip()[:240]
        bullets = [summary, f"Метод YCLIENTS API: {method} /{ep}"]
        plan = {
            "kind": "raw_api",
            "title": f"Запрос YCLIENTS API · {method}",
            "bullets": bullets,
            "steps": [{"kind": "raw", "method": method, "endpoint": ep, "merge_get": merge_ep, "payload": payload}],
        }
        return {"status": "awaiting_owner_confirmation", "method": method, "endpoint": ep, "note": "Запрос подготовлен к подтверждению."}, plan

    raise ValueError(f"Неизвестная операция: {op}")


def _exec_update_service(yc, service_id: int, fields: dict[str, Any]) -> str:
    cur1 = _yc_request(yc, "GET", f"services/{COMPANY_ID}/{service_id}").get("data") or {}
    cur2 = _yc_request(yc, "GET", f"company/{COMPANY_ID}/services/{service_id}").get("data") or {}
    cur = {**cur1, **cur2}
    title = str(fields.get("title") or cur.get("title") or "").strip()
    cat_id = int(fields.get("category_id") or cur.get("category_id") or 0)
    dur = int(fields.get("duration") or cur.get("duration") or 3600)
    raw_staff = fields.get("staff") if "staff" in fields else cur.get("staff")
    staff_payload = []
    for st in (raw_staff or []):
        if isinstance(st, dict) and st.get("id"):
            staff_payload.append({
                "id": int(st["id"]),
                "seance_length": int(st.get("seance_length") or dur),
            })
    body = {
        "title": title,
        "booking_title": str(fields.get("booking_title") or cur.get("booking_title") or title),
        "category_id": cat_id,
        "price_min": int(fields["price_min"] if "price_min" in fields else (cur.get("price_min") or 0)),
        "price_max": int(fields["price_max"] if "price_max" in fields else (cur.get("price_max") or 0)),
        "discount": int(fields["discount"] if "discount" in fields else (cur.get("discount") or 0)),
        "comment": str(fields["comment"] if "comment" in fields else (cur.get("comment") or "")),
        "weight": int(fields["weight"] if "weight" in fields else (cur.get("weight") or 0)),
        "active": int(fields["active"] if "active" in fields else (cur.get("active", 1))),
        "duration": dur,
        "seance_length": dur,
        "staff": staff_payload,
    }
    for extra_k, extra_v in fields.items():
        if extra_k not in body:
            body[extra_k] = extra_v
    try:
        _yc_request(yc, "PATCH", f"company/{COMPANY_ID}/services/{service_id}", json_body=body)
    except Exception:
        _yc_request(yc, "PUT", f"services/{COMPANY_ID}/{service_id}", json_body=body)
    return f"Услуга «{body['title']}» (#{service_id}) обновлена ({body['price_min']} ₽, {round(dur/60)} мин)."


def _exec_update_staff(yc, staff_id: int, fields: dict[str, Any]) -> str:
    cur = _yc_request(yc, "GET", f"company/{COMPANY_ID}/staff/{staff_id}").get("data") or {}
    pos = cur.get("position") if isinstance(cur.get("position"), dict) else {}
    body: dict[str, Any] = {
        "name": str(fields.get("name") or cur.get("name") or "").strip(),
        "specialization": str(fields["specialization"] if "specialization" in fields else (cur.get("specialization") or "")),
        "information": str(fields["information"] if "information" in fields else (cur.get("information") or "")),
        "hidden": int(fields["hidden"] if "hidden" in fields else (1 if cur.get("hidden") else 0)),
        "fired": int(fields["fired"] if "fired" in fields else (1 if (cur.get("fired") or cur.get("is_fired")) else 0)),
        "weight": int(fields["weight"] if "weight" in fields else (cur.get("weight") or 0)),
    }
    pos_id = fields.get("position_id") or pos.get("id")
    if pos_id:
        body["position_id"] = int(pos_id)
    if cur.get("user_id"):
        body["user_id"] = cur["user_id"]
    for extra_k, extra_v in fields.items():
        if extra_k not in body:
            body[extra_k] = extra_v
    try:
        _yc_request(yc, "PUT", f"staff/{COMPANY_ID}/{staff_id}", json_body=body)
    except Exception:
        _yc_request(yc, "PUT", f"company/{COMPANY_ID}/staff/{staff_id}", json_body=body)
    status_tag = "уволен" if body["fired"] else f"«{body['specialization'] or 'обновлён'}»"
    return f"Сотрудник «{body['name']}» (#{staff_id}) — {status_tag}."


def execute_confirmed_plan(yc, plan: dict[str, Any]) -> dict[str, Any]:
    """Execute an owner-confirmed YCLIENTS mutation plan and invalidate local caches."""
    if str(getattr(yc, "company_id", "")) != COMPANY_ID:
        raise RuntimeError("Недоступный филиал.")
    steps = plan.get("steps") or []
    if not isinstance(steps, list) or not steps:
        raise RuntimeError("План изменений пуст.")
    reports: list[str] = []
    for step in steps:
        sk = step.get("kind")
        if sk == "update_service":
            reports.append(_exec_update_service(yc, int(step["service_id"]), dict(step["fields"])))
        elif sk == "create_service":
            payload = dict(step["payload"])
            try:
                res = _yc_request(yc, "POST", f"company/{COMPANY_ID}/services", json_body=payload)
            except Exception:
                res = _yc_request(yc, "POST", f"services/{COMPANY_ID}", json_body=payload)
            new_id = (res.get("data") or {}).get("id") if isinstance(res, dict) else None
            reports.append(f"Создана услуга «{payload.get('title')}»" + (f" (ID #{new_id})" if new_id else "") + f" · {payload.get('price_min')} ₽.")
        elif sk == "delete_service":
            svid = int(step["service_id"])
            try:
                _yc_request(yc, "DELETE", f"services/{COMPANY_ID}/{svid}")
            except Exception:
                _yc_request(yc, "DELETE", f"company/{COMPANY_ID}/services/{svid}")
            reports.append(f"Услуга #{svid} удалена из YCLIENTS.")
        elif sk == "hire_staff":
            payload = dict(step["payload"])
            try:
                res = _yc_request(yc, "POST", f"staff/{COMPANY_ID}", json_body=payload)
            except Exception:
                res = _yc_request(yc, "POST", f"company/{COMPANY_ID}/staff", json_body=payload)
            created = (res.get("data") or {}) if isinstance(res, dict) else {}
            new_sid = created.get("id")
            msg = f"Добавлен сотрудник «{payload.get('name')}» ({payload.get('specialization')})" + (f" · ID #{new_sid}" if new_sid else "") + "."
            if new_sid and step.get("attach_all_services"):
                all_sv = _yc_request(yc, "GET", f"company/{COMPANY_ID}/services").get("data") or []
                attached = 0
                for s in all_sv:
                    if not isinstance(s, dict) or not s.get("active", 1) or not s.get("id"):
                        continue
                    cur_staff = [st for st in (s.get("staff") or []) if isinstance(st, dict) and st.get("id")]
                    if len(cur_staff) >= 4 and not any(int(st["id"]) == int(new_sid) for st in cur_staff):
                        dur = int(s.get("duration") or 3600)
                        _exec_update_service(yc, int(s["id"]), {"staff": [*cur_staff, {"id": int(new_sid), "seance_length": dur}]})
                        attached += 1
                msg += f" Привязано услуг единого прайса: {attached}."
            reports.append(msg)
        elif sk == "update_staff":
            reports.append(_exec_update_staff(yc, int(step["staff_id"]), dict(step["fields"])))
        elif sk == "delete_staff":
            sid = int(step["staff_id"])
            try:
                _yc_request(yc, "DELETE", f"staff/{COMPANY_ID}/{sid}")
            except Exception:
                _yc_request(yc, "DELETE", f"company/{COMPANY_ID}/staff/{sid}")
            reports.append(f"Карточка сотрудника #{sid} удалена из YCLIENTS.")
        elif sk == "schedule_day":
            sid = int(step["staff_id"])
            ds = str(step["date"])
            res = yc.change_staff_day_schedule(sid, ds, is_working=bool(step["is_working"]), slots=list(step.get("slots") or []))
            if not res.get("ok") and res.get("error"):
                raise RuntimeError(str(res.get("message") or res.get("error")))
            mode_txt = ("смена " + ", ".join(f"{x['from']}–{x['to']}" for x in (step.get("slots") or []))) if step["is_working"] else "выходной"
            reports.append(f"График #{sid} на {ds}: {mode_txt}.")
        elif sk == "create_record":
            res = yc.create_record_admin(
                staff_id=int(step["staff_id"]),
                service_ids=[int(x) for x in (step.get("service_ids") or [])],
                datetime_str=str(step["datetime"]),
                client_name=str(step.get("client_name") or "Гость"),
                client_phone=str(step.get("client_phone") or "+79624476747"),
                seance_length=int(step.get("seance_length") or 3600),
                comment=str(step.get("comment") or ""),
            )
            if not res.get("success"):
                raise RuntimeError(str(res.get("error") or "YCLIENTS отклонил создание записи."))
            dt_human = str(step["datetime"])[:16].replace("T", " в ")
            reports.append(f"Создана запись #{res.get('record_id')} на {dt_human} · {step.get('staff_name')} · «{step.get('service_title')}».")
        elif sk == "cancel_record":
            rid = int(step["record_id"])
            res = yc.cancel_booking(rid)
            if not res.get("success"):
                raise RuntimeError(str(res.get("error") or f"Не удалось отменить запись #{rid}."))
            reports.append(f"Запись #{rid} отменена в YCLIENTS.")
        elif sk == "raw":
            method = str(step["method"]).upper()
            ep = str(step["endpoint"])
            payload = step.get("payload")
            if step.get("merge_get") and isinstance(payload, dict) and method in ("PUT", "PATCH"):
                cur_data = _yc_request(yc, "GET", str(step["merge_get"])).get("data")
                if isinstance(cur_data, dict):
                    payload = {**cur_data, **payload}
            _yc_request(yc, method, ep, json_body=payload)
            reports.append(f"Выполнено: {method} /{ep}.")
        else:
            raise RuntimeError(f"Неизвестный шаг: {sk}")

    _invalidate_yc_caches()
    reply_lines = ["Выполнено в YCLIENTS:", *[f"• {line}" for line in reports]]
    return {"reply": "\n".join(reply_lines), "executed_count": len(reports)}
