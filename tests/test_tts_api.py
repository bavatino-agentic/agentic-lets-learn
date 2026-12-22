import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from edge_tts.exceptions import NoAudioReceived
from fastapi.testclient import TestClient

from src.api.tts_service import LocalTTSProvider


class TTSCacheTests(unittest.TestCase):
    def test_cache_path_is_in_project_data_from_another_working_directory(self):
        project_dir = Path(__file__).resolve().parents[1]
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(project_dir)
        with tempfile.TemporaryDirectory() as working_dir:
            result = subprocess.run(
                [sys.executable, "-c", "from src.api.tts_service import CACHE_DIR; print(CACHE_DIR)"],
                cwd=working_dir,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(Path(result.stdout.strip()), project_dir / "data" / "tts_cache")
            self.assertFalse((Path(working_dir) / "tts_cache").exists())


class TTSAPITests(unittest.TestCase):
    def setUp(self):
        from src.api.conn import app

        self.client = TestClient(app)

    def test_synthesizes_cleaned_text_with_selected_voice_and_speed(self):
        async def audio(*args):
            yield b"first"
            yield b"second"

        provider = Mock()
        provider.media_type.return_value = "audio/mpeg"
        provider.stream.side_effect = audio
        with patch("src.api.conn.get_tts_provider", return_value=provider):
            response = self.client.post(
                "/tts",
                json={"text": "**Hello** [world](https://example.com)", "voice": "vi-VN-HoaiMyNeural", "speed": 1.25},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "audio/mpeg")
        self.assertEqual(response.content, b"firstsecond")
        provider.stream.assert_called_once_with("Hello world", "vi-VN-HoaiMyNeural", 1.25)

    def test_rejects_empty_text_and_invalid_speed(self):
        for payload in (
            {"text": "  "},
            {"text": "***"},
            {"text": "Hello", "speed": 0.4},
            {"text": "Hello", "speed": 2.1},
        ):
            with self.subTest(payload=payload):
                self.assertEqual(self.client.post("/tts", json=payload).status_code, 422)

    def test_uses_default_voice_and_speed(self):
        async def audio(*args):
            yield b"audio"

        provider = Mock()
        provider.media_type.return_value = "audio/mpeg"
        provider.stream.side_effect = audio
        with patch("src.api.conn.get_tts_provider", return_value=provider):
            response = self.client.post("/tts", json={"text": "Hello"})
        self.assertEqual(response.status_code, 200)
        provider.stream.assert_called_once_with("Hello", "en-US-AriaNeural", 1.0)

    def test_reports_provider_failure_before_streaming(self):
        async def failed_audio(*args):
            raise NoAudioReceived("provider failure")
            yield b""

        provider = Mock()
        provider.stream.side_effect = failed_audio
        with patch("src.api.conn.get_tts_provider", return_value=provider):
            response = self.client.post("/tts", json={"text": "Hello"})
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["detail"], "The TTS service is unavailable.")

    def test_reports_unimplemented_local_backend(self):
        with patch("src.api.conn.get_tts_provider", return_value=LocalTTSProvider()):
            response = self.client.post("/tts", json={"text": "Hello"})
        self.assertEqual(response.status_code, 503)

    def test_reports_empty_audio(self):
        async def empty_audio(*args):
            if False:
                yield b""

        provider = Mock()
        provider.stream.side_effect = empty_audio
        with patch("src.api.conn.get_tts_provider", return_value=provider):
            response = self.client.post("/tts", json={"text": "Hello"})
        self.assertEqual(response.status_code, 502)


if __name__ == "__main__":
    unittest.main()
