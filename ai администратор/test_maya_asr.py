"""Unit tests for maya_asr: PCM/WAV decoding, 60s support, barbershop entity
reranking & polishing, neural recognition path, silence detection, and offline fallback.
"""
import asyncio
import base64
import io
import unittest
import wave
from unittest.mock import AsyncMock, patch

import maya_asr


class MayaAsrTests(unittest.IsolatedAsyncioTestCase):
    def test_polish_transcript_fixes_salon_names_and_preserves_dates(self):
        self.assertEqual(
            maya_asr.polish_transcript("мая покажи выручку в вай клиентс за неделю"),
            "Майя покажи выручку в YClients за неделю",
        )
        self.assertEqual(
            maya_asr.polish_transcript("запиши меня к алексею дарье завтра в 15 мая"),
            "Запиши меня к Алексею Дарме завтра в 15 мая",
        )
        self.assertEqual(
            maya_asr.polish_transcript("сколько клиентов у стаса мосино и черсинова"),
            "Сколько клиентов у Стаса Мосина и Чурсинова",
        )
        self.assertEqual(
            maya_asr.polish_transcript("перенеси к киянскому или третьякову"),
            "Перенеси к Киянскому или Третьякову",
        )

    def test_pick_best_hypothesis_boosts_barbershop_entities(self):
        google_resp = {
            "alternative": [
                {"transcript": "запиши меня завтра к дарье на стрижку", "confidence": 0.86},
                {"transcript": "запиши меня завтра к дарме на стрижку", "confidence": 0.81},
            ]
        }
        self.assertEqual(
            maya_asr.pick_best_hypothesis(google_resp),
            "Запиши меня завтра к Дарме на стрижку",
        )

    def test_decode_accepts_short_utterance_60s_and_wav(self):
        # 0.15s short answer ("Да") = 4800 bytes PCM
        short_pcm = b"\x10\x00" * 2400
        self.assertEqual(maya_asr.decode(base64.b64encode(short_pcm).decode()), short_pcm)

        # 45s long dictation (> old 20s limit) = 1_440_000 bytes PCM
        long_pcm = b"\x01\x00" * (45 * 16000)
        self.assertEqual(len(maya_asr.decode(base64.b64encode(long_pcm).decode())), len(long_pcm))

        # WAV container wrapping 16 kHz mono 16-bit PCM
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(short_pcm)
        wav_b64 = "data:audio/wav;base64," + base64.b64encode(buf.getvalue()).decode()
        self.assertEqual(maya_asr.decode(wav_b64), short_pcm)

    async def test_recognize_uses_neural_and_falls_back_to_vosk_on_network_error(self):
        pcm_b64 = base64.b64encode(b"\x10\x00" * 4000).decode()
        with patch.object(maya_asr, "_recognize_google_neural_sync", return_value="Покажи выручку за неделю"):
            res = await maya_asr.recognize(pcm_b64, uid=101)
        self.assertEqual(res, {"transcript": "Покажи выручку за неделю"})

        with patch.object(maya_asr, "_recognize_google_neural_sync", side_effect=OSError("offline")), patch.object(
            maya_asr, "_recognize_vosk_offline", AsyncMock(return_value="Свободные окна завтра")
        ):
            res_fb = await maya_asr.recognize(pcm_b64, uid=102)
        self.assertEqual(res_fb, {"transcript": "Свободные окна завтра"})

        with patch.object(maya_asr, "_recognize_google_neural_sync", side_effect=maya_asr._NoSpeechDetected()):
            res_empty = await maya_asr.recognize(pcm_b64, uid=103)
        self.assertEqual(res_empty["error"], "no_speech")


if __name__ == "__main__":
    unittest.main()
