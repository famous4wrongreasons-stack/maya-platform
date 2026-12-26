"""Owner, master and client dictation for MAYA chat.

Accepts 16 kHz 16-bit mono PCM (up to 60s), performs fast Russian neural ASR
in memory (zero audio files written to disk, zero transcript text logged),
reranks hypotheses and normalizes «Мужская Эстетика» names & terms, with an
automatic offline Vosk fallback if the neural endpoint is unreachable.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import os
import re
import sys
import time
import wave
import io
from pathlib import Path
from typing import Any

SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2
MAX_SECONDS = 60
MIN_PCM_BYTES = 3200  # 0.10 s — allows crisp one-word replies ("Да", "Стас", "Завтра")
LIMIT = MAX_SECONDS * SAMPLE_RATE * SAMPLE_WIDTH

_neural_sem = asyncio.Semaphore(4)
_vosk_lock = asyncio.Lock()
_attempts: dict[Any, list[float]] = {}

_SALON_BONUS_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bмосин\w*\b",
        r"\bтретьяков\w*\b",
        r"\bдарм[аеуыой]\b",
        r"\bчурсинов\w*\b",
        r"\bкиянск\w*\b",
        r"\byclients\b",
        r"\bмай[яеюи]\b",
        r"\bмаюш\w*\b",
        r"\bфейд\w*\b",
        r"\bкамуфляж\w*\b",
        r"\bсертификат\w*\b",
        r"\bвыручк\w*\b",
        r"\bзагрузк\w*\b",
        r"\bсмен[аеуы]\b",
    )
)

_YCLIENTS_RE = re.compile(
    r"\b(?:(?:вай|уай|ай|ю)\s*клиентс|иклиентс|иглиентс|уайклиентс|вайклиентс|y\s+clients)\b",
    re.IGNORECASE,
)
_ALEXEY_DARMA_RE = re.compile(
    r"\b(алексе(й|я|ю|ем|е))\s+дарь(я|и|е|ю|ей)\b",
    re.IGNORECASE,
)
_PREP_DARMA_RE = re.compile(
    r"\b(к|у)\s+дарь(е|и)\b",
    re.IGNORECASE,
)
_STAS_MOSIN_RE = re.compile(
    r"\b(стас(а|у|ом|е)?)\s+мосин[ауомеы]?\b",
    re.IGNORECASE,
)
_CHURSINOV_RE = re.compile(r"\bч[уе]рсинов(а|у|ым|е)?\b", re.IGNORECASE)
_TRETYAKOV_RE = re.compile(r"\bтретьяков(а|у|ым|е)?\b", re.IGNORECASE)
_KIYANSKY_RE = re.compile(r"\bкиянск(ий|ого|ому|им|ом)\b", re.IGNORECASE)
_DARMA_PROPER_RE = re.compile(r"\bдарм(а|ы|е|у|ой)\b", re.IGNORECASE)
_LEADING_MAYA_RE = re.compile(r"^\s*мая(?=(?:\s+|[,!.?:;]|$))", re.IGNORECASE)


def _alexey_darma_repl(match: re.Match[str]) -> str:
    ending = (match.group(2) or "").lower()
    darma_map = {"й": "Дарма", "я": "Дармы", "ю": "Дарме", "ем": "Дармой", "е": "Дарме"}
    alexey_cap = "Алексе" + ending
    return f"{alexey_cap} {darma_map.get(ending, 'Дарма')}"


def _prep_darma_repl(match: re.Match[str]) -> str:
    prep = match.group(1)
    case_end = match.group(2).lower()
    return f"{prep} {'Дарме' if case_end == 'е' else 'Дармы'}"


def _stas_mosin_repl(match: re.Match[str]) -> str:
    ending = (match.group(2) or "").lower()
    mosin_map = {"": "Мосин", "а": "Мосина", "у": "Мосину", "ом": "Мосиным", "е": "Мосине"}
    return f"Стас{ending} {mosin_map.get(ending, 'Мосин')}"


def polish_transcript(raw_text: str) -> str:
    """Normalizes barbershop names, YClients/MAYA terms, spacing, and capitalization."""
    text = " ".join(str(raw_text or "").split())
    if not text:
        return ""

    text = _LEADING_MAYA_RE.sub("Майя", text)
    text = _YCLIENTS_RE.sub("YClients", text)
    text = _ALEXEY_DARMA_RE.sub(_alexey_darma_repl, text)
    text = _PREP_DARMA_RE.sub(_prep_darma_repl, text)
    text = _STAS_MOSIN_RE.sub(_stas_mosin_repl, text)
    text = _CHURSINOV_RE.sub(lambda m: "Чурсинов" + (m.group(1) or "").lower(), text)
    text = _TRETYAKOV_RE.sub(lambda m: "Третьяков" + (m.group(1) or "").lower(), text)
    text = _KIYANSKY_RE.sub(lambda m: "Киянск" + (m.group(1) or "").lower(), text)
    text = _DARMA_PROPER_RE.sub(lambda m: "Дарм" + (m.group(1) or "").lower(), text)

    # Capitalize the first alphabetic character if lowercase
    if text and text[0].isalpha() and text[0].islower():
        text = text[0].upper() + text[1:]
    return text[:2000]


def pick_best_hypothesis(response: Any) -> str:
    """Selects the highest-scoring ASR hypothesis with barbershop entity boosting."""
    if isinstance(response, str):
        return polish_transcript(response)
    if not isinstance(response, dict):
        return ""
    alts = response.get("alternative")
    if not isinstance(alts, list) or not alts:
        return ""

    best_text = ""
    best_score = -1.0
    for idx, item in enumerate(alts):
        if not isinstance(item, dict):
            continue
        cand = " ".join(str(item.get("transcript") or "").split())
        if not cand:
            continue
        raw_conf = item.get("confidence")
        try:
            score = float(raw_conf) if raw_conf is not None else max(0.55, 0.84 - idx * 0.03)
        except (TypeError, ValueError):
            score = max(0.55, 0.84 - idx * 0.03)
        for pat in _SALON_BONUS_PATTERNS:
            if pat.search(cand):
                score += 0.14
        if score > best_score:
            best_score = score
            best_text = cand
    return polish_transcript(best_text)


def decode(value: Any) -> bytes:
    if not isinstance(value, str):
        raise ValueError("audio must be base64 string")
    encoded = value.strip()
    if encoded.startswith("data:") and "," in encoded:
        encoded = encoded.split(",", 1)[1].strip()
    max_b64 = 4 * ((LIMIT + 256) // 3)
    if not encoded or len(encoded) > max_b64:
        raise ValueError("audio size out of bounds")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("invalid base64") from None

    # Support optional RIFF WAV header wrapping 16 kHz mono 16-bit PCM
    if len(raw) > 44 and raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(raw), "rb") as wf:
                if wf.getnchannels() == 1 and wf.getsampwidth() == 2 and wf.getframerate() == SAMPLE_RATE:
                    raw = wf.readframes(wf.getnframes())
        except Exception:
            pass

    if not MIN_PCM_BYTES <= len(raw) <= LIMIT or len(raw) % 2:
        raise ValueError("pcm length out of bounds")
    return raw


class _NoSpeechDetected(Exception):
    pass


def _recognize_google_neural_sync(pcm: bytes) -> str:
    import speech_recognition as sr

    recognizer = sr.Recognizer()
    recognizer.operation_timeout = 8.0
    audio_data = sr.AudioData(pcm, SAMPLE_RATE, SAMPLE_WIDTH)
    try:
        raw_resp = recognizer.recognize_google(audio_data, language="ru-RU", show_all=True)
    except sr.UnknownValueError as exc:
        raise _NoSpeechDetected() from exc
    if not raw_resp:
        raise _NoSpeechDetected()
    text = pick_best_hypothesis(raw_resp)
    if not text:
        raise _NoSpeechDetected()
    return text


async def _recognize_vosk_offline(pcm: bytes) -> str:
    vosk_root = Path("/opt/maya-offline-ru-022/libvosk.so")
    if not vosk_root.is_file():
        return ""
    async with _vosk_lock:
        process = None
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-IB",
                str(Path(__file__).resolve()),
                "--decode",
                stdout=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env={"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "LC_ALL": "C.UTF-8"},
            )
            out, _ = await asyncio.wait_for(process.communicate(pcm), 24)
            if process.returncode or len(out) > 12000:
                return ""
            result = json.loads(out)
            return polish_transcript(str(result.get("text") or ""))
        except Exception:
            return ""
        finally:
            if process and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()


async def recognize(value: Any, uid: Any) -> dict[str, str]:
    try:
        raw = decode(value)
    except ValueError:
        return {"error": "audio_invalid", "message": "Запишите голосовое от 0,2 до 60 секунд."}

    now = time.monotonic()
    for key in list(_attempts):
        if _attempts[key][-1] < now - 60:
            del _attempts[key]
    history = [t for t in _attempts.get(uid, []) if t >= now - 60]
    if len(history) >= 24:
        return {"error": "audio_busy", "message": "Слишком много записей подряд. Подождите пару секунд."}
    _attempts[uid] = history + [now]

    try:
        await asyncio.wait_for(_neural_sem.acquire(), timeout=8.0)
    except asyncio.TimeoutError:
        return {"error": "audio_busy", "message": "Распознавание занято. Попробуйте через пару секунд."}

    text = ""
    try:
        try:
            text = await asyncio.wait_for(asyncio.to_thread(_recognize_google_neural_sync, raw), timeout=9.0)
        except _NoSpeechDetected:
            return {"error": "no_speech", "message": "Речь не распознана. Попробуйте сказать чуть громче."}
        except Exception:
            text = await _recognize_vosk_offline(raw)
            if not text:
                return {
                    "error": "voice_unavailable",
                    "message": "Не удалось распознать запись. Повторите или напишите текстом.",
                }
    finally:
        _neural_sem.release()

    if not text or len(text) > 2000:
        return {"error": "no_speech", "message": "Речь не распознана. Попробуйте ещё раз."}
    return {"transcript": text}


def worker() -> None:
    import ctypes as c
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (22, 25))
    audio = sys.stdin.buffer.read(LIMIT + 1)
    if not MIN_PCM_BYTES <= len(audio) <= LIMIT or len(audio) % 2:
        raise ValueError
    root = "/opt/maya-offline-ru-022/"
    lib = c.CDLL(root + "libvosk.so")

    def bind(name: str, restype: Any, *args: Any) -> Any:
        fn = getattr(lib, "vosk_" + name)
        fn.argtypes = args
        fn.restype = restype
        return fn

    ptr, buf, num = c.c_void_p, c.c_char_p, c.c_int
    bind("set_log_level", None, num)(-1)
    model = bind("model_new", ptr, buf)((root + "model").encode())
    if not model:
        raise RuntimeError
    rec = bind("recognizer_new", ptr, ptr, c.c_float)(model, SAMPLE_RATE)
    if not rec:
        raise RuntimeError
    accept = bind("recognizer_accept_waveform", num, ptr, buf, num)
    read = bind("recognizer_result", buf, ptr)
    final = bind("recognizer_final_result", buf, ptr)
    parts = []
    for i in range(0, len(audio), 8000):
        piece = audio[i : i + 8000]
        status = accept(rec, piece, len(piece))
        if status < 0:
            raise RuntimeError
        if status:
            parts.append(json.loads(read(rec))["text"])
    parts.append(json.loads(final(rec))["text"])
    print(json.dumps({"text": " ".join(parts).strip()}, ensure_ascii=False))


if __name__ == "__main__" and sys.argv[1:] == ["--decode"]:
    worker()
