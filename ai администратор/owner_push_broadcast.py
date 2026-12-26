"""Owner-confirmed personalized Push broadcasts to consented app guests.

Names and contact details never leave the server or enter LLM prompts/outputs.
Each recipient's first name is substituted locally on the server only after explicit
owner confirmation in MAYA CEO.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import sqlite3
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import app_consent
import club_insights as ci
import database as db
import guest_push


NAME_TOKEN = "{имя}"

_PLACEHOLDER_RE = re.compile(
    r"(?i)\{\{\s*(?:имя_гостя|имя|name|first_name)\s*\}\}"
    r"|\{\s*(?:имя_гостя|имя|name|first_name)\s*\}"
    r"|\[\s*(?:имя_гостя|имя|name|first_name)\s*\]"
    r"|\(\s*(?:встав[а-яё]*\s+(?:сюда\s+)?имя(?:\s+(?:гостя|клиента|человека|получателя))?"
    r"|подстав[а-яё]*\s+(?:сюда\s+)?имя(?:\s+(?:гостя|клиента|человека|получателя))?"
    r"|имя(?:\s+(?:гостя|клиента|человека|получателя))?)\s*\)"
)

_NON_PERSONAL_NAMES = frozenset({
    "гость", "гостья", "клиент", "клиентка", "неизвестно", "неизвестный",
    "без", "имени", "тест", "тестовый", "админ", "администратор", "мастер",
    "руководитель", "пользователь", "номер", "телефон", "запись",
    "user", "client", "guest", "admin", "test", "unknown", "none",
})

_MALE_A_YA_NAMES = frozenset({
    "илья", "никита", "данила", "даниила", "саша", "леша", "лёша", "миша",
    "паша", "дима", "коля", "ваня", "женя", "валя", "толя", "боря", "костя",
    "слава", "вова", "кузьма", "фома", "лука", "савва", "добрыня", "сережа",
    "серёжа", "антоха", "илюха", "лёха", "леха", "максимка", "стасик", "саня",
})


_FILTERS = {
    "not_visited_since": {"type": "string", "description":
        "YYYY-MM-DD. Исключить любой завершённый визит в салон с этой даты включительно. "
        "Например, без визитов в декабре — с 1 декабря, даже если прошло 20 дней."},
    "exclude_upcoming_bookings": {"type": "boolean", "description":
        "Исключать любую будущую запись в салон (по умолчанию true)."},
    "status": {"type": "string", "enum": ["all", "active", "risk", "lost"], "description":
        "По умолчанию all. active означает недавний визит, а не активную подписку или лояльность."},
    "staff_code": {"type": "string", "description": "Код мастера М1..М5."},
    "relation": {"type": "string", "enum": ["any", "primary", "last"], "description":
        "С мастером: any — любой визит, primary — основной мастер (минимум два визита и больше половины), "
        "last — мастер последнего визита. По умолчанию any."},
    "min_days_absent": {"type": "integer", "minimum": 0, "maximum": 20000, "description":
        "Минимум дней с последнего завершённого визита в салон, включая визиты к другим мастерам."},
    "min_visits": {"type": "integer", "minimum": 0, "maximum": 9999, "description":
        "Минимум завершённых визитов к указанному мастеру, без мастера — в салон."},
}
TOOLS = [
    {"type": "function", "function": {
        "name": "inspect_push_audience",
        "description": (
            "Проверить аудиторию Push в рамках выбранной группы. Счётчики вложены: scope_count — исходная группа, "
            "visit_matched_count — из неё по истории и записям, consented_count — из них однозначно связанные "
            "гости с действующим согласием, matched_recipients_count — из них с доступным Push. "
            "Только последнее число означает потенциальных получателей. Ничего не отправляет."
        ),
        "parameters": {"type": "object", "additionalProperties": False, "required": [],
            "properties": {**_FILTERS, "show_list": {"type": "boolean", "description":
                "Показать в приложении список только доступных получателей Push."}}},
    }},
    {"type": "function", "function": {
        "name": "propose_push_broadcast",
        "description": (
            "Подготовить карточку подтверждения Push по тем же фильтрам, что у inspect_push_audience. "
            "Если владелец не дал готовый текст, а указал только тему/повод (или просто попросил отправить пуш), "
            "САМА сгенерируй подходящий заголовок (title) и живой текст (body_template) с {имя} в стиле «Мужской Эстетики» и сразу вызови этот инструмент без лишних вопросов. "
            "Только однозначно связанные гости с действующим согласием в приложении и доступным Push. "
            "Копия сообщения сохраняется в чате приложения. Отправка только после отдельного подтверждения "
            "руководителя и повторной проверки. Если получателей нет, карточки нет. "
            "Маркер {имя} заменяется на имя гостя при отправке. Если имя неизвестно, в карточке есть "
            "отдельный пример сообщения без имени."
        ),
        "parameters": {"type": "object", "additionalProperties": False, "required": ["body_template"],
            "properties": {**_FILTERS,
                "title": {"type": "string", "minLength": 2, "maxLength": 80, "description": "Короткий живой заголовок Push по теме сообщения (сгенерируй сама, если владелец не указал)."},
                "body_template": {"type": "string", "minLength": 4, "maxLength": 500, "description":
                    "Текст Push (1–3 коротких предложения по теме, сгенерируй сама если владелец не дал готовый текст). Используй {имя} для персонального обращения."},
                "personalize_with_name": {"type": "boolean", "description":
                    "Добавить обращение по имени, если в тексте нет маркера. По умолчанию true."},
            }},
    }},
]


def protect_template_placeholders(text: str) -> str:
    """Turn owner-written [имя] / {имя} / (вставь сюда имя) into a safe token before PII scrubbing."""
    if not isinstance(text, str) or not text:
        return text
    return _PLACEHOLDER_RE.sub("{{ИМЯ_ГОСТЯ}}", text)


def normalize_body_template(raw_template: str, personalize_with_name: bool = True) -> str:
    text = _PLACEHOLDER_RE.sub(NAME_TOKEN, str(raw_template or "").strip())
    # Clean spacing before punctuation around {имя}: "Уважаемый {имя} !" -> "Уважаемый {имя}!"
    text = re.sub(r"\{имя\}\s+([!?,.:;])", r"{имя}\1", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    if personalize_with_name and NAME_TOKEN not in text:
        m = re.match(r"^(?i:(уважаем(?:ый|ая)|дорогой|дорогая|привет|здравствуйте))\s*([!,.]?)\s*(.*)$", text, re.S)
        if m:
            greet, punct, rest = m.group(1), m.group(2) or "!", m.group(3).strip()
            sep = ", " if greet.lower() in ("привет", "здравствуйте") else " "
            text = f"{greet}{sep}{NAME_TOKEN}{punct}" + (f" {rest}" if rest else "")
        else:
            text = f"{NAME_TOKEN}, {text}"
    return text


def extract_clean_first_name(raw_name: str | None) -> str:
    if not raw_name:
        return ""
    cleaned = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(raw_name))
    for tok in re.findall(r"[А-ЯЁа-яёA-Za-z]{2,24}(?:-[А-ЯЁа-яёA-Za-z]{2,24})?", cleaned):
        low = tok.lower().replace("ё", "е")
        if low in _NON_PERSONAL_NAMES:
            continue
        parts = tok.split("-")
        return "-".join(p[0].upper() + p[1:].lower() for p in parts if p)
    return ""


def _is_likely_female_name(first_name: str) -> bool:
    low = first_name.lower().replace("ё", "е")
    if not re.fullmatch(r"[а-яе-]+", low):
        return False
    if low in _MALE_A_YA_NAMES:
        return False
    return low.endswith(("а", "я"))


def render_for_recipient(template: str, first_name: str) -> str:
    text = normalize_body_template(template, personalize_with_name=False)
    if NAME_TOKEN not in text:
        return text
    clean_name = extract_clean_first_name(first_name)
    if clean_name:
        if _is_likely_female_name(clean_name):
            text = re.sub(r"(?i)\bуважаемый\s+\{имя\}", f"Уважаемая {clean_name}", text)
            text = re.sub(r"(?i)\bдорогой\s+\{имя\}", f"Дорогая {clean_name}", text)
        out = text.replace(NAME_TOKEN, clean_name)
    else:
        out = re.sub(r"(?i)\b(уважаем(?:ый|ая)|дорогой|дорогая)\s+\{имя\}", r"\1 гость", text)
        out = re.sub(r",\s*\{имя\}\s*([!?.])", r"\1", out)
        out = re.sub(r"^\s*\{имя\}\s*,\s*", "", out)
        out = out.replace(NAME_TOKEN, "гость")
        if out:
            out = out[0].upper() + out[1:]
    return re.sub(r"\s{2,}", " ", out).strip()


def _open_default_push_db():
    path = os.environ.get(
        "MASTER_PUSH_DB",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "master_push_subscriptions.sqlite3"),
    )
    if not os.path.exists(path):
        alt = os.path.join(os.path.dirname(os.path.abspath(str(db.DB_PATH))), "master_push_subscriptions.sqlite3")
        if os.path.exists(alt):
            path = alt
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _decrypt_client_name(c, chat_id: int, plain_name: str, name_enc: str, fp: str) -> str:
    if plain_name and extract_clean_first_name(plain_name):
        return plain_name
    if name_enc:
        with contextlib.suppress(Exception):
            import pii_crypto
            dec = pii_crypto.decrypt(name_enc)
            if dec and extract_clean_first_name(dec):
                return dec
    with contextlib.suppress(Exception):
        ws = c.execute(
            """SELECT display_name, tg_first_name FROM web_sessions
               WHERE (chat_id=? OR (length(?)>0 AND phone_hash=?))
                 AND length(coalesce(display_name, tg_first_name, ''))>0
               ORDER BY revoked ASC, last_seen_at DESC LIMIT 1""",
            (chat_id, fp, fp),
        ).fetchone()
        if ws:
            cand = ws[1] or ws[0] or ""
            if extract_clean_first_name(cand):
                return cand
    return ""


def _decrypt_phone(plain_phone: str, phone_enc: str) -> str:
    if plain_phone:
        return plain_phone
    if phone_enc:
        with contextlib.suppress(Exception):
            import pii_crypto
            return pii_crypto.decrypt(phone_enc) or ""
    return ""


def _is_staff_account(c, chat_id: int, phone_raw: str | None = None) -> bool:
    import config
    if not chat_id or chat_id in getattr(config, "FOUNDER_IDS", ()):
        return True
    if c.execute("SELECT 1 FROM masters_telegram WHERE telegram_chat_id=? AND is_active=1", (chat_id,)).fetchone():
        return True
    if c.execute("SELECT 1 FROM admins WHERE telegram_user_id=?", (chat_id,)).fetchone():
        return True
    if c.execute(
        "SELECT 1 FROM web_sessions WHERE chat_id=? AND staff_id IS NOT NULL AND staff_id>0",
        (chat_id,),
    ).fetchone():
        return True
    if phone_raw and hasattr(db, "get_salon_admin_contact") and db.get_salon_admin_contact(phone=phone_raw):
        return True
    return False


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _criteria(args):
    # Never silently broaden a request carrying an unsupported filter.
    if args.keys() - _FILTERS.keys() - {"show_list", "title", "body_template", "personalize_with_name",
                                        "only_with_push_device"}:
        raise ValueError("unsupported_push_filter")
    params = {key: args[key] for key in _FILTERS if key in args}
    for field, spec in _FILTERS.items():
        if field not in params:
            continue
        v = params[field]
        if (type(v) is not {"boolean": bool, "integer": int, "string": str}[spec["type"]]
                or ("enum" in spec and v not in spec["enum"])
                or ("minimum" in spec and not spec["minimum"] <= v <= spec["maximum"])):
            raise ValueError("invalid_push_filter")
    cutoff = params.get("not_visited_since")
    if cutoff is not None and date.fromisoformat(cutoff).isoformat() != cutoff:
        raise ValueError("invalid_date")
    return params


def _staff_id(d, params):
    if "staff_code" not in params:
        return 0
    code = params["staff_code"].strip().upper().replace("M", "М")
    staff = {"М" + str(i): k for i, k in enumerate(sorted(d.staff), 1)}
    if code not in staff:
        raise ValueError("invalid_staff_code")
    return staff[code]


def _eligible(d, params, limit, scope_keys):
    from owner_sandbox_data import guest_keys
    if d.data.get("branch") != ci.BRANCH:
        raise ValueError("invalid_push_branch")
    people = list(d.people.values())
    by_key = dict(zip(guest_keys(people), people))
    if len(by_key) != len(people) or (scope_keys is not None and (
            not isinstance(scope_keys, frozenset) or not scope_keys.issubset(by_key))):
        raise ValueError("expired_push_group")
    scope = by_key if scope_keys is None else scope_keys
    sid = _staff_id(d, params)
    relation = params.get("relation", "any")
    if relation != "any" and not sid:
        raise ValueError("missing_staff_code")
    status = params.get("status", "all")
    cutoff = params.get("not_visited_since")
    days = params.get("min_days_absent", 0)
    eligible = {}
    for key in sorted(scope):
        g = by_key[key]
        p = d.person(g, sid, limit, relation)
        if not p or p["status"] == "check":
            continue
        if params.get("exclude_upcoming_bookings", True) and g["future"]:
            continue
        if status != "all" and p["status"] != status:
            continue
        if cutoff and p["last"] >= cutoff:
            continue
        if days and (p["days"] is None or p["days"] < days):
            continue
        if p["count"] < params.get("min_visits", 0):
            continue
        eligible[key] = g
    # A shared number outside the selected group still makes a match ambiguous.
    counts = Counter(g["card"][1] for g in people)
    unique = {g["card"][1]: (k, g) for k, g in eligible.items()
              if g["card"][1] and counts[g["card"][1]] == 1}
    return len(scope), sid, eligible, unique


def _account_rows(c, only_cid=None):
    # Exclude shared app identities even if only one account selected advertising.
    sql = """SELECT u.id,u.telegram_chat_id,u.phone_hash,u.phone,u.phone_enc,u.name,u.name_enc
             FROM clients u
             WHERE u.telegram_chat_id IS NOT NULL AND u.telegram_chat_id<>0 AND length(u.phone_hash)>0
             AND EXISTS(SELECT 1 FROM app_consent_events e
                        WHERE e.client_id=u.id AND e.purpose='ads' AND e.decision=1)
             AND NOT EXISTS(SELECT 1 FROM clients v WHERE v.phone_hash=u.phone_hash AND v.id<>u.id)
             AND NOT EXISTS(SELECT 1 FROM clients v WHERE v.telegram_chat_id=u.telegram_chat_id AND v.id<>u.id)"""
    if only_cid is not None:
        return c.execute(sql + " AND u.id=?", (only_cid,))
    return c.execute(sql)


def _account(c, row, entry, push_db_fn):
    cid, chat, fp, phone, phone_enc, name, name_enc = row
    key, g = entry
    if fp != g["card"][1] or _is_staff_account(c, chat, _decrypt_phone(phone, phone_enc)):
        return None
    state = app_consent._status(c, db, cid)
    if not all(app_consent.permitted(c, db, cid, channel, state) for channel in ("app", "app_push")):
        return None
    # Capture actual live bindings, not merely a subscription row or a device count.
    # No endpoint, session or name goes into the model or the persisted plan.
    devices = sorted(_fingerprint(pair) for pair in guest_push.bound(push_db_fn or _open_default_push_db, db, chat))
    first = extract_clean_first_name(g["card"][0]) or extract_clean_first_name(
        _decrypt_client_name(c, chat, name, name_enc, fp))
    return dict(key=key, client_id=cid, chat_id=chat, first_name=first, has_push=bool(devices),
                snapshot=_fingerprint([key, cid, chat, fp, sorted(g["cids"]), g["past"], g["future"],
                                       g["pending"], state["revision"], devices, first]))


def _audience(d, params, limit, scope_keys, push_db_fn):
    size, sid, eligible, unique = _eligible(d, params, limit, scope_keys)
    consented = []
    if unique:
        with db._db() as c:
            for row in _account_rows(c):
                entry = unique.get(row[2])
                if entry:
                    candidate = _account(c, row, entry, push_db_fn)
                    if candidate:
                        consented.append(candidate)
    targets = sorted((r for r in consented if r["has_push"]), key=lambda r: r["key"])
    summary = dict(scope_count=size, visit_matched_count=len(eligible), consented_count=len(consented),
                   with_active_push_device_count=len(targets), matched_recipients_count=len(targets))
    signature = _fingerprint([params, limit, sid, list(eligible), summary,
                              [r["snapshot"] for r in targets]])
    return summary, targets, eligible, signature


def _result(summary, targets, eligible, bind_selection):
    result = dict(summary)
    if bind_selection:
        # owner_agent consumes both fields locally and never includes them in tool messages.
        result["_selection_keys"] = [r["key"] for r in targets]
        result["_eligible_keys"] = list(eligible)
    return result


def resolve_consented_targets(d, args: dict, limit: int, *, scope_keys=None, push_db_fn=None):
    summary, targets, _, _ = _audience(d, _criteria(args), limit, scope_keys, push_db_fn)
    return summary, [dict(client_id=r["client_id"], chat_id=r["chat_id"], has_push=True,
                          has_name=bool(r["first_name"])) for r in targets]


def inspect_audience(d, args: dict, limit: int, *, labels=None, push_db_fn=None, scope_keys=None,
                     bind_selection=False) -> dict:
    summary, targets, eligible, _ = _audience(d, _criteria(args), limit, scope_keys, push_db_fn)
    return _result(summary, targets, eligible, bind_selection)


def _filter_description(d, params):
    details = []
    if "staff_code" in params:
        sid = _staff_id(d, params)
        how = {"any": "хотя бы один визит", "primary": "основной мастер",
               "last": "последний визит"}[params.get("relation", "any")]
        details.append(f"{d.master(sid)} ({how})")
    else:
        details.append("Все мастера")
    if params.get("min_visits"):
        where = "у мастера" if "staff_code" in params else "в салоне"
        details.append(f"визитов {where} от {params['min_visits']}")
    if params.get("min_days_absent"):
        details.append(f"дней без визита в салон от {params['min_days_absent']}")
    if params.get("not_visited_since"):
        cutoff = date.fromisoformat(params["not_visited_since"])
        details.append(f"без визитов в салон с {cutoff:%d.%m.%Y} включительно")
    if params.get("status", "all") != "all":
        details.append({"risk": "в зоне риска", "lost": "вероятно потеряны",
                        "active": "недавний визит"}[params["status"]])
    if params.get("exclude_upcoming_bookings", True):
        details.append("без будущих записей")
    else:
        details.append("гости с будущими записями не исключены")
    return " · ".join(details)


def prepare_broadcast(d, args: dict, limit: int, *, push_db_fn=None, scope_keys=None,
                      bind_selection=False) -> tuple[dict, dict | None]:
    import owner_sandbox_cohorts as cohorts
    params = _criteria(args)
    title = str(args.get("title") or "Мужская Эстетика").strip()
    raw = str(args.get("body_template") or "").strip()
    template = normalize_body_template(raw, personalize_with_name=args.get("personalize_with_name", True) is not False)
    if not 2 <= len(title) <= 80 or len(raw) < 4 or len(template) > 500:
        raise ValueError("invalid_push_message")
    summary, targets, eligible, signature = _audience(d, params, limit, scope_keys, push_db_fn)
    result = _result(summary, targets, eligible, bind_selection)
    if not targets:
        return dict(result, status="empty_audience", message="По этим условиям нет доступных получателей Push."), None

    count = len(targets)
    named = sum(bool(r["first_name"]) for r in targets)
    bullets = [
        _filter_description(d, params),
        f"В группе {summary['scope_count']}, по истории и записям подходят {summary['visit_matched_count']}. "
        f"Из них с согласием — {summary['consented_count']}, с доступным Push — {count}.",
        "Копия этого сообщения сохранится в чате приложения.",
        f"Заголовок — {title}",
        f"Пример — «{render_for_recipient(template, 'Иван')}»",
    ]
    if NAME_TOKEN in template and named < count:
        bullets.append(f"Без имени ({count-named}) — «{render_for_recipient(template, '')}»")
    token = cohorts.save(ci.BRANCH, sorted(scope_keys)) if scope_keys is not None else None
    plan = dict(kind="push_broadcast", version=2, title=f"Персональный Push · получателей {count}",
                push_title=title, body_template=template, personalize_with_name=NAME_TOKEN in template,
                bullets=bullets, target_cids=[r["client_id"] for r in targets], recipients_count=count,
                with_push_device_count=count, with_known_first_name_count=named, criteria=params, limit=limit,
                scope_token=token, snapshot=_fingerprint([signature, token, title, template]))
    return dict(result, status="confirmation_prepared", note="Нужно отдельное подтверждение. Ничего не отправлено."), plan


def _revalidate(d, plan, push_db_fn):
    import owner_sandbox_cohorts as cohorts
    if plan["kind"] != "push_broadcast" or plan["version"] != 2:
        return None
    token = plan["scope_token"]
    scope = None
    if token is not None:
        keys = cohorts.resolve(ci.BRANCH, token)
        if not keys or len(set(keys)) != len(keys):
            return None
        scope = frozenset(keys)
    params = _criteria(plan["criteria"])
    _, targets, eligible, signature = _audience(d, params, plan["limit"], scope, push_db_fn)
    if (not targets or len(targets) != plan["recipients_count"]
            or [r["client_id"] for r in targets] != plan["target_cids"]
            or _fingerprint([signature, token, plan["push_title"], plan["body_template"]]) != plan["snapshot"]):
        return None
    return targets, eligible


async def execute_confirmed_broadcast(d, plan: dict, client_push_fn, *, push_db_fn=None) -> dict:
    try:
        validated = _revalidate(d, plan, push_db_fn)
    except Exception:
        validated = None
    if not validated or not callable(client_push_fn):
        return dict(push_sent=False, reply="Не отправила. Не удалось подтвердить прежний список и условия. "
                                           "Нужно заново проверить группу и подготовить новую карточку.")
    targets, eligible = validated
    tag = secrets.token_hex(6)
    sent = devices = 0
    for target in targets:
        cid, chat = target["client_id"], target["chat_id"]
        try:
            # A prior send can await a network provider. Check bindings and consent again
            # before dispatching each subsequent message, never adding a replacement.
            with db._db() as c:
                row = _account_rows(c, cid).fetchone()
                entry = target["key"], eligible[target["key"]]
                if not row or _account(c, row, entry, push_db_fn) != target:
                    break
            title = plan["push_title"]
            body = render_for_recipient(plan["body_template"], target["first_name"])
            hits = await client_push_fn(chat, title=title, body=body, url="/app/?tab=book",
                                        tag=f"marketing-bcast-{tag}-{cid}", data={"event": "marketing.push"},
                                        persist_in_chat=True, chat_text=f"{title}\n\n{body}")
            if int(hits or 0) > 0:
                sent += 1
                devices += int(hits)
            with db._db() as c:
                db._marketing_last_ensure(c)
                c.execute("INSERT OR REPLACE INTO client_marketing_last(client_id,sent_at) VALUES(?,?)",
                          (cid, datetime.now().isoformat(timespec="seconds")))
        except Exception:
            break
    reply = (f"Сервис принял Push для {sent} из {len(targets)} гостей, устройств — {devices}. "
             "Это не подтверждает прочтение.")
    if sent < len(targets):
        reply += " Для остальных отправка Push не подтверждена. Копия могла сохраниться в чате."
    return dict(push_sent=sent > 0, reply=reply)
