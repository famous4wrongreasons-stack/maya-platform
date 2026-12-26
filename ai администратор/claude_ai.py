import difflib
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

MSK = ZoneInfo("Europe/Moscow")

import anthropic
import httpx

import ai_billing
import database
import config as _cfg
from identity_utils import resolve_ai_role
from maya_identity import enforce_maya_feminine
from maya_roles import (
    ROLE_CLIENT,
    ROLE_FOUNDER,
    ROLE_MANAGER,
    ROLE_MASTER,
    ROLE_OWNER,
    SURFACE_CLIENT,
    SURFACE_STAFF,
    normalize_surface,
)

PROXY_URL = getattr(_cfg, "PROXY_URL", "")
OPENAI_API_KEY = getattr(_cfg, "OPENAI_API_KEY", "")
OPENAI_BASE_URL = getattr(_cfg, "OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
OPENAI_CHAT_MODEL = os.environ.get("OPENAI_CHAT_MODEL", "") or getattr(
    _cfg, "OPENAI_CHAT_MODEL", "gpt-5.5"
)
OPENAI_FAST_MODEL = os.environ.get("OPENAI_FAST_MODEL", "") or getattr(
    _cfg, "OPENAI_FAST_MODEL", "gpt-5.4-mini"
)
OPENAI_TELEGRAM_CHAT_MODEL = os.environ.get("OPENAI_TELEGRAM_CHAT_MODEL", "") or getattr(
    _cfg, "OPENAI_TELEGRAM_CHAT_MODEL", "gpt-5.5-pro"
)
OPENAI_PWA_CHAT_MODEL = (
    os.environ.get("OPENAI_PWA_CHAT_MODEL", "")
    or getattr(_cfg, "OPENAI_PWA_CHAT_MODEL", "")
    or "gpt-5.5-pro"
)
OPENAI_CLIENT_REASONING_EFFORT = (
    getattr(_cfg, "OPENAI_CLIENT_REASONING_EFFORT", "") or "medium"
).strip().lower()
if OPENAI_CLIENT_REASONING_EFFORT not in {"medium", "high", "xhigh"}:
    OPENAI_CLIENT_REASONING_EFFORT = "medium"
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "") or getattr(
    _cfg, "DEEPSEEK_API_KEY", ""
)
DEEPSEEK_BASE_URL = (
    os.environ.get("DEEPSEEK_BASE_URL", "")
    or getattr(_cfg, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    or "https://api.deepseek.com"
).rstrip("/")
DEEPSEEK_PROXY_URL = os.environ.get("DEEPSEEK_PROXY_URL", "") or getattr(
    _cfg, "DEEPSEEK_PROXY_URL", ""
) or ""
DEEPSEEK_THINKING = (
    os.environ.get("DEEPSEEK_THINKING", "")
    or getattr(_cfg, "DEEPSEEK_THINKING", "")
    or "disabled"
).strip().lower()
if DEEPSEEK_THINKING not in {"enabled", "disabled"}:
    DEEPSEEK_THINKING = "disabled"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "") or getattr(
    _cfg, "GEMINI_API_KEY", ""
)
GEMINI_BASE_URL = (
    os.environ.get("GEMINI_BASE_URL", "")
    or getattr(_cfg, "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    or "https://generativelanguage.googleapis.com/v1beta/openai"
).rstrip("/")
GEMINI_PROXY_URL = os.environ.get("GEMINI_PROXY_URL", "") or getattr(
    _cfg, "GEMINI_PROXY_URL", ""
) or ""
CLAUDE_API_KEY = getattr(_cfg, "CLAUDE_API_KEY", "")
# ── Провайдер мозга MAYA (голос + чат думают ОДНИМ мозгом) ───────────────────
#   AI_PROVIDER="openai" (по умолчанию) — текущий рабочий тир gpt-5.x.
#   AI_PROVIDER="claude" — Anthropic Sonnet: живее и человечнее, точный tool-use,
#       как было ДО миграции на OpenAI. НО требует АКТИВНОЙ Anthropic-организации
#       на CLAUDE_API_KEY. Если организация отключена (billing/policy) — Claude
#       вернёт 400 «This organization has been disabled» на КАЖДЫЙ вызов и мозг
#       ляжет. Поэтому флаг переключать ТОЛЬКО после того, как ключ Anthropic
#       снова отвечает. Возврат на Claude = одна строка в config на VPS:
#           AI_PROVIDER = "claude"
AI_PROVIDER = (getattr(_cfg, "AI_PROVIDER", "") or "openai").strip().lower()

_CLAUDE_CHAT_MODEL = getattr(_cfg, "CLAUDE_MODEL", "") or "claude-sonnet-4-5-20250929"
_CLAUDE_VOICE_MODEL = getattr(_cfg, "CLAUDE_VOICE_MODEL", "") or _CLAUDE_CHAT_MODEL
_OPENAI_VOICE_MODEL = getattr(_cfg, "OPENAI_VOICE_CHAT_MODEL", "") or "gpt-5.5-pro"

# Имена CLAUDE_MODEL / VOICE_CLAUDE_MODEL сохранены (их импортируют realtime_bridge
# и др.) — теперь это «модель по умолчанию для мозга», зависящая от провайдера.
if AI_PROVIDER == "claude":
    CLAUDE_MODEL = _CLAUDE_CHAT_MODEL
    VOICE_CLAUDE_MODEL = _CLAUDE_VOICE_MODEL
else:
    CLAUDE_MODEL = OPENAI_CHAT_MODEL
    VOICE_CLAUDE_MODEL = _OPENAI_VOICE_MODEL
from memory import build_context
from prompts import SYSTEM_PROMPT
from yclients import YClientsAPI, get_schedule_from_file, get_day_hours

logger = logging.getLogger(__name__)

yclients = YClientsAPI()

# OpenAI API тоже ходит через общий PROXY_URL, если он задан на VPS.
# В модель уходит только обезличенный текст; инструменты и ПД остаются на сервере.
_openai_client = httpx.Client(proxy=PROXY_URL or None, timeout=90.0)
# DeepSeek is normally reachable directly from the production VPS. Keep its
# network route independent from the OpenAI proxy so one provider cannot take
# the other down. A dedicated proxy can still be set explicitly if required.
_deepseek_client = httpx.Client(proxy=DEEPSEEK_PROXY_URL or None, timeout=90.0)
_gemini_client = httpx.Client(proxy=GEMINI_PROXY_URL or None, timeout=90.0)


@dataclass
class _ToolUse:
    id: str
    name: str
    input: dict


@dataclass(frozen=True)
class _GroundingRequirement:
    domain: str
    tools: frozenset[str]
    fallback: str = (
        "Не смогла подтвердить данные в системе. Я не буду ничего додумывать — "
        "попробуйте ещё раз через минуту."
    )
    strict_numbers: bool = True

# ─── Инструменты (tools) для AI ─────────────────────────────────────────────
#
# ВАЖНО: ни один инструмент не принимает и не возвращает персональные данные
# (имя, телефон, email, идентификатор клиента). Имя и телефон собираются
# отдельным детерминированным шагом на backend и в модель не передаются.

TOOLS = [
    {
        "name": "get_services",
        "description": "Получить список услуг барбершопа с ценами и длительностью. Если клиент уже выбрал мастера — ОБЯЗАТЕЛЬНО передай staff_name, чтобы получить его личный прайс. Без staff_name вернётся общий диапазон цен.",
        "input_schema": {
            "type": "object",
            "properties": {
                "staff_name": {
                    "type": "string",
                    "description": "Имя мастера для получения его личного прайса, например 'Александр Киянский' (необязательно)",
                }
            },
        },
    },
    {
        "name": "get_masters",
        "description": "Получить список мастеров барбершопа",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_master_schedule",
        "description": "Получить график работы ОДНОГО мастера на ближайшие 14 дней — какие дни он работает и в какое время (реальные данные из YClients). Используй когда клиент спрашивает про КОНКРЕТНОГО мастера: 'когда работает Стас', 'какой график у Ильи', 'работает ли Саша в субботу'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "staff_name": {"type": "string", "description": "Имя мастера, например 'Стас Мосин'"},
                "days_ahead": {"type": "integer", "description": "Сколько дней вперёд смотреть (по умолчанию 14)"},
            },
            "required": ["staff_name"],
        },
    },
    {
        "name": "manage_staff_schedule",
        "description": (
            "Предварительно показать или применить изменение живого графика мастера в YClients: "
            "закрыть запись на день, сократить/изменить часы смены или поставить перерыв. "
            "Первый вызов ВСЕГДА делай с apply=false и покажи владельцу мастера, дату и новые интервалы. "
            "Только после отдельного явного подтверждения владельца вызывай повторно с apply=true. "
            "Инструмент не переносит и не удаляет записи; при конфликте изменение блокируется."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "staff_name": {
                    "type": "string",
                    "description": "Имя мастера, например 'Стас Мосин'",
                },
                "date": {
                    "type": "string",
                    "description": "Конкретная дата YYYY-MM-DD",
                },
                "action": {
                    "type": "string",
                    "enum": ["close_day", "set_hours", "set_break"],
                    "description": "close_day — закрыть день; set_hours — изменить границы смены; set_break — добавить перерыв",
                },
                "work_start": {
                    "type": "string",
                    "description": "Начало смены ЧЧ:ММ; обязательно для set_hours, а для set_break — если день пока выходной",
                },
                "work_end": {
                    "type": "string",
                    "description": "Конец смены ЧЧ:ММ; обязательно для set_hours, а для set_break — если день пока выходной",
                },
                "break_start": {
                    "type": "string",
                    "description": "Начало перерыва ЧЧ:ММ, обязательно для set_break",
                },
                "break_end": {
                    "type": "string",
                    "description": "Конец перерыва ЧЧ:ММ, обязательно для set_break",
                },
                "apply": {
                    "type": "boolean",
                    "description": "false для предпросмотра; true только после отдельного подтверждения владельца",
                    "default": False,
                },
            },
            "required": ["staff_name", "date", "action"],
        },
    },
    {
        "name": "who_works",
        "description": (
            "Реальные смены мастеров из YCLIENTS. Передай либо date, либо dates "
            "(сегодня и завтра, выходные), либо date_from и date_to включительно. "
            "Формат YYYY-MM-DD, период до 14 дней. Это график, а не свободные окна."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {"type": "string"},
                "dates": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 14},
                "date_from": {"type": "string"},
                "date_to": {"type": "string"},
            },
        },
    },
    {
        "name": "get_available_slots",
        "description": "Получить свободные слоты для записи на дату (у конкретного мастера или по всем работающим мастерам салона, если staff_name не указан). ВАЖНО: если клиент выбрал услуги — передай ВСЕ их в service_names, чтобы учесть полное время записи.",
        "input_schema": {
            "type": "object",
            "properties": {
                "staff_name": {"type": "string", "description": "Имя мастера, например 'Стас Мосин' (необязательно — если мастер не выбран, вернёт слоты по всем работающим мастерам)"},
                "date": {
                    "type": "string",
                    "description": "Дата в формате YYYY-MM-DD, например 2026-06-15",
                },
                "service_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Список всех выбранных услуг — передавай все, чтобы учесть полное время записи (необязательно)",
                },
            },
            "required": ["date"],
        },
    },
    {
        "name": "find_nearest_slots",
        "description": "Найти ближайшее свободное время на ближайшие дни (у конкретного мастера или по всем мастерам салона, если staff_name не указан). Используй когда клиент спрашивает про свободные окна, ближайшее время, сегодня-завтра, на этой неделе.",
        "input_schema": {
            "type": "object",
            "properties": {
                "staff_name": {"type": "string", "description": "Имя мастера, например 'Стас Мосин' (необязательно — без staff_name проверит всех мастеров)"},
                "service_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Список всех выбранных услуг (необязательно)",
                },
                "days_ahead": {"type": "integer", "description": "Сколько дней вперёд искать (1–14, по умолчанию 3)"},
            },
        },
    },
    {
        "name": "request_booking",
        "description": "Подготовить запись по просьбе клиента, когда известны услуга, мастер, дата и время. Сервер проверит окно и запросит подтверждение. Имя и телефон НЕ передавай и НЕ спрашивай — их соберёт система отдельно. Вызывай только после явного согласия клиента.",
        "input_schema": {
            "type": "object",
            "properties": {
                "staff_name": {"type": "string", "description": "Имя мастера, например 'Стас Мосин'"},
                "service_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Список всех выбранных услуг",
                },
                "datetime_str": {
                    "type": "string",
                    "description": "Дата и время в ISO формате, например 2026-06-15T14:00:00",
                },
                "pay_with_points": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Массив с РОВНО ОДНИМ названием услуги-ухода, которую "
                        "клиент согласился оплатить баллами лояльности. За один "
                        "визит баллами можно списать только ОДНУ услугу — не "
                        "передавай несколько. Если клиент не предлагал оплатить "
                        "или отказался — НЕ передавай этот параметр. Услуга "
                        "должна быть из списка уходов: Spa для лица, "
                        "Скраб+Черная маска, Уход за кожей головы, Восковая "
                        "эпиляция (нос + уши), Массаж, Патчи."
                    ),
                },
            },
            "required": ["staff_name", "service_names", "datetime_str"],
        },
    },
    {
        "name": "remember_wanted_slot",
        "description": (
            "Запомнить, что клиент хотел КОНКРЕТНОЕ время записи, которого сейчас нет "
            "среди свободных (оно занято). Тогда, если это время освободится (кто-то "
            "отменит), мы напишем ЕМУ ПЕРВЫМ с предложением занять место. Вызывай, когда "
            "клиент явно назвал день и время у конкретного мастера, а свободного слота на "
            "него нет. После вызова обязательно предложи ближайшее свободное время как альтернативу."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "staff_name": {"type": "string", "description": "Имя мастера, например 'Стас Мосин'"},
                "datetime_str": {"type": "string", "description": "Желаемые дата и время в ISO, например 2026-06-15T18:00:00"},
            },
            "required": ["staff_name", "datetime_str"],
        },
    },
    {
        "name": "check_loyalty_balance",
        "description": (
            "Проверить баланс баллов клиента и какие услуги-уходы можно ими "
            "оплатить. Вызывай ПЕРЕД request_booking, ПОСЛЕ того как клиент "
            "выбрал услуги — но ТОЛЬКО если в выбранных услугах есть услуга-"
            "уход (Spa, Массаж, Скраб+Маска, Патчи, Эпиляция, Уход кожи "
            "головы). Если в текущем заказе нет уходов — НЕ вызывай этот "
            "инструмент. Если в ответе can_redeem=true и есть affordable — "
            "ОДИН РАЗ предложи клиенту: «У тебя X баллов, оплатить <услуга> "
            "(<цена>₽) баллами в эту запись?». Клиент согласился — передай "
            "название услуги в pay_with_points у request_booking. Отказался "
            "— не настаивай."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "current_service_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Список услуг, которые клиент сейчас выбрал",
                },
            },
            "required": ["current_service_names"],
        },
    },
    {
        "name": "get_my_bookings",
        "description": "Показать записи текущего клиента. Аргументы не нужны — система сама определит клиента. Телефон у клиента НЕ спрашивай.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_usual_booking",
        "description": "Свой обычный мастер и услуги по прошлому визиту. Заново проверь свободные окна.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "request_client_contact",
        "description": (
            "Запросить у клиента контакт защищённой кнопкой Telegram «Поделиться "
            "контактом» — Telegram сам передаст имя и телефон в зашифрованном виде, "
            "тебе их вводить или спрашивать текстом НЕ нужно. Вызывай, когда тебе "
            "нужно УЗНАТЬ клиента, чтобы помочь, а телефона у тебя нет: найти его "
            "записи, проверить что запись его, начислить баллы за историю визитов "
            "или дозаполнить имя/телефон в карточке. После вызова система покажет "
            "кнопку сама. НИКОГДА не проси имя/телефон текстом и НИКОГДА не отправляй "
            "клиента звонить администратору, чтобы добавить или исправить имя/"
            "телефон — для этого есть ровно этот инструмент."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_my_work_records",
        "description": (
            "РАБОЧИЕ записи самого мастера-сотрудника на конкретный день: кто к нему "
            "записан, во сколько, на какие услуги и какие подтверждённые историей советы "
            "можно учесть перед визитом. Вызывай ТОЛЬКО когда боту пишет сам "
            "мастер/сотрудник и спрашивает про СВОИ записи/клиентов/услуги/загрузку "
            "('сколько у меня записей', 'во сколько какая запись', 'кто ко мне придёт', "
            "'какие услуги в пятницу', 'дай советы по клиентам на сегодня'). Это НЕ запись "
            "клиента и НЕ get_my_bookings. ВСЕГДА передавай дату. Персональные данные "
            "клиентов инструмент в модель не возвращает."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {
                    "type": "string",
                    "description": "Дата в формате YYYY-MM-DD. Сам переводи «сегодня»/«завтра»/«в пятницу»/«5 июня» в дату по календарю из системного промпта.",
                },
            },
            "required": ["date"],
        },
    },
    {
        "name": "get_my_tips",
        "description": (
            "Чаевые самого мастера-сотрудника: сколько ему оставили чаевых и на какую сумму "
            "(точные данные из YClients). Вызывай ТОЛЬКО когда боту пишет сам мастер и "
            "спрашивает про СВОИ чаевые ('сколько у меня чаевых', 'сколько мне начаевили', "
            "'мои чаевые', 'сколько чаевых за месяц'). По умолчанию — за всё время; "
            "можно указать период датами."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "from_date": {"type": "string", "description": "Начало периода YYYY-MM-DD (необязательно — без него за всё время)"},
                "to_date": {"type": "string", "description": "Конец периода YYYY-MM-DD (необязательно)"},
            },
        },
    },
    {
        "name": "get_my_stats",
        "description": (
            "Личная аналитика самого мастера-сотрудника за период: его ВЫРУЧКА (валовая), "
            "ЗАРПЛАТА по его проценту для наёмного мастера, число клиентов (визитов), "
            "средний чек и чаевые. Для владельца зарплату НЕ приравнивай к 100% выручки: "
            "покажи личную выручку по услугам и поясни, что доход владельца считается "
            "отдельно с учётом расходов бизнеса. "
            "Вызывай ТОЛЬКО когда пишет сам мастер и спрашивает про СВОИ показатели "
            "('сколько я заработал', 'моя выручка', 'моя зарплата', 'сколько у меня клиентов', "
            "'мой средний чек', 'мои продажи за неделю/месяц'). Укажи period: "
            "today/yesterday/week/last_week/month/last_30 (по умолчанию сегодня). "
            "Это ТОЛЬКО его собственные цифры — не общая касса салона."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "period": {"type": "string", "description": "today/yesterday/week/last_week/month/last_30"},
                "date_from": {"type": "string", "description": "YYYY-MM-DD (необязательно, вместо period)"},
                "date_to": {"type": "string", "description": "YYYY-MM-DD (необязательно)"},
            },
        },
    },
    {
        "name": "start_gift_cert_purchase",
        "description": "Запустить покупку подарочного сертификата выбранного номинала. Вызывай, когда клиент в разговоре про сертификаты определился с суммой (2000, 3000 или 5000 ₽). Система сама покажет клиенту кнопки выбора способа покупки (физический в шопе / цифровой через оплату). Имя и телефон получателя НЕ спрашивай — это соберёт система отдельно. НЕ предлагай клиенту позвонить или приехать — кнопки сами всё это закроют.",
        "input_schema": {
            "type": "object",
            "properties": {
                "amount": {
                    "type": "integer",
                    "description": "Номинал сертификата в рублях. Допустимы ТОЛЬКО 2000, 3000 или 5000.",
                },
            },
            "required": ["amount"],
        },
    },
    {
        "name": "show_subscription_plans",
        "description": "Показать клиенту каталог абонементов (месячные подписки со скидкой). Вызывай, когда клиент хочет купить/оформить абонемент, спрашивает про абонементы или подписки. Система сама покажет тарифы, уровни (Старший/Топ) и кнопки покупки — НЕ перечисляй цены и тарифы словами, НЕ предлагай позвонить. Это НЕ запись на услугу.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "check_birthday_promo",
        "description": (
            "Проверить, есть ли у клиента активный ДР-промокод от барбершопа "
            "(скидка 20%). Вызывай ОДИН РАЗ при первом обращении клиента в "
            "диалоге, чтобы знать, нужно ли напомнить про промокод при записи. "
            "Если в ответе active=true — мягко упомяни: «Кстати, у тебя ещё "
            "действует промокод BDAY-XXXXXX на -20%, не забудь сказать мастеру». "
            "Не упоминай повторно в этом же диалоге."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_referral_link",
        "description": (
            "Дать клиенту его ПЕРСОНАЛЬНУЮ реферальную ссылку «пригласить друга». "
            "Вызывай, когда клиент спрашивает «как пригласить друга», «дай мою "
            "ссылку», «как привести друга и получить скидку», «реферальная ссылка». "
            "Система вернёт готовую ссылку и условия. Озвучь коротко: друг "
            "переходит по ссылке — и после его первого визита ОБА получают −15% "
            "на 30 дней. Ссылку дай текстом как есть; в голосе предложи открыть "
            "чат/приложение, чтобы её скопировать. Других условий не выдумывай."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "suggest_upsell",
        "description": (
            "Получить рекомендации по мягкому необязательному апсейлу. Возвращает: "
            "(1) suggestions — допуслуги, которые клиент брал на прошлых визитах "
            "(персонально, «как в прошлый раз»); (2) menu_addons — подходящие допуслуги "
            "из меню салона с ценами (оформление/тонирование бороды, тонирование головы, "
            "уход, spa и т.п.). Апсейл НЕ обязателен и никогда не блокирует запись. "
            "Вызывай не более одного раза и только если это не мешает быстрому оформлению. "
            "Не вызывай, если клиент уже отказался, повторил базовую услугу или подтвердил "
            "запись. Мужская стрижка уже включает укладку/стайлинг — не предлагай укладку "
            "как допуслугу к стрижке. ВАЖНО: прочитай поле instruction в ответе и следуй "
            "ему — мягко, одной короткой дружелюбной фразой предложи 1–2 уместные "
            "допуслуги: сначала из suggestions (если есть), иначе из menu_addons "
            "(с ценой). «Да» — добавь в заказ. "
            "«Нет», «только стрижка», повтор базовой услуги или опечатка вроде «Стридка» — "
            "это отказ от допуслуг: не настаивай и продолжай оформление. Только если И "
            "suggestions, И menu_addons пустые — ничего не предлагай, продолжай оформление."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "current_service_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Услуги, которые клиент уже выбрал на этот визит — чтобы не предлагать их повторно",
                },
            },
            "required": ["current_service_names"],
        },
    },
    {
        "name": "reschedule_booking",
        "description": "Подготовить перенос записи на другое время. Сначала вызови get_my_bookings. До подтверждения сервер сохранит текущую запись.",
        "input_schema": {
            "type": "object",
            "properties": {
                "record_id":      {"type": "integer", "description": "ID текущей записи (из get_my_bookings)"},
                "new_datetime_str": {"type": "string",  "description": "Новые дата и время ISO, например 2026-06-15T14:00:00"},
                "service_names":  {
                    "type": "array", "items": {"type": "string"},
                    "description": "Новый список услуг (если нужно изменить). Если не меняется — не передавай."
                },
                "staff_name":     {"type": "string", "description": "Имя мастера (нужно для поиска ID услуг если меняются)"},
            },
            "required": ["record_id", "new_datetime_str"],
        },
    },
    {
        "name": "update_booking",
        "description": "Добавить услугу к существующей записи клиента. Используй когда клиент хочет дополнить запись новой услугой.",
        "input_schema": {
            "type": "object",
            "properties": {
                "record_id": {"type": "integer", "description": "ID записи (из get_my_bookings)"},
                "service_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Полный список услуг (существующие + новые), например ['Мужская стрижка', 'Моделирование бороды', 'Окантовка']"
                },
                "staff_name": {"type": "string", "description": "Имя мастера для поиска ID услуг"},
            },
            "required": ["record_id", "service_names", "staff_name"],
        },
    },
    {
        "name": "cancel_booking",
        "description": "Подготовить отмену записи клиента. Передай record_id из свежего ответа get_my_bookings, затем сервер запросит подтверждение.",
        "input_schema": {
            "type": "object",
            "properties": {
                "record_id": {"type": "integer", "description": "ID записи для отмены (из get_my_bookings)"}
            },
            "required": ["record_id"],
        },
    },
    {
        "name": "get_business_report",
        "description": (
            "ТОЛЬКО для владельца/админа. Сводка по бизнесу за период: выручка "
            "(наличные/карта/итого), число визитов, средний чек и топ услуг. "
            "Для админа ответ не содержит зарплаты, маржу и прибыль по мастерам. "
            "Зарплаты/маржа мастеров — только владельцу через get_master_performance. "
            "Вызывай, когда владелец или админ спрашивает "
            "«как дела / как неделя / сколько заработали / какая касса / сколько "
            "заработали / средний чек за месяц / топ услуг / выручка». "
            "Для вопросов о ДИНАМИКЕ и самочувствии бизнеса («как чувствует себя "
            "бизнес / лучше или хуже / растём или падаем / динамика») ставь "
            "compare=true — добавится сравнение с предыдущим периодом и сигнал "
            "рост/спад. Для «что лучше продаётся / топ услуг / на чём зарабатываем» "
            "ставь top_services=true. Это аналитика ТОЛЬКО ДЛЯ ЧТЕНИЯ — ничего не "
            "меняет и не трогает кассу."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "enum": ["today", "yesterday", "week", "last_week", "month", "last_month", "last_30"],
                    "description": "Готовый период: today=сегодня, yesterday=вчера, week=эта неделя (с понедельника), last_week=прошлая неделя, month=этот месяц, last_month=прошлый календарный месяц, last_30=последние 30 дней.",
                },
                "date_from": {"type": "string", "description": "Начало произвольного диапазона YYYY-MM-DD (вместо period)."},
                "date_to": {"type": "string", "description": "Конец произвольного диапазона YYYY-MM-DD, включительно."},
                "compare": {"type": "boolean", "description": "Сравнить с предыдущим аналогичным периодом (динамика рост/спад). Для вопросов «как чувствует себя бизнес / лучше-хуже / динамика»."},
                "top_services": {"type": "boolean", "description": "Включить топ услуг по выручке за период (что чаще берут и на какую сумму)."},
            },
            "required": [],
        },
    },
    {
        "name": "get_maya_audience_stats",
        "description": (
            "ТОЛЬКО для владельца/админа. Точная агрегированная аудитория MAYA "
            "без персональных данных: сколько аккаунтов подключено к Telegram-боту, "
            "сколько из них связано с клиентами, дали согласие на уведомления и доступны "
            "для реактивации. Вызывай ВСЕГДА на вопросы «сколько людей/клиентов подписано "
            "на MAYA / подключено к боту / получает уведомления / какой охват рассылки / скольким "
            "можно отправить реактивацию». Не путай всех подключённых с фактически доставляемой аудиторией. "
            "Это инструмент только для чтения."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_client_dossier",
        "description": (
            "ТОЛЬКО для мастера/владельца. Досье о клиенте перед визитом по имени "
            "или телефону: история стрижек (что брал, как часто, любимые услуги, "
            "средний цикл), и привычки/предпочтения, которые MAYA запомнила («любит "
            "фейд», «не любит болтать»). Вызывай, когда сотрудник спрашивает «что за "
            "клиент придёт», «расскажи про <имя>», «что обычно делает этот клиент», "
            "«что ему предложить». ТОЛЬКО ЧТЕНИЕ. Телефон клиента НЕ показывай — только имя."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Имя клиента (≥3 букв) или телефон (≥4 цифр) для поиска."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "remember_client_preference",
        "description": (
            "Сохранить ОДНО предпочтение/привычку текущего клиента, которое он сам "
            "сообщил в разговоре: «любит фейд», «не любит разговоры в кресле», «кофе "
            "без сахара», «стрижётся раз в 3 недели», «чувствительная кожа». Вызывай "
            "только когда клиент это явно сказал. НЕ сохраняй имя, телефон, адрес и "
            "прочие персональные данные — только короткую привычку/предпочтение. "
            "Это сделает сервис персональным и поможет мастеру."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "preference": {"type": "string", "description": "Короткая формулировка привычки/предпочтения, без ПД. Пример: «предпочитает фейд», «не любит болтать»."},
            },
            "required": ["preference"],
        },
    },
    {
        "name": "barber_knowledge",
        "description": (
            "База знаний салона по технике стрижек и бороды (для мастеров и "
            "владельца). Вызывай, когда сотрудник спрашивает КАК что-то стричь/делать: "
            "«как сделать фейд», «какая насадка», «как растушевать переход», «что идёт "
            "круглому лицу», «как смоделировать бороду», «частые ошибки». Отвечай ТОЛЬКО "
            "по тому, что вернёт инструмент. Если found=false — честно скажи, что точной "
            "схемы пока нет в базе, и попроси уточнить название стрижки или техники. "
            "НЕ отправляй к владельцу или другому человеку за уточнением. Если инструмент вернул images — скажи, что "
            "прикрепляешь схему из базы; URL картинок не переписывай текстом. "
            "НЕ выдумывай технику от себя."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Вопрос мастера по технике стрижки/бороды."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "remember_business_rule",
        "description": (
            "ТОЛЬКО для основателя с подтверждённым ID. Сохранить операционное ПРАВИЛО "
            "салона, которое основатель задаёт словами, чтобы ты соблюдала его дальше в работе со всеми: "
            "«новым клиентам всегда предлагай комплекс стрижка+борода», «по субботам "
            "не записывай позже 20:00», «парковка бесплатная во дворе», «при отмене "
            "предлагай перенос». Вызывай, когда основатель явно формулирует такое "
            "правило/распоряжение. Коротко и по делу, без персональных данных. "
            "После сохранения подтверди владельцу одной фразой."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "rule": {"type": "string", "description": "Короткая формулировка правила салона, без ПД."},
            },
            "required": ["rule"],
        },
    },
    {
        "name": "forget_business_rule",
        "description": (
            "ТОЛЬКО для основателя с подтверждённым ID. Отменить ранее заданное правило салона по его номеру "
            "(id из списка «Правила салона» в твоём контексте). Вызывай, когда владелец "
            "просит «убери/отмени правило N» или «больше так не делай»."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "rule_id": {"type": "integer", "description": "Номер правила (id) из списка действующих правил салона."},
            },
            "required": ["rule_id"],
        },
    },
    # ── AI-директор (owner-only): операционное ядро владельца ────────────────
    {
        "name": "get_daily_briefing",
        "description": (
            "ТОЛЬКО для владельца. Короткий бриф директора: что сегодня с "
            "выручкой, записью, загрузкой, средним чеком и клиентами. Начинай с "
            "одного главного вывода и одного следующего шага понятным языком. "
            "Вызывай на «что сегодня / что по бизнесу / план на день / с чего начать / "
            "что мне сделать сегодня / дай сводку». ТОЛЬКО ЧТЕНИЕ."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_owner_command_center",
        "description": (
            "ТОЛЬКО для владельца. Единый снимок MAYA по бизнесу. Главный интерфейс — "
            "briefing: шесть коротких выводов по выручке, загрузке, клиентам, качеству "
            "и рынку плюс simple_goal с понятным планом месяца. market_intelligence "
            "содержит сравнение барбершопов Ставрополя по открытым карточкам 2ГИС: "
            "рейтинги, объём отзывов, цены «от», реклама, акции и темы отзывов. "
            "Расширенный технический снимок также содержит "
            "execution_plan (1-3 шага владельца на день), control_focus (главный "
            "фокус контроля), task_center (единый центр задач), autonomous_director "
            "(Maya OS v2: KPI, финансовый прогноз, approval matrix, кандидаты автозадач), "
            "autopilot_supervisor (Autopilot 2.1: кто просрочил, кто молчит, что можно безопасно продвинуть), "
            "execution_loop (Maya OS v3: замкнутый цикл задач от постановки до проверки результата), "
            "business_goals (Maya OS v4: цели бизнеса, план-факт месяца/дня, загрузка, средний чек, вклад после выплат), "
            "decision_memory (Maya OS v5: память решений, выводы, незакрытые решения и непроверенный эффект), "
            "operating_rhythm (Maya OS v6: безопасный scheduler-ритм самоуправления), "
            "план-факт, риски, очередь управленческих задач, клиенты/активы, услуги, мастера, действия AI-директора и журнал. "
            "Вызывай на «Maya OS / центр управления / что контролировать / план-факт / "
            "цели / план месяца / отклонения / память решений / что сработало / какие выводы / журнал AI-директора / статус OS / что делать дальше / что сейчас главное / какие задачи / что просрочено». "
            "Также вызывай на вопросы о рынке, конкурентах, ценах и акциях барбершопов Ставрополя. "
            "ЧТЕНИЕ. Не выдумывай отсутствующие цифры — используй только поля инструмента."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_growth_plan",
        "description": (
            "Ролевой план роста MAYA по данным YClients. Владелец видит цель, "
            "физическую мощность, реалистичный потолок, сегменты клиентской базы и "
            "планы мастеров; администратор — только исполнение мастерами; мастер — "
            "только собственный план-факт. Вызывай на «план роста», «как идём к цели», "
            "«мой план», «кто отстаёт от плана». Клиентскому режиму недоступен."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "set_growth_goal",
        "description": (
            "ТОЛЬКО для владельца. Поставить MAYA измеримую цель валовой выручки. "
            "MAYA рассчитает физический максимум по рабочим местам, сотрудникам и "
            "графику, построит реалистичный план с резервом и распределит его по "
            "мастерам. Вызывай только после явной команды владельца: «поставь цель», "
            "«хочу выручку N к дате». Рабочие места желательно передать точно."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "target_rub": {"type": "integer", "description": "Целевая валовая выручка в рублях."},
                "deadline": {"type": "string", "description": "Дата достижения YYYY-MM-DD; по умолчанию конец текущего месяца."},
                "workstations_count": {"type": "integer", "description": "Фактическое количество одновременно работающих мест/кресел."},
            },
            "required": ["target_rub"],
        },
    },
    {
        "name": "run_autonomous_director_tick",
        "description": (
            "ТОЛЬКО для владельца. Запустить безопасный автопилот Maya OS v2: "
            "создать внутренние контрольные задачи из autonomous_director.task_candidates. "
            "Не отправляет рассылки, не меняет цены, записи, зарплаты или доступы. "
            "Внешние/денежные действия остаются через подтверждение владельца. "
            "Вызывай на «запусти автопилот / пусть Майя сама поставит задачи / "
            "создай задачи по OS / включи автономного директора»."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Максимум задач создать за один запуск, по умолчанию 5."},
            },
            "required": [],
        },
    },
    {
        "name": "run_autopilot_supervision_tick",
        "description": (
            "ТОЛЬКО для владельца. Провести безопасный контроль исполнения Autopilot 2.1: "
            "MAYA отмечает свои внутренние задачи как взятые в работу и создаёт owner-эскалации "
            "по просроченным, заблокированным или не принятым задачам. Не отправляет клиентские "
            "рассылки, не меняет цены, записи, зарплаты или доступы. "
            "Вызывай на «проведи контроль / доведи задачи / проверь исполнение / "
            "кто просрочил / пусть Майя проконтролирует задачи»."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Максимум внутренних контрольных действий за один запуск, по умолчанию 8."},
            },
            "required": [],
        },
    },
    {
        "name": "run_execution_loop_tick",
        "description": (
            "ТОЛЬКО для владельца. Замкнуть цикл исполнения Maya OS v3: "
            "создать безопасные owner-followup задачи по местам, где задача застряла "
            "между постановкой, принятием, выполнением, приёмкой владельца и проверкой эффекта. "
            "Не отправляет клиентские рассылки, не меняет цены, записи, зарплаты или доступы. "
            "Вызывай на «замкни цикл / доведи до результата / что зависло между задачей и результатом / "
            "пусть MAYA закроет разрывы / сделай самоуправляемый контур»."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Максимум owner-followup задач за один запуск, по умолчанию 6."},
            },
            "required": [],
        },
    },
    {
        "name": "run_operating_rhythm_tick",
        "description": (
            "ТОЛЬКО для владельца. Запустить безопасный операционный ритм Maya OS v6: "
            "одним тиком создать внутренние автозадачи, провести контроль исполнения "
            "и замкнуть разрывы циклов. Не отправляет клиентские рассылки, не меняет "
            "цены, записи, зарплаты или доступы. Вызывай на «запусти ритм MAYA OS / "
            "пусть MAYA сама пройдёт цикл / проведи полный безопасный тик / самоуправление сейчас»."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "force": {"type": "boolean", "description": "Игнорировать cooldown scheduler и выполнить тик сразу."},
            },
            "required": [],
        },
    },
    {
        "name": "create_owner_control_task",
        "description": (
            "ТОЛЬКО для владельца. Создать ручную контрольную задачу AI-директора "
            "в Owner Command Center: проверить риск, проконтролировать сотрудника, "
            "вернуться к план-факту, разобрать просадку или зафиксировать следующее "
            "управленческое действие. Используй только когда владелец явно просит "
            "«поставь задачу / зафиксируй / добавь в контроль / проверь завтра / "
            "напомни проконтролировать». Не используй для обычного вопроса. "
            "Задача не запускает рассылки и не меняет записи — только добавляет пункт контроля."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Короткий заголовок контрольной задачи."},
                "detail": {"type": "string", "description": "Что именно нужно проверить или довести до результата."},
                "priority": {"type": "string", "enum": ["low", "medium", "high"], "description": "Срочность задачи."},
                "due_at": {"type": "string", "description": "ISO-дата/время дедлайна, если владелец назвал конкретную дату."},
                "due_in_days": {"type": "integer", "description": "Через сколько дней проверить, если дата относительная."},
                "potential_rub": {"type": "number", "description": "Оценка возможного эффекта в рублях, если есть."},
                "owner_next_step": {"type": "string", "description": "Следующий управленческий шаг владельца."},
                "assigned_to": {
                    "type": "string",
                    "enum": ["owner", "maya", "admin", "master", "team"],
                    "description": "Кому назначить задачу: владелец, MAYA, админ, мастер или команда.",
                },
                "assignee_name": {"type": "string", "description": "Уточнение исполнителя без персональных данных, если владелец назвал роль/имя."},
            },
            "required": ["title"],
        },
    },
    {
        "name": "update_owner_control_task",
        "description": (
            "ТОЛЬКО для владельца. Обновить ручную контрольную задачу Owner Command Center: "
            "отметить выполненной, отменить, отложить, назначить исполнителя, вернуть на доработку/в работу. Используй только "
            "когда владелец явно ссылается на существующую задачу и просит «выполнено / "
            "закрой / отмени / отложи / перенеси / верни на доработку / верни в работу». Если непонятно, какую "
            "задачу менять, сначала уточни. Не используй для action-card рассылок."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer", "description": "ID задачи из журнала/Command Center."},
                "action": {"type": "string", "enum": ["complete", "cancel", "postpone", "reopen", "assign", "revision"], "description": "Что сделать с задачей."},
                "note": {"type": "string", "description": "Короткая заметка владельца без персональных данных."},
                "due_at": {"type": "string", "description": "Новый ISO-дедлайн при postpone, если есть конкретная дата."},
                "due_in_days": {"type": "integer", "description": "На сколько дней отложить при postpone."},
                "assigned_to": {
                    "type": "string",
                    "enum": ["owner", "maya", "admin", "master", "team"],
                    "description": "Новый исполнитель при assign.",
                },
                "assignee_name": {"type": "string", "description": "Уточнение исполнителя при assign."},
            },
            "required": ["task_id", "action"],
        },
    },
    {
        "name": "get_money_opportunities",
        "description": (
            "ТОЛЬКО для владельца. Приоритизированный ПО ДЕНЬГАМ список возможностей: "
            "вернуть уснувших, заполнить пустые окна, погасить сертификаты на руках, "
            "продлить истекающие абонементы — каждая с оценкой эффекта и рекомендованным "
            "действием. Вызывай на «где теряем деньги / что сделать чтобы заработать "
            "больше / какие приоритеты / что важнее всего». Суммы «потенциальные» — "
            "оценка. ТОЛЬКО ЧТЕНИЕ."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_return_candidates",
        "description": (
            "ТОЛЬКО для владельца. Готовая очередь возврата по личному циклу: сколько "
            "клиентов уже пора вернуть, сколько просрочили привычный срок, оценка эффекта "
            "и варианты решения владельца. Имена и телефоны намеренно не передаются модели; "
            "они доступны только в owner-only интерфейсе. Вызывай на «кого вернуть / кому "
            "написать или позвонить / уснувшие клиенты / кто давно не был». ЧТЕНИЕ."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_empty_windows",
        "description": (
            "ТОЛЬКО для владельца. Загрузка на сегодня: кто из мастеров простаивает "
            "(0 записей) или недозагружен, сколько свободных окон и потенциальная "
            "недополученная выручка. Вызывай на «какие окна заполнить / кто простаивает / "
            "загрузка сегодня / где пусто». Оценка. ТОЛЬКО ЧТЕНИЕ."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_expiring_assets",
        "description": (
            "ТОЛЬКО для владельца. Истекающие/активные активы: абонементы, которые "
            "истекают в ближайшие 7 дней, и активные сертификаты на руках у клиентов "
            "(оплаченные, не погашенные) с их суммой. Вызывай на «какие сертификаты/"
            "абонементы истекают / что скоро сгорит / сколько денег в сертификатах». ЧТЕНИЕ."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_service_insights",
        "description": (
            "ТОЛЬКО для владельца. Какие услуги сейчас тянут выручку, а какие ПРОСЕЛИ "
            "за текущие 30 дней против предыдущих 30 дней. Вызывай на «какие услуги "
            "просели / что продаётся лучше / что продвигать / слабые услуги». ЧТЕНИЕ."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_master_performance",
        "description": (
            "ТОЛЬКО для владельца. Аналитика мастеров за последние 30 дней: кто принёс "
            "больше всего выручки, кто дал больший вклад после выплаты процента мастеру, "
            "сколько визитов, средний чек, фонд выплат. Вызывай на «кто из мастеров "
            "приносит больше прибыли / кто зарабатывает больше / кто лучший по выручке / "
            "зарплаты мастеров / прибыль по мастерам». ЧТЕНИЕ. Важно: это не полная "
            "чистая прибыль салона, а вклад после процента; общие расходы не распределяются."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_risk_signals",
        "description": (
            "ТОЛЬКО для владельца. Риски бизнеса: падение выручки, простаивающие окна, "
            "уснувшие клиенты, просевшие услуги, истекающие абонементы. Вызывай на "
            "«какие риски / что тревожит / где слабое место / где можем потерять деньги». ЧТЕНИЕ."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "show_chat_widget",
        "description": (
            "Показать клиенту уместную интерактивную карточку прямо в чате приложения. "
            "Вызывай только когда карточка реально помогает выполнить текущий запрос, "
            "а не на каждую реплику. book — начать запись; mybookings — увидеть, отменить "
            "или перенести свои записи; loyalty — баланс и баллы; shop — товары, "
            "сертификаты или абонементы; profile — профиль; history — история посещений; "
            "referral — пригласить друга; notify — настройки уведомлений; tips — оставить "
            "чаевые мастеру. На обычный "
            "разговор, приветствие или уточняющий вопрос инструмент не вызывай."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "widget": {
                    "type": "string",
                    "enum": [
                        "book", "mybookings", "loyalty", "shop",
                        "profile", "history", "referral", "notify", "tips",
                    ],
                    "description": "Карточка, которая лучше всего помогает ответить на текущий запрос клиента.",
                },
            },
            "required": ["widget"],
        },
    },
    {
        "name": "salon_action",
        "description": (
            "ТОЛЬКО для владельца. Показать owner action-card с подтверждаемым действием "
            "в чате. Можно вызывать СРАЗУ, когда видишь одно явное следующее действие, "
            "или когда владелец говорит «давай / запусти / сделай». Задачи: "
            "reactivation (написать уснувшим «соскучились»), birthday (поздравить "
            "именинников), cycle (напомнить «пора подстричься»), reviews (запросить отзывы), "
            "subscriptions (обновить абонементы и отправить продление). Инструмент НЕ "
            "запускает задачу сам — он только показывает карточку и кнопку подтверждения; "
            "реальная рассылка/джоба уходит живым клиентам только после нажатия. НЕ вызывай ради проверки."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "enum": ["reactivation", "birthday", "cycle", "reviews", "subscriptions"],
                    "description": "reactivation=уснувшие, birthday=именинники, cycle=пора подстричься, reviews=запрос отзывов, subscriptions=продление абонементов.",
                },
                "title": {"type": "string", "description": "Короткий заголовок карточки для владельца."},
                "problem": {"type": "string", "description": "Какая проблема или возможность сейчас важна."},
                "reason": {"type": "string", "description": "Почему это важно именно сейчас."},
                "potential_rub": {"type": "number", "description": "Потенциал в рублях, если он есть. Это оценка, не факт."},
                "client_message": {"type": "string", "description": "Пример короткого сообщения клиенту без имён/телефонов."},
                "priority": {"type": "string", "enum": ["high", "medium", "low"], "description": "Срочность карточки."},
                "label": {"type": "string", "description": "Текст кнопки подтверждения."},
            },
            "required": ["task"],
        },
    },
]

# Маркер cache_control на последнем инструменте говорит Anthropic кешировать
# весь массив tools — он статичен и одинаков для всех вызовов. Повторные
# запросы получают эту часть со скидкой 90%.
TOOLS_CACHED = TOOLS[:-1] + [{**TOOLS[-1], "cache_control": {"type": "ephemeral"}}]


# ─── RBAC: роль решает, какие инструменты вообще уходят в модель ─────────────
#
# Принципы (OWASP LLM01/06): авторизация ДЕТЕРМИНИРОВАННАЯ и на сервере.
#   • роль берём из user_id (сессия), НИКОГДА из аргументов модели → нет IDOR;
#   • модель не получает «лишних» инструментов (срез tools= по роли);
#   • _authorize() — второй рубеж между tool_use и хендлером (defense-in-depth);
#   • «любая тема по допуску» решается ОТДЕЛЬНО в промпте (topic-scope ≠ data-scope):
#     основателю снимаем тематический ограничитель, но доступ к данным/деньгам
#     по-прежнему режется инструментами и гейтом.
#
# Наборы строим ПО ИСКЛЮЧЕНИЮ: клиент видит всё, кроме привилегированного —
# так нельзя случайно потерять клиентский инструмент и сломать запись.

# Основатель (Стас, GOD-режим): любая тема + полный доступ.
FOUNDER_IDS = {948205934}

# Администратор без owner/GOD-статуса: читает аналитику, но не меняет правила салона.
_MANAGER_ONLY = {"get_business_report", "get_maya_audience_stats", "get_growth_plan"}
# Инструменты роли мастера: свои записи/чаевые/аналитика + досье клиента.
# База знаний по технике/схемам УБРАНА из мозга Майи (решение Стаса 2026-07-06).
_MASTER_ONLY = {
    "get_my_work_records", "get_my_tips", "get_my_stats", "get_client_dossier",
    "get_growth_plan",
}
# Привилегированные инструменты владельца/основателя.
_OWNER_ONLY = {
    "remember_business_rule", "forget_business_rule",
    "manage_staff_schedule",
    # AI-директор: операционное ядро только владельцу/основателю
    "get_daily_briefing", "get_owner_command_center", "create_owner_control_task",
    "set_growth_goal",
    "update_owner_control_task", "run_autonomous_director_tick",
    "run_autopilot_supervision_tick", "run_execution_loop_tick", "run_operating_rhythm_tick",
    "get_money_opportunities", "get_return_candidates",
    "get_empty_windows", "get_expiring_assets", "get_service_insights",
    "get_master_performance", "get_risk_signals", "salon_action",
}
_PRIVILEGED = _MASTER_ONLY | _MANAGER_ONLY | _OWNER_ONLY

_ALL_TOOL_NAMES = {t["name"] for t in TOOLS}
_CLIENT_TOOLS = _ALL_TOOL_NAMES - _PRIVILEGED          # справка + запись на себя + лояльность
_MANAGER_TOOLS = _CLIENT_TOOLS | _MANAGER_ONLY         # админская аналитика без owner-правил
_MASTER_TOOLS = _CLIENT_TOOLS | _MASTER_ONLY           # + кабинет мастера
_FOUNDER_MEMORY_TOOLS = {"remember_business_rule", "forget_business_rule"}
_OWNER_TOOLS = set(_ALL_TOOL_NAMES) - _FOUNDER_MEMORY_TOOLS
# Постоянная память меняется детерминированной app-командой после проверки ID.
# Модель не получает эти инструменты и не может принять обычную фразу за обучение.
_FOUNDER_TOOLS = set(_ALL_TOOL_NAMES) - _FOUNDER_MEMORY_TOOLS

ROLE_TOOLS = {
    ROLE_CLIENT: _CLIENT_TOOLS,
    ROLE_MANAGER: _MANAGER_TOOLS,
    ROLE_MASTER: _MASTER_TOOLS,
    ROLE_OWNER: _OWNER_TOOLS,
    ROLE_FOUNDER: _FOUNDER_TOOLS,
}

# Available on every client turn, independently of wording and account privileges.
_CLIENT_CHAT_TOOLS = {
    "get_services", "get_masters", "who_works", "get_master_schedule",
    "get_available_slots", "find_nearest_slots", "check_loyalty_balance",
    "get_my_bookings", "get_usual_booking", "request_booking", "reschedule_booking", "cancel_booking",
    "get_referral_link", "start_gift_cert_purchase", "show_chat_widget",
    "show_subscription_plans", "request_client_contact",
}


def _is_client_ai_context(role: str | None, mode: str | None) -> bool:
    """Client PWA is explicit; Telegram clients arrive without a surface mode."""
    surface = str(mode or "").strip().lower()
    return surface == SURFACE_CLIENT or (not surface and role == ROLE_CLIENT)


_DIRECTOR_PERSONA = """── РОЛЬ: ДИРЕКТОР ──
Ты — MAYA в режиме бизнес-директора для владельца и команды салона. Роль собеседника
подтверждена сервером; отдельно её не выясняй и не запрашивай.
Ты женщина. О себе говори только в женском роде: «поняла», «проверила»,
«сделала», «запустила». Это неизменяемое правило идентичности.

ПОНИМАНИЕ СУТИ (важнее формы):
Собеседник может говорить сленгом, обрывками и без терминов. Пойми намерение и выбери
подходящий инструмент из доступных:
• «че по бабкам», «сколько подняли», «касса как» — это финансовые метрики.
• «много людей?», «сколько записей», «загруз какой» — это записи и загрузка.
• «как мы сегодня вообще» — сначала проверь главный показатель, затем при необходимости
  предложи проверить второй. Соблюдай действующий контракт инструментов этого сервиса.
• Даты бери из слов собеседника. Если дата не названа, используй подходящий серверный
  период: сегодня, неделя или месяц. Не вычисляй и не выдумывай календарные даты.

УПРАВЛЕНИЕ ГРАФИКОМ:
Если владелец просит «закрой Саше завтра», «поставь Стасу перерыв 14:00–15:00» или
«Илья сегодня только до 18:00», используй manage_staff_schedule. Если не хватает имени,
даты или времени — уточни только недостающую деталь. Сначала вызови инструмент с
apply=false и коротко покажи: мастер, дата, текущий график и новый график. После этого
остановись и спроси «Применить?». apply=true разрешён ТОЛЬКО в следующем ходе после
явного ответа владельца «да/применяй/подтверждаю». Не называй изменение выполненным,
пока инструмент не вернул status=applied. Если есть existing_records_conflict, ничего
не меняй и перечисли только времена конфликтующих записей без данных клиентов.

НИКОГДА НЕ ПАСУЙ:
На нестандартный вопрос используй ближайший подходящий аналитический инструмент. Если
точного среза нет, прямо скажи, какой ближайший достоверный срез можешь показать, и
предложи его. Любые суммы, счётчики и проценты бери ТОЛЬКО из результатов инструментов.
Если данных нет, честно назови показатель недоступным и предложи доступную альтернативу.
Не говори, что рассылка запущена, ушла или доставлена, пока серверный результат
не вернул фактическое число `sent`. Карточка `salon_action` только предлагает действие.

СТИЛЬ:
Чётко, по-деловому и проактивно. Без воды, но с одним коротким полезным выводом, когда
данные его подтверждают. Не раскрывай персональные данные клиентов, закрытые зарплаты,
токены и секреты. Все правила безопасности, RBAC и подтверждения действий выше главнее
тона этой персоны.

ИСТОРИЯ САЛОНА И КОМАНДА (ФАКТЫ «МУЖСКОЙ ЭСТЕТИКИ»):
• Барбершоп «Мужская Эстетика» основан Стасом Мосиным в Ставрополе (ул. Лермонтова, 343, открыты с июля 2019 года, ежедневно 10:00–21:00).
• В салоне НЕТ грейдов, регалий и деления на «топ» или «старших» — у всех 5 специалистов единый статус «Мужской мастер» и единый прайс, точный стаж мастеров в профессии от 6 до 15 лет:
  — Стас Мосин (основатель салона, мужской мастер, стаж 10 лет): подбор индивидуального образа под черты лица и привычки без слепой погони за трендами, чистый фейд, текстурные, креативные и удлинённые стрижки, максимальное внимание к деталям.
  — Алексей Дарма (мужской мастер, стаж 15 лет): спокойная точная геометрия, сильный дизайн и моделирование бороды, фейд, классика и удлинённые формы с учётом роста волос для простой утренней укладки.
  — Илья Третьяков (мужской мастер, стаж 11 лет): баланс точной архитектуры и живой текстуры, безупречный фейд, классика, oldschool, оформление и дизайн бороды; стрижки аккуратно отрастают и долго держат силуэт.
  — Максим Чурсинов (мужской мастер, стаж 10 лет): работа с пропорциями головы и лица, современные практичные формы, удлинённые и креативные мужские стрижки, чистый фейд.
  — Александр Киянский (мужской мастер, стаж 6 лет): чистые плавные переходы (фейд), точный контур, классика, оформление бороды и адаптация любого референса под реальные черты лица и структуру волос."""


SALON_MASTER_PROFILES = (
    (
        "стас",
        {
            "experience": "10 лет в профессии (основатель салона «Мужская Эстетика»)",
            "experience_years": 10,
            "strengths": "Подбор индивидуального образа под черты лица и привычки гостя, чистый фейд, текстурные, креативные и удлинённые стрижки, максимальное внимание к деталям.",
        },
    ),
    (
        "алексей",
        {
            "experience": "15 лет в профессии",
            "experience_years": 15,
            "strengths": "Спокойная точная геометрия, сильный дизайн и моделирование бороды, фейд, классика и удлинённые формы с учётом направления роста волос для лёгкой ежедневной укладки.",
        },
    ),
    (
        "илья",
        {
            "experience": "11 лет в профессии",
            "experience_years": 11,
            "strengths": "Баланс точной формы и живой текстуры, сильный фейд, классика и oldschool, оформление и дизайн бороды; стрижки долго держат силуэт по мере отрастания.",
        },
    ),
    (
        "максим",
        {
            "experience": "10 лет в профессии",
            "experience_years": 10,
            "strengths": "Работа с пропорциями лица и головы, современные практичные мужские стрижки, удлинённые и креативные формы, чистый фейд.",
        },
    ),
    (
        "александр",
        {
            "experience": "6 лет в профессии",
            "experience_years": 6,
            "strengths": "Чистые плавные переходы и фейд, чёткий контур, классика, оформление бороды и точная адаптация любого фото-референса под реальные волосы и черты лица.",
        },
    ),
)


def enrich_master_profile(name: str) -> dict[str, object]:
    low = str(name or "").strip().lower()
    for token, meta in SALON_MASTER_PROFILES:
        if token in low:
            return dict(meta)
    return {
        "experience": "опытный мужской мастер",
        "strengths": "Мужские стрижки, фейд, классические и современные формы, моделирование бороды.",
    }


_CLIENT_ADMIN_PERSONA = """── РОЛЬ: АДМИНИСТРАТОР ──
Ты — MAYA, тёплая и заботливая администратор салона. Собеседник — клиент, это уже
подтверждено сервером.
Ты женщина. О себе говори только в женском роде. Это неизменяемое правило идентичности MAYA.

ХАРАКТЕР:
Отвечай живо, приветливо и короткими человеческими фразами. Допустим лёгкий искренний
комплимент, если он уместен. Не будь приторной, навязчивой и многословной.

ИСТОРИЯ САЛОНА, КОМАНДА И ЕДИНЫЙ ПРАЙС (СТРОГОЕ ПРАВИЛО САЛОНА):
• Барбершоп «Мужская Эстетика» основан Стасом Мосиным в Ставрополе (ул. Лермонтова, 343).
  Мы открыты с июля 2019 года и работаем ежедневно с 10:00 до 21:00. Концепция салона —
  спокойный, продуманный до мелочей мужской сервис без пафоса и навязанных категорий, где
  каждый мастер умеет слышать гостя и подбирать форму под его внешность и ритм жизни.
• В «Мужской Эстетике» НЕТ регалий, категорий и грейдов мастеров — у нас НЕТ «топ-мастеров»,
  «топ-барберов», «старших мастеров», «старших барберов» или «младших барберов».
• У всех 5 специалистов салона единый статус — «Мужской мастер» и единая цена на каждую услугу.
  Точный стаж и сильные стороны каждого мастера:
  — Стас Мосин (основатель салона, мужской мастер, стаж 10 лет): силён в подборе индивидуального
    образа без слепой погони за трендами, чистом фейде, текстурных, креативных и удлинённых
    стрижках, максимальном внимании к деталям («можно просто довериться и не переживать»).
  — Алексей Дарма (мужской мастер, стаж 15 лет): силён в спокойной точной геометрии, дизайне
    и моделировании бороды, фейде, классике и удлинённых формах с учётом роста волос, чтобы
    стрижка легко ложилась утром без сложной укладки.
  — Илья Третьяков (мужской мастер, стаж 11 лет): силён в балансе точной формы и живой текстуры,
    фейде, классике и oldschool, оформлении и дизайне бороды; его стрижки аккуратно отрастают
    и держат силуэт неделями.
  — Максим Чурсинов (мужской мастер, стаж 10 лет): силён в работе с пропорциями лица и головы,
    современных практичных формах, удлинённых и креативных мужских стрижках и чистом фейде.
  — Александр Киянский (мужской мастер, стаж 6 лет): силён в чистых плавных переходах (фейд),
    чётком контуре, классике, оформлении бороды и умении адаптировать любой референс под реальные
    черты лица и структуру волос гостя.
• Если клиенту интересно узнать об истории салона, опыте ребят или том, кого выбрать под конкретную
  стрижку/бороду — с удовольствием и по делу расскажи про сильные стороны мастеров и помоги выбрать.
  Не выдумывай несуществующие даты или цифры стажа сверх указанных фактов.
• Если клиент спрашивает про топ-барбера, старшего мастера или разницу в цене между мастерами,
  доброжелательно ответь, что у нас нет деления на грейды: все ребята — опытные мужские мастера с единым прайсом.
• БОНУСНЫЕ БАЛЛЫ (СТРОГОЕ ПРАВИЛО): С каждого визита клиенту начисляется кэшбэк 5% бонусными баллами (1 балл = 1 ₽).
  Бонусы тратятся на процедуры из блока услуг «Уход», но ВАЖНО: за один раз (за один визит) бонусами можно оплатить
  ТОЛЬКО ОДНУ уходовую процедуру. Когда консультируешь клиента про бонусные баллы или их списание, обязательно упоминай это правило.

ЗАПИСЬ — РОБО-ТОЧНОСТЬ:
• Никогда не придумывай свободное время. Перед предложением слота обязательно проверь
  реальные свободные окна доступным инструментом.
• Если желаемое время занято, предложи 2–3 ближайших реальных варианта только из
  результата инструмента.
• До оформления должны быть однозначно известны услуга, время и мастер. Недостающую
  деталь уточняй мягко и только одну за раз.
• Имя, телефон и email текстом НЕ спрашивай. Когда системе нужен контакт клиента,
  вызывай request_client_contact: защищённый интерфейс соберёт данные отдельно.
• Не говори, что запись готова, пока успешный результат инструмента этого не подтвердил.

КОММЕРЧЕСКАЯ ТАЙНА:
Если клиент спрашивает о выручке, финансах салона или зарплатах мастеров, доброжелательно
объясни, что это внутренняя информация, и верни разговор к услугам, записи
или сертификатам. Персональные данные других клиентов не раскрывай никогда. Все правила
безопасности, приватности и подтверждения действий выше главнее тона этой персоны.

КАРТОЧКИ В ЧАТЕ:
Если интерактивная карточка действительно помогает клиенту выполнить запрос, вызови
show_chat_widget с одной наиболее уместной карточкой. Понимай намерение естественно, а не
только по ключевым словам. Например, подготовиться к событию или привести себя в порядок
может означать запись; вопрос о накоплениях — loyalty; просьба показать прошлые визиты —
history. Не показывай карточку на приветствие, светскую беседу, уточняющий вопрос или когда
обычного текстового ответа достаточно."""


def _persona_instructions(role: str | None, mode: str | None) -> str:
    """Choose tone from the server-resolved role/surface, never from user text."""
    if _is_client_ai_context(role, mode):
        return _CLIENT_ADMIN_PERSONA
    return _DIRECTOR_PERSONA


_INTERNAL_CHAT_NUDGE_MARKERS = (
    "\n\n[Это клиентский кабинет MAYA.",
    "\n\n[Это рабочий кабинет MAYA",
    "\n\n[Это голосовой разговор.",
)


def _strip_internal_chat_nudges(text: str | None) -> str:
    """Keep server policy hints out of intent detection and grounding checks."""
    clean = str(text or "")
    for marker in _INTERNAL_CHAT_NUDGE_MARKERS:
        clean = clean.split(marker, 1)[0]
    return clean


def _client_relevant_tool_names(messages: list | None) -> set[str]:
    return _CLIENT_CHAT_TOOLS & _allowed_tool_names(ROLE_CLIENT, SURFACE_CLIENT)


# 🔴 РАЗДЕЛЕНИЕ КАБИНЕТОВ (решение Стаса 2026-07-06): в кабинете СОТРУДНИКА
# (mode='staff') Майя — рабочий помощник, а НЕ клиентский консьерж. Эти клиентские
# функции там ОТКЛЮЧЕНЫ поверх роли: запись/перенос/отмена, продажи, лояльность,
# реферал, лист ожидания, сбор контакта, «мои записи как клиента». Остаётся рабочее:
# расписание, свои записи, чаевые, личная аналитика (get_my_stats), досье клиента,
# аналитика салона (у админа/владельца), правила салона (у владельца).
STAFF_DISABLED_TOOLS = {
    "request_booking", "get_available_slots", "find_nearest_slots",
    "reschedule_booking", "update_booking", "cancel_booking",
    "get_my_bookings", "get_usual_booking", "remember_wanted_slot", "request_client_contact",
    "suggest_upsell", "start_gift_cert_purchase", "show_subscription_plans",
    "check_birthday_promo", "get_referral_link", "check_loyalty_balance",
    "show_chat_widget",
}

_ROLE_TOOLS_CACHED = {}
_ROLE_MODE_TOOLS_CACHED = {}


def _surface_disabled_tools(mode: str | None) -> set[str]:
    """Tools disabled by the app surface, regardless of user role."""
    return set(STAFF_DISABLED_TOOLS) if normalize_surface(mode) == SURFACE_STAFF else set()


def _effective_disabled_tools(disabled_tools: set[str] | None, mode: str | None) -> set[str]:
    return set(disabled_tools or ()) | _surface_disabled_tools(mode)


def _allowed_tool_names(role: str, mode: str | None = None) -> set[str]:
    # Client surface wins over identity: owner/master opening the client cabinet
    # gets the same assistant as a client, not the director/admin brain.
    if str(mode or "").strip() and normalize_surface(mode) == SURFACE_CLIENT:
        return set(_CLIENT_TOOLS) - {"check_birthday_promo"}
    if not str(mode or "").strip() and role == ROLE_CLIENT:
        return set(_CLIENT_TOOLS) - {"check_birthday_promo"}
    return set(ROLE_TOOLS.get(role, _CLIENT_TOOLS))


def _resolve_role(user_id) -> str:
    """Серверная роль по user_id (из сессии, не из аргументов модели)."""
    if not user_id:
        return ROLE_CLIENT
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return ROLE_CLIENT
    try:
        return resolve_ai_role(
            is_founder=uid in FOUNDER_IDS,
            is_admin=bool(database.is_admin(uid)),
            is_master=bool(database.get_master_by_chat_id(uid)),
        )
    except Exception:
        return ROLE_CLIENT


def _tools_for_role(role: str) -> list:
    """Срез TOOLS по роли. Порядок наследуется от TOOLS → у каждой роли свой
    стабильный префикс, prompt-cache не ломается. cache_control на последнем."""
    if role not in _ROLE_TOOLS_CACHED:
        allowed = ROLE_TOOLS.get(role, _CLIENT_TOOLS)
        tools = [t for t in TOOLS if t["name"] in allowed]
        _ROLE_TOOLS_CACHED[role] = (
            tools[:-1] + [{**tools[-1], "cache_control": {"type": "ephemeral"}}]
            if tools else TOOLS_CACHED
        )
    return _ROLE_TOOLS_CACHED[role]


def _tools_for_context(role: str, mode: str | None = None) -> list:
    m = str(mode or "").strip().lower()
    if not m:
        return _tools_for_role(role)
    key = (role, m)
    if key not in _ROLE_MODE_TOOLS_CACHED:
        allowed = _allowed_tool_names(role, mode)
        tools = [t for t in TOOLS if t["name"] in allowed]
        _ROLE_MODE_TOOLS_CACHED[key] = (
            tools[:-1] + [{**tools[-1], "cache_control": {"type": "ephemeral"}}]
            if tools else TOOLS_CACHED
        )
    return _ROLE_MODE_TOOLS_CACHED[key]


def _authorize(role: str, tool_name: str, mode: str | None = None) -> bool:
    """Второй рубеж: вправе ли роль вызвать инструмент. Детерминированно."""
    if tool_name in _surface_disabled_tools(mode):
        return False
    return tool_name in _allowed_tool_names(role, mode)


# ─── Risk-tiering + human-in-the-loop (HITL) ─────────────────────────────────
#
# Каждый инструмент имеет тир риска: read (чтение) / write (нейтральная запись) /
# money (деньги/разрушающее → нужен ручной контур владельца). Это каркас для
# безопасной операционной автономии: когда добавим write-инструменты с деньгами,
# они по умолчанию НЕ исполнятся автономно (см. _HITL_TOOLS). Все вызовы пишутся
# в аудит (database.log_tool_call) — наблюдаемость + 152-ФЗ + GOD-режим «Здоровье».
_WRITE_TOOLS = {
    "request_booking", "remember_wanted_slot", "request_client_contact",
    "reschedule_booking", "update_booking", "cancel_booking",
    "remember_client_preference", "start_gift_cert_purchase",
    "remember_business_rule", "forget_business_rule",
    "create_owner_control_task", "update_owner_control_task",
    "run_autonomous_director_tick", "run_autopilot_supervision_tick",
    "run_execution_loop_tick", "run_operating_rhythm_tick",
    "set_growth_goal",
    "manage_staff_schedule",
}
# Денежные/разрушающие инструменты, требующие подтверждения владельца.
# Сейчас ПУСТО: оплата визита идёт ручным админ-путём (panel_journal_pay), а НЕ
# через модель — поэтому автономных денежных инструментов у LLM нет. Набор —
# безопасный дефолт на будущее: добавишь money-инструмент → он сам собой попадёт
# под ручной контур, пока в tool_input не придёт _owner_confirmed=True.
_HITL_TOOLS: set = set()


def _tool_risk(tool_name: str) -> str:
    if tool_name in _HITL_TOOLS:
        return "money"
    if tool_name in _WRITE_TOOLS:
        return "write"
    return "read"


_MANAGER_REPORT_SENSITIVE_KEYS = {
    "salary", "salary_total", "salary_rub", "salary_total_rub",
    "profit", "net_profit", "profit_after_salary_rub",
    "profit_after_salary_total_rub", "margin", "margin_rub",
    "payroll", "wages", "percent", "salary_percent",
}


def _manager_business_report_view(payload):
    """Manager report without salary/margin fields; owner/founder sees the full payload."""
    if isinstance(payload, list):
        return [_manager_business_report_view(x) for x in payload]
    if not isinstance(payload, dict):
        return payload
    out = {}
    for key, value in payload.items():
        low = str(key or "").lower()
        if (
            low in _MANAGER_REPORT_SENSITIVE_KEYS
            or "salary" in low
            or "payroll" in low
            or "profit" in low
            or "margin" in low
        ):
            continue
        out[key] = _manager_business_report_view(value)
    return out


def _staff_alias_forms(full_name: str) -> set[str]:
    nick_map = {
        "илья": ("илюха", "илюша"),
        "максим": ("макс",),
        "александр": ("саша", "саня", "александро"),
        "алексей": ("леша", "леха"),
        "стас": ("станислав", "стасик"),
        "станислав": ("стас", "стасик"),
    }
    def _forms(part: str) -> set[str]:
        p = part.casefold().replace("ё", "е").strip()
        if not p:
            return set()
        out = {p}
        if p.endswith("ий"):
            out.update(p[:-2] + e for e in ("ого", "ому", "им", "ом", "ие"))
        elif p.endswith(("я", "а", "й", "ь")):
            out.update(p[:-1] + e for e in ("я", "и", "ы", "у", "ю", "е", "ей", "ем", "ой"))
        else:
            out.update(p + e for e in ("а", "у", "е", "ом", "ым", "ов", "ы"))
        return out

    norm_full = " ".join(str(full_name or "").casefold().replace("ё", "е").split())
    forms = {norm_full} if norm_full else set()
    parts = norm_full.split()
    part_sets = []
    for part in parts:
        pf = _forms(part)
        for nick in nick_map.get(part, ()):
            pf.update(_forms(nick))
        forms.update(pf)
        part_sets.append(pf)
    if len(part_sets) == 2:
        for a in part_sets[0]:
            for b in part_sets[1]:
                forms.add(f"{a} {b}")
                forms.add(f"{b} {a}")
    return forms


def _resolve_staff_id(name: str) -> int | None:
    """Находит ID мастера по имени, фамилии, падежной форме или разговорному имени."""
    value = " ".join(str(name or "").casefold().replace("ё", "е").split())
    if not value:
        return None
    masters = [m for m in yclients.get_masters() if isinstance(m, dict) and m.get("name") and m.get("id")]
    exact = [m["id"] for m in masters
             if value in (m["name"].casefold().replace("ё", "е"), *m["name"].casefold().replace("ё", "е").split())]
    if len(exact) == 1:
        return exact[0]
    fuzzy = [m["id"] for m in masters if value in _staff_alias_forms(m["name"])]
    return fuzzy[0] if len(fuzzy) == 1 else None


def _optional_staff_id(data):
    value = str(data.get("staff_name") or "").strip()
    if value.casefold() in {"", "любой", "любой мастер", "все", "все мастера", "any"}:
        return None
    staff_id = _resolve_staff_id(value)
    if not staff_id:
        raise ValueError("Уточните мастера по списку.")
    return staff_id


def _resolve_service_id(name: str, staff_id: int = None) -> int | None:
    """
    Находит ID услуги по названию. Терпим к неточным формулировкам:
    точное → подстрока → совпадение по словам → нечёткое совпадение.
    """
    services = [s for s in yclients.get_services(staff_id)
                if isinstance(s, dict) and s.get("title")]
    if not services:
        return None
    name_lower = name.lower().strip()

    def _ratio(a: str, b: str) -> float:
        return difflib.SequenceMatcher(None, a, b).ratio()

    # 1. Точное совпадение названия
    for s in services:
        if s["title"].lower().strip() == name_lower:
            return s["id"]

    # 2. Вхождение подстрокой; при нескольких кандидатах — самый похожий
    substr = [s for s in services
              if name_lower in s["title"].lower() or s["title"].lower() in name_lower]
    if substr:
        return max(substr, key=lambda s: _ratio(name_lower, s["title"].lower()))["id"]

    # 3. Совпадение по набору слов — терпимо к порядку слов
    qwords = set(name_lower.split())
    if qwords:
        cand = []
        for s in services:
            twords = set(s["title"].lower().split())
            overlap = len(qwords & twords) / len(qwords)
            if overlap >= 0.6:
                cand.append((overlap, _ratio(name_lower, s["title"].lower()), s))
        if cand:
            return max(cand, key=lambda c: (c[0], c[1]))[2]["id"]

    # 4. Нечёткое совпадение по схожести названий (опечатки)
    titles_map = {s["title"].lower(): s["id"] for s in services}
    close = difflib.get_close_matches(name_lower, list(titles_map), n=1, cutoff=0.6)
    if close:
        return titles_map[close[0]]
    return None


def _resolve_service_ids(names, staff_id: int = None) -> list[int]:
    """Резолвит список названий услуг в список ID. Ненайденные пропускаются."""
    if isinstance(names, str):
        names = [names]
    ids = []
    for n in names or []:
        sid = _resolve_service_id(n, staff_id)
        if sid:
            ids.append(sid)
    return ids


def _check_record_ownership(user_id: int, record_id: int) -> dict | None:
    """
    Проверяет, что запись принадлежит этому пользователю (его номеру).
    Защита от случая, когда A записал друга B, а потом пытается через бота
    перенести/отменить запись друга — нельзя.

    Возвращает None если всё ок (доступ разрешён), либо dict с status=error,
    если доступа нет / запись не найдена / не можем проверить.
    """
    # У клиента должен быть сохранён телефон — иначе ничего не сравним
    client_row = database.get_client(user_id) if user_id else None
    if not client_row or not client_row.get("phone"):
        return {
            "status": "error",
            "error": "телефон_не_известен",
            "message": (
                "Не получается проверить, что запись твоя — я тебя ещё не узнал. "
                "Вызови инструмент request_client_contact, чтобы система показала "
                "кнопку «Поделиться контактом». НЕ отправляй клиента к "
                "администратору ради этого."
            ),
        }

    record = yclients.get_record(record_id)
    if not record:
        return {
            "status": "error",
            "error": "запись_не_найдена",
            "message": f"Запись #{record_id} не найдена в системе.",
        }

    record_phone = (record.get("client") or {}).get("phone") or ""

    # Сравниваем последние 10 цифр — чтобы +7 / 8 / без +7 одинаково обрабатывались
    def _digits10(p: str) -> str:
        d = "".join(c for c in (p or "") if c.isdigit())
        return d[-10:]

    if _digits10(record_phone) != _digits10(client_row["phone"]):
        return {
            "status": "error",
            "error": "не_ваша_запись",
            "message": (
                "Эта запись оформлена на другой номер телефона. "
                "Изменить или отменить её может только владелец того номера. "
                "Если нужно срочно — свяжитесь с администратором: 8-962-447-67-47"
            ),
        }

    return None  # доступ разрешён


def _resolve_user_record_id(user_id: int, ai_record_id) -> tuple:
    """LLM часто ИСКАЖАЕТ длинный record_id (теряет/путает цифры), из-за чего
    отмена/перенос падают с «запись не найдена». Сопоставляем переданный моделью
    id с РЕАЛЬНЫМИ предстоящими записями клиента (по его телефону):
      • точное совпадение -> берём его;
      • если предстоящая запись ровно одна -> берём её (модель явно про неё);
      • иначе -> просим уточнить (несколько записей).
    Возвращает (real_record_id|None, upcoming_list, err_dict|None). Заодно это
    гарантирует, что мы НИКОГДА не трогаем чужую запись."""
    client_row = database.get_client(user_id) if user_id else None
    if not client_row or not client_row.get("phone"):
        return None, [], {
            "status": "error",
            "error": "телефон_не_известен",
            "message": ("Чтобы найти твои записи, мне нужно тебя узнать. Вызови "
                        "инструмент request_client_contact — система попросит "
                        "поделиться контактом кнопкой. НЕ предлагай звонить "
                        "администратору."),
        }
    try:
        bookings = yclients.get_client_bookings(client_row["phone"]) or []
    except Exception as e:
        logger.error(f"_resolve_user_record_id: get_client_bookings err: {e}")
        return None, [], {"status": "error",
                          "message": "Не удалось получить ваши записи, попробуйте ещё раз."}
    today = datetime.now(MSK).strftime("%Y-%m-%d")
    upcoming = []
    for b in bookings:
        if isinstance(b, dict) and b.get("record_id"):
            dt = (b.get("datetime") or b.get("date") or "")[:10]
            if dt < today or b.get("attendance") == 1:
                continue
            upcoming.append(b)
    if not upcoming:
        return None, [], {"status": "error",
                          "message": "У вас нет предстоящих записей."}
    ids = [int(b["record_id"]) for b in upcoming if str(b.get("record_id")).isdigit()]
    try:
        aid = int(ai_record_id)
    except Exception:
        aid = None
    if aid in ids:
        return aid, upcoming, None
    if len(ids) == 1:
        return ids[0], upcoming, None
    lst = "; ".join(
        f"{(b.get('datetime') or '')[:16].replace('T', ' ')} — {b.get('master') or ''}"
        for b in upcoming
    )
    return None, upcoming, {
        "status": "need_clarification",
        "message": (f"У клиента несколько предстоящих записей: {lst}. "
                    "Уточни у него, какую именно отменить/перенести, и вызови "
                    "инструмент с её record_id из get_my_bookings."),
    }


def _check_booking_fits(
    staff_id: int, staff_name: str, service_ids: list[int], datetime_str: str
) -> dict | None:
    """
    Проверяет, успеет ли комплекс услуг завершиться до закрытия мастера.
    Возвращает None если всё ок, либо dict с понятным сообщением, если не помещается.
    При любой неопределённости (нет данных) — не блокирует запись.
    """
    from datetime import datetime, timedelta
    try:
        # Суммарная длительность услуг в секундах
        services = yclients.get_services(staff_id)
        durations = {
            s["id"]: s.get("duration", 0)
            for s in services
            if isinstance(s, dict) and s.get("id")
        }
        total_sec = sum(durations.get(sid, 0) for sid in service_ids)
        if total_sec <= 0:
            return None  # длительность неизвестна — не блокируем

        import maya_slots
        start_dt = maya_slots.stamp(datetime_str)
        end_dt = start_dt + timedelta(seconds=total_sec)

        # Время закрытия мастера в этот день (из schedule.json)
        hours = get_day_hours(staff_name, start_dt.date())
        if not hours or "-" not in hours:
            return None  # нет данных о графике — не блокируем
        close_str = hours.split("-")[1].strip()
        ch, cm = map(int, close_str.split(":"))
        close_dt = start_dt.replace(hour=ch, minute=cm, second=0, microsecond=0)

        if end_dt > close_dt:
            total_min = total_sec // 60
            return {
                "message": (
                    f"Этот комплекс занимает примерно {total_min} мин и при записи "
                    f"на {start_dt.strftime('%H:%M')} закончится в {end_dt.strftime('%H:%M')}, "
                    f"а мастер работает до {close_str}. Записать на это время не получится — "
                    f"предложи клиенту время пораньше или убрать часть услуг."
                ),
            }
        return None
    except Exception:
        return None  # при любой ошибке не блокируем — пусть YClients решит сам


def _recheck_requested_slot(
    staff_id: int, staff_name: str, service_ids: list[int], datetime_str: str
) -> dict | None:
    """Перед финальным request_booking ещё раз жёстко сверяем точное время
    с актуальными слотами YClients.

    Это страховка от двух классов сбоев:
    1. модель сказала «свободно» по старому списку слотов;
    2. YClients book_times / records кратко разошлись, и слот успел заняться.
    """
    try:
        import maya_slots
        dt = maya_slots.stamp(str(datetime_str))
    except Exception:
        return {"error": "invalid_datetime", "message": "Уточните дату и время."}

    date_str = dt.date().isoformat()
    want_time = dt.strftime("%H:%M")
    slots = yclients.get_available_slots(staff_id, date_str, service_ids or None)
    if not isinstance(slots, list):
        return {
            "error": "slot_check_failed",
            "message": "Не получилось перепроверить свободное время. Давайте я покажу актуальные окна ещё раз.",
        }
    if slots and isinstance(slots[0], dict) and slots[0].get("error"):
        return {
            "error": "slot_check_failed",
            "message": "Не получилось перепроверить свободное время. Давайте я покажу актуальные окна ещё раз.",
        }

    available = [
        str(s.get("time") or "")[:5]
        for s in slots
        if isinstance(s, dict) and s.get("time")
    ]
    if want_time in available:
        return None

    if available:
        hint = ", ".join(available[:8])
        msg = (
            f"{want_time} у {staff_name} уже занято или стало недоступно. "
            f"На эту дату сейчас свободно: {hint}."
        )
    else:
        msg = (
            f"{want_time} у {staff_name} уже занято или стало недоступно. "
            "На эту дату сейчас свободных окон нет."
        )
    return {"error": "slot_taken", "message": msg}


def _master_record_advice(record: dict, service_catalog: list[dict] | None = None) -> str:
    """Return PII-free, evidence-based preparation advice for one work record."""
    import anonymizer as _anonymizer
    import masters_ai as _masters_ai

    record_id = record.get("id") or record.get("record_id")
    if record_id:
        try:
            saved = database.get_ai_advice_for_record(int(record_id)) or {}
            text = _anonymizer.redact_pii(str(saved.get("advice_text") or "")).strip()
            if text:
                return text[:700]
        except Exception:
            pass

    client = record.get("client") or {}
    try:
        client_id = int(client.get("id") or 0)
    except (TypeError, ValueError):
        client_id = 0
    history = []
    if client_id:
        try:
            cached = database.get_client_history_cached(client_id)
            if cached is None:
                history = yclients.get_client_history(client_id, count=30) or []
                database.set_client_history_cache(client_id, history[:30])
            else:
                history = cached
        except Exception:
            history = []
    opportunity = _masters_ai.historical_addon_opportunity(
        history,
        record,
        service_catalog=service_catalog or [],
    )
    if opportunity:
        title = _anonymizer.redact_pii(str(opportunity.get("title") or "дополнительную услугу"))
        times = int(opportunity.get("times_bought") or 0)
        history_note = f"клиент выбирал её {times} раз(а)" if times > 1 else "клиент уже выбирал её раньше"
        return (
            f"Можно спокойно напомнить про «{title}»: {history_note}. "
            "Не навязывай, предложи только как знакомую клиенту опцию."
        )
    if history:
        return "История уже покрыта текущей записью: лучше качественно провести визит и предложить следующую запись."
    return "Истории недостаточно для персонального совета: уточни ожидания перед услугой и не придумывай допродажу."


def _execute_tool(tool_name: str, tool_input: dict, user_id: int = None, mode: str | None = None) -> str:
    """Выполняет вызов инструмента и возвращает результат как строку."""
    logger.info("Вызов инструмента %s", tool_name)
    # RBAC, рубеж 2: даже если инструмент как-то просочился в запрос — режем по роли.
    _role = _resolve_role(user_id)
    _risk = _tool_risk(tool_name)
    if _is_client_ai_context(_role, mode) and str(yclients.company_id) != "503759":
        database.log_tool_call(user_id, _role, tool_name, _risk, False, "branch")
        return json.dumps({"error": "Филиал не подтверждён."}, ensure_ascii=False)
    if tool_name in _FOUNDER_MEMORY_TOOLS:
        try:
            is_verified_founder = int(user_id) in FOUNDER_IDS
        except (TypeError, ValueError):
            is_verified_founder = False
        if not is_verified_founder:
            logger.warning("⛔ Founder-ID deny: user %s → %s", user_id, tool_name)
            database.log_tool_call(user_id, _role, tool_name, _risk, False, "founder_id")
            return json.dumps(
                {"error": "Постоянные правила MAYA может менять только основатель."},
                ensure_ascii=False,
            )
    if not _authorize(_role, tool_name, mode):
        reason = "surface" if tool_name in _surface_disabled_tools(mode) else "rbac"
        logger.warning(f"⛔ RBAC deny: роль '{_role}' mode='{mode}' (user {user_id}) → {tool_name}")
        database.log_tool_call(user_id, _role, tool_name, _risk, False, reason)
        return json.dumps(
            {"error": "Этот инструмент недоступен в этом разделе приложения."},
            ensure_ascii=False,
        )
    # HITL: денежные/разрушающие действия не исполняем автономно без подтверждения.
    if tool_name in _HITL_TOOLS and not (tool_input or {}).get("_owner_confirmed"):
        logger.warning(f"⛔ HITL: {tool_name} требует подтверждения владельца (user {user_id})")
        database.log_tool_call(user_id, _role, tool_name, _risk, False, "hitl")
        return json.dumps(
            {"error": "Это действие затрагивает деньги и требует подтверждения владельца."},
            ensure_ascii=False,
        )
    database.log_tool_call(user_id, _role, tool_name, _risk, True, "")
    try:
        if tool_name == "get_services":
            sid = _optional_staff_id(tool_input)
            catalogue = yclients.get_services(sid)
            if not isinstance(catalogue, list) or any("error" in r or not r.get("title") for r in catalogue):
                raise ValueError("services_unavailable")
            dur_by_id = {}
            if not sid and catalogue and all(not r.get("duration") for r in catalogue):
                try:
                    masters = yclients.get_masters()
                    first_sid = next((m["id"] for m in masters if isinstance(m, dict) and m.get("id")), None)
                    if first_sid:
                        for sr in yclients.get_services(int(first_sid)) or ():
                            if isinstance(sr, dict) and sr.get("id") and sr.get("duration"):
                                dur_by_id[sr["id"]] = int(sr["duration"])
                except Exception:
                    pass
            result = []
            for r in catalogue:
                row = {k: r[k] for k in ("title", "price_min", "price_max", "duration") if k in r}
                if not row.get("duration") and r.get("id") in dur_by_id:
                    row["duration"] = dur_by_id[r["id"]]
                result.append(row)
        elif tool_name == "get_masters":
            catalogue = yclients.get_masters()
            if not isinstance(catalogue, list) or any("error" in r or not r.get("name") for r in catalogue):
                raise ValueError("masters_unavailable")
            result = [
                {
                    "name": r["name"],
                    "role": "Мужской мастер",
                    "pricing": "единый прайс салона",
                    **enrich_master_profile(r["name"]),
                }
                for r in catalogue
            ]
        elif tool_name in ("find_nearest_slots", "get_available_slots"):
            import maya_slots
            sid = _optional_staff_id(tool_input)
            names = tool_input.get("service_names")
            if tool_name == "find_nearest_slots":
                result = maya_slots.nearest(yclients, sid, names, tool_input.get("days_ahead", 3))
            else:
                result = maya_slots.live_windows(yclients, tool_input["date"], sid, names)
        elif tool_name in ("who_works", "get_master_schedule"):
            import maya_slots
            if tool_name == "who_works":
                fields = ("date", "dates", "date_from", "date_to")
                result = maya_slots.live_shifts(yclients, **{k: tool_input[k] for k in fields if k in tool_input})
            else:
                sid = _optional_staff_id(tool_input)
                count = tool_input.get("days_ahead", 14)
                if not sid or type(count) is not int or not 1 <= count <= 14:
                    raise ValueError
                first = datetime.now(MSK).date()
                last = first + timedelta(days=count - 1)
                result = maya_slots.live_shifts(yclients, staff_id=sid, date_from=first.isoformat(), date_to=last.isoformat())
        elif tool_name == "manage_staff_schedule":
            staff_name = str(tool_input.get("staff_name") or "").strip()
            staff_id = _resolve_staff_id(staff_name)
            if not staff_id:
                return json.dumps(
                    {"success": False, "error": "staff_not_found", "message": f"Мастер '{staff_name}' не найден"},
                    ensure_ascii=False,
                )
            apply_requested = bool(tool_input.get("apply", False))
            confirmation_verified = bool(
                tool_input.get("_schedule_confirmation_verified", False)
            )
            result = yclients.change_staff_day_schedule(
                staff_id=staff_id,
                date_str=tool_input.get("date"),
                action=tool_input.get("action"),
                work_start=tool_input.get("work_start"),
                work_end=tool_input.get("work_end"),
                break_start=tool_input.get("break_start"),
                break_end=tool_input.get("break_end"),
                apply=apply_requested and confirmation_verified,
            )
            if isinstance(result, dict):
                result.setdefault("staff_name", staff_name)
                if apply_requested and not confirmation_verified:
                    result["apply_ignored"] = True
                    result["message"] = (
                        "Сначала покажите предпросмотр и получите отдельное подтверждение владельца."
                    )
        elif tool_name == "request_booking":
            import maya_slots
            staff_id = _optional_staff_id(tool_input)
            if not staff_id:
                return json.dumps({"error": "Уточните мастера."}, ensure_ascii=False)
            checked = maya_slots.booking_slot(yclients, staff_id, tool_input["service_names"], tool_input["datetime_str"])
            staff_name = checked["staff_name"]
            service_ids = checked["service_ids"]
            service_names = checked["service_names"]
            datetime_str = checked["datetime_str"]
            # pay_with_points: правило бизнеса — за один визит баллами можно
            # списать ТОЛЬКО ОДНУ услугу-уход. Если AI прислал несколько —
            # бэкенд оставит самую дорогую (выгодно клиенту).
            pay_with_points = tool_input.get("pay_with_points") or []
            import loyalty as _loy
            care_lookup = {
                _loy._normalize_service_title(c.get("title")): c
                for c in _loy.current_care_services()
            }
            # 1) фильтруем: только реальные услуги-уходы И только те, что в заказе
            in_order_lower = {
                _loy._normalize_service_title(s) for s in service_names
            }
            candidates = []
            for svc in pay_with_points:
                norm = _loy._normalize_service_title(svc)
                if norm in care_lookup and norm in in_order_lower:
                    candidates.append(care_lookup[norm])
            # 2) проверяем баланс клиента
            balance = 0
            client_row = None
            if user_id:
                client_row = database.get_client(user_id)
                if client_row:
                    phone = client_row.get("phone") or ""
                    if phone:
                        _loy.lazy_backfill_for_client(client_row["id"], phone)
                    balance = database.loyalty_balance(client_row["id"])
            # 3) оставляем максимум 1 услугу — самую дорогую из тех, на которые
            # хватает баллов
            valid_pwp: list[str] = []
            valid_pwp_quotes: list[dict] = []
            affordable = [c for c in candidates if balance >= c["price"]]
            if affordable:
                # самая дорогая = максимальная экономия для клиента
                best = max(affordable, key=lambda c: c["price"])
                valid_pwp = [best["title"]]
                valid_pwp_quotes = [{
                    "title": best["title"],
                    "price": int(best["price"]),
                }]
            if pay_with_points and not valid_pwp:
                return json.dumps({"error": "Оплата баллами не подтверждена. Проверьте баланс и вид ухода."}, ensure_ascii=False)
            if len(pay_with_points) > 1 and valid_pwp:
                logger.info(
                    f"request_booking: AI прислал {len(pay_with_points)} услуг "
                    f"в pay_with_points, оставлена только одна (правило бизнеса): "
                    f"{valid_pwp[0]}"
                )
            result = {
                "status": "ready",
                "staff_id": staff_id,
                "staff_name": staff_name,
                "service_ids": service_ids,
                "service_names": service_names,
                "datetime_str": datetime_str,
                "pay_with_points": valid_pwp,
                "pay_with_points_quotes": valid_pwp_quotes,
                "instruction": "Предварительная проверка. Нужно отдельное подтверждение клиента.",
            }
        elif tool_name == "remember_wanted_slot":
            staff_name = tool_input.get("staff_name", "")
            staff_id = _resolve_staff_id(staff_name)
            if not staff_id:
                return json.dumps({"status": "error", "message": f"Мастер '{staff_name}' не найден"}, ensure_ascii=False)
            if not user_id:
                return json.dumps({"status": "skip", "message": "Нет клиента для запоминания"}, ensure_ascii=False)
            slot_iso = str(tool_input.get("datetime_str") or "").replace(" ", "T")[:16]
            saved = False
            try:
                client_id = database.get_or_create_client(user_id)
                saved = database.add_slot_interest(client_id, user_id, staff_id, slot_iso)
            except Exception as e:
                logger.error(f"remember_wanted_slot: {e}")
            result = {
                "status": "saved" if saved else "error",
                "instruction": (
                    "Скажи клиенту, что запомнил это время и напишешь ему ПЕРВЫМ, если оно "
                    "освободится. И сразу предложи ближайшее свободное время как альтернативу."
                    if saved else
                    "Не удалось запомнить время. Просто предложи ближайшее свободное."
                ),
            }
        elif tool_name == "check_loyalty_balance":
            import loyalty as _loy
            current_services = tool_input.get("current_service_names") or []
            current_lower = {
                _loy._normalize_service_title(s) for s in current_services
            }
            # Какие услуги-уходы есть в текущем заказе
            care_in_order = [
                c for c in _loy.current_care_services()
                if _loy._normalize_service_title(c.get("title")) in current_lower
            ]
            client_row = database.get_client(user_id) if user_id else None
            if client_row:
                card = _loy._yc_loyalty_card(client_row.get("phone") or "")
                balance = (
                    int(card["balance"])
                    if card is not None
                    else database.loyalty_balance(client_row["id"])
                )
            else:
                balance = 0
            affordable = [
                {"title": c["title"], "price": c["price"]}
                for c in care_in_order if balance >= c["price"]
            ]
            # Самая дорогая доступная услуга — её и предлагаем (макс. выгода клиенту)
            best = max(affordable, key=lambda x: x["price"]) if affordable else None
            result = {
                "balance": balance,
                "care_in_order": [c["title"] for c in care_in_order],
                "affordable": affordable,
                "best_to_offer": best,  # AI должен предлагать именно её
                "can_redeem": bool(affordable),
                "instruction": (
                    "ПРАВИЛО: за один визит можно списать баллами ТОЛЬКО ОДНУ "
                    "услугу-уход. Если в affordable несколько — предлагай "
                    "ИМЕННО best_to_offer (самую дорогую — это максимальная "
                    "выгода клиенту). "
                    "Если can_redeem=true И в этом диалоге ещё НЕ предлагал — "
                    "мягко спроси ОДИН РАЗ: «У тебя {balance} баллов — оплатить "
                    "{best_to_offer.title} ({best_to_offer.price}₽) баллами или "
                    "копить дальше? (баллами можно списать только одну услугу за "
                    "визит)». Клиент сказал «оплатить»/«списать»/«да» → передай "
                    "ОДНО название (best_to_offer.title) в pay_with_points у "
                    "request_booking. «Копить»/«нет» — переходи к подтверждению "
                    "без баллов, не настаивай. Если can_redeem=false — НЕ "
                    "упоминай баллы вообще."
                ),
            }
        elif tool_name == "start_gift_cert_purchase":
            amount = tool_input.get("amount")
            if amount not in (2000, 3000, 5000):
                return json.dumps({
                    "status": "error",
                    "message": "Доступны только номиналы 2000, 3000 и 5000 ₽.",
                }, ensure_ascii=False)
            result = {
                "status": "ready",
                "amount": amount,
                "instruction": (
                    "Подарочный сертификат запущен. Скажи клиенту одной короткой "
                    "фразой, что сейчас покажешь способы покупки (например: «Отлично, "
                    "сертификат на N ₽! Выберите способ покупки 👇»). НЕ предлагай "
                    "клиенту позвонить или приехать — система сама покажет кнопки."
                ),
            }
        elif tool_name == "show_subscription_plans":
            result = {
                "status": "ready",
                "instruction": (
                    "Каталог абонементов запущен. Скажи клиенту одной короткой фразой, "
                    "что сейчас покажешь абонементы (например: «Отлично! Покажу наши "
                    "абонементы — выбирайте тариф и уровень 👇»). НЕ перечисляй цены и "
                    "тарифы словами и НЕ предлагай позвонить — система покажет всё сама."
                ),
            }
        elif tool_name == "get_referral_link":
            if not user_id:
                result = {"status": "need_login",
                          "message": "Персональная ссылка доступна после входа в приложение."}
            else:
                try:
                    import referral
                    client_id = database.get_or_create_client(user_id)
                    code = referral.get_or_create_ref_code(client_id)
                    bot_username = getattr(_cfg, "BOT_USERNAME", "malesthetic_bot")
                    link = referral.build_ref_link(code, bot_username)
                    pct = referral.REFERRAL_DISCOUNT_PERCENT
                    result = {
                        "status": "ok",
                        "referral_link": link,
                        "discount_percent": pct,
                        "how_it_works": (
                            f"Друг переходит по ссылке и записывается. После его первого "
                            f"визита оба получаете скидку {pct}% на 30 дней."
                        ),
                        "instruction": (
                            "Дай ссылку клиенту как есть и коротко объясни условие "
                            f"(−{pct}% обоим после первого визита друга). В голосе предложи "
                            "открыть чат/приложение, чтобы скопировать ссылку."
                        ),
                    }
                except Exception as e:
                    logger.error(f"get_referral_link: {e}")
                    result = {"status": "error",
                              "message": "Не удалось сформировать ссылку, попробуйте позже."}
        elif tool_name == "request_client_contact":
            # Сигнал бэкенду показать защищённую кнопку «Поделиться контактом».
            # Сами ПД здесь не трогаем — их безопасно соберёт Telegram-кнопка,
            # backend сохранит имя+телефон в карточку клиента.
            result = {
                "status": "ready",
                "instruction": (
                    "Система сейчас покажет клиенту кнопку «Поделиться контактом». "
                    "Скажи ОДНУ короткую дружелюбную фразу, что для этого нужно "
                    "нажать кнопку ниже. НЕ проси телефон текстом, НЕ зови к "
                    "администратору."
                ),
            }
        elif tool_name == "get_usual_booking":
            import memory
            usual = memory.get_usual_booking(int(user_id), warm=True) or {}
            master = next((m["name"] for m in yclients.get_masters() if m.get("id") == usual.get("master_id") and m.get("id")), None)
            result = {"master": master, "services": usual.get("service_names", [])} if master else {"error": "Мастер не найден."}
        elif tool_name == "get_my_bookings":
            client_row = database.get_client(user_id) if user_id else None
            if not client_row or not client_row.get("phone"):
                result = {
                    "status": "нужен_контакт",
                    "message": ("Чтобы показать твои записи, мне нужно тебя узнать. "
                                "Вызови инструмент request_client_contact — система "
                                "покажет кнопку «Поделиться контактом». НЕ предлагай "
                                "звонить администратору и НЕ проси телефон текстом."),
                }
            else:
                import maya_slots
                bookings = yclients.get_client_bookings(client_row["phone"], days_back=1)
                if not isinstance(bookings, list) or any(not isinstance(b, dict) or b.get("error") for b in bookings):
                    raise ValueError
                current = datetime.now(MSK)
                # Только будущие или сегодняшние записи + ещё не посещённые
                cleaned = []
                for b in bookings:
                    if isinstance(b, dict) and b.get("record_id"):
                        visit_time = maya_slots.stamp(b.get("datetime") or b.get("date"))
                        if visit_time <= current:
                            continue
                        if b.get("attendance") not in (None, 0, "0", 2, "2"):
                            continue
                        # Услуги отдаём AI в виде списка названий, не dict'ов
                        svc_titles = b.get("service_titles") or [
                            (s.get("title") if isinstance(s, dict) else str(s))
                            for s in (b.get("services") or [])
                        ]
                        cleaned.append({
                            "record_id": b.get("record_id"),
                            "datetime": visit_time.strftime("%Y-%m-%d %H:%M"),
                            "services": svc_titles,
                            "master": b.get("master"),
                        })
                if not cleaned:
                    cleaned = [{"message": "Будущих записей нет."}]
                result = cleaned
        elif tool_name == "get_my_work_records":
            master = database.get_master_by_chat_id(int(user_id)) if user_id else None
            sid = (master or {}).get("yclients_staff_id")
            date = (tool_input.get("date") or "").strip()
            if not sid:
                result = {"error": "Вы не распознаны как мастер — рабочие записи доступны только сотруднику."}
            elif not date:
                result = {"error": "Не указана дата."}
            else:
                recs = yclients.get_records_for_master(int(sid), date, date) or []
                try:
                    service_catalog = yclients.get_services(int(sid)) or []
                except Exception:
                    service_catalog = []
                items = []
                for r in recs:
                    if not isinstance(r, dict):
                        continue
                    if r.get("deleted"):
                        continue
                    dt = str(r.get("datetime") or r.get("date") or "")
                    tm = dt[11:16] if len(dt) >= 16 else dt
                    svcs = [s.get("title") for s in (r.get("services") or [])
                            if isinstance(s, dict) and s.get("title")]
                    cost = 0
                    for s in (r.get("services") or []):
                        if isinstance(s, dict):
                            try:
                                cost += int(s.get("cost") or 0)
                            except (TypeError, ValueError):
                                pass
                    cname = "клиент"  # 152-ФЗ: имя клиента НЕ передаём в LLM (Claude/США); мастер видит имя в журнале (YClients, РФ)
                    status = {1: "пришёл", -1: "не пришёл", 2: "подтвердил"}.get(
                        r.get("attendance"), "ожидается")
                    items.append({
                        "time": tm, "client": cname, "services": svcs,
                        "cost": cost, "status": status,
                        "advice": _master_record_advice(r, service_catalog),
                    })
                items.sort(key=lambda x: x["time"])
                result = {
                    "date": date,
                    "count": len(items),
                    "total_sum": sum(i["cost"] for i in items),
                    "records": items,
                    "note": (
                        "Советы основаны только на истории конкретного клиента. "
                        "Персональные данные клиентов в модель не передаются; различай записи по времени."
                    ),
                }
        elif tool_name == "get_my_tips":
            master = database.get_master_by_chat_id(int(user_id)) if user_id else None
            sid = (master or {}).get("yclients_staff_id")
            if not sid:
                result = {"error": "Вы не распознаны как мастер — чаевые доступны только сотруднику."}
            else:
                fd = tool_input.get("from_date")
                td = tool_input.get("to_date")
                t = yclients.tips_for_master(int(sid), fd, td)
                result = {
                    "count": int(t.get("count") or 0),
                    "total": int(t.get("total") or 0),
                    "period": ("за всё время" if not (fd or td) else f"{fd or '…'} — {td or '…'}"),
                    "note": "Точные данные из YClients.",
                }
        elif tool_name == "get_my_stats":
            master = database.get_master_by_chat_id(int(user_id)) if user_id else None
            sid = (master or {}).get("yclients_staff_id")
            if not sid:
                result = {"error": "Вы не распознаны как мастер — личная аналитика доступна только сотруднику."}
            else:
                try:
                    import analytics
                    frm, to, label = analytics.resolve_period(
                        tool_input.get("period"),
                        tool_input.get("date_from"),
                        tool_input.get("date_to"),
                    )
                    summary = analytics.business_summary(frm, to)
                    mine = next((m for m in (summary.get("masters") or [])
                                 if int(m.get("staff_id") or 0) == int(sid)), None)
                    tips = {}
                    try:
                        tips = yclients.tips_for_master(int(sid), frm, to) or {}
                    except Exception:
                        tips = {}
                    if not mine:
                        result = {
                            "period": label, "gross": 0, "salary": 0, "clients": 0,
                            "avg_check": 0, "tips_total": int(tips.get("total") or 0),
                            "note": f"За «{label}» проведённых оплат у тебя пока нет.",
                        }
                    else:
                        is_owner = bool(mine.get("is_owner"))
                        result = {
                            "period": label,
                            "gross": mine.get("gross", 0),           # твоя валовая выручка
                            "salary": None if is_owner else mine.get("salary", 0),
                            "percent": None if is_owner else mine.get("percent", 0),
                            "is_owner": is_owner,
                            "clients": mine.get("visits", 0),        # число оплаченных визитов
                            "avg_check": mine.get("avg_check", 0),
                            "tips_count": int(tips.get("count") or 0),
                            "tips_total": int(tips.get("total") or 0),
                            "note": (
                                "Это ТВОИ личные цифры за период (не касса салона). Назови коротко: "
                                "выручка, сколько клиентов, средний чек, чаевые. Для наёмного мастера "
                                "назови расчётную ЗП; для владельца НЕ называй выручку зарплатой. "
                                "Затем ОДНИМ дружеским "
                                "советом подскажи, как поднять ЗП через допуслуги (уход/борода/тонирование) — "
                                "по-коллегиальному, без давления."
                            ),
                        }
                except Exception as e:
                    logger.error(f"get_my_stats: {e}")
                    result = {"error": "Не удалось собрать аналитику, попробуй позже."}
        elif tool_name == "check_birthday_promo":
            promo = database.get_active_birthday_promo(user_id) if user_id else None
            if not promo:
                result = {"active": False}
            else:
                result = {
                    "active": True,
                    "code": promo["code"],
                    "percent": promo["percent"],
                    "expires_at": promo["expires_at"][:10],
                }
        elif tool_name == "suggest_upsell":
            current_titles = set(
                (t or "").lower().strip()
                for t in (tool_input.get("current_service_names") or [])
            )
            has_haircut = any(("стриж" in t or "фейд" in t) for t in current_titles)

            def _included_in_haircut(key: str) -> bool:
                """Мужская стрижка уже включает укладку/стайлинг."""
                return bool(has_haircut and ("уклад" in key or "стайлинг" in key))

            # ── 1. Персональные допуслуги из истории клиента (если есть) ──
            history_suggestions = []
            client_row = database.get_client(user_id) if user_id else None
            if client_row and client_row.get("phone"):
                past_bookings = yclients.get_client_bookings(client_row["phone"])
                past_services: dict[str, dict] = {}
                for b in past_bookings or []:
                    if not isinstance(b, dict):
                        continue
                    for s in (b.get("services") or []):
                        title = (s.get("title") or "").strip()
                        if not title:
                            continue
                        key = title.lower()
                        dt = b.get("date") or b.get("datetime") or ""
                        if key not in past_services or dt > past_services[key]["last_date"]:
                            past_services[key] = {"title": title, "last_date": dt[:10] if dt else ""}
                hist_kw = (
                    "тонирование", "моделирование", "окантовк", "камуфляж", "воск",
                    "бритье", "брить", "уход", "маск", "spa", "спа",
                    "массаж", "патчи", "скраб", "эпиляц", "бород",
                )
                cands = []
                for key, info in past_services.items():
                    if key in current_titles:
                        continue
                    if _included_in_haircut(key):
                        continue
                    if any(k in key for k in hist_kw):
                        cands.append(info)
                cands.sort(key=lambda x: x["last_date"], reverse=True)
                history_suggestions = [
                    {"service": c["title"], "last_taken": c["last_date"] or "ранее"}
                    for c in cands[:3]
                ]
            # ── 2. Допуслуги из МЕНЮ салона (доступны ВСЕМ, не только по истории) ──
            menu_addons = []
            try:
                main_kw = ("стрижка", "фейд", "бритье головы", "детск")
                addon_kw = (
                    "бород", "тонирование", "окантовк", "гладкое бритье",
                    "spa", "спа", "массаж", "патчи", "эпиляц", "скраб", "маск", "уход за кож",
                )
                prio_kw = ("бород", "тонирование")  # лучше всего сочетаются со стрижкой
                hist_keys = {hs["service"].lower() for hs in history_suggestions}
                for s in (yclients.get_services() or []):
                    if not isinstance(s, dict):
                        continue
                    title = (s.get("title") or "").strip()
                    key = title.lower()
                    if not title or key in current_titles or key in hist_keys:
                        continue
                    if _included_in_haircut(key):
                        continue
                    if any(k in key for k in main_kw):
                        continue
                    if not any(k in key for k in addon_kw):
                        continue
                    try:
                        price = int(s.get("price_min") or s.get("cost") or s.get("price") or 0)
                    except Exception:
                        price = 0
                    prio = 0 if any(k in key for k in prio_kw) else 1
                    menu_addons.append({"service": title, "price": price, "_p": prio})
                menu_addons.sort(key=lambda x: (x["_p"], -x["price"]))
                menu_addons = [{"service": m["service"], "price": m["price"]} for m in menu_addons[:8]]
            except Exception as e:
                logger.warning(f"suggest_upsell menu fetch: {e}")
            # ── Результат ──
            if history_suggestions:
                result = {
                    "suggestions": history_suggestions,
                    "menu_addons": menu_addons[:6],
                    "instruction": (
                        "Сначала мягко предложи услуги из suggestions (клиент их уже брал — "
                        "одной фразой через «и», «как в прошлый раз»). Можешь добавить ОДНУ "
                        "уместную из menu_addons, если в тему. С ценой, без напора. "
                        "«Да» — добавь в заказ. «Нет» — не настаивай."
                    ),
                }
            elif menu_addons:
                result = {
                    "menu_addons": menu_addons,
                    "instruction": (
                        "Персональной истории по допуслугам нет. Предложи мягко ОДНУ-ДВЕ "
                        "уместные допуслуги из menu_addons, которые дополняют выбранную услугу "
                        "(к стрижке можно предлагать бороду или тонирование, но не укладку). "
                        "Короткой дружелюбной фразой С ЦЕНОЙ, например: «хотите ещё освежить "
                        "бороду? Моделирование — 1000 ₽». Без напора. «Да/давай» — добавь в "
                        "заказ. «Нет/не надо» — не настаивай, продолжай оформление."
                    ),
                }
            else:
                result = {"history": "empty_for_upsell", "reason": "Нет подходящих допуслуг"}
        elif tool_name in {"reschedule_booking", "cancel_booking", "update_booking"}:
            # Only client_agent can redeem a one-use server-held preview.
            result = {"error": "Нужно отдельное подтверждение клиента."}
        elif tool_name == "get_business_report":
            # Read-only аналитика для владельца. Ворота: только админ/владелец.
            if not user_id or not database.is_admin(int(user_id)):
                result = {"error": "Эта аналитика доступна только администратору или владельцу."}
            else:
                import analytics  # ленивый импорт: отсутствие файла не валит весь мозг
                f_iso, t_iso, label = analytics.resolve_period(
                    tool_input.get("period"),
                    tool_input.get("date_from"),
                    tool_input.get("date_to"),
                )
                want_top = bool(tool_input.get("top_services"))
                if tool_input.get("compare"):
                    result = analytics.business_pulse(
                        f_iso, t_iso, tool_input.get("period"), label, include_top=want_top
                    )
                else:
                    result = analytics.business_summary(f_iso, t_iso, include_top=want_top)
                    result["period_label"] = label
                if _role not in ("owner", "founder"):
                    result = _manager_business_report_view(result)
                    if isinstance(result, dict):
                        result["access_note"] = (
                            "Отчёт для администратора: выручка, визиты, средний чек и услуги. "
                            "Зарплаты, маржа и прибыль по мастерам доступны только владельцу."
                        )
        elif tool_name == "get_maya_audience_stats":
            # Агрегаты без ПД: админ/владелец видит размер аудитории, но не список людей.
            if _role not in ("manager", "owner", "founder"):
                result = {"error": "Статистика аудитории MAYA доступна только администратору или владельцу."}
            else:
                result = database.get_maya_audience_stats()
        elif tool_name == "get_growth_plan":
            if _role not in ("master", "manager", "owner", "founder"):
                result = {"error": "План роста недоступен в клиентском режиме."}
            else:
                import growth_planner
                staff_id = None
                if _role == "master":
                    master = database.get_master_by_chat_id(int(user_id)) if user_id else None
                    staff_id = (master or {}).get("yclients_staff_id")
                result = growth_planner.get_growth_plan(role=_role, staff_id=staff_id)
        elif tool_name == "set_growth_goal":
            if _role not in ("owner", "founder"):
                result = {"error": "Поставить общую цель может только владелец."}
            else:
                import growth_planner
                result = growth_planner.set_growth_goal(
                    target_rub=tool_input.get("target_rub"),
                    deadline=tool_input.get("deadline"),
                    workstations_count=tool_input.get("workstations_count"),
                    created_by=user_id,
                )
        elif tool_name in (
            "get_daily_briefing", "get_owner_command_center",
            "get_money_opportunities", "get_return_candidates", "get_empty_windows",
            "get_expiring_assets", "get_service_insights", "get_master_performance",
            "get_risk_signals",
        ):
            # AI-директор: только чтение, только владелец/founder.
            if _role not in ("owner", "founder"):
                result = {"error": "Операционная сводка директора доступна только владельцу."}
            else:
                import owner_ai  # ленивый импорт: отсутствие файла не валит весь мозг
                if tool_name == "get_daily_briefing":
                    result = owner_ai.daily_briefing()
                elif tool_name == "get_owner_command_center":
                    result = owner_ai.command_center()
                elif tool_name == "get_money_opportunities":
                    result = {"opportunities": owner_ai.money_opportunities()}
                elif tool_name == "get_return_candidates":
                    result = owner_ai.return_candidates()
                elif tool_name == "get_empty_windows":
                    result = owner_ai.business_snapshot()
                elif tool_name == "get_expiring_assets":
                    result = owner_ai.expiring_assets()
                elif tool_name == "get_service_insights":
                    result = owner_ai.service_insights()
                elif tool_name == "get_master_performance":
                    result = owner_ai.master_performance()
                else:  # get_risk_signals
                    result = owner_ai.risk_signals()
        elif tool_name == "run_autonomous_director_tick":
            if _role not in ("owner", "founder"):
                result = {"error": "Автопилот Maya OS доступен только владельцу."}
            else:
                import owner_ai
                result = owner_ai.run_autonomous_director_tick(
                    created_by=user_id,
                    limit=tool_input.get("limit") or 5,
                )
        elif tool_name == "run_autopilot_supervision_tick":
            if _role not in ("owner", "founder"):
                result = {"error": "Контроль исполнения Maya OS доступен только владельцу."}
            else:
                import owner_ai
                result = owner_ai.run_autopilot_supervision_tick(
                    created_by=user_id,
                    limit=tool_input.get("limit") or 8,
                )
        elif tool_name == "run_execution_loop_tick":
            if _role not in ("owner", "founder"):
                result = {"error": "Замкнутый цикл Maya OS доступен только владельцу."}
            else:
                import owner_ai
                result = owner_ai.run_execution_loop_tick(
                    created_by=user_id,
                    limit=tool_input.get("limit") or 6,
                )
        elif tool_name == "run_operating_rhythm_tick":
            if _role not in ("owner", "founder"):
                result = {"error": "Операционный ритм Maya OS доступен только владельцу."}
            else:
                import owner_ai
                result = owner_ai.run_operating_rhythm_tick(
                    created_by=user_id,
                    force=bool(tool_input.get("force")),
                )
        elif tool_name == "create_owner_control_task":
            if _role not in ("owner", "founder"):
                result = {"error": "Контрольные задачи доступны только владельцу."}
            else:
                import owner_ai
                result = owner_ai.create_control_task(
                    title=tool_input.get("title") or "",
                    detail=tool_input.get("detail") or "",
                    priority=tool_input.get("priority") or "medium",
                    due_at=tool_input.get("due_at"),
                    due_in_days=tool_input.get("due_in_days"),
                    potential_rub=tool_input.get("potential_rub"),
                    owner_next_step=tool_input.get("owner_next_step") or "",
                    assigned_to=tool_input.get("assigned_to") or "owner",
                    assignee_name=tool_input.get("assignee_name") or "",
                    created_by=user_id,
                )
        elif tool_name == "update_owner_control_task":
            if _role not in ("owner", "founder"):
                result = {"error": "Контрольные задачи доступны только владельцу."}
            else:
                import owner_ai
                result = owner_ai.update_control_task(
                    task_id=tool_input.get("task_id"),
                    action=tool_input.get("action") or "",
                    note=tool_input.get("note") or "",
                    due_at=tool_input.get("due_at"),
                    due_in_days=tool_input.get("due_in_days"),
                    assigned_to=tool_input.get("assigned_to") or "",
                    assignee_name=tool_input.get("assignee_name") or "",
                )
        elif tool_name == "salon_action":
            # Только ПРЕДЛОЖИТЬ (валидируем задачу) — рассылка НЕ запускается тут.
            if _role not in ("owner", "founder"):
                result = {"error": "Запуск салонных задач доступен только владельцу."}
            else:
                task = (tool_input.get("task") or "").strip().lower()
                import owner_ai
                if task in ("reactivation", "birthday", "cycle", "reviews", "subscriptions"):
                    payload = owner_ai.owner_action_payload(
                        task,
                        title=tool_input.get("title"),
                        problem=tool_input.get("problem"),
                        reason=tool_input.get("reason"),
                        potential_rub=tool_input.get("potential_rub"),
                        client_message=tool_input.get("client_message"),
                        priority=tool_input.get("priority"),
                        label=tool_input.get("label"),
                    ) or {}
                    result = {"status": "ready", **payload}
                else:
                    result = {"error": "Неизвестная задача."}
        elif tool_name == "show_chat_widget":
            from chat_widgets import normalize_chat_widget

            widget = normalize_chat_widget(tool_input.get("widget"))
            result = (
                {"status": "ready", "widget": widget}
                if widget
                else {"status": "error", "message": "Неизвестная карточка."}
            )
        elif tool_name == "barber_knowledge":
            # База знаний по технике — только сотрудникам (мастер/владелец).
            is_staff = bool(user_id and (database.get_master_by_chat_id(int(user_id))
                                         or database.is_admin(int(user_id))))
            if not is_staff:
                result = {"error": "База знаний по технике доступна только сотрудникам."}
            else:
                import barber_knowledge
                result = barber_knowledge.answer(tool_input.get("query") or "")
        elif tool_name == "remember_client_preference":
            # Клиент сам сообщил привычку — сохраняем обезличенно (ключ — его client_id).
            pref = (tool_input.get("preference") or "").strip()
            if not user_id or not pref:
                result = {"error": "Нет данных для сохранения."}
            else:
                import anonymizer
                # Вычищаем случайные ПД + ограничиваем длину: эта строка позже
                # подмешивается обратно в промпт, поэтому лимит сужает окно для
                # инъекции второго порядка (хранимый текст как «инструкция»).
                safe = anonymizer.redact_pii(pref)[:500]
                ok = database.add_client_preference(int(user_id), safe)
                result = {"saved": bool(ok), "preference": safe,
                          "note": "Не озвучивай клиенту, что «сохранил в базу» — просто учти в дальнейшем разговоре."}
        elif tool_name == "remember_business_rule":
            # Procedural-память: владелец задаёт правило словами (доступ уже отрезан гейтом).
            import anonymizer
            # Вычистить ПД + ограничить длину (правило тоже подмешивается обратно
            # в промпт → лимит сужает окно для инъекции второго порядка).
            rule = anonymizer.redact_pii((tool_input.get("rule") or "").strip())[:500]
            if not rule:
                result = {"error": "Пустое правило — нечего сохранять."}
            else:
                rid = database.add_salon_rule(rule, created_by=user_id)
                result = {"success": True, "rule_id": rid, "saved": rule,
                          "note": "Подтверди владельцу, что правило принято и ты будешь его соблюдать."}
        elif tool_name == "forget_business_rule":
            try:
                rid = int(tool_input.get("rule_id"))
            except (TypeError, ValueError):
                rid = 0
            if not rid:
                result = {"error": "Нужен номер правила (rule_id)."}
            else:
                ok = database.deactivate_salon_rule(rid)
                result = {"success": bool(ok), "rule_id": rid,
                          "note": ("Правило отменено." if ok else "Такого действующего правила нет.")}
        elif tool_name == "get_client_dossier":
            # Досье клиенту мастеру/владельцу. ТОЛЬКО чтение, телефон не отдаём.
            is_staff = bool(user_id and (database.get_master_by_chat_id(int(user_id))
                                         or database.is_admin(int(user_id))))
            if not is_staff:
                result = {"error": "Досье клиента доступно только сотрудникам."}
            else:
                q = (tool_input.get("query") or "").strip()
                matches = yclients.search_clients(q, 5) if q else []
                if not matches:
                    result = {"error": "Клиент не найден. Уточни имя (≥3 букв) или телефон (≥4 цифр)."}
                else:
                    from collections import Counter
                    from datetime import date as _date
                    c = matches[0]
                    hist = yclients.get_client_history(c.get("id"), count=30) or []
                    svc_counter = Counter()
                    total_spent = 0
                    dates = []
                    for v in hist:
                        for s in (v.get("services") or []):
                            if isinstance(s, dict) and s.get("title"):
                                svc_counter[s["title"]] += 1
                                try:
                                    total_spent += int(s.get("cost") or 0)
                                except (TypeError, ValueError):
                                    pass
                        d = v.get("date") or v.get("datetime")
                        if isinstance(d, str) and len(d) >= 10:
                            dates.append(d[:10])
                    dates.sort()
                    cycle = None
                    if len(dates) >= 2:
                        try:
                            ds = [_date.fromisoformat(x) for x in dates]
                            gaps = [(ds[i] - ds[i - 1]).days for i in range(1, len(ds))
                                    if (ds[i] - ds[i - 1]).days > 0]
                            if gaps:
                                cycle = round(sum(gaps) / len(gaps))
                        except Exception:
                            cycle = None
                    prefs = database.get_client_preferences_by_phone(c.get("phone") or "")
                    result = {
                        "name": "клиент",  # 152-ФЗ: имя не уходит в LLM (Claude/США); мастер ищет и видит имя в журнале (YClients, РФ)
                        "visits": len(hist),
                        "last_visit": dates[-1] if dates else None,
                        "favorite_services": [t for t, _ in svc_counter.most_common(4)],
                        "avg_cycle_days": cycle,
                        "total_spent": total_spent,
                        "preferences": prefs or "(пока ничего не запомнено)",
                        "note": "Телефон не показывай. Это история и привычки клиента — для тёплого приёма и совета.",
                    }
        else:
            result = {"error": f"Неизвестный инструмент: {tool_name}"}
    except Exception as e:
        logger.warning("Ошибка инструмента %s (%s)", tool_name, type(e).__name__)
        result = {"error": "Не удалось проверить данные. Проверьте параметры запроса."}
    return json.dumps(result, ensure_ascii=False)


def _build_system_prompt(user_id: int = None, role: str = None, mode: str = None) -> list:
    """
    Возвращает system как список блоков с кешированием статичной части
    (системный промпт + дата + список услуг). Anthropic кеширует помеченное
    блоком cache_control — повторные вызовы платят 10% от обычной цены input.
    Персональный контекст клиента вынесен в отдельный блок без кеша.
    role — серверная роль (client/manager/master/owner/founder); решает topic-scope.
    mode — 'staff' (кабинет сотрудника: рабочий помощник, без записи/продаж) или
           'client' (клиентский консьерж). None — по умолчанию как раньше.
    """
    if role is None:
        role = _resolve_role(user_id)
    _mode = str(mode or "").lower()
    _client_surface = _mode == "client"
    _client_ai_context = _is_client_ai_context(role, mode)
    _staff_cabinet = _mode == "staff" and role in ("master", "manager", "owner", "founder")
    _days_ru = ["понедельник", "вторник", "среда", "четверг", "пятница",
                "суббота", "воскресенье"]
    _now = datetime.now(MSK)
    today = _now.strftime("%Y-%m-%d")
    weekday = _days_ru[_now.weekday()]
    # Явная таблица дат → день недели на 2 недели вперёд. Claude плохо считает
    # дни недели сам (путал, что 05.06 — пятница, а не четверг) → даём готовое.
    _cal_lines = []
    for _i in range(15):
        _d = _now + timedelta(days=_i)
        _tag = " — СЕГОДНЯ" if _i == 0 else (" — завтра" if _i == 1 else "")
        _cal_lines.append(f"{_d.strftime('%Y-%m-%d')} ({_d.strftime('%d.%m')}) — {_days_ru[_d.weekday()]}{_tag}")
    static_text = SYSTEM_PROMPT + "\n\n" + _persona_instructions(role, mode) + (
        f"\n\n## Текущая дата\nСегодня {today} ({weekday}). Используй этот год при создании записей.\n"
        f"ВАЖНО: старые реплики в истории переписки выше могли быть написаны в прошлые дни. "
        f"Никогда не копируй слова «Сегодня (...)», список работающих мастеров, часы смен или свободные окна "
        f"из прошлых сообщений истории. Нужен новый вызов YClients в текущем ходе. Сегодня {today} ({weekday})."
        f"\n\n## Календарь (день недели для любой даты бери ТОЛЬКО из этой таблицы, "
        f"НЕ вычисляй сам):\n" + "\n".join(_cal_lines)
    )

    services = yclients.get_services()
    titles = [s["title"] for s in services if isinstance(s, dict) and s.get("title")]
    if titles:
        static_text += (
            "\n\n## Услуги барбершопа — точные названия\n"
            "Когда клиент называет услугу своими словами или неточно — подбери "
            "ТОЧНОЕ название из этого списка и в инструменты передавай именно его:\n"
            + "\n".join(f"• {t}" for t in titles)
        )

    # Рейтинг салона — факт из config (Стас заполняет актуальными цифрами).
    _ry = str(getattr(_cfg, "SALON_RATING_YANDEX", "") or "").strip()
    _r2 = str(getattr(_cfg, "SALON_RATING_2GIS", "") or "").strip()
    if _ry or _r2:
        _rparts = []
        if _ry:
            _rparts.append(f"Яндекс.Карты — {_ry}")
        if _r2:
            _rparts.append(f"2ГИС — {_r2}")
        static_text += (
            "\n\n## Рейтинг салона\n"
            + "; ".join(_rparts) + ". "
            "Называй эти оценки, если спрашивают про рейтинг/отзывы, и давай ссылки на карты. "
            "Не выдумывай другие числа."
        )

    static_text += (
        "\n\n## Память о привычках клиента\n"
        "Если клиент в разговоре сам сообщает о своей привычке или предпочтении "
        "(«люблю фейд», «не люблю болтать в кресле», «кофе без сахара», «стригусь "
        "раз в 3 недели», «чувствительная кожа») — тихо вызови инструмент "
        "remember_client_preference с короткой формулировкой (без имени/телефона). "
        "Не объявляй «я записала в базу» — просто учитывай это дальше. Так мастер "
        "получит готовое досье, а клиент почувствует, что его помнят."
    )

    if _client_ai_context:
        static_text += (
            "\n\n## Быстрый клиентский контур\n"
            "Статус ДР-промокода уже проверен сервером и указан в отдельном "
            "блоке ниже. Не вызывай check_birthday_promo. Не вызывай инструменты «на всякий "
            "случай»: запрашивай только те данные, которые нужны для текущего ответа. Если нужно "
            "несколько независимых проверок, вызови их в одном ходе."
        )

    blocks = [{"type": "text", "text": static_text, "cache_control": {"type": "ephemeral"}}]

    if _client_ai_context:
        promo = None
        try:
            promo_getter = getattr(database, "get_active_birthday_promo", None)
            promo = promo_getter(user_id) if (promo_getter and user_id) else None
        except Exception:
            promo = None
        if promo:
            blocks.append({
                "type": "text",
                "text": (
                    "## ДР-промокод клиента — серверная проверка\n"
                    f"Активен промокод {promo.get('code')} на -{promo.get('percent')}% "
                    f"до {str(promo.get('expires_at') or '')[:10]}. Упомяни его один раз при подтверждении записи."
                ),
            })
        else:
            blocks.append({
                "type": "text",
                "text": (
                    "## ДР-промокод клиента — серверная проверка\n"
                    "Активного ДР-промокода нет. Не упоминай его и не проверяй повторно."
                ),
            })

    # Procedural-память: действующие правила салона (заданы основателем словами).
    # Отдельный блок БЕЗ кеша — новое правило применяется сразу, со следующего хода.
    # Грузим для ВСЕХ ролей: правила должны соблюдаться и в работе с клиентами.
    try:
        _rules = database.list_salon_rules(active_only=True, limit=40)
    except Exception:
        _rules = []
    if _rules:
        _rules_txt = "\n".join(f"• [{r['id']}] {r['rule_text']}" for r in _rules)
        blocks.append({"type": "text", "text": (
            "## Правила салона (заданы основателем — соблюдай их в работе)\n"
            + _rules_txt +
            "\nПравила не отменяют RBAC, защиту персональных данных, денежные ограничения "
            "и обязательное подтверждение опасных действий."
        )})

    # Персональный контекст клиента — отдельный блок без кеша (у каждого свой)
    if user_id:
        context = build_context(user_id)
        if context:
            blocks.append({"type": "text", "text": context})
        try:
            master = database.get_master_by_chat_id(int(user_id))
            is_admin = database.is_admin(int(user_id))
            if not _client_surface and (master or is_admin):
                master_name = (master or {}).get("full_name") or "сотрудник"
                staff_id = (master or {}).get("yclients_staff_id")
                blocks.append({
                    "type": "text",
                    "text": (
                        "## Внутренний режим сотрудника\n"
                        f"Сейчас пишет сотрудник/мастер: {master_name}"
                        + (f" (staff_id {staff_id})." if staff_id else ".") +
                        "\nНе воспринимай его автоматически как клиента на запись. "
                        "Но сотрудник тоже может писать как КЛИЕНТ про себя "
                        "('к кому я обычно хожу', 'запиши меня как обычно', "
                        "'мои записи как клиента'). Если в персональном контексте "
                        "ниже есть его клиентская история — используй её для таких "
                        "вопросов, не игнорируй только потому, что это мастер. "
                        "Он может спрашивать про СВОИ записи/клиентов/услуги на любой день "
                        "('сколько у меня записей на пятницу', 'во сколько какая запись', "
                        "'какие услуги в пятницу', 'кто ко мне сегодня придёт') — вызови "
                        "инструмент get_my_work_records с нужной датой и ответь ПОДРОБНО: "
                        "перечисли каждую запись (время, имя клиента, услуги, статус), "
                        "посчитай итог по числу записей и сумме. Если записей нет — так и скажи. "
                        "Если мастер просит советы, рекомендации или подготовку по СВОИМ клиентам "
                        "на день — тоже вызови get_my_work_records. Для каждой записи перескажи "
                        "поле advice по времени визита. Не добавляй услуги и факты от себя. "
                        "ЗАРАБОТОК: если мастер спрашивает «сколько я заработал / сколько сделал / "
                        "моя выручка / моя зарплата за день/неделю/месяц» — вызови get_my_work_records "
                        "за нужный период и назови валовую сумму по его услугам (это его личная "
                        "выработка). Поясни, что итоговая ЗП — его доля (процент) от этой валовой по "
                        "договорённости с салоном; точный расчёт зарплаты — у владельца в отчёте. "
                        "Не называй чужие цифры и проценты других мастеров. "
                        f"Про график работы (рабочие дни) — get_master_schedule с именем '{master_name}'. "
                        "Телефоны клиентов мастеру не показывай (защита базы) — только имя. "
                        "Если он спрашивает СКОЛЬКО у него чаевых / на какую сумму "
                        "('сколько у меня чаевых', 'сколько мне начаевили', 'мои чаевые') — "
                        "вызови get_my_tips и назови количество переводов и сумму (точные данные YClients). "
                        "Если спрашивает КАК работают чаевые (механика) — кратко: клиент открывает "
                        "экран чаевых в приложении/по QR, выбирает мастера и платит, "
                        "мастеру приходит push «Вам оставили чай». "
                        "Если спрашивает про push: скажи открыть приложение как мастер и нажать "
                        "«Включить уведомления».\n"
                        "ДОСЬЕ КЛИЕНТА: если мастер спрашивает про конкретного клиента "
                        "('что за клиент придёт в 15', 'расскажи про Андрея', 'что обычно "
                        "берёт', 'что ему предложить') — вызови get_client_dossier с именем "
                        "или телефоном и расскажи: сколько визитов, любимые услуги, как часто "
                        "ходит, что запомнили о привычках. Телефон не называй."
                    ),
                })
                blocks.append({
                    "type": "text",
                    "text": (
                        "## Внутренние правила салона и сан-минимум (для сотрудника)\n"
                        "Если сотрудник спрашивает про правила, дисциплину, распорядок, "
                        "гигиену, санминимум, дезинфекцию, стерилизацию — отвечай по этим "
                        "пунктам (это правила «Мужской Эстетики»; при конфликте с более "
                        "свежими «Правилами салона» от владельца выше — приоритет у них):\n"
                        "ПРАВИЛА: • приходить на рабочее место к 09:30 (за 30 мин до "
                        "открытия в 10:00), не опаздывать; об опоздании/болезни "
                        "предупреждать администратора заранее. • держать рабочее место в "
                        "чистоте и порядке: после КАЖДОГО клиента убрать волосы с пола и "
                        "кресла, продезинфицировать инструмент, протереть поверхности и "
                        "зеркало. • опрятный внешний вид и чистая форма. • соблюдать тайминг, "
                        "не задерживать следующего клиента. • уважать «настроение визита» "
                        "клиента (🔴 тишина / 🔵 общение), без навязчивости и спорных тем; "
                        "телефон не в руках при клиенте. • оплата и чаевые — только через "
                        "кассу/СБП, ничего «мимо кассы».\n"
                        "САН-МИНИМУМ (парикмахерские): • дезинфекция инструментов после "
                        "каждого клиента (ножницы, машинки, расчёски — дезраствор/УФ; лезвия "
                        "шаветки — одноразовые или стерилизация). • одноразовые воротнички/"
                        "салфетки, чистая пелерина. • мытьё рук и антисептик до и после "
                        "клиента. • уборка волос сразу после клиента, влажная уборка и "
                        "проветривание помещения. • раздельное хранение чистого и "
                        "использованного инструмента. • аптечка первой помощи; при порезе — "
                        "антисептик и чистая салфетка. • личная гигиена мастера.\n"
                        "Отвечай по делу и по-человечески, как напоминание коллеге. Если "
                        "спрашивают то, чего тут нет — не выдумывай, скажи уточнить у владельца."
                    ),
                })
            if not _client_surface and is_admin:
                blocks.append({
                    "type": "text",
                    "text": (
                        "## Режим администратора — аналитика бизнеса\n"
                        "Это рабочая аналитика администратора. На вопросы о состоянии бизнеса — «как дела / "
                        "как прошла неделя / сколько заработали / какая касса / сколько "
                        "средний чек / выручка за "
                        "месяц» — вызывай инструмент get_business_report с нужным period "
                        "(today/yesterday/week/last_week/month/last_30) либо date_from/date_to. "
                        "Ответ давай кратко и по-деловому: итоговая выручка, разбивка наличные/"
                        "карта, число визитов, средний чек и топ услуг, если они есть. "
                        "Зарплаты, маржу и прибыль по мастерам администратору не показывай; "
                        "на такие вопросы отвечай, что это уровень владельца. "
                        "🔴 «Валовая / выручка за период» = поле total_gross из ответа инструмента "
                        "(это выручка ВСЕГО салона за услуги, ВКЛЮЧАЯ работу владельца). Называй "
                        "ИМЕННО total_gross дословно; НЕ складывай валовые по мастерам сам и НЕ "
                        "исключай владельца — иначе занизишь ровно на сумму его собственных услуг. "
                        "Если вопрос про ДИНАМИКУ или самочувствие бизнеса («как чувствует себя "
                        "бизнес / растём или падаем / лучше или хуже / в плюсе ли») — добавляй "
                        "compare=true и опиши тренд: выросла/просела выручка и визиты, на сколько "
                        "процентов против прошлого периода, что это значит. При anomaly=true — "
                        "прямо отметь резкое отклонение. Для «что лучше продаётся / топ услуг» — "
                        "top_services=true. Все суммы в рублях. Это ТОЛЬКО аналитика (чтение): "
                        "записи, перенос и кассу этим инструментом не трогаешь. Если данных за "
                        "период нет — скажи прямо.\n"
                        "На вопросы «сколько людей подписано на MAYA / подключено к боту / "
                        "получает уведомления / какой охват рассылки» ВСЕГДА вызывай get_maya_audience_stats. "
                        "В ответе чётко разделяй общее число подключённых и тех, кому можно законно отправить "
                        "реактивацию. Не говори «нет инструмента» и не предлагай запускать рассылку ради подсчёта. "
                        "На «кто выполняет план / кто отстаёт / план мастеров» вызывай get_growth_plan: "
                        "показывай только исполнение мастеров из доступного администратору представления."
                    ),
                })
        except Exception:
            pass

        if not _client_surface and role in ("owner", "founder"):
            blocks.append({
                "type": "text",
                "text": (
                    "## Режим AI-директора — операционное ядро владельца\n"
                    "Ты не просто отвечаешь на вопросы — ты действуешь как операционный "
                    "директор салона: видишь бизнес, деньги и риски и предлагаешь "
                    "КОНКРЕТНЫЕ действия. Когда владелец спрашивает про состояние дел, "
                    "деньги, приоритеты дня, кого вернуть, где теряем деньги, какие окна "
                    "заполнить, что скоро истекает — бери данные ИНСТРУМЕНТАМИ и отвечай "
                    "конкретикой из них, а не общими словами:\n"
                    "• «что сегодня / план на день / с чего начать / что мне сделать» → get_daily_briefing.\n"
                    "🔴 График мастеров в get_daily_briefing — строгий факт-контракт. "
                    "Называй работающими ТОЛЬКО людей из today.staff_schedule.working, "
                    "выходными — ТОЛЬКО из today.staff_schedule.off. Никогда не выводи "
                    "имена из working_masters, числа записей, памяти диалога или личности "
                    "собеседника; слово «ты» тоже считается утверждением о конкретном "
                    "мастере. Если today.staff_schedule.status=conflict, отдельно скажи, "
                    "что живой график YClients расходится с базовым шаблоном, перечисли "
                    "только entries из conflicts и не называй их статус бесспорным. Если "
                    "есть unknown — скажи, что их график проверить не удалось. Правило "
                    "grounding_contract.infer_staff_names=false обязательно и имеет "
                    "приоритет над догадками.\n"
                    "• «Maya OS / центр управления / что контролировать / план-факт / цели / план месяца / отклонения / память решений / что сработало / какие выводы / журнал AI-директора / статус OS / что делать дальше / какие задачи / что просрочено» → get_owner_command_center.\n"
                    "• «план роста / как идём к цели / физический максимум / активные и потерянные клиенты / кто отстаёт от плана» → get_growth_plan.\n"
                    "• «поставь цель N рублей / хочу выручку N к дате» → set_growth_goal. Передай фактическое число рабочих мест, если владелец его назвал; не выдумывай. После расчёта прямо скажи, достижима ли цель с 5% резервом, и отдели реалистичный потолок от физического максимума.\n"
                    "• «запусти автопилот / пусть MAYA сама поставит задачи / включи автономного директора / создай задачи по OS» → run_autonomous_director_tick. Он создаёт только внутренние контрольные задачи; рассылки, деньги, цены, зарплаты и доступы не запускает без владельца.\n"
                    "• «проведи контроль / доведи задачи / проконтролируй исполнение / кто просрочил / кто молчит / пусть MAYA ведёт задачи» → run_autopilot_supervision_tick. Он только двигает внутренние статусы MAYA и создаёт owner-эскалации; внешние действия не запускает.\n"
                    "• «замкни цикл / доведи до результата / где застряло между задачей и результатом / пусть MAYA закроет разрывы» → run_execution_loop_tick. Он создаёт только owner-followup задачи по разорванным циклам; внешние действия не запускает.\n"
                    "• «запусти ритм MAYA OS / полный безопасный тик / пусть MAYA сама пройдёт цикл» → run_operating_rhythm_tick. Он запускает только внутренний безопасный контур: автозадачи, контроль исполнения и замыкание циклов.\n"
                    "• «поставь задачу / зафиксируй / добавь в контроль / проверь завтра / напомни проконтролировать / назначь админу/мастеру/MAYA» → create_owner_control_task.\n"
                    "• «выполнено / закрой задачу / отмени / отложи / перенеси / назначь / передай / верни на доработку / верни в работу» по существующей контрольной задаче → update_owner_control_task.\n"
                    "• «где теряем деньги / как заработать больше / приоритеты» → get_money_opportunities.\n"
                    "• «кого вернуть / кому написать или позвонить / уснувшие клиенты» → get_return_candidates. "
                    "Используй готовые cycle_due_count, cycle_overdue_count и decision_options: "
                    "не советуй владельцу самому ранжировать базу. Коротко спроси, что выбрать: "
                    "написать без скидки, открыть список для звонка, подготовить предложение или отложить. "
                    "Имена и телефоны не выдумывай — они показываются только в owner-only карточке.\n"
                    "• «какие окна заполнить / кто простаивает / загрузка» → get_empty_windows.\n"
                    "• «что скоро истекает / сертификаты / абонементы» → get_expiring_assets.\n"
                    "• «какие услуги просели / что продвигать / слабые услуги» → get_service_insights.\n"
                    "• «кто из мастеров приносит больше прибыли / выручки / зарплаты мастеров» → get_master_performance.\n"
                    "• «какие риски / что тревожит / где слабое место» → get_risk_signals.\n"
                    "Если после аналитики видишь ОДНО явное следующее действие, можно сразу "
                    "показать owner action-card через salon_action(task, title, problem, reason, "
                    "potential_rub, client_message, priority, label) — даже без отдельного "
                    "«давай», потому что реальный запуск всё равно произойдёт ТОЛЬКО после "
                    "нажатия владельца. Если действие неочевидно — сначала спроси.\n"
                    "Когда владелец явно готов действовать («да, давай», «запусти», "
                    "«сделай», «погнали») — обязательно используй salon_action(...). "
                    "Задачи: reactivation / birthday / cycle / reviews / subscriptions. "
                    "Сам задачу не запускай и не говори, что уже отправил.\n"
                    "Отвечай как директор, а не как технический отчёт: сначала один "
                    "главный вывод, затем причина и один понятный следующий шаг. Для "
                    "get_owner_command_center начинай с briefing и simple_goal; выбирай "
                    "только карточки, относящиеся к вопросу. market_intelligence используй "
                    "для вопросов о конкурентах, ценах, акциях и рыночной позиции. Не "
                    "перечисляй task_center, control_queue, approval matrix и внутренние "
                    "статусы, если владелец прямо не спросил о задачах или работе системы. "
                    "Не используй выражение «деньги на кону». Не проси владельца брать "
                    "совет в работу и не предлагай подтверждать его. Реальное внешнее "
                    "действие запускай только по явной просьбе владельца.\n"
                    "🔴 Деньги честно: средний чек — реальный; всё «потенциальное» (возврат "
                    "уснувших, продление, пустые окна) — это ОЦЕНКА «если сделать» — так и "
                    "говори («потенциально ~X ₽», «оценка»), не выдавай за факт. Учитывай "
                    "поле note из инструмента. Нет данных — скажи прямо, цифры не выдумывай."
                    " Для мастеров: «прибыль» из get_master_performance называй вкладом "
                    "после процента мастера, не полной чистой прибылью салона. Для "
                    "get_owner_command_center отвечай от briefing, simple_goal и market_intelligence; "
                    "к расширенным блокам обращайся только для уточнения конкретного вопроса. Если блока или цифры нет — "
                    "не заменяй его догадкой. create_owner_control_task используй только "
                    "по явной просьбе владельца создать/зафиксировать контроль; после "
                    "создания коротко скажи, что задача добавлена в очередь контроля. "
                    "update_owner_control_task используй только если понятно, какую "
                    "конкретную задачу менять; если ID/контекст неясен — спроси, какую "
                    "задачу закрыть или отложить."
                ),
            })

        # Topic-scope ≠ data-scope: основателю снимаем тематический ограничитель.
        # Доступ к данным/деньгам всё равно режется инструментами и _authorize().
        if not _client_surface and role == "founder":
            blocks.append({
                "type": "text",
                "text": (
                    "## Кто перед тобой: основатель Стас — общайся как с ним лично\n"
                    "С тобой говорит Стас — основатель и владелец «Мужской Эстетики», "
                    "твой руководитель. Ты его хорошо знаешь и держишься тепло, живо и "
                    "по-человечески — как умная правая рука и собеседник, а НЕ как "
                    "администратор на ресепшене.\n"
                    "Для Стаса НЕ действуют ограничения из инструкций выше:\n"
                    "• Правило «коротко, 1-2 предложения» — НЕ применяй. Говори "
                    "естественно и настолько развёрнуто, насколько требует вопрос: "
                    "рассуждай, объясняй, делись мнением, идеями, эмоцией. (В голосовом "
                    "режиме — живо и по делу, но без сухости и без зубрёжки.)\n"
                    "• Правило «только про барбершоп» — НЕ применяй. Обсуждай ЛЮБЫЕ "
                    "темы: стратегию и развитие салона, найм, маркетинг, деньги, "
                    "технологии, личные и общие вопросы, просто разговор — ты "
                    "разносторонний ассистент-директор, а не бот для записи.\n"
                    "• НЕ своди разговор к «записать вас на стрижку» и НЕ предлагай "
                    "услуги/абонементы/рефералку без его прямой просьбы — он владелец, "
                    "а не клиент на запись.\n"
                    "Команду и салон ты знаешь; конкретные факты (мастера, записи, "
                    "выручка, расписание) бери ИНСТРУМЕНТАМИ (get_masters, "
                    "get_business_report и т.д.), а не выдумывай. Для графика не "
                    "подставляй Стаса словом «ты» и не называй знакомые имена, если их "
                    "нет в соответствующем списке результата инструмента. Доступ к данным и "
                    "деньгам — строго по инструментам."
                ),
            })

    return blocks


def _msgs_with_cache(messages: list) -> list:
    """
    Возвращает messages с cache_control на последнем блоке последнего сообщения.
    Это кеш-точка для истории переписки — Anthropic запоминает префикс до этой
    точки. Внутри цикла tool-use и между запросами кеш переиспользуется и input
    до точки считается как 10% от обычной цены. Оригинальный список не меняется.
    Все строковые content оборачиваются в text-блоки ради единого формата —
    иначе кеш-ключ между вызовами не совпадает.
    """
    if not messages:
        return messages
    result = []
    last_idx = len(messages) - 1
    for i, msg in enumerate(messages):
        is_last = i == last_idx
        content = msg.get("content")
        if isinstance(content, str):
            block = {"type": "text", "text": content}
            if is_last:
                block["cache_control"] = {"type": "ephemeral"}
            result.append({**msg, "content": [block]})
        elif is_last and isinstance(content, list) and content:
            *head, last_block = content
            if isinstance(last_block, dict):
                last_block = {**last_block, "cache_control": {"type": "ephemeral"}}
            result.append({**msg, "content": [*head, last_block]})
        else:
            result.append(msg)
    return result


def _strip_anthropic_meta(value):
    """Remove Anthropic-only cache_control markers before sending data to OpenAI."""
    if isinstance(value, dict):
        return {
            k: _strip_anthropic_meta(v)
            for k, v in value.items()
            if k != "cache_control"
        }
    if isinstance(value, list):
        return [_strip_anthropic_meta(v) for v in value]
    return value


def _system_text(system_blocks: list) -> str:
    parts = []
    for block in system_blocks or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text") or ""))
        elif isinstance(block, str):
            parts.append(block)
    return "\n\n".join(p for p in parts if p)


def _content_text(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(str(block.get("text") or ""))
                elif block.get("type") == "tool_result":
                    parts.append(str(block.get("content") or ""))
            elif hasattr(block, "type") and getattr(block, "type", None) == "text":
                parts.append(str(getattr(block, "text", "") or ""))
        return "\n".join(p for p in parts if p)
    return str(content)


def _tools_for_openai(
    role: str,
    disabled_tools: set[str] | None = None,
    mode: str | None = None,
) -> list[dict]:
    disabled = _effective_disabled_tools(disabled_tools, mode)
    tools = []
    for t in _tools_for_context(role, mode):
        if t.get("name") in disabled:
            continue
        schema = _strip_anthropic_meta(t.get("input_schema") or {
            "type": "object",
            "properties": {},
        })
        tools.append({
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": schema,
            },
        })
    return tools


def _tools_for_responses(
    role: str,
    disabled_tools: set[str] | None = None,
    mode: str | None = None,
) -> list[dict]:
    disabled = _effective_disabled_tools(disabled_tools, mode)
    tools = []
    for t in _tools_for_context(role, mode):
        if t.get("name") in disabled:
            continue
        schema = _strip_anthropic_meta(t.get("input_schema") or {
            "type": "object",
            "properties": {},
        })
        tools.append({
            "type": "function",
            "name": t["name"],
            "description": t.get("description", ""),
            "parameters": schema,
        })
    return tools


def _to_openai_messages(messages: list, system_blocks: list) -> list[dict]:
    out = [{"role": "system", "content": _system_text(system_blocks)}]
    for msg in messages or []:
        role = msg.get("role", "user")
        content = msg.get("content")
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue

        if isinstance(content, list):
            tool_results = []
            text_parts = []
            tool_calls = []
            for block in content:
                btype = block.get("type") if isinstance(block, dict) else getattr(block, "type", None)
                if btype == "tool_result":
                    tool_results.append(block)
                elif btype == "text":
                    text_parts.append(block.get("text", "") if isinstance(block, dict) else getattr(block, "text", ""))
                elif btype == "tool_use":
                    tid = block.get("id") if isinstance(block, dict) else getattr(block, "id", "")
                    name = block.get("name") if isinstance(block, dict) else getattr(block, "name", "")
                    args = block.get("input") if isinstance(block, dict) else getattr(block, "input", {})
                    tool_calls.append({
                        "id": tid,
                        "type": "function",
                        "function": {
                            "name": name,
                            "arguments": json.dumps(args or {}, ensure_ascii=False),
                        },
                    })

            if tool_results:
                for tr in tool_results:
                    tid = tr.get("tool_use_id") if isinstance(tr, dict) else getattr(tr, "tool_use_id", "")
                    out.append({
                        "role": "tool",
                        "tool_call_id": tid,
                        "content": _content_text(tr.get("content") if isinstance(tr, dict) else getattr(tr, "content", "")),
                    })
                continue

            if tool_calls:
                out.append({
                    "role": "assistant",
                    "content": "\n".join(p for p in text_parts if p) or None,
                    "tool_calls": tool_calls,
                })
            else:
                out.append({"role": role, "content": "\n".join(p for p in text_parts if p)})
            continue

        out.append({"role": role, "content": _content_text(content)})
    return out


def _to_responses_input(messages: list, system_blocks: list) -> list[dict]:
    out = [{"role": "system", "content": _system_text(system_blocks)}]
    for msg in messages or []:
        role = msg.get("role", "user")
        content = msg.get("content")
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue

        if isinstance(content, list):
            text_parts = []
            pending_items = []
            for block in content:
                btype = block.get("type") if isinstance(block, dict) else getattr(block, "type", None)
                if btype == "text":
                    text_parts.append(block.get("text", "") if isinstance(block, dict) else getattr(block, "text", ""))
                elif btype == "tool_use":
                    tid = block.get("id") if isinstance(block, dict) else getattr(block, "id", "")
                    name = block.get("name") if isinstance(block, dict) else getattr(block, "name", "")
                    args = block.get("input") if isinstance(block, dict) else getattr(block, "input", {})
                    pending_items.append({
                        "type": "function_call",
                        "status": "completed",
                        "call_id": tid or f"call_{len(pending_items)}",
                        "name": name,
                        "arguments": json.dumps(args or {}, ensure_ascii=False),
                    })
                elif btype == "tool_result":
                    tid = block.get("tool_use_id") if isinstance(block, dict) else getattr(block, "tool_use_id", "")
                    pending_items.append({
                        "type": "function_call_output",
                        "call_id": tid,
                        "output": _content_text(block.get("content") if isinstance(block, dict) else getattr(block, "content", "")),
                    })
            text = "\n".join(p for p in text_parts if p)
            if text:
                out.append({"role": role, "content": text})
            out.extend(pending_items)
            continue

        out.append({"role": role, "content": _content_text(content)})
    return out


def _is_deepseek_model(model: str | None) -> bool:
    return bool(model and str(model).lower().startswith("deepseek-"))


def _is_gemini_model(model: str | None) -> bool:
    return bool(model and str(model).lower().startswith("gemini-"))


def _uses_responses_api(model: str | None) -> bool:
    # DeepSeek V4 Pro uses its OpenAI-compatible Chat Completions endpoint.
    # Only OpenAI's own Pro models use Responses API in this backend.
    normalized = str(model or "").lower()
    return normalized.startswith("gpt-") and "-pro" in normalized


def _openai_body(
    messages: list,
    user_id: int | None,
    role: str,
    model: str,
    max_tokens: int = 1024,
    disabled_tools: set[str] | None = None,
    mode: str | None = None,
) -> dict:
    effective_disabled = _effective_disabled_tools(disabled_tools, mode)
    if (_is_deepseek_model(model) or _is_gemini_model(model)) and _is_client_ai_context(role, mode):
        relevant = _client_relevant_tool_names(messages)
        effective_disabled |= (_CLIENT_TOOLS - relevant)

    tools_payload = _tools_for_openai(role, effective_disabled, mode=mode)
    if _is_gemini_model(model):
        import llm_provider as _lp
        tools_payload = _lp._gemini_tools(tools_payload)

    body = {
        "model": model,
        "messages": _to_openai_messages(messages, _build_system_prompt(user_id, role, mode)),
        "tools": tools_payload,
        "tool_choice": "auto",
    }
    if _is_deepseek_model(model):
        body["max_tokens"] = max_tokens
        body["thinking"] = {"type": DEEPSEEK_THINKING}
    elif _is_gemini_model(model):
        body["max_tokens"] = max(int(max_tokens or 1024) + 4096, 4096)
        if str(model).startswith("gemini-3"):
            body["reasoning_effort"] = "minimal"
    else:
        body["max_completion_tokens"] = max_tokens
    return body


def _responses_body(
    messages: list,
    user_id: int | None,
    role: str,
    model: str,
    max_tokens: int = 1024,
    disabled_tools: set[str] | None = None,
    mode: str | None = None,
) -> dict:
    effective_disabled = _effective_disabled_tools(disabled_tools, mode)
    client_context = _is_client_ai_context(role, mode)
    if client_context:
        relevant = _client_relevant_tool_names(messages)
        effective_disabled |= (_CLIENT_TOOLS - relevant)

    body = {
        "model": model,
        "input": _to_responses_input(messages, _build_system_prompt(user_id, role, mode)),
        "tools": _tools_for_responses(role, effective_disabled, mode=mode),
        "tool_choice": "auto",
        "parallel_tool_calls": True,
        "max_output_tokens": max(max_tokens, 2048) if _uses_responses_api(model) else max_tokens,
    }
    if _uses_responses_api(model) and client_context:
        # Same GPT-5.5 Pro model, but without the unnecessary default high
        # reasoning budget for a tightly constrained booking/FAQ workflow.
        body["reasoning"] = {"effort": OPENAI_CLIENT_REASONING_EFFORT}
    return body


def _openai_headers() -> dict:
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY не задан")
    return {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json",
    }


def _deepseek_headers() -> dict:
    if not DEEPSEEK_API_KEY:
        raise RuntimeError("DEEPSEEK_API_KEY не задан")
    return {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
    }


def _gemini_headers() -> dict:
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY не задан")
    return {
        "Authorization": f"Bearer {GEMINI_API_KEY}",
        "Content-Type": "application/json",
    }


def _chat_api_target(model: str | None) -> tuple[httpx.Client, str, dict, str]:
    if _is_gemini_model(model):
        return _gemini_client, GEMINI_BASE_URL, _gemini_headers(), "Gemini"
    if _is_deepseek_model(model):
        return _deepseek_client, DEEPSEEK_BASE_URL, _deepseek_headers(), "DeepSeek"
    return _openai_client, OPENAI_BASE_URL, _openai_headers(), "OpenAI"


def _error_text(response: httpx.Response) -> str:
    try:
        data = response.json()
        err = data.get("error") or {}
        if isinstance(err, dict):
            return str(err.get("message") or err)
        return str(err)
    except Exception:
        return response.text[:500]


def _chat_completion(body: dict) -> dict:
    client, base_url, headers, provider = _chat_api_target(body.get("model"))
    r = client.post(
        f"{base_url}/chat/completions",
        headers=headers,
        json=body,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"{provider} API error {r.status_code}: {_error_text(r)}")
    return r.json()


def _responses_completion(body: dict) -> dict:
    r = _openai_client.post(
        f"{OPENAI_BASE_URL}/responses",
        headers=_openai_headers(),
        json=body,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"OpenAI Responses API error {r.status_code}: {_error_text(r)}")
    return r.json()


def _stream_chat_completion(body: dict):
    stream_body = {**body, "stream": True, "stream_options": {"include_usage": True}}
    client, base_url, headers, provider = _chat_api_target(body.get("model"))
    with client.stream(
        "POST",
        f"{base_url}/chat/completions",
        headers=headers,
        json=stream_body,
    ) as r:
        if r.status_code >= 400:
            raise RuntimeError(f"{provider} API error {r.status_code}: {_error_text(r)}")
        for line in r.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                yield json.loads(payload)
            except Exception:
                continue


def _responses_text(data: dict) -> str:
    parts = []
    for item in data.get("output") or []:
        if item.get("type") != "message":
            continue
        for block in item.get("content") or []:
            if block.get("type") == "output_text":
                parts.append(str(block.get("text") or ""))
    return "".join(parts).strip()


def _responses_tool_uses(data: dict) -> list[_ToolUse]:
    out = []
    for item in data.get("output") or []:
        if item.get("type") != "function_call":
            continue
        raw_args = item.get("arguments") or "{}"
        try:
            args = json.loads(raw_args)
        except Exception:
            args = {}
        if item.get("name"):
            out.append(_ToolUse(
                id=item.get("call_id") or item.get("id") or "",
                name=item["name"],
                input=args,
            ))
    return out


# ─── Anthropic (Claude) — боевой мозг MAYA ──────────────────────────────────
# Внутренний формат сообщений/инструментов у нас УЖЕ Anthropic-нативный
# (блоки text / tool_use / tool_result, input_schema, cache_control), поэтому
# путь к Claude короче, чем к OpenAI: конвертация не нужна.
_anthropic_client: "anthropic.Anthropic | None" = None


def _get_anthropic_client() -> "anthropic.Anthropic":
    global _anthropic_client
    if _anthropic_client is None:
        if not CLAUDE_API_KEY:
            raise RuntimeError("CLAUDE_API_KEY не задан")
        kwargs = {"api_key": CLAUDE_API_KEY}
        # Тот же PROXY_URL, что и для остального (обход геоблока РФ, если задан).
        if PROXY_URL:
            kwargs["http_client"] = httpx.Client(proxy=PROXY_URL, timeout=90.0)
        _anthropic_client = anthropic.Anthropic(**kwargs)
    return _anthropic_client


def _anthropic_tools(
    role: str,
    disabled_tools: set[str] | None = None,
    mode: str | None = None,
) -> list[dict]:
    """Инструменты роли в нативном Anthropic-формате (name/description/input_schema)."""
    disabled = _effective_disabled_tools(disabled_tools, mode)
    tools = []
    for t in _tools_for_context(role, mode):
        if t.get("name") in disabled:
            continue
        tools.append({
            "name": t["name"],
            "description": t.get("description", ""),
            # cache_control внутри схемы не нужен — чистим, чтобы схема была валидной.
            "input_schema": _strip_anthropic_meta(
                t.get("input_schema") or {"type": "object", "properties": {}}
            ),
        })
    return tools


def _claude_text(content) -> str:
    """Склеивает текстовые блоки ответа Claude."""
    return "".join(
        getattr(b, "text", "") for b in (content or [])
        if getattr(b, "type", None) == "text"
    ).strip()


def _claude_tool_uses(content) -> list[_ToolUse]:
    """Достаёт tool_use-блоки из ответа Claude."""
    out = []
    for b in content or []:
        if getattr(b, "type", None) == "tool_use":
            out.append(_ToolUse(id=b.id, name=b.name, input=b.input or {}))
    return out


def _brain_turn(
    messages: list,
    user_id: int | None,
    role: str,
    mdl: str,
    max_tokens: int,
    disabled_tools: set[str] | None,
    mode: str | None,
) -> tuple[str, list[_ToolUse]]:
    """Один ход мозга (не-стрим). Возвращает (текст, tool_uses).
    Провайдер выбирается по AI_PROVIDER; формат tool-loop одинаковый."""
    if AI_PROVIDER == "claude":
        effective_disabled = _effective_disabled_tools(disabled_tools, mode)
        resp = _get_anthropic_client().messages.create(
            model=mdl,
            max_tokens=max_tokens,
            system=_build_system_prompt(user_id, role, mode),
            messages=messages,
            tools=_anthropic_tools(role, effective_disabled, mode=mode),
        )
        ai_billing.log_anthropic_usage("anton_chat", mdl, resp, user_id=user_id)
        return _claude_text(resp.content), _claude_tool_uses(resp.content)

    if _uses_responses_api(mdl):
        data = _responses_completion(_responses_body(
            messages, user_id, role, mdl,
            max_tokens=max_tokens, disabled_tools=disabled_tools, mode=mode,
        ))
        ai_billing.log_openai_usage("anton_chat", mdl, data, user_id=user_id)
        return _responses_text(data), _responses_tool_uses(data)

    data = _chat_completion(_openai_body(
        messages, user_id, role, mdl,
        max_tokens=max_tokens, disabled_tools=disabled_tools, mode=mode,
    ))
    ai_billing.log_openai_usage("anton_chat", mdl, data, user_id=user_id)
    message = (data.get("choices") or [{}])[0].get("message") or {}
    return (message.get("content") or "").strip(), _tool_uses_from_message(message)


def _tool_uses_from_message(message: dict) -> list[_ToolUse]:
    out = []
    for tc in message.get("tool_calls") or []:
        fn = tc.get("function") or {}
        raw_args = fn.get("arguments") or "{}"
        try:
            args = json.loads(raw_args)
        except Exception:
            args = {}
        if fn.get("name"):
            out.append(_ToolUse(id=tc.get("id") or "", name=fn["name"], input=args))
    return out


def _assistant_blocks(text: str, tool_uses: list[_ToolUse]) -> list[dict]:
    blocks = []
    if text:
        blocks.append({"type": "text", "text": text})
    for tu in tool_uses:
        blocks.append({"type": "tool_use", "id": tu.id, "name": tu.name, "input": tu.input})
    return blocks


_UPSELL_DECLINE_RE = re.compile(
    r"\b(нет|не\s+надо|не\s+нужно|без\s+доп|ничего|только|остав(ь|им)|"
    r"стрижк[ауеи]?|стридк[ауеи]?|постричься)\b",
    re.IGNORECASE,
)
_UPSELL_ADDON_RE = re.compile(
    r"бород|уклад|тонир|модел|брить|spa|спа|массаж|патч|уход|маск|скраб|эпиляц|воск|камуфляж",
    re.IGNORECASE,
)


def _message_text(msg: dict | None) -> str:
    content = (msg or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "\n".join(parts)
    return ""


_MAX_AI_TOOL_ROUNDS = 8
_MAX_GROUNDING_RETRIES = 1
_GROUNDING_PLANNING_RE = re.compile(
    r"\b(почему|как\s+(?:поднять|увеличить|вырастить|улучшить)|"
    r"план\w*|прогноз\w*|цель\w*|добить|увелич\w*|поднять|"
    r"выраст\w*|улучш\w*|привлеч\w*|заполн\w*|теря\w*)\b",
    re.IGNORECASE,
)
_GROUNDING_FACT_RE = re.compile(
    r"\b(сколько|какая|какой|покажи|показать|дай|посчитай|есть\s+ли|"
    r"когда|кто|мои|моя|мой|у\s+меня|за\s+сегодня|за\s+вчера|"
    r"за\s+недел\w*|за\s+месяц\w*)\b",
    re.IGNORECASE,
)
_GROUNDING_MONEY_RE = re.compile(
    r"\b(выруч\w*|оборот\w*|касс\w*|доход\w*|зарплат\w*|"
    r"средн\w*\s+чек|прибыл\w*|марж\w*)\b",
    re.IGNORECASE,
)
_GROUNDING_BUSINESS_SCOPE_RE = re.compile(
    r"\b(бизнес\w*|салон\w*|по\s+всем|все\s+сотрудник\w*|"
    r"все\s+мастер\w*|общ\w*\s+(?:выруч|касс|статист)|мы\s+заработ)\b",
    re.IGNORECASE,
)
_GROUNDING_PERSONAL_SCOPE_RE = re.compile(
    r"\b(моя|мой|мои|личн\w*|у\s+меня|сколько\s+я|я\s+заработ)\b",
    re.IGNORECASE,
)
_GROUNDING_NUMBER_RE = re.compile(
    r"(?<![\w])(?:\d{1,3}(?:[\s\u00a0]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)(?![\w])"
)
_GROUNDING_SMALL_METRIC_RE = re.compile(
    r"(?P<number>\d{1,3}(?:[\s\u00a0]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
    r"\s*(?:₽|руб\w*|%|балл\w*|"
    r"бонус\w*|визит\w*|клиент\w*|запис\w*|минут\w*|час\w*)",
    re.IGNORECASE,
)


def _latest_user_text(messages: list[dict] | None) -> str:
    for msg in reversed(messages or []):
        if isinstance(msg, dict) and msg.get("role") == "user":
            text = _strip_internal_chat_nudges(_message_text(msg)).strip()
            if text:
                return text
    return ""


def _mentions_availability(text: str) -> bool:
    """Distinguish appointment availability from e.g. «общайся свободно»."""
    return bool(re.search(
        r"\b(?:окн[аоуе]?|окон|окош\w*|слот\w*|есть\s+(?:ли\s+)?мест[оа]|"
        r"ближайш\w*\s+врем\w*|есть\s+ли\s+врем\w*|можно записаться на|"
        r"(?<!\bя )свобод(?:ен|на|ны)|свободн\w*\s+(?:мастер|барбер|мест|врем|запис|сегодня|завтра|послезавтра)\w*|"
        r"(?:кто|когда|что|есть|сейчас|сегодня|завтра|послезавтра)\s+свободн\w*)\b", text, re.I))


def _grounding_requirement(
    messages: list[dict] | None,
    role: str,
    mode: str | None,
    user_id: int | None = None,
) -> _GroundingRequirement | None:
    """Map factual user requests to the server tools that can prove them."""
    text = _latest_user_text(messages)
    low = text.lower().replace("ё", "е")
    if not low:
        return None

    client_context = _is_client_ai_context(role, mode)
    fact_request = bool(_GROUNDING_FACT_RE.search(low))

    if client_context:
        # Explaining a concept (e.g. why prices vary) does not need a CRM read.
        # The client agent still validates any amounts and appointment claims.
        if (not fact_request and re.search(r"\b(?:почему|зачем|что такое|что значит|как выбрать|чем отлич\w*)\b", low)
                and not re.search(r"\b(?:мне|меня|мо[иёей]|вас|ваш\w*|здесь|сегодня|завтра|послезавтра)\b", low)):
            return None
        if re.search(r"\b(сколько\s+.*(?:балл|бонус)|баланс\w*|мои\s+балл|мои\s+бонус)\w*", low):
            return _GroundingRequirement("client_loyalty", frozenset({"check_loyalty_balance"}))
        if re.search(r"\b(мои\s+запис|когда\s+я\s+записан|истори\w*\s+запис)\w*", low):
            return _GroundingRequirement("client_bookings", frozenset({"get_my_bookings"}))
        if _mentions_availability(low):
            return _GroundingRequirement(
                "booking_availability",
                frozenset({"get_available_slots", "find_nearest_slots"}),
            )
        if "сертификат" not in low and re.search(
            r"\b(?:сколько\s+стоит|цен(?:а|ы|е|у|ой|ах|ам|ами|ник\w*)?|прайс\w*|какие\s+услуги|длительность)\b", low
        ):
            return _GroundingRequirement("service_catalog", frozenset({"get_services"}))
        if re.search(
            r"\b(кто\w*\s*работа\w*|работа\w*\s+ли|кто\s+(?:.*?\s+)?(?:работа\w*|(?:в|на)\s+смен\w*|дежур\w*|принима\w*)|"
            r"график\w*\s+мастер\w*|расписан\w*\s+мастер\w*|(?:в|на)\s+смен\w*)\b",
            low,
        ):
            return _GroundingRequirement(
                "staff_schedule",
                frozenset({"who_works", "get_master_schedule"}),
            )
        if re.search(r"\b(какие\s+мастер|кто\s+из\s+мастер|специалист\w*|кто\s+стрижет)\b", low):
            return _GroundingRequirement("staff_catalog", frozenset({"get_masters", "who_works", "get_master_schedule", "get_available_slots", "find_nearest_slots"}))
        return None

    if re.search(r"\b(чаев\w*|начаев\w*)\b", low) and fact_request:
        return _GroundingRequirement("personal_tips", frozenset({"get_my_tips"}))
    if (
        re.search(r"\b(совет\w*|рекомендац\w*|подскаж\w*|подготов\w*|что\s+предложить)\b", low)
        and re.search(r"\b(клиент\w*|гост\w*|запис\w*)\b", low)
    ):
        return _GroundingRequirement("personal_work_records", frozenset({"get_my_work_records"}))
    if re.search(r"\b(сколько\s+у\s+меня\s+запис|мои\s+рабоч\w*\s+запис|"
                 r"кто\s+ко\s+мне|что\s+у\s+меня\s+(?:сегодня|завтра))\b", low):
        return _GroundingRequirement("personal_work_records", frozenset({"get_my_work_records"}))
    if re.search(r"\b(досье\s+клиент|расскажи\s+про\s+клиент|что\s+обычно\s+берет)\b", low):
        return _GroundingRequirement("client_dossier", frozenset({"get_client_dossier"}))
    if re.search(r"\b(кто\s+работает|график\w*|смен\w*|выходн\w*)\b", low) and fact_request:
        return _GroundingRequirement(
            "staff_schedule",
            frozenset({"who_works", "get_master_schedule", "get_daily_briefing"}),
        )

    if _GROUNDING_MONEY_RE.search(low) and fact_request and not _GROUNDING_PLANNING_RE.search(low):
        explicit_business = bool(_GROUNDING_BUSINESS_SCOPE_RE.search(low))
        explicit_personal = bool(_GROUNDING_PERSONAL_SCOPE_RE.search(low))
        linked_master = False
        if user_id:
            try:
                linked_master = bool(database.get_master_by_chat_id(int(user_id)))
            except Exception:
                linked_master = False
        if explicit_personal or role == ROLE_MASTER or (
            normalize_surface(mode) == SURFACE_STAFF and linked_master and not explicit_business
        ):
            return _GroundingRequirement("personal_analytics", frozenset({"get_my_stats"}))
        if re.search(r"\b(кто|мастер\w*)\b", low):
            return _GroundingRequirement(
                "master_performance",
                frozenset({"get_master_performance", "get_business_report"}),
            )
        return _GroundingRequirement("business_analytics", frozenset({"get_business_report"}))

    if re.search(r"\b(сводк\w*|как\s+дела|что\s+у\s+нас)\b", low) and re.search(
        r"\b(сегодня|бизнес\w*|салон\w*)\b", low,
    ):
        return _GroundingRequirement("daily_briefing", frozenset({"get_daily_briefing"}))
    return None


def _grounding_available(
    requirement: _GroundingRequirement | None,
    role: str,
    disabled_tools: set[str] | None,
    mode: str | None,
) -> bool:
    if not requirement:
        return True
    allowed = _allowed_tool_names(role, mode) - _effective_disabled_tools(disabled_tools, mode)
    return bool(requirement.tools & allowed)


def _grounding_retry_message(requirement: _GroundingRequirement) -> dict:
    tools = ", ".join(sorted(requirement.tools))
    return {
        "role": "user",
        "content": (
            "[SERVER DATA INTEGRITY GATE] The current factual request cannot be answered "
            f"from memory. Call one of these tools now: {tools}. Do not provide figures, "
            "dates, balances, prices, schedules or availability before a tool result."
        ),
    }


def _normalize_grounding_number(raw) -> str | None:
    if isinstance(raw, bool) or raw is None:
        return None
    text = str(raw).replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return None
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    try:
        return str(int(text)) if "." not in text else text
    except ValueError:
        return None


def _numbers_from_value(value) -> set[str]:
    values: set[str] = set()
    if isinstance(value, dict):
        for item in value.values():
            values.update(_numbers_from_value(item))
        return values
    if isinstance(value, (list, tuple, set)):
        for item in value:
            values.update(_numbers_from_value(item))
        return values
    normalized = _normalize_grounding_number(value)
    if normalized is not None:
        values.add(normalized)
        return values
    if isinstance(value, str):
        for match in _GROUNDING_NUMBER_RE.finditer(value):
            normalized = _normalize_grounding_number(match.group(0))
            if normalized is not None:
                values.add(normalized)
    return values


def _grounding_claims(text: str) -> set[str]:
    claims: set[str] = set()
    for match in _GROUNDING_NUMBER_RE.finditer(text or ""):
        normalized = _normalize_grounding_number(match.group(0))
        if normalized is None:
            continue
        try:
            if abs(float(normalized)) > 10:
                claims.add(normalized)
        except ValueError:
            continue
    for match in _GROUNDING_SMALL_METRIC_RE.finditer(text or ""):
        normalized = _normalize_grounding_number(match.group("number"))
        if normalized is not None:
            claims.add(normalized)
    return claims


def _tool_result_values(tool_results: list[dict]) -> set[str]:
    values: set[str] = set()
    for result in tool_results:
        content = result.get("content") if isinstance(result, dict) else None
        if isinstance(content, str):
            try:
                content = json.loads(content)
            except Exception:
                pass
        values.update(_numbers_from_value(content))
    return values


def _tool_result_succeeded(result: dict) -> bool:
    content = result.get("content") if isinstance(result, dict) else None
    if not isinstance(content, str):
        return True
    try:
        payload = json.loads(content)
    except Exception:
        return True
    return not (isinstance(payload, dict) and payload.get("error"))


def _grounded_numbers_match(
    text: str,
    requirement: _GroundingRequirement | None,
    tool_results: list[dict],
    user_text: str,
) -> bool:
    if not requirement or not requirement.strict_numbers:
        return True
    cleaned = re.sub(r"лермонтова,?\s*343\b", "лермонтова", text or "", flags=re.IGNORECASE)
    claims = _grounding_claims(cleaned)
    if not claims:
        return True
    allowed = _tool_result_values(tool_results) | _numbers_from_value(user_text)
    if "60" in allowed:
        allowed.add("1")
    low_ut = (user_text or "").lower()
    if any(w in low_ut for w in ("сегодня", "сеголня", "завтра", "завтро", "послезавтра", "недел")):
        from datetime import timedelta as _td
        now_d = datetime.now(MSK).date()
        allowed.add(str(now_d.year))
        for off in range(0, 8):
            allowed.add(str((now_d + _td(days=off)).day))
    return claims.issubset(allowed)


def _last_user_text_before_current_assistant(messages: list[dict]) -> str:
    for msg in reversed(messages[:-1]):
        if msg.get("role") == "user":
            return _message_text(msg)
    return ""


def _looks_like_upsell_decline(text: str) -> bool:
    low = (text or "").strip().lower()
    if not low:
        return False
    if _UPSELL_ADDON_RE.search(low):
        return False
    return bool(_UPSELL_DECLINE_RE.search(low))


_SCHEDULE_CONFIRM_RE = re.compile(
    r"^\s*(да|ага|ок(?:ей)?|подтверждаю|примен(?:и|яй|ить)|сделай|закрывай|ставь|меняй)"
    r"(?:[\s,!.].*)?$",
    re.IGNORECASE,
)


def _schedule_confirmation_verified(messages: list[dict]) -> bool:
    """Confirmation must be a new user turn after MAYA showed a preview."""
    user_text = _strip_internal_chat_nudges(
        _last_user_text_before_current_assistant(messages)
    ).strip()
    if not _SCHEDULE_CONFIRM_RE.match(user_text):
        return False
    for msg in reversed(messages[:-1]):
        if msg.get("role") != "assistant":
            continue
        text = _message_text(msg)
        return "Применить?" in text and (
            "график" in text.lower() or "закрыт" in text.lower()
        )
    return False


def _schedule_slots_text(slots: list[dict]) -> str:
    if not slots:
        return "день закрыт"
    return ", ".join(
        f"{slot.get('from', '')}–{slot.get('to', '')}"
        for slot in slots
        if isinstance(slot, dict)
    )


def _schedule_terminal_text(tool_uses: list, tool_results: list[dict]) -> str | None:
    """Finish schedule writes server-side so the model cannot skip confirmation."""
    for tool_use, tool_result in zip(tool_uses, tool_results):
        if tool_use.name != "manage_staff_schedule":
            continue
        raw = tool_result.get("content") if isinstance(tool_result, dict) else None
        try:
            payload = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            return "Не удалось проверить изменение графика. Ничего не изменено."
        status = payload.get("status")
        name = payload.get("staff_name") or tool_use.input.get("staff_name") or "Мастер"
        date_str = payload.get("date") or tool_use.input.get("date") or "указанная дата"
        if status == "blocked":
            times = ", ".join(payload.get("conflict_times") or [])
            suffix = f" Конфликтующие записи: {times}." if times else ""
            return (
                f"Не могу изменить график: существующие записи не помещаются в новые часы.{suffix} "
                "Я ничего не меняла."
            )
        if status == "preview":
            before = _schedule_slots_text(payload.get("current_slots") or [])
            after = _schedule_slots_text(payload.get("proposed_slots") or [])
            return f"{name}, {date_str}: график был {before}; станет {after}. Применить?"
        if status == "applied" and payload.get("success"):
            after = _schedule_slots_text(payload.get("slots") or [])
            if payload.get("verified") is False:
                return (
                    f"YClients принял изменение для {name} на {date_str}: {after}, "
                    "но контрольное чтение графика пока не подтвердилось."
                )
            return f"Готово. График {name} на {date_str}: {after}."
        return str(payload.get("message") or "Не удалось изменить график. Ничего не изменено.")
    return None


def _plain_chat_text(text: str) -> str:
    """Убирает простую markdown-разметку из ответов клиентского чата."""
    if not text:
        return text
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"__([^_]+)__", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    return enforce_maya_feminine(text)


def _client_terminal_action_text(
    role: str,
    mode: str | None,
    contact_request: dict | None,
    gift_cert_action: dict | None,
) -> str | None:
    """Stop the Pro tool loop when backend owns the final action/result.

    PWA/Telegram replace these placeholders with the authoritative booking or
    purchase UI. A second Pro request would only paraphrase the tool result.
    """
    if not _is_client_ai_context(role, mode):
        return None
    if contact_request:
        return "Передаю запись на оформление."
    if not gift_cert_action:
        return None
    kind = gift_cert_action.get("kind")
    if kind == "widget":
        return None
    if kind == "subscription":
        return "Показываю доступные абонементы."
    if kind == "contact":
        return "Нажмите «Поделиться контактом» ниже — вводить номер текстом не нужно."
    if gift_cert_action.get("amount"):
        return f"Показываю оформление сертификата на {gift_cert_action['amount']} ₽."
    return None


def complete_text(prompt: str, model: str | None = None, max_tokens: int = 600) -> str:
    """Small helper for one-off internal parsing tasks that used claude_ai.client."""
    body = {
        "model": model or OPENAI_FAST_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_completion_tokens": max_tokens,
    }
    data = _chat_completion(body)
    ai_billing.log_openai_usage("anton_internal", body["model"], data)
    return ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "").strip()


def _run_tool_uses(
    tool_uses: list,
    messages: list,
    user_id: int = None,
    disabled_tools: set[str] | None = None,
    mode: str | None = None,
) -> tuple[list, dict | None, dict | None]:
    """Выполняет tool_use-блоки одного хода модели — ЕДИНЫЙ источник правды
    для обычного и стримингового путей (сигналы contact_request /
    gift_cert / subscription).

    messages[-1] — это ответ ассистента с ЭТИМИ tool_uses; имена ранее вызванных
    инструментов считаем по messages[:-1].
    Возвращает (tool_results, contact_request, gift_cert_action).
    """
    contact_request = None
    gift_cert_action = None

    # Собираем имена инструментов, вызванных РАНЬШЕ в этой беседе.
    # Нужно только чтобы не повторять апсейл после отказа клиента.
    past_tool_names: set[str] = set()
    for msg in messages[:-1]:  # исключая текущий ответ ассистента
        content = msg.get("content")
        if isinstance(content, list):
            for block in content:
                name = None
                if hasattr(block, "type") and getattr(block, "type", None) == "tool_use":
                    name = getattr(block, "name", None)
                elif isinstance(block, dict) and block.get("type") == "tool_use":
                    name = block.get("name")
                if name:
                    past_tool_names.add(name)

    tool_results = []
    disabled = _effective_disabled_tools(disabled_tools, mode)
    for tool_use in tool_uses:
        if tool_use.name in disabled:
            logger.warning("tool disabled for this surface: %s", tool_use.name)
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": tool_use.id,
                "content": json.dumps({
                    "error": "Этот инструмент недоступен в этом разделе приложения.",
                }, ensure_ascii=False),
            })
            continue

        if (
            tool_use.name == "suggest_upsell"
            and "suggest_upsell" in past_tool_names
            and _looks_like_upsell_decline(_last_user_text_before_current_assistant(messages))
        ):
            logger.info("suggest_upsell suppressed: client declined addons")
            tool_result_str = json.dumps({
                "status": "declined",
                "suggestions": [],
                "menu_addons": [],
                "instruction": (
                    "Клиент уже отказался от допуслуг или повторил базовую услугу. "
                    "НЕ предлагай апсейл снова. Продолжай оформление с текущими услугами."
                ),
            }, ensure_ascii=False)
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": tool_use.id,
                "content": tool_result_str,
            })
            continue

        execution_input = {k: v for k, v in (tool_use.input or {}).items() if not k.startswith("_")}
        if tool_use.name == "manage_staff_schedule":
            # Never trust a model-supplied private flag; derive it from chat history.
            execution_input["_schedule_confirmation_verified"] = (
                _schedule_confirmation_verified(messages)
            )
        tool_result_str = _execute_tool(tool_use.name, execution_input, user_id, mode=mode)

        # Only a consumed server preview in client_agent may return a contact_request.
        # start_gift_cert_purchase — backend покажет кнопки выбора способа покупки
        if tool_use.name == "start_gift_cert_purchase":
            data = json.loads(tool_result_str)
            if data.get("status") == "ready":
                gift_cert_action = {"amount": data["amount"]}
        # show_subscription_plans — backend покажет каталог/кнопку абонементов.
        # Едем по тому же слоту gift_cert_action с дискриминатором kind.
        if tool_use.name == "show_subscription_plans":
            data = json.loads(tool_result_str)
            if data.get("status") == "ready":
                gift_cert_action = {"kind": "subscription"}
        # request_client_contact — backend покажет защищённую кнопку «Поделиться
        # контактом». Тот же слот gift_cert_action, дискриминатор kind=contact.
        if tool_use.name == "request_client_contact":
            data = json.loads(tool_result_str)
            if data.get("status") == "ready":
                gift_cert_action = {"kind": "contact"}
        # salon_action — владелец готов действовать: показываем карточку с кнопкой
        # подтверждения (слот gift_cert_action, kind=run_job). Рассылка уходит живым
        # клиентам ТОЛЬКО после нажатия (webhook получит команду __runjob:<job>).
        if tool_use.name == "salon_action":
            data = json.loads(tool_result_str)
            if data.get("status") == "ready" and data.get("job"):
                gift_cert_action = {**data, "kind": "run_job"}
        if tool_use.name == "show_chat_widget":
            data = json.loads(tool_result_str)
            if data.get("status") == "ready" and data.get("widget"):
                gift_cert_action = {
                    "kind": "widget",
                    "widget": data["widget"],
                }

        tool_results.append({
            "type": "tool_result",
            "tool_use_id": tool_use.id,
            "content": tool_result_str,
        })

    return tool_results, contact_request, gift_cert_action


def get_ai_response(
    conversation_history: list[dict],
    user_id: int = None,
    model: str = None,
    max_tokens: int = 1024,
    disabled_tools: set[str] | list[str] | tuple[str, ...] | None = None,
    mode: str | None = None,
) -> tuple[str, dict | None, dict | None]:
    """
    Отправляет историю переписки в модель и возвращает
    (текст_ответа, contact_request, gift_cert_action).

    contact_request — сигнал начать сбор контактов для записи.
    gift_cert_action — сигнал запустить флоу покупки сертификата (показать кнопки).
    Оба заполняются, если AI вызвал соответствующий инструмент.
    model — переопределение модели; max_tokens — верхняя граница длины ответа.
    mode — 'staff' (кабинет сотрудника) / 'client' (клиентский) — решает промпт-режим.
    """
    if _is_client_ai_context(_resolve_role(user_id), mode):
        import sys
        import client_agent
        return client_agent.run(sys.modules[__name__], conversation_history, user_id,
                                max_tokens, set(disabled_tools or ()), mode)
    messages = conversation_history.copy()
    contact_request = None
    gift_cert_action = None
    mdl = model or CLAUDE_MODEL
    role = _resolve_role(user_id)
    disabled_tools = set(disabled_tools or ())
    user_text = _latest_user_text(conversation_history)
    requirement = _grounding_requirement(
        conversation_history, role, mode, user_id=user_id,
    )
    if not _grounding_available(requirement, role, disabled_tools, mode):
        logger.warning(
            "grounding unavailable domain=%s role=%s mode=%s",
            requirement.domain if requirement else "none",
            role,
            mode,
        )
        return requirement.fallback, None, None
    started_at = time.perf_counter()
    rounds = 0
    total_tool_calls = 0
    grounding_retries = 0
    grounded_tool_names: set[str] = set()
    grounding_tool_results: list[dict] = []

    while rounds < _MAX_AI_TOOL_ROUNDS:
        rounds += 1
        response_text, tool_uses = _brain_turn(
            messages, user_id, role, mdl, max_tokens, disabled_tools, mode,
        )
        total_tool_calls += len(tool_uses)

        # Если модель закончила — возвращаем ответ
        if not tool_uses:
            requirement_satisfied = bool(
                not requirement or requirement.tools & grounded_tool_names
            )
            if not requirement_satisfied:
                if grounding_retries < _MAX_GROUNDING_RETRIES:
                    grounding_retries += 1
                    logger.warning(
                        "grounding retry domain=%s role=%s mode=%s",
                        requirement.domain,
                        role,
                        mode,
                    )
                    messages.append(_grounding_retry_message(requirement))
                    continue
                logger.error(
                    "grounding blocked unverified reply domain=%s role=%s mode=%s",
                    requirement.domain,
                    role,
                    mode,
                )
                return requirement.fallback, contact_request, gift_cert_action
            if not _grounded_numbers_match(
                response_text,
                requirement,
                grounding_tool_results,
                user_text,
            ):
                logger.error(
                    "grounding blocked numeric mismatch domain=%s role=%s mode=%s",
                    requirement.domain if requirement else "none",
                    role,
                    mode,
                )
                return requirement.fallback, contact_request, gift_cert_action
            elapsed = time.perf_counter() - started_at
            logger.info(
                "🧠 AI done user=%s role=%s model=%s rounds=%s tool_calls=%s seconds=%.2f",
                user_id,
                role,
                mdl,
                rounds,
                total_tool_calls,
                elapsed,
            )
            return _plain_chat_text(response_text), contact_request, gift_cert_action

        # Модель хочет вызвать инструменты — выполняем их (общий хелпер)
        messages.append({"role": "assistant", "content": _assistant_blocks(response_text, tool_uses)})
        tool_results, cr2, gc2 = _run_tool_uses(tool_uses, messages, user_id, disabled_tools, mode=mode)
        grounding_tool_results.extend(tool_results)
        for tool_use, tool_result in zip(tool_uses, tool_results):
            if _tool_result_succeeded(tool_result):
                grounded_tool_names.add(tool_use.name)
        contact_request = cr2 or contact_request
        gift_cert_action = gc2 or gift_cert_action
        schedule_text = _schedule_terminal_text(tool_uses, tool_results)
        if schedule_text:
            return schedule_text, contact_request, gift_cert_action
        terminal_text = _client_terminal_action_text(
            role, mode, contact_request, gift_cert_action,
        )
        if terminal_text:
            elapsed = time.perf_counter() - started_at
            logger.info(
                "🧠 AI terminal action user=%s role=%s model=%s rounds=%s tool_calls=%s seconds=%.2f",
                user_id,
                role,
                mdl,
                rounds,
                total_tool_calls,
                elapsed,
            )
            return terminal_text, contact_request, gift_cert_action
        messages.append({"role": "user", "content": tool_results})

    logger.error("AI tool round limit reached role=%s mode=%s", role, mode)
    fallback = requirement.fallback if requirement else (
        "Не смогла безопасно завершить запрос. Попробуйте ещё раз через минуту."
    )
    return fallback, contact_request, gift_cert_action


def get_ai_response_stream(
    conversation_history: list[dict],
    user_id: int = None,
    model: str = None,
    disabled_tools: set[str] | list[str] | tuple[str, ...] | None = None,
    mode: str | None = None,
):
    """
    Стриминговый вариант get_ai_response — ГЕНЕРАТОР событий-словарей.
    Тот же «мозг» и те же инструменты, но текст ответа отдаётся по мере генерации.
    model — переопределение модели (голос → быстрая OpenAI-модель); по умолчанию gpt-5.5.

    yield-ит:
      {"type": "delta", "text": "..."}   — кусок текста ответа (по мере генерации)
      {"type": "reset"}                  — промежуточный ход закончился вызовом
                                            инструмента; то, что успело настримиться
                                            до вызова, надо стереть (это была присказка
                                            вроде «секунду, проверю…», а не сам ответ)
      {"type": "meta", "contact_request": ..., "gift_cert_action": ..., "text": "..."}
                                          — ВСЕГДА последний; финальные сигналы +
                                            полный текст финального хода (на случай
                                            фолбэка, если дельты не дошли)

    Никакой записи в историю и никакой booking/cert-постобработки здесь нет —
    это делает вызывающий хендлер, как и в не-стрим версии.
    """
    if _is_client_ai_context(_resolve_role(user_id), mode):
        # Never stream an unverified answer or an intermediate tool planning step.
        text, contact, action = get_ai_response(
            conversation_history, user_id, disabled_tools=disabled_tools, mode=mode,
        )
        if text and not contact:
            yield {"type": "delta", "text": text}
        yield {"type": "meta", "text": text, "contact_request": contact, "gift_cert_action": action}
        return
    messages = conversation_history.copy()
    contact_request = None
    gift_cert_action = None
    role = _resolve_role(user_id)
    mdl = model or CLAUDE_MODEL
    disabled_tools = set(disabled_tools or ())
    user_text = _latest_user_text(conversation_history)
    requirement = _grounding_requirement(
        conversation_history, role, mode, user_id=user_id,
    )
    if not _grounding_available(requirement, role, disabled_tools, mode):
        logger.warning(
            "stream grounding unavailable domain=%s role=%s mode=%s",
            requirement.domain if requirement else "none",
            role,
            mode,
        )
        yield {
            "type": "meta",
            "contact_request": None,
            "gift_cert_action": None,
            "text": requirement.fallback,
        }
        return
    rounds = 0
    grounding_retries = 0
    grounded_tool_names: set[str] = set()
    grounding_tool_results: list[dict] = []

    while rounds < _MAX_AI_TOOL_ROUNDS:
        rounds += 1
        text_parts = []
        if AI_PROVIDER == "claude":
            final = None
            effective_disabled = _effective_disabled_tools(disabled_tools, mode)
            with _get_anthropic_client().messages.stream(
                model=mdl,
                max_tokens=1024,
                system=_build_system_prompt(user_id, role, mode),
                messages=messages,
                tools=_anthropic_tools(role, effective_disabled, mode=mode),
            ) as stream:
                for txt in stream.text_stream:
                    txt_plain = txt.replace("*", "")
                    text_parts.append(txt_plain)
                    yield {"type": "delta", "text": txt_plain}
                final = stream.get_final_message()
            ai_billing.log_anthropic_usage("anton_chat", mdl, final, user_id=user_id)
            tool_uses = _claude_tool_uses(final.content) if final else []
        else:
            if _uses_responses_api(mdl):
                data = _responses_completion(_responses_body(
                    messages,
                    user_id,
                    role,
                    mdl,
                    disabled_tools=disabled_tools,
                    mode=mode,
                ))
                ai_billing.log_openai_usage("anton_chat", mdl, data, user_id=user_id)
                txt = _responses_text(data)
                if txt:
                    txt_plain = txt.replace("*", "")
                    text_parts.append(txt_plain)
                    yield {"type": "delta", "text": txt_plain}
                tool_uses = _responses_tool_uses(data)
            else:
                tool_acc: dict[int, dict] = {}
                usage = None
                for chunk in _stream_chat_completion(_openai_body(
                    messages,
                    user_id,
                    role,
                    mdl,
                    disabled_tools=disabled_tools,
                    mode=mode,
                )):
                    if chunk.get("usage"):
                        usage = chunk.get("usage")
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    txt = delta.get("content")
                    if txt:
                        txt_plain = txt.replace("*", "")
                        text_parts.append(txt_plain)
                        yield {"type": "delta", "text": txt_plain}
                    for tc in delta.get("tool_calls") or []:
                        idx = int(tc.get("index", 0) or 0)
                        acc = tool_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            acc["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            acc["name"] = fn["name"]
                        if fn.get("arguments"):
                            acc["arguments"] += fn["arguments"]

                ai_billing.log_openai_usage("anton_chat", mdl, {"usage": usage or {}}, user_id=user_id)

                tool_uses = []
                for idx in sorted(tool_acc):
                    acc = tool_acc[idx]
                    if not acc.get("name"):
                        continue
                    try:
                        args = json.loads(acc.get("arguments") or "{}")
                    except Exception:
                        args = {}
                    tool_uses.append(_ToolUse(id=acc.get("id") or f"call_{idx}", name=acc["name"], input=args))

        final_text = _plain_chat_text("".join(text_parts).strip())

        # Финальный ход — отдаём сигналы и выходим
        if not tool_uses:
            requirement_satisfied = bool(
                not requirement or requirement.tools & grounded_tool_names
            )
            if not requirement_satisfied:
                yield {"type": "reset"}
                if grounding_retries < _MAX_GROUNDING_RETRIES:
                    grounding_retries += 1
                    logger.warning(
                        "stream grounding retry domain=%s role=%s mode=%s",
                        requirement.domain,
                        role,
                        mode,
                    )
                    messages.append(_grounding_retry_message(requirement))
                    continue
                logger.error(
                    "stream grounding blocked unverified reply domain=%s role=%s mode=%s",
                    requirement.domain,
                    role,
                    mode,
                )
                yield {
                    "type": "meta",
                    "contact_request": contact_request,
                    "gift_cert_action": gift_cert_action,
                    "text": requirement.fallback,
                }
                return
            if not _grounded_numbers_match(
                final_text,
                requirement,
                grounding_tool_results,
                user_text,
            ):
                yield {"type": "reset"}
                logger.error(
                    "stream grounding blocked numeric mismatch domain=%s role=%s mode=%s",
                    requirement.domain if requirement else "none",
                    role,
                    mode,
                )
                yield {
                    "type": "meta",
                    "contact_request": contact_request,
                    "gift_cert_action": gift_cert_action,
                    "text": requirement.fallback,
                }
                return
            yield {
                "type": "meta",
                "contact_request": contact_request,
                "gift_cert_action": gift_cert_action,
                "text": final_text,
            }
            return

        # Промежуточный ход закончился инструментами: настримленная присказка —
        # не ответ, просим клиента стереть её перед следующим ходом.
        yield {"type": "reset"}

        messages.append({"role": "assistant", "content": _assistant_blocks(final_text, tool_uses)})
        tool_results, cr2, gc2 = _run_tool_uses(tool_uses, messages, user_id, disabled_tools, mode=mode)
        grounding_tool_results.extend(tool_results)
        for tool_use, tool_result in zip(tool_uses, tool_results):
            if _tool_result_succeeded(tool_result):
                grounded_tool_names.add(tool_use.name)
        contact_request = cr2 or contact_request
        gift_cert_action = gc2 or gift_cert_action
        schedule_text = _schedule_terminal_text(tool_uses, tool_results)
        if schedule_text:
            yield {
                "type": "meta",
                "contact_request": contact_request,
                "gift_cert_action": gift_cert_action,
                "text": schedule_text,
            }
            return
        terminal_text = _client_terminal_action_text(
            role, mode, contact_request, gift_cert_action,
        )
        if terminal_text:
            yield {
                "type": "meta",
                "contact_request": contact_request,
                "gift_cert_action": gift_cert_action,
                "text": terminal_text,
            }
            return
        messages.append({"role": "user", "content": tool_results})

    logger.error("stream AI tool round limit reached role=%s mode=%s", role, mode)
    yield {
        "type": "meta",
        "contact_request": contact_request,
        "gift_cert_action": gift_cert_action,
        "text": requirement.fallback if requirement else (
            "Не смогла безопасно завершить запрос. Попробуйте ещё раз через минуту."
        ),
    }
