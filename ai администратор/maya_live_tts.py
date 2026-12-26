"""Owner-only neural Russian TTS for MAYA Live (hands-free Gemini Live mode).

Uses Microsoft Edge Neural Russian female voice (`ru-RU-SvetlanaNeural`) over a warm
persistent IPv4 connector (~0.5–0.85s latency, ~30 KB MP3, 0 RUB extra cost, works
without VPN on client devices, zero audio files or user text written to disk/logs),
with automatic fallback to Gemini 2.5 Flash TTS if Edge is unreachable.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
from pathlib import Path
import re
import socket
import sys
import time
from typing import Any
import wave
import weakref

try:
    import httpx as _real_httpx  # noqa: F401
except Exception:  # pragma: no cover — lightweight local test fallback
    import types as _types
    sys.modules.setdefault("httpx", _types.ModuleType("httpx"))

import voice as voice_clean

logger = logging.getLogger("maya_live_tts")

DEFAULT_VOICE = "ru-RU-SvetlanaNeural"
DEFAULT_RATE = "+8%"
GEMINI_TTS_MODELS = ("gemini-2.5-flash-preview-tts",)
GEMINI_TTS_VOICE = "Aoede"
MAX_TTS_CHARS = 380
_tts_sem = asyncio.Semaphore(4)
_warm_connectors: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Any]" = weakref.WeakKeyDictionary()
_last_warm_at: float = 0.0
_warm_task: asyncio.Task[Any] | None = None

_ABBR_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bп\.\s*п\.", re.IGNORECASE), " процентных пункта"),
    (re.compile(r"\bвиз\.", re.IGNORECASE), " визитов"),
    (re.compile(r"\bсм\.", re.IGNORECASE), " смен"),
    (re.compile(r"\bдн\.", re.IGNORECASE), " дней"),
    (re.compile(r"\bтыс\.", re.IGNORECASE), " тысяч"),
    (re.compile(r"\bмлн\b\.?", re.IGNORECASE), " миллионов"),
    (re.compile(r"\bYCLIENTS\b", re.IGNORECASE), "Уай Клиентс"),
    (re.compile(r"\bMAYA\s+CEO\b", re.IGNORECASE), "Майя СЕО"),
    (re.compile(r"\bMAYA\b", re.IGNORECASE), "Майя"),
    (re.compile(r"(?<=\d)\s*%"), " процентов"),
    (re.compile(r"[·•▪▸►↗→]+"), ", "),
)


def prepare_live_speech_text(raw_text: Any) -> str:
    """Prepares an assistant reply (including CEO financial summaries) for concise natural Russian speech."""
    text = str(raw_text or "").strip()
    if not text:
        return ""
    # Join thousand separators ("48 500" -> "48500") so TTS pronounces one number naturally
    text = re.sub(r"(?<=\d)[\s\u00a0\u202f](?=\d{3}\b)", "", text)
    for pat, repl in _ABBR_PATTERNS:
        text = pat.sub(repl, text)
    cleaned = voice_clean._clean_for_speech(text)
    polished = voice_clean._polish_tts_prosody(cleaned)
    if len(polished) > MAX_TTS_CHARS:
        cut = polished[:MAX_TTS_CHARS]
        dot = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"), cut.rfind("\n"))
        polished = cut[: dot + 1] if dot > 80 else cut.rstrip(" ,;:-") + "."
    return polished.strip()


def _get_warm_ipv4_connector(force_new: bool = False):
    import aiohttp

    loop = asyncio.get_running_loop()
    existing = _warm_connectors.get(loop)
    if existing is not None and not existing.closed and not force_new:
        return existing
    if existing is not None and not existing.closed:
        try:
            loop.create_task(existing.close())
        except Exception:
            pass
    conn = aiohttp.TCPConnector(
        family=socket.AF_INET,
        limit=6,
        keepalive_timeout=300.0,
        ttl_dns_cache=900,
    )
    _warm_connectors[loop] = conn
    return conn


async def _edge_inproc_mp3(speech_text: str, *, force_new_conn: bool = False) -> bytes:
    global _last_warm_at
    import edge_tts

    conn = _get_warm_ipv4_connector(force_new=force_new_conn)
    comm = edge_tts.Communicate(
        speech_text,
        DEFAULT_VOICE,
        rate=DEFAULT_RATE,
        connector=conn,
    )
    buf = bytearray()
    async for ch in comm.stream():
        if ch.get("type") == "audio" and ch.get("data"):
            buf.extend(ch["data"])
    if not buf or len(buf) > 4 * 1024 * 1024:
        raise RuntimeError("edge_empty")
    _last_warm_at = time.monotonic()
    return bytes(buf)


async def _edge_synthesize_mp3(speech_text: str) -> bytes:
    try:
        return await asyncio.wait_for(_edge_inproc_mp3(speech_text, force_new_conn=False), timeout=10.5)
    except Exception:
        return await asyncio.wait_for(_edge_inproc_mp3(speech_text, force_new_conn=True), timeout=10.5)


async def warmup() -> None:
    """Pre-warm the persistent IPv4 Edge TTS socket in the background so Live replies synthesize in ~0.75s."""
    global _last_warm_at
    if (time.monotonic() - _last_warm_at) < 210.0:
        return
    try:
        await _edge_inproc_mp3("Да.", force_new_conn=False)
    except Exception:
        pass


def schedule_warmup() -> None:
    """Fire-and-forget background warmup when owner opens chat or starts speaking."""
    global _warm_task
    if (time.monotonic() - _last_warm_at) < 210.0:
        return
    if _warm_task is not None and not _warm_task.done():
        return
    try:
        loop = asyncio.get_running_loop()
        _warm_task = loop.create_task(warmup())
    except Exception:
        pass


def _pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


async def _gemini_synthesize_wav(speech_text: str) -> tuple[bytes, str]:
    import config as _cfg

    key = str(os.environ.get("GEMINI_API_KEY", "") or getattr(_cfg, "GEMINI_API_KEY", "") or "").strip()
    if not key:
        raise RuntimeError("gemini_key_missing")
    proxy = str(os.environ.get("GEMINI_PROXY_URL", "") or getattr(_cfg, "GEMINI_PROXY_URL", "") or "").strip() or None
    payload = {
        "contents": [{"parts": [{"text": speech_text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": GEMINI_TTS_VOICE}}
            },
        },
    }
    last_err = "gemini_tts_failed"
    async with _real_httpx.AsyncClient(proxy=proxy, timeout=9.5) as client:
        for model in GEMINI_TTS_MODELS:
            try:
                r = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                    json=payload,
                )
                if r.status_code >= 400:
                    last_err = f"{model}_{r.status_code}"
                    continue
                data = r.json()
                inline = (
                    ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [{}]
                )[0].get("inlineData") or {}
                b64 = inline.get("data") or ""
                if not b64:
                    continue
                raw_audio = base64.b64decode(b64)
                mime = str(inline.get("mimeType") or "").lower()
                if raw_audio[:4] == b"RIFF" or "wav" in mime:
                    return raw_audio, "audio/wav"
                rate_m = re.search(r"rate=(\d+)", mime)
                rate = int(rate_m.group(1)) if rate_m else 24000
                return _pcm16_to_wav(raw_audio, sample_rate=rate), "audio/wav"
            except Exception as exc:
                last_err = type(exc).__name__
    raise RuntimeError(last_err)


async def synthesize_mp3_b64(raw_text: Any) -> dict[str, Any]:
    speech_text = prepare_live_speech_text(raw_text)
    if not speech_text:
        return {"ok": False, "error": "empty_text"}

    try:
        await asyncio.wait_for(_tts_sem.acquire(), timeout=5.0)
    except asyncio.TimeoutError:
        return {"ok": False, "error": "tts_busy"}

    audio_bytes = b""
    mime = "audio/mpeg"
    try:
        try:
            audio_bytes = await _edge_synthesize_mp3(speech_text)
            mime = "audio/mpeg"
        except Exception as edge_exc:
            logger.info("edge_live_tts fallback to gemini (%s)", type(edge_exc).__name__)
            audio_bytes, mime = await _gemini_synthesize_wav(speech_text)
    except Exception as exc:
        logger.warning("maya_live_tts failed (%s)", type(exc).__name__)
        return {"ok": False, "error": "tts_unavailable"}
    finally:
        _tts_sem.release()

    if not audio_bytes:
        return {"ok": False, "error": "tts_empty"}

    return {
        "ok": True,
        "mime": mime,
        "audio_b64": base64.b64encode(audio_bytes).decode("ascii"),
    }


def _worker_main() -> None:
    import edge_tts

    raw = sys.stdin.buffer.read(MAX_TTS_CHARS * 6 + 64).decode("utf-8", errors="ignore").strip()
    if not raw:
        sys.exit(1)

    orig_gai = socket.getaddrinfo
    socket.getaddrinfo = lambda h, p, f=0, *a, **kw: orig_gai(h, p, socket.AF_INET, *a, **kw)

    async def _run() -> bytes:
        comm = edge_tts.Communicate(raw, DEFAULT_VOICE, rate=DEFAULT_RATE)
        buf = bytearray()
        async for ch in comm.stream():
            if ch.get("type") == "audio" and ch.get("data"):
                buf.extend(ch["data"])
        return bytes(buf)

    mp3 = asyncio.run(_run())
    if not mp3:
        sys.exit(2)
    sys.stdout.buffer.write(mp3)
    sys.stdout.buffer.flush()


if __name__ == "__main__" and sys.argv[1:] == ["--speak"]:
    _worker_main()
