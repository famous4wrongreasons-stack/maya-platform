"""Server-side pasted guest list vault & persistent call-tracking registry for MAYA CEO.

Privacy invariant:
- Raw guest names and phone numbers pasted by the salon owner NEVER leave this server
  and NEVER enter LLM prompts or persistent plaintext logs.
- Guests are matched and stored strictly as HMAC-SHA256 `phone_hash` digests
  (`pii_crypto.hash_phone`, identical to `Directory.people[k]["card"][1]`),
  or `cid:<id>` when a CRM card has no phone number.
"""
from __future__ import annotations

import re
import time
from collections import Counter

import club_insights as ci
import database as db
import pii_crypto

BRANCH = 503759

_DATE_SPAN_RE = re.compile(
    r'(?<!\d)(?:20\d{2}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}(?:[./](?:19|20)?\d{2})?)'
    r'(?:\s*(?:[-–—]|по|до)\s*(?:20\d{2}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}(?:[./](?:19|20)?\d{2})?))?(?!\d)'
)
_PHONE_MATCH_RE = re.compile(
    r'(?<!\d)(?:\+?[78][\s().-]*)?(?:\d[\s().-]*){9}\d(?!\d|\s*(?:₽|руб))'
)
_MASKED_TAIL_LINE_RE = re.compile(
    r'(?m)^\s*(?:\d+[.)]\s*)?([А-ЯЁA-Zа-яёa-z][^\n—–•0-9]{0,60}?)\s*[—–-]\s*[•*·]{2,}\s*(\d{4})(?:\s*\([^\n)]*\))?\s*$'
)
_STRUCTURED_GUEST_LINE_RE = re.compile(
    r'(?m)^[ \t]*(?:\d+[.)][ \t]*)?[^\n+0-9]{0,75}?[—–:-][ \t]*(?:\+?[78][\s().-]*)?(?:\d[\s().-]*){9}\d(?:[ \t]*\([^\n)]*\))?[ \t]*$'
)
_INLINE_GUEST_ITEM_RE = re.compile(
    r'(?:(?:\b\d+[.)]\s*)?(?:[А-ЯЁ][а-яё-]{1,}(?:\s+[А-ЯЁ][а-яё-]{1,})?\s*[—–:-]\s*))?'
    r'(?:\+?[78][\s().-]*)?(?:\d[\s().-]*){9}\d'
    r'(?:\s*\([^)\n]{0,140}(?:виз|дн\.|без\s+визита|мастер)[^)\n]{0,80}\))?'
)
_PAREN_VISIT_META_RE = re.compile(
    r'\(\s*\d+\s*виз\.[^)\n]{0,140}\)'
)
_CALL_OR_LIST_CONTEXT_RE = re.compile(
    r'(?i)\b(?:обзвон\w*|позвон\w*|звонил\w*|прозвон\w*|дозвон\w*|не\s+дозвон\w*|'
    r'виз\.|без\s+визита|из\s+списка|в\s+списке|список|групп\w*\s+риск\w*|зон\w*\s+риск\w*|'
    r'потерян\w*|не\s+успел\w*|остал\w*|оставш\w*|исключ\w*|вычт\w*|вычест\w*|убер\w*|убра\w*|свер\w*)\b'
)
_SINGLE_ADMIN_MUTATION_RE = re.compile(
    r'(?i)\b(?:запиш\w*|созда\w*\s+запис\w*|перенес\w*\s+запис\w*|отмен\w*\s+запис\w*|'
    r'найм\w*|наня\w*|приня\w*\s+на\s+работу|увол\w*|добав\w*\s+сотрудник\w*)\b'
)


def install(conn) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS salon_called_guests (
            branch INTEGER NOT NULL,
            guest_key TEXT NOT NULL,
            tail TEXT NOT NULL DEFAULT '',
            added_at INTEGER NOT NULL,
            PRIMARY KEY (branch, guest_key)
        );
        CREATE INDEX IF NOT EXISTS idx_salon_called_branch_at
            ON salon_called_guests(branch, added_at);

        CREATE TABLE IF NOT EXISTS salon_pasted_batch (
            branch INTEGER NOT NULL,
            pos INTEGER NOT NULL,
            guest_key TEXT NOT NULL,
            tail TEXT NOT NULL DEFAULT '',
            pasted_at INTEGER NOT NULL,
            PRIMARY KEY (branch, pos)
        );
        """
    )


def guest_key_for_entry(g: dict) -> str:
    card = g.get("card") or ()
    digest = card[1] if len(card) > 1 else ""
    if digest:
        return str(digest)
    cids = g.get("cids") or ()
    return f"cid:{int(cids[0])}" if cids else ""


def load_called_keys(branch: int = BRANCH) -> set[str]:
    try:
        with db._db() as c:
            install(c)
            rows = c.execute(
                "SELECT guest_key FROM salon_called_guests WHERE branch=?",
                (int(branch),),
            ).fetchall()
        return {str(r[0]) for r in rows if r and r[0]}
    except Exception:
        return set()


def _save_pasted_batch(items: list[tuple[str, str]], branch: int = BRANCH) -> None:
    now_ts = int(time.time())
    with db._db() as c:
        install(c)
        c.execute("BEGIN IMMEDIATE")
        c.execute("DELETE FROM salon_pasted_batch WHERE branch=?", (int(branch),))
        for idx, (gkey, tail) in enumerate(items, 1):
            c.execute(
                "INSERT INTO salon_pasted_batch(branch, pos, guest_key, tail, pasted_at) VALUES(?,?,?,?,?)",
                (int(branch), idx, gkey, tail, now_ts),
            )


def load_pasted_keys(branch: int = BRANCH) -> set[str]:
    try:
        return {k for k, _ in _load_last_pasted_batch(branch=branch) if k}
    except Exception:
        return set()


def _load_last_pasted_batch(branch: int = BRANCH, max_age_sec: int = 86400 * 3) -> list[tuple[str, str]]:
    cutoff = int(time.time()) - max_age_sec
    with db._db() as c:
        install(c)
        rows = c.execute(
            "SELECT guest_key, tail FROM salon_pasted_batch WHERE branch=? AND pasted_at>=? ORDER BY pos",
            (int(branch), cutoff),
        ).fetchall()
    return [(str(r[0]), str(r[1] or "")) for r in rows if r and r[0]]


def _canonical_phone_digits(raw_match: str) -> str:
    digits = re.sub(r"\D", "", raw_match or "")
    if len(digits) == 10 and digits.startswith("9"):
        return "7" + digits
    if len(digits) == 11 and digits[0] in ("7", "8"):
        return "7" + digits[1:]
    return digits if len(digits) in (10, 11) and len(set(digits)) > 2 else ""


def extract_pasted_guest_list(question: str, d, scrub_fn=None) -> tuple[dict | None, str]:
    """If `question` contains a pasted client list (or call-tracking phone entries),
    extract phone hashes server-side and return `(pasted_meta, pii_free_question)`.
    Otherwise return `(None, question)`.
    """
    if not isinstance(question, str) or not question.strip():
        return None, question

    without_dates = _DATE_SPAN_RE.sub(" ", question)
    raw_phones = [m.group(0) for m in _PHONE_MATCH_RE.finditer(without_dates)]
    valid_phones: list[str] = []
    for rp in raw_phones:
        canon = _canonical_phone_digits(rp)
        if canon:
            valid_phones.append(canon)

    masked_matches = list(_MASKED_TAIL_LINE_RE.finditer(question))
    total_detected = len(valid_phones) + len(masked_matches)
    if total_detected == 0:
        return None, question

    if total_detected == 1:
        # Single phone: only treat as call-list entry when call/list markers exist
        # and it's NOT a single YCLIENTS booking/hire command.
        if _SINGLE_ADMIN_MUTATION_RE.search(question) or not _CALL_OR_LIST_CONTEXT_RE.search(question):
            return None, question

    ordered_items: list[tuple[str, str]] = []
    seen_keys: set[str] = set()

    for canon in valid_phones:
        ph_hash = pii_crypto.hash_phone(canon)
        if ph_hash and ph_hash not in seen_keys:
            seen_keys.add(ph_hash)
            ordered_items.append((ph_hash, canon[-4:]))

    if masked_matches and d is not None:
        by_name_tail: dict[tuple[str, str], str] = {}
        for g in d.people.values():
            nm = ci.normalized((g.get("card") or [""])[0])
            tl = str((g.get("card") or ["", "", ""])[2] or "")[-4:]
            gk = guest_key_for_entry(g)
            if nm and tl and gk:
                by_name_tail.setdefault((nm, tl), gk)
        for mm in masked_matches:
            nm = ci.normalized(mm.group(1))
            tl = mm.group(2)
            gk = by_name_tail.get((nm, tl))
            if gk and gk not in seen_keys:
                seen_keys.add(gk)
                ordered_items.append((gk, tl))

    if not ordered_items:
        return None, question

    _save_pasted_batch(ordered_items)

    # Strip structured guest rows and inline phone+name items while keeping owner's prose
    rem = _STRUCTURED_GUEST_LINE_RE.sub(" ", question)
    rem = _MASKED_TAIL_LINE_RE.sub(" ", rem)
    rem = _PAREN_VISIT_META_RE.sub(" ", rem)
    rem = _INLINE_GUEST_ITEM_RE.sub(" ", rem)
    # Remove orphaned list numbering like "1." / "15)" left behind after stripping items
    rem = re.sub(r"(?m)^\s*\d{1,4}[.)]\s*", " ", rem)
    rem = re.sub(r"\b\d{1,4}[.)]\s*(?=[,\n]|$)", " ", rem)

    if callable(scrub_fn):
        rem = scrub_fn(rem, d)
    # Remove any residual anonymizer placeholders coming from stripped guest rows
    rem = re.sub(r"\[(?:гость|имя|телефон|номер|адрес|email|почта|карта|ник)\]", " ", rem, flags=re.I)
    rem = re.sub(r"[ \t—–•·]+", " ", rem)
    rem = re.sub(r"\s*\n\s*", " ", rem).strip(" ,.;:—–-")

    user_note = rem if len(rem) >= 2 else "Сверь этот вставленный список гостей с контекстом разговора."
    count = len(ordered_items)
    llm_question = f"Вставлен список гостей ({count} клиентов). {user_note}"
    short_note = rem[:220] if rem else "Список номеров"
    history_question = f"[Список гостей · {count} чел.] {short_note}".strip()

    meta = {
        "items": ordered_items,
        "keys": [k for k, _ in ordered_items],
        "count": count,
        "history_question": history_question,
        "user_note": user_note,
    }
    return meta, llm_question


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "manage_called_guests",
            "description": (
                "Учёт обзвоненных гостей и сверка вставленного владельцем списка номеров с базой YCLIENTS "
                "(например, с группой риска status='risk' или потерянными status='lost'). "
                "Используй: "
                "1) action='mark_called' — когда владелец вставил список гостей/номеров и пишет «этих я обзвонил», "
                "«мы им позвонили», «убери их из списка», «кто остался необзвоненным» (добавляет номера в журнал обзвона, "
                "сверяет с группой target_status и сразу выводит карточку оставшихся необзвоненных гостей с телефонами); "
                "2) action='compare' — просто сверить вставленный список с группой без сохранения в журнал обзвона; "
                "3) action='show_uncalled' — показать список тех, кому ещё НЕ звонили в группе target_status с учётом ранее сохранённых обзвонов; "
                "4) action='unmark_pasted' — убрать вставленный список из обзвоненных; "
                "5) action='status' — проверить, сколько всего гостей сейчас отмечено обзвоненными и сколько осталось; "
                "6) action='clear_all' — полностью очистить список обзвоненных для нового обзвона."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["action"],
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["mark_called", "compare", "show_uncalled", "unmark_pasted", "status", "clear_all"],
                        "description": "Операция с журналом обзвона и сверкой списков.",
                    },
                    "target_status": {
                        "type": "string",
                        "enum": ["risk", "lost", "active", "booked", "all"],
                        "description": "Целевая группа YCLIENTS для сверки и выдачи остатка необзвоненных (по умолчанию 'risk' — зона риска).",
                    },
                    "staff_code": {
                        "type": "string",
                        "description": "Код мастера М1..М5, если нужен остаток только по одному мастеру. Опусти для всего салона.",
                    },
                    "min_visits": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 9999,
                        "description": "Минимум завершённых визитов (0 — без фильтра).",
                    },
                    "show_remaining_list": {
                        "type": "boolean",
                        "description": "Вывести под ответом интерактивную карточку оставшихся необзвоненных гостей с телефонами и кнопкой «Скопировать весь список» (по умолчанию true).",
                    },
                },
            },
        },
    }
]


def execute(d, args: dict, limit: int, labels: dict, pasted_meta: dict | None = None) -> dict:
    action = str(args.get("action") or "status")
    target_status = str(args.get("target_status") or "risk")
    if target_status not in ("risk", "lost", "active", "booked", "all"):
        target_status = "risk"

    sid = 0
    staff_code = args.get("staff_code")
    if staff_code:
        norm_code = str(staff_code).upper().replace("M", "М")
        for k_sid, v_lbl in labels.items():
            if v_lbl == norm_code:
                sid = int(k_sid)
                break
        if not sid:
            raise ValueError("invalid_staff_code")

    min_visits = int(args.get("min_visits") or 0)
    show_remaining = args.get("show_remaining_list")
    if show_remaining is None:
        show_remaining = action in ("mark_called", "compare", "show_uncalled")

    pasted_items: list[tuple[str, str]] = []
    if isinstance(pasted_meta, dict) and pasted_meta.get("items"):
        pasted_items = list(pasted_meta["items"])
    elif action in ("mark_called", "compare", "unmark_pasted"):
        pasted_items = _load_last_pasted_batch()

    pasted_keys = {k for k, _ in pasted_items if k}
    added_now = 0
    removed_now = 0
    now_ts = int(time.time())

    with db._db() as c:
        install(c)
        c.execute("BEGIN IMMEDIATE")
        if action == "clear_all":
            removed_now = c.execute(
                "SELECT COUNT(*) FROM salon_called_guests WHERE branch=?", (BRANCH,)
            ).fetchone()[0]
            c.execute("DELETE FROM salon_called_guests WHERE branch=?", (BRANCH,))
            c.execute("DELETE FROM salon_pasted_batch WHERE branch=?", (BRANCH,))
        elif action == "mark_called" and pasted_items:
            existing = {
                str(r[0])
                for r in c.execute(
                    "SELECT guest_key FROM salon_called_guests WHERE branch=?", (BRANCH,)
                ).fetchall()
            }
            for gkey, tail in pasted_items:
                if gkey not in existing:
                    c.execute(
                        "INSERT OR IGNORE INTO salon_called_guests(branch, guest_key, tail, added_at) VALUES(?,?,?,?)",
                        (BRANCH, gkey, tail, now_ts),
                    )
                    existing.add(gkey)
                    added_now += 1
        elif action == "unmark_pasted" and pasted_keys:
            for gkey in pasted_keys:
                cur = c.execute(
                    "DELETE FROM salon_called_guests WHERE branch=? AND guest_key=?",
                    (BRANCH, gkey),
                )
                removed_now += cur.rowcount

        saved_called_keys = {
            str(r[0])
            for r in c.execute(
                "SELECT guest_key FROM salon_called_guests WHERE branch=?", (BRANCH,)
            ).fetchall()
            if r and r[0]
        }

    # Index all CRM guests by guest_key so we can inspect current statuses accurately
    crm_by_key: dict[str, list[tuple[dict, dict]]] = {}
    for g in d.people.values():
        gk = guest_key_for_entry(g)
        p_all = d.person(g, 0, limit)
        if gk and p_all:
            crm_by_key.setdefault(gk, []).append((p_all, g))

    pasted_matched_keys = {k for k in pasted_keys if k in crm_by_key}
    pasted_status_counts: Counter = Counter()
    for k in pasted_matched_keys:
        # Use primary record status for this phone hash
        statuses = [p["status"] for p, _ in crm_by_key[k]]
        chosen_st = (
            "booked" if "booked" in statuses
            else "risk" if "risk" in statuses
            else "lost" if "lost" in statuses
            else "active" if "active" in statuses
            else statuses[0]
        )
        pasted_status_counts[chosen_st] += 1

    saved_booked_count = 0
    for k in saved_called_keys:
        if k in crm_by_key and any(p["status"] == "booked" for p, _ in crm_by_key[k]):
            saved_booked_count += 1

    # Evaluate the target cohort (e.g. salon-wide 'risk' = 134) using exact Directory._matches rules
    base_params: dict[str, object] = {"status": target_status, "staff_id": sid, "relation": "any", "min_days": 0}
    if min_visits > 0:
        base_params["min_visits"] = min_visits
    target_matches = d._matches(base_params, limit, True, d.people.values())
    target_total = len(target_matches)

    effective_called = saved_called_keys if action != "compare" else (saved_called_keys | pasted_keys)
    pasted_in_target = 0
    called_in_target = 0
    remaining_uncalled = 0
    uncalled_by_master: Counter = Counter()
    name_to_code = {d.master(m_sid): code for m_sid, code in labels.items()}

    for p, g in target_matches:
        gk = guest_key_for_entry(g)
        if gk in pasted_keys:
            pasted_in_target += 1
        if gk in effective_called:
            called_in_target += 1
        else:
            remaining_uncalled += 1
            m_name = p.get("usual") or p.get("last_master") or ""
            m_code = name_to_code.get(m_name, "")
            if m_code:
                uncalled_by_master[m_code] += 1

    result: dict[str, object] = {
        "operation": action,
        "target_group": target_status,
        "target_cohort_total": target_total,
        "pasted_contacts_count": len(pasted_keys),
        "pasted_matched_in_yclients": len(pasted_matched_keys),
        "pasted_in_target_cohort": pasted_in_target,
        "pasted_already_booked": pasted_status_counts["booked"],
        "pasted_in_lost": pasted_status_counts["lost"],
        "pasted_in_active": pasted_status_counts["active"],
        "newly_marked_called": added_now,
        "removed_from_called": removed_now,
        "total_called_in_log": len(saved_called_keys),
        "called_overlap_with_target": called_in_target,
        "called_who_already_booked": saved_booked_count,
        "remaining_uncalled_in_target": remaining_uncalled,
        "remaining_uncalled_by_master": dict(sorted(uncalled_by_master.items())),
    }

    if action in ("mark_called", "show_uncalled") and show_remaining and action != "clear_all":
        c_filters: dict[str, object] = {"relation": "any", "min_days": 0, "exclude_called": 1}
        if min_visits > 0:
            c_filters["min_visits"] = min_visits
        result["_directory_request"] = {
            "cohort": True,
            "context_status": target_status,
            "context_staff": sid,
            "context_rank": True,
            "context_count": 0,
            "top_visits": 0,
            "context_filters": c_filters,
        }
    elif action == "compare" and (pasted_keys or saved_called_keys) and show_remaining:
        c_filters = {"relation": "any", "min_days": 0, "exclude_called": 1, "exclude_pasted": 1}
        if min_visits > 0:
            c_filters["min_visits"] = min_visits
        result["_directory_request"] = {
            "cohort": True,
            "context_status": target_status,
            "context_staff": sid,
            "context_rank": True,
            "context_count": 0,
            "top_visits": 0,
            "context_filters": c_filters,
        }

    return result
