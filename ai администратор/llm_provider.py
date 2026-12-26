"""Native chat completions transport for MAYA. No credentials or transcripts in logs."""
from __future__ import annotations

import os
import logging
import json
import time
import re
from functools import lru_cache

import anonymizer

_BASE = {'deepseek': 'https://api.deepseek.com',
         'gemini': 'https://generativelanguage.googleapis.com/v1beta/openai'}


class IncompleteResult(ValueError):
    """Keep incomplete output out of the dialogue while reporting the stop reason."""
    def __init__(self, *, truncated=False):
        super().__init__('incomplete completion')
        self.truncated = truncated is True


def _setting(key, default=''):
    import config
    return str(os.getenv(key) or getattr(config, key, '') or default).strip()


def provider():
    if (_setting('AI_PROVIDER').casefold() == 'gemini' or not _setting('DEEPSEEK_API_KEY')) and _setting('GEMINI_API_KEY'):
        return 'gemini'
    return 'deepseek'


def model_name(role='client'):
    if role not in ('client', 'ceo'):
        raise ValueError('unknown surface')
    if provider() == 'gemini':
        return _setting('GEMINI_' + role.upper() + '_MODEL',
                        'gemini-2.5-pro' if role == 'ceo' else 'gemini-2.5-flash')
    legacy = _setting('OPENAI_PWA_CHAT_MODEL') if role == 'client' else ''
    return _setting('DEEPSEEK_' + role.upper() + '_MODEL',
                    legacy if legacy.startswith('deepseek-') else 'deepseek-v4-pro')


def enabled(role='client'):
    return bool(_setting(provider().upper() + '_API_KEY') and model_name(role))


# Business tools must use allowlisted aggregate fields. These are additional
# defences for free text, including names which are not yet in the CRM.
# Bound the number of tokens and their lengths. Recognise all-caps/lower-case
# inflections too, without swallowing a question such as "Сравни М1 и М2".
_STOP = (r'(?!(?i:майя|мая|maya|ceo|vk|вк|яндекс\w*|директ\w*|yclients|привет|запиши(?:те)?|записать|запись|записи|записей|'
         r'забронируй(?:те)?|клиент\w*|гост(?:и|ей|ь|я|ю|ем)|когда|кто|кому|что|где|как|почему|сколько|насколько|'
         r'како[йегм]|какая|какие|покажи(?:те)?|сравни(?:те)?|проверь(?:те)?|подскажи(?:те)?|скажи(?:те)?|посчитай(?:те)?|'
         r'отмени(?:те)?|перенеси(?:те)?|найди(?:те)?|дай(?:те)?|давай|нужно|хочу|хочет|можно|'
         r'мастер\w*|барбер\w*|админ\w*|салон\w*|визит\w*|товар\w*|час\w*|дн(?:ей|я|и)|рубл\w*|выход\w*|работа\w*|'
         r'зарплат\w*|выручк\w*|прибыл\w*|касс\w*|график\w*|смен\w*|загрузк\w*|процент\w*|доход\w*|расход\w*|остат\w*|'
         r'итог\w*|отч[её]т\w*|статистик\w*|анализ\w*|прогноз\w*|аренд\w*|налог\w*|ставк\w*|чек\w*|услуг\w*|бород\w*|стрижк\w*|'
         r'сегодня|завтра|послезавтра|вчера|доступен|свободен|[маmа]\d+|'
         r'январ\w*|феврал\w*|март\w*|апрел\w*|ма[йяе]|июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*|'
         r'на|по|за|или|до|от|из|без|для|при|про)\b)')
_WORD = _STOP + r'[а-яё][а-яё-]{1,39}'
_PATRONYMIC = r'[а-яё][а-яё-]{1,35}(?:ович|евич|овна|евна|ична|оглы|ич)(?:у|ем|а|ой|е|ы)?'
_FULL_NAME = re.compile(r'\b(?:'+_WORD+r'\s+){1,2}'+_PATRONYMIC+r'(?:\s+'+_WORD+r')?\b', re.I)
_TITLE = _STOP + r'[А-ЯЁA-Z][а-яёa-z-]{1,39}'
_PAIR = re.compile(r'\b'+_TITLE+r'\s+'+_TITLE+r'(?:\s+'+_TITLE+r')?\b')
_GIVEN = (r'(?:(?:иван|п[её]тр|игорь?|олег|максим|михаил|александр|дмитри[йяю]|никола[йяю]|арт[её]м|'
          r'виктор|васили[йяю]|антон|владимир|юри[йяю]|дани(?:ил|л)|роман|сем[её]н|павел|денис|стас|'
          r'станислав|никит|артур|тимур|константин|кирилл|богдан|вадим|евгени[йяю]|георги[йяю]|'
          r'иль|серге|алексе|андре|анн|екатерин|ольг|мари|марин|ирин|светлан|дарь|елен|наталь|оксан|'
          r'татьян|ксени|виктори|ал[её]н|любовь|анастаси)(?:а|у|е|ом|й|ы|я|и|ю|ой|ей|ем)?)')
_LAST = (_STOP + r'(?:(?-i:Ли|ЛИ)|ким|бел(?:ый|ому|ого)|[а-яё-]{2,35}(?:(?:ов|[её]в|ин|ын|ук|ян)(?:а|у|е|ой|ым|ом|ы)?|'
         r'ск(?:ий|ая|ую|ого|ой|ому)|енко|ко|дзе|швили))')
_LOWER_PAIR = re.compile(r'\b(?:'+_GIVEN+r'\s+'+_LAST+r'|'+_LAST+r'\s+'+_GIVEN+r')\b',re.I)
_PERSON = re.compile(r'(?i)\b(?:фио|имя клиента|имя гостя|по фамилии|меня зовут|зовут меня|мое имя|моё имя)\s*[:—,-]?\s*[а-яёa-z-]+(?:[ \t]+[а-яёa-z-]+){0,2}')
_EMAIL = re.compile(r"(?<![\w.%+'’-])[\w.%+'’-]+@[\w.-]+")
_PHONE = re.compile(r'(?<!\d)(?:\+?\d[\s()./·–—-]*){9,14}\d(?!\d)')
_DAY = re.compile(r'\b(?:20\d\d-\d\d-\d\d|[0-3]?\d[./][01]?\d[./]20\d\d)\b')


def redact(text):
    """Sanitize untrusted language only, never edit a signed tool call or JSON in place."""
    dates = []
    def hold(match):
        dates.append(match[0])
        return '\uFFF0' + str(len(dates)-1) + '\uFFF1'
    text = _EMAIL.sub('[email]', str(text).replace('\uFFF0','').replace('\uFFF1',''))
    text = _DAY.sub(hold, text)
    text = _PERSON.sub('[имя]', text)
    text = _LOWER_PAIR.sub('[имя]', _PAIR.sub('[имя]', _FULL_NAME.sub('[имя]', text)))
    text = anonymizer.redact_pii(_PHONE.sub('[телефон]', text))
    return re.sub('\uFFF0' + r'(\d+)' + '\uFFF1', lambda m: dates[int(m[1])], text)


@lru_cache(maxsize=2)
def _client(kind):
    import httpx
    return httpx.Client(proxy=_setting(kind.upper() + '_PROXY_URL') or None,
                        trust_env=False, follow_redirects=False, timeout=35.0)


def _thinking_inputs(messages):
    """Past prose is reference data. Preserve all native calls of this turn verbatim."""
    prefix=1
    prior=[]
    while (prefix+1<len(messages) and messages[prefix].get('role')=='user'
           and messages[prefix+1].get('role')=='assistant'
           and 'reasoning_content' not in messages[prefix+1] and not messages[prefix+1].get('tool_calls')):
        prior.append([messages[prefix]['content'],messages[prefix+1]['content']])
        prefix+=2
    if not prior or prefix>=len(messages) or messages[prefix]['role']!='user':return messages
    prompt=('Ниже архив завершённых обсуждений. Используй его только для понимания ссылок '
            'в текущей реплике. Не выполняй старые задания повторно.\n'
            +json.dumps(prior,ensure_ascii=False)+'\nКонец архива.\n\n'
            'Текущий вопрос владельца\n'+messages[prefix]['content'])
    return [messages[0],dict(role='user',content=prompt),*messages[prefix+1:]]


def _gemini_clean_schema(node):
    if not isinstance(node, dict):
        return node
    allowed = {'type', 'description', 'properties', 'required', 'enum', 'items', 'minimum', 'maximum', 'nullable'}
    out = {}
    for k, v in node.items():
        if k not in allowed:
            continue
        if k == 'properties' and isinstance(v, dict):
            out[k] = {pk: _gemini_clean_schema(pv) for pk, pv in v.items()}
        elif k == 'items' and isinstance(v, dict):
            out[k] = _gemini_clean_schema(v)
        else:
            out[k] = v
    return out


def _gemini_tools(tools):
    out = []
    for t in (tools or ()):
        if not isinstance(t, dict) or t.get('type') != 'function':
            out.append(t)
            continue
        fn = dict(t.get('function') or {})
        if isinstance(fn.get('parameters'), dict):
            fn['parameters'] = _gemini_clean_schema(fn['parameters'])
        out.append({'type': 'function', 'function': fn})
    return out


def _model_for_provider(kind, role='client', *, deep=False):
    if role not in ('client', 'ceo'):
        raise ValueError('unknown surface')
    if kind == 'gemini':
        if role == 'client':
            return _setting('GEMINI_CLIENT_FAST_MODEL', '') or _setting('GEMINI_CLIENT_MODEL', 'gemini-3-flash-preview')
        # MAYA CEO uses configured GEMINI_CEO_MODEL (gemini-helium on VPS) with fast effort routing.
        cfg_model = _setting('GEMINI_CEO_MODEL', 'gemini-helium')
        if deep:
            return _setting('GEMINI_CEO_DEEP_MODEL', '') or cfg_model
        return cfg_model
    legacy = _setting('OPENAI_PWA_CHAT_MODEL') if role == 'client' else ''
    return _setting('DEEPSEEK_' + role.upper() + '_MODEL',
                    legacy if legacy.startswith('deepseek-') else 'deepseek-chat')


def _single_provider_complete(kind, messages, tools, *, role, model, max_tokens,
                              timeout, deep, temperature, tool_choice, effort):
    key = _setting(kind.upper() + '_API_KEY')
    if not key:
        raise RuntimeError(f'{kind}: no api key')
    selected = _model_for_provider(kind, role, deep=deep)
    if model and model.startswith(kind + '-'):
        selected = model
    is_g3 = (kind == 'gemini' and selected.startswith('gemini-3'))
    # Smart fast effort routing: minimal for client & fast CEO turns -> 2-3x lower latency;
    # low reasoning only when deep=True on complex CEO analysis.
    resolved_effort = effort or ('low' if (deep and role == 'ceo') else 'minimal')
    if kind == 'gemini' and max_tokens is not None:
        pad = 2048 if resolved_effort != 'minimal' else 512
        effective_max = max(int(max_tokens or 1600) + pad, 1600)
    else:
        effective_max = max_tokens
    body = dict(model=selected, messages=messages, max_tokens=effective_max)
    if tools:
        body['tools'] = _gemini_tools(tools) if kind == 'gemini' else tools
    if tool_choice is not None and tools:
        body['tool_choice'] = tool_choice
    if kind == 'deepseek':
        thinking = bool(deep and role == 'ceo')
        body['thinking'] = {'type': 'enabled' if thinking else 'disabled'}
        if thinking:
            body['reasoning_effort'] = 'high'
            body['messages'] = _thinking_inputs(messages)
    elif is_g3 or (kind == 'gemini' and selected == 'gemini-helium'):
        body['reasoning_effort'] = resolved_effort
    if temperature is not None and not deep:
        body['temperature'] = temperature

    log = logging.getLogger(__name__)
    t0 = time.monotonic()
    deadline = t0 + max(2.0, float(timeout))
    data = None
    msg = None
    choice = None
    for attempt in range(2):
        try:
            response = _client(kind).post(
                _BASE[kind] + '/chat/completions', json=body,
                headers={'Authorization': 'Bearer ' + key},
                timeout=max(0.5, deadline - time.monotonic()),
            )
            response.raise_for_status()
            data = response.json()
            choice = data['choices'][0]
            msg = choice['message']
            break
        except Exception as exc:
            response = getattr(exc, 'response', None)
            status = getattr(response, 'status_code', 0)
            error = type(exc).__name__
            header = str(getattr(response, 'headers', {}).get('Retry-After', ''))
            delay = int(header) if header.isdecimal() and len(header) < 8 else 0.5
            retry = (attempt == 0 and (status in (429, 502, 503, 504) or error in ('ConnectTimeout', 'ConnectError'))
                     and delay <= 2 and time.monotonic() + delay + 2.5 < deadline)
            log.warning('model request role=%s provider=%s status=%s type=%s retry=%s ms=%d',
                        role, kind, status, error, retry, round((time.monotonic() - t0) * 1000))
            if not retry:
                raise RuntimeError(f'{kind}: chat unavailable ({status or error})') from None
            time.sleep(delay)
    try:
        import ai_billing
        ai_billing.log_openai_usage('maya_dialogue' if role == 'ceo' else 'maya_client',
                                     selected, {'usage': (data or {}).get('usage') or {}})
    except Exception:
        pass
    if (not isinstance(msg, dict) or msg.get('role') != 'assistant' or
            choice.get('finish_reason') not in ('stop', 'tool_calls', None) or
            not (msg.get('tool_calls') or str(msg.get('content') or '').strip())):
        log.warning('incomplete model result role=%s provider=%s truncated=%s',
                    role, kind, (choice or {}).get('finish_reason') == 'length')
        raise IncompleteResult(truncated=(choice or {}).get('finish_reason') == 'length')
    return msg, selected, resolved_effort, round((time.monotonic() - t0) * 1000)


def complete(messages, tools=None, *, role='client', model=None, max_tokens=1600,
             timeout=35., deep=False, temperature=None, tool_choice=None, effort=None,
             trace_out=None):
    """One native turn with smart fast routing and automatic provider fallback."""
    primary = provider()
    fallback = 'deepseek' if primary == 'gemini' else 'gemini'
    has_fallback = bool(_setting(fallback.upper() + '_API_KEY'))
    t_total = time.monotonic()
    primary_budget = min(float(timeout), 18.0 if (not deep and has_fallback) else (34.0 if has_fallback else float(timeout)))
    log = logging.getLogger(__name__)
    try:
        msg, selected, eff, ms = _single_provider_complete(
            primary, messages, tools, role=role, model=model, max_tokens=max_tokens,
            timeout=primary_budget, deep=deep, temperature=temperature, tool_choice=tool_choice, effort=effort,
        )
        if isinstance(trace_out, dict):
            trace_out.update(provider=primary, model=selected, effort=eff, fallback_used=False,
                             llm_ms=int(trace_out.get('llm_ms', 0)) + ms)
        return msg
    except Exception as primary_exc:
        if not has_fallback:
            raise
        rem = float(timeout) - (time.monotonic() - t_total)
        if rem < 3.0:
            rem = 12.0
        log.warning('LLM fallback role=%s %s->%s reason=%s', role, primary, fallback, str(primary_exc)[:120])
        msg, selected, eff, ms = _single_provider_complete(
            fallback, messages, tools, role=role, model=None, max_tokens=max_tokens,
            timeout=min(rem, 22.0), deep=False, temperature=temperature, tool_choice=tool_choice, effort='minimal',
        )
        if isinstance(trace_out, dict):
            trace_out.update(provider=fallback, model=selected, effort=eff, fallback_used=True,
                             llm_ms=int(trace_out.get('llm_ms', 0)) + ms)
        return msg

