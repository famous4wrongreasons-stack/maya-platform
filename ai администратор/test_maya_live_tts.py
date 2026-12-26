"""Unit tests for maya_live_tts: number/abbreviation speech normalization,
MP3 base64 payload encoding, and graceful fallback on empty/unavailable TTS.
"""
import base64
import unittest
from unittest.mock import AsyncMock, patch

import maya_live_tts


class MayaLiveTtsTests(unittest.IsolatedAsyncioTestCase):
    def test_prepare_live_speech_text_expands_salon_metrics_and_numbers(self):
        spoken = maya_live_tts.prepare_live_speech_text(
            "MAYA CEO · Выручка 48 500 ₽ · 19 виз. · Загрузка 74% (+5.2 п. п.) в YCLIENTS"
        )
        self.assertIn("48500 рублей", spoken)
        self.assertIn("19 визитов", spoken)
        self.assertIn("74 процентов", spoken)
        self.assertIn("процентных пункта", spoken)
        self.assertIn("Уай Клиентс", spoken)

    async def test_synthesize_mp3_b64_encodes_audio_and_handles_errors(self):
        self.assertEqual((await maya_live_tts.synthesize_mp3_b64("   "))["error"], "empty_text")

        fake_mp3 = b"ID3\x04\x00\x00" + b"\x11" * 64
        with patch.object(maya_live_tts, "_edge_synthesize_mp3", AsyncMock(return_value=fake_mp3)):
            res = await maya_live_tts.synthesize_mp3_b64("Привет, Стас!")
        self.assertTrue(res["ok"])
        self.assertEqual(res["mime"], "audio/mpeg")
        self.assertEqual(base64.b64decode(res["audio_b64"]), fake_mp3)

        with patch.object(maya_live_tts, "_edge_synthesize_mp3", AsyncMock(side_effect=RuntimeError("offline"))):
            err = await maya_live_tts.synthesize_mp3_b64("Привет, Стас!")
        self.assertFalse(err["ok"])
        self.assertEqual(err["error"], "tts_unavailable")


if __name__ == "__main__":
    unittest.main()
