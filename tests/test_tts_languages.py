import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from src.api.tts_service import LANGUAGE_VOICES, detect_language, resolve_voice


class LanguageDetectionTests(unittest.TestCase):
    def test_detects_the_five_supported_languages(self):
        cases = {
            "en": "Here is your study plan for this week, with three review sessions.",
            "vi": "Đây là kế hoạch học tập của bạn trong tuần này, với ba buổi ôn tập.",
            "fr": "Voici votre plan d'étude pour cette semaine, avec trois séances de révision.",
            "ja": "今週の学習計画です。復習のセッションが三回あります。",
            "zh": "这是你本周的学习计划，包括三次复习课程。",
        }
        for expected, text in cases.items():
            with self.subTest(language=expected):
                self.assertEqual(detect_language(text), expected)

    def test_other_languages_fall_back_to_english(self):
        for text in ("Hier ist dein Lernplan für diese Woche.", "이번 주 학습 계획입니다.", "", "12345"):
            with self.subTest(text=text):
                self.assertEqual(detect_language(text), "en")

    def test_resolve_voice_accepts_only_supported_languages(self):
        self.assertEqual(resolve_voice("auto", "Bonjour, voici la réponse et les étapes."), LANGUAGE_VOICES["fr"])
        self.assertEqual(resolve_voice("ja", "anything"), "ja-JP-NanamiNeural")
        self.assertEqual(resolve_voice("en-GB-SoniaNeural", "Hi"), "en-GB-SoniaNeural")
        for voice in ("de-DE-KatjaNeural", "es-ES-ElviraNeural", "ko", "klingon"):
            with self.subTest(voice=voice):
                with self.assertRaises(ValueError):
                    resolve_voice(voice, "Hello")


class TTSLanguageAPITests(unittest.TestCase):
    def setUp(self):
        from src.api.conn import app

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch("src.api.tts_service.CACHE_DIR", Path(tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(app)

    def _provider(self):
        async def audio(*args):
            yield b"audio"

        provider = Mock()
        provider.media_type.return_value = "audio/mpeg"
        provider.stream.side_effect = audio
        return provider

    def test_auto_voice_matches_answer_language(self):
        provider = self._provider()
        with patch("src.api.conn.get_tts_provider", return_value=provider):
            response = self.client.post("/tts", json={"text": "这是你本周的学习计划。"})
        self.assertEqual(response.status_code, 200)
        provider.stream.assert_called_once_with("这是你本周的学习计划。", "zh-CN-XiaoxiaoNeural", 0.9)

    def test_unsupported_voice_is_rejected(self):
        provider = self._provider()
        with patch("src.api.conn.get_tts_provider", return_value=provider):
            response = self.client.post("/tts", json={"text": "Hallo", "voice": "de-DE-KatjaNeural"})
        self.assertEqual(response.status_code, 422)
        provider.stream.assert_not_called()

    def test_unsupported_language_question_lists_five_languages(self):
        from src.agent.rag.edge_cases import short_circuit_question

        result = short_circuit_question("Can you speak Spanish?")
        self.assertIsNotNone(result)
        self.assertIn("can't speak Spanish", result["answer"])
        self.assertIn("English (default), Vietnamese, French, Japanese, and Chinese", result["answer"])


if __name__ == "__main__":
    unittest.main()
