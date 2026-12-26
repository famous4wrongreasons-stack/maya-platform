"""Owner iOS/PWA analytics. Only projections enter the worker, only aggregates enter the LLM."""
from __future__ import annotations

import json
import math
from pathlib import Path
import os
import re
import selectors
from time import monotonic
import subprocess
import sys
import tempfile
import threading

from owner_grounding import _MONEY

NAME = "run_analytics_python"
TOOL = {"type": "function", "function": {
    "name": NAME,
    "description": "Произвольный расчёт по локальному обезличенному срезу гостей и визитов. Только чтение.",
    "parameters": {"type": "object", "additionalProperties": False,
        "properties": {
            "purpose": {"type": "string", "minLength": 1, "maxLength": 160},
            "code": {"type": "string", "minLength": 1, "maxLength": 6000},
            "show_guest_list": {"type": "boolean", "description": "Показать владельцу карточку Гости. По умолчанию false."},
        }, "required": ["purpose", "code"]}}}

INSTRUCTIONS = """
В этой сессии доступен run_analytics_python. Общайся естественно. Для нестандартной аналитики,
пересечений списков, когорт по дням, часам, суммам, перетокам, гипотез и свободной математики
смело используй Python. Для изменений YCLIENTS используй yclients_propose_change, для Push
propose_push_broadcast, для журнала обзвона manage_called_guests, для точного личного дохода
со сменами администраторов get_owner_income. Анализ сам по себе ничего не меняет.
Вызов получает purpose (до 160 символов), code (до 6000), show_guest_list (по умолчанию false).
Python 3 без импортов, файлов, сети, print и приватных атрибутов. Доступны math, statistics,
Counter, defaultdict, date, datetime, timedelta, re, itertools, len, sum, min, max, round, abs,
sorted, reversed, enumerate, zip, map, filter, any, all, int, float, str, bool, list, dict, set,
tuple, range, isinstance. Для дат используй fromisoformat, isoformat и срезы строк вместо strptime и strftime. Каждый запуск независим.
DATA — словарь. today (ГГГГ-ММ-ДД), time_msk (ЧЧ:ММ), return_limit_days (целое L),
admin_shift_rate_rub (целое), owner_master_code (код), pay_cycles (зарплатный цикл мастеров Чт–Ср, выплата в четверг: open_cycle={start,end,payday}, previous_cycle={start,end,payday}, is_thursday, default_cycle — для расчёта зарплаты мастерам ВСЕГДА бери даты из pay_cycles, а не календарную неделю Пн–Вс!), masters — список словарей
{code: М1..М5, is_owner: bool, commission_pct: число, доля мастера}, services_catalog — список названий услуг салона.
guests — список словарей. gid (локальное целое от 1), status (active/risk/lost/booked/check/none),
days_absent (целое или None), visits_total, spent_total_rub (целые), last_visit_date,
next_visit_date (ГГГГ-ММ-ДД или пустая строка), primary_master, last_master (код или пустая строка),
visits_by_master, spent_by_master (словари код → число), services_by_name (словарь название услуги → число визитов; для фильтра по услугам ищи по подстроке в нижнем регистре, например 'бород', 'воск', 'стрижк', 'тонир'), is_called, is_pasted, app_consented (bool).
app_consented показывает только согласие. Python не знает, доступно ли устройство для Push.
Для проверки получателей и доступных Push используй inspect_push_audience для той же группы.
Без будущей записи risk от L//2 до L-1 дней, lost от L. Используй готовый status.
visits — список словарей. gid (0 без привязки, не считай отдельным гостем), master (код или OTHER),
date (ГГГГ-ММ-ДД), time (ЧЧ:ММ), weekday (пн=1..вс=7), hour (0..23), attended, is_future (bool),
duration_min, amount_rub (целые), paid_full (1/0/None), services (список названий услуг визита). Для фактических визитов бери attended
и не is_future. Сумма услуг не равна кассе. При неизвестной оплате не делай вывод о долге.
Итог положи в RESULT — небольшой JSON-словарь агрегатов до 15 КБ. Все расчётные числа передай
числами, деньги с суффиксом _rub, проценты _pct, счётчики обычными ключами без начального _
и без date/time/hour/status/id. Используй короткие ключи до 28 символов, средние и проценты округляй до двух знаков. Не выводи строки гостей, контакты, идентификаторы или код.
При отборе гостей (по мастерам, постоянному мастеру, числу посещений, услугам, датам, чеку, отсутствию записи) запиши их gid в GUEST_IDS (список в нужном порядке, [] при пустом отборе).
Сервер сохранит эту группу для уточнений и вернёт её точный размер matched_guests_count.
Если владелец просит найти/показать/открыть гостей («кто из них...», «покажи...», «открой список», «дай базу...»), сразу ставь show_guest_list=true. Для расчёта без нового отбора не задавай GUEST_IDS.
При ошибке поправь код и вызови инструмент снова. Дай вывод по проверенным данным, без кода.
"""

SCOPED_INSTRUCTIONS = """
При выборе группы (кроме all) DATA['guests'] и DATA['visits'] содержат только гостей выбранной группы и их записи.
Не переноси gid из других запусков. Пустая группа
означает отсутствие совпадений. Для нового уточнения фильтруй только внутри этой группы.
"""

_WORKER = Path(__file__).with_name('owner_sandbox_worker.py').resolve()
_SLOT = threading.BoundedSemaphore(1)
_LIST = re.compile(r'(?i)\b(?:спис[ко]\w*|людей|номера?\w*|телефон\w*|контакт\w*|'
                   r'кого\b|кто\s+(?:из|эти|именно|не\s+записан|был)|(?:покажи|выведи|дай|найди|открой)\s+(?:\w+\s+){0,3}(?:гост|клиент|тех|их\b|список))')
_PRIVATE = re.compile(r'(?i)(?:^|_)(?:gids?|ids?|guest_ids?|guest_keys?|cids?|client_ids?|yclients_client_ids?|tail|'
                      r'phone|phone_hash|last4|name|fio|email|token|sandbox_token|контакт|телефон|фио)(?:_|$)')
_FAILURE = {'error': 'Расчёт сейчас недоступен. Не подменяй результат нулём.'}
_INVALID = {'error': 'Верни RESULT как JSON-словарь агрегатов до 15 КБ без контактов, строк гостей и ID. GUEST_IDS — отдельно.'}


def protocol_text(text):
    return bool(re.search(r'(?i)\b(?:run_analytics_python|GUEST_IDS|sandbox_token|matched_guests_count)\b|'
                          r'\bRESULT\s*=|\bDATA\s*\[', text))


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()


def _run(data, code):
    if not sys.platform.startswith('linux'):
        return {'error': 'Unavailable'}
    raw = _json({'data': data, 'code': code})
    if len(raw) > 64 * 1024 * 1024:
        return {'error': 'MemoryError'}
    with tempfile.TemporaryDirectory(prefix='maya-calc-') as cwd:
        with subprocess.Popen([sys.executable, '-I', '-B', '-S', str(_WORKER)],
                              stdin=subprocess.PIPE, cwd=cwd, env={}, close_fds=True,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                output = _exchange(proc, raw, monotonic() + 4.0)
            except (TimeoutError, subprocess.TimeoutExpired):
                proc.kill()
                return {'error': 'Timeout'}
            except BaseException:
                proc.kill()
                raise
    if proc.returncode == -9:
        return {'error': 'Timeout'}
    if proc.returncode or not output:
        return {'error': 'Unavailable'}
    return json.loads(output)


def _exchange(proc, raw, deadline):
    """Bound both wall time and stdout independently of the worker's own checks."""
    pending, result = memoryview(raw), bytearray()
    with selectors.DefaultSelector() as io:
        for stream, operation in ((proc.stdin, selectors.EVENT_WRITE), (proc.stdout, selectors.EVENT_READ)):
            os.set_blocking(stream.fileno(), False)
            io.register(stream, operation)
        while io.get_map():
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            for key, mode in io.select(remaining):
                if mode == selectors.EVENT_WRITE:
                    try:
                        pending = pending[os.write(key.fd, pending[:65536]):]
                    except BrokenPipeError:
                        pending = pending[:0]
                    if not pending:
                        io.unregister(key.fd)
                        proc.stdin.close()
                else:
                    chunk = os.read(key.fd, 16384)
                    if not chunk:
                        io.unregister(key.fd)
                    result.extend(chunk)
                    if len(result) > 512 * 1024:
                        raise ValueError('output_size')
    proc.wait(timeout=max(0, deadline - monotonic()))
    return result


def _error(packet):
    kind = packet.get('error')
    if kind == 'Unavailable':
        return dict(_FAILURE)
    if kind in ('Size', 'Shape'):
        return dict(_INVALID)
    if kind in ('Timeout', 'MemoryError'):
        return {'error': 'Превышен лимит времени или памяти. Упрости расчёт и повтори.'}
    if kind == 'Policy':
        return {'error': 'Недоступная операция. Используй только разрешённые функции без import и приватных атрибутов.'}
    if kind not in ('SyntaxError', 'TypeError', 'KeyError', 'IndexError', 'AttributeError',
                    'ValueError', 'ZeroDivisionError', 'NameError', 'OverflowError', 'StatisticsError'):
        kind = 'RuntimeError'
    line = packet.get('line')
    where = f', строка {line}' if type(line) is int and 0 < line <= 6000 else ''
    return {'error': f'{kind}{where}. Исправь код и повтори расчёт.'}


def _safe(obj, depth=0):
    if depth > 12:
        return False
    if type(obj) is dict:
        return all(isinstance(k, str) and k and not k.startswith('_') and not _PRIVATE.search(k)
                   and _safe(v, depth + 1) for k, v in obj.items())
    if type(obj) is list:
        return all(_safe(v, depth + 1) for v in obj)
    if type(obj) in (int, float):
        return math.isfinite(obj)
    return obj is None or type(obj) in (bool, str)


def grounding_facts(result):
    """Avoid treating arbitrary JSON as the internal by_master report schema."""
    fields = {'values': [], 'values_pct': [], 'values_rub': []}

    def collect(obj, key=''):
        if isinstance(obj, dict):
            for k, v in obj.items():
                collect(v, k)
        elif isinstance(obj, list):
            for v in obj:
                collect(v, key)
        elif type(obj) in (float, int):
            kind = ('values_pct' if 'pct' in key or 'percent' in key or key == 'roas' else
                    'values_rub' if _MONEY.search(key) else 'values')
            fields[kind].append(obj)
    collect(result)
    return fields


def _accept(packet, index, show, has_contact_pii, *, bind_selection=False):
    if not isinstance(packet, dict):
        return dict(_INVALID)
    if 'error' in packet:
        return _error(packet)
    result, ids = packet.get('result'), packet.get('ids')
    if type(result) is not dict or type(ids) is not list or 'error' in result or not _safe(result):
        return dict(_INVALID)
    ordered = list(dict.fromkeys(gid for gid in ids if type(gid) is int and gid in index))
    result.pop('matched_guests_count', None)
    selected = bool(ids) or packet.get('selected') is True
    if selected:
        result['matched_guests_count'] = len(ordered)
    raw = _json(result)
    if len(raw) > 15 * 1024 or has_contact_pii(raw.decode()):
        return dict(_INVALID)
    if bind_selection and selected:
        # Internal only. The caller pins the order once and removes these keys
        # before logging history or returning aggregates to the provider.
        result['_selection_keys'] = [index[gid] for gid in ordered]
    elif show and ordered:
        from owner_sandbox_cohorts import save
        keys = [index[gid] for gid in ordered]
        token = save(503759, keys)
        result['_directory_request'] = {
            'cohort': True, 'context_status': 'all', 'context_staff': 0, 'context_rank': False,
            'context_count': len(keys), 'top_visits': 0,
            'context_filters': {'relation': 'any', 'min_days': 0, 'sandbox_token': token},
        }
    return result


def wants_list(args, question):
    return args.get('show_guest_list') is True or bool(_LIST.search(question))


def execute(d, labels, limit, args, question, has_contact_pii, *, scope_keys=None, bind_selection=False):
    """Caller has authenticated the owner and enabled the tool for this turn."""
    code, purpose = args.get('code'), args.get('purpose')
    if (not isinstance(code, str) or not code.strip() or len(code) > 6000
            or not isinstance(purpose, str) or not purpose.strip() or len(purpose) > 160
            or type(args.get('show_guest_list', False)) is not bool):
        return {'error': 'Проверь purpose (до 160 символов), code (до 6000) и show_guest_list (bool).'}
    if d.data.get('branch') != 503759:
        return dict(_FAILURE)
    if d.now.timestamp() - float(d.data.get('updated') or 0) > 86400:
        return {'error': 'Срез старше суток. Обнови сводку салона.'}
    if not _SLOT.acquire(timeout=0.25):
        return {'error': 'Расчёт занят. Повтори чуть позже.'}
    try:
        from owner_sandbox_data import build_data, StaleScope
        try:
            data, index = build_data(d, labels, limit, 503759, scope_keys=scope_keys)
        except StaleScope:
            return {'error': 'Состав группы изменился. Запроси новый отбор. Не считай по всей базе.'}
        packet = _run(data, code)
        if (args.get('show_guest_list') is True and 'result' in packet
                and not packet.get('selected') and not packet.get('ids')):
            return {'error': 'Для карточки запиши отобранные gid в список GUEST_IDS и повтори расчёт.'}
        return _accept(packet, index, wants_list(args, question), has_contact_pii,
                       bind_selection=bind_selection)
    except Exception:
        # Never include payload, generated source, exception text or worker stderr.
        return dict(_FAILURE)
    finally:
        _SLOT.release()
