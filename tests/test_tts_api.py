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

        self.cache_temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.cache_temp.cleanup)
        self.cache_dir = Path(self.cache_temp.name)
        patcher = patch("src.api.tts_service.CACHE_DIR", self.cache_dir)
        patcher.start()
        self.addCleanup(patcher.stop)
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
        provider.stream.assert_called_once_with("Hello", "en-US-AriaNeural", 0.9)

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

    def test_caches_completed_audio_and_serves_repeat_from_disk(self):
        async def audio(*args):
            yield b"first-"
            yield b"second"

        provider = Mock()
        provider.media_type.return_value = "audio/mpeg"
        provider.stream.side_effect = audio
        with patch("src.api.conn.get_tts_provider", return_value=provider):
            first = self.client.post("/tts", json={"text": "Cache this line"})
            second = self.client.post("/tts", json={"text": "Cache this line"})

        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.headers.get("x-tts-cache"), "MISS")
        self.assertEqual(first.content, b"first-second")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.headers.get("x-tts-cache"), "HIT")
        self.assertEqual(second.content, b"first-second")
        self.assertEqual(provider.stream.call_count, 1)
        cached_files = list(self.cache_dir.glob("*.mp3"))
        self.assertEqual(len(cached_files), 1)
        self.assertEqual(cached_files[0].read_bytes(), b"first-second")

    def test_does_not_cache_mid_stream_failure(self):
        async def broken_audio(*args):
            yield b"partial"
            raise NoAudioReceived("mid-stream failure")

        provider = Mock()
        provider.media_type.return_value = "audio/mpeg"
        provider.stream.side_effect = broken_audio
        with patch("src.api.conn.get_tts_provider", return_value=provider):
            with self.assertRaises(NoAudioReceived):
                self.client.post("/tts", json={"text": "Broken stream"})

        self.assertEqual(list(self.cache_dir.glob("*.mp3")), [])
        self.assertEqual(list(self.cache_dir.glob("*.tmp")), [])

    def test_prunes_least_recently_used_entries_when_over_limit(self):
        import time
        from src.api.tts_service import save_cache_bytes, touch_cache_entry

        p1 = self.cache_dir / "one.mp3"
        p2 = self.cache_dir / "two.mp3"
        p3 = self.cache_dir / "three.mp3"
        self.assertTrue(save_cache_bytes(p1, b"1" * 10, max_bytes=100, max_files=2))
        time.sleep(0.02)
        self.assertTrue(save_cache_bytes(p2, b"2" * 10, max_bytes=100, max_files=2))
        time.sleep(0.02)
        touch_cache_entry(p1)
        time.sleep(0.02)
        self.assertTrue(save_cache_bytes(p3, b"3" * 10, max_bytes=100, max_files=2))
        self.assertTrue(p1.exists())
        self.assertFalse(p2.exists())
        self.assertTrue(p3.exists())

        p4 = self.cache_dir / "four.mp3"
        time.sleep(0.02)
        self.assertTrue(save_cache_bytes(p4, b"4" * 15, max_bytes=20, max_files=10))
        self.assertFalse(p1.exists())
        self.assertFalse(p3.exists())
        self.assertTrue(p4.exists())

        p_huge = self.cache_dir / "huge.mp3"
        self.assertFalse(save_cache_bytes(p_huge, b"x" * 25, max_bytes=20, max_files=10))
        self.assertFalse(p_huge.exists())


class ChatTTSHelperTests(unittest.TestCase):
    def test_split_answer_and_sources_extracts_sources_and_cleans_speech(self):
        from src.frontend.components.chat import split_answer_and_sources

        source_links = {
            "DOCUMENT 01": {
                "filename": "doc01.pdf",
                "record_key": "DOCUMENT 01",
                "url": "/datasets/imports/imp-01/file",
            }
        }
        answer = (
            "Price is $10 today.\n"
            "- **Operations**: Wants capacity.\n\n"
            "Source: [DOCUMENT 01 | Overview], legacy_note"
        )
        body_md, source_items, speakable = split_answer_and_sources(answer, source_links)

        self.assertNotIn("Source:", body_md)
        self.assertIn(r"\$10", body_md)
        self.assertEqual(
            source_items,
            [
                {
                    "label": "DOCUMENT 01",
                    "url": "http://localhost:8000/datasets/imports/imp-01/file",
                },
                {"label": "legacy_note", "url": ""},
            ],
        )
        self.assertEqual(speakable, "Price is $10 today. Operations: Wants capacity.")
        self.assertNotIn("Source:", speakable)

    def test_split_answer_and_sources_handles_answer_without_source(self):
        from src.frontend.components.chat import split_answer_and_sources

        body_md, source_items, speakable = split_answer_and_sources(
            "Simple answer without citations."
        )
        self.assertEqual(body_md, "Simple answer without citations.")
        self.assertEqual(source_items, [])
        self.assertEqual(speakable, "Simple answer without citations.")

    def test_prepare_tts_text_cleans_markdown_and_truncates(self):
        from src.frontend.components.chat import prepare_tts_text

        raw = (
            "Intro [Docs](https://example.com) and `code`.\n"
            "```python\nprint('hi')\n```\n"
            "- First item\n"
            "+ Second item"
        )
        self.assertEqual(
            prepare_tts_text(raw),
            "Intro Docs and code. Code block omitted. First item. Second item",
        )

        long_text = ("Sentence one. " * 400).strip()
        truncated = prepare_tts_text(long_text, max_length=5000)
        self.assertLessEqual(len(truncated), 5000)
        self.assertTrue(truncated.endswith("."))

    def test_prepare_tts_text_excludes_transition_and_assumption_framing(self):
        from src.frontend.components.chat import prepare_tts_text

        northstar = (
            "Key points to remember about NorthStar Retail Group for your discussion "
            "with the sponsor include:\n\n"
            "* **Leadership and Culture:** Pragmatic and operations-focused.\n"
            "* **Stakeholder Dynamics:**\n"
            "  * **Finance:** Wants facts separated from assumptions.\n"
            "  * **Operations:** Wants more capacity.\n\n"
            "Note: This assumes no vendor delays."
        )
        spoken = prepare_tts_text(northstar)
        self.assertNotIn("Key points to remember", spoken)
        self.assertNotIn("Note:", spoken)
        self.assertIn("Leadership and Culture: Pragmatic and operations-focused.", spoken)
        self.assertIn("Stakeholder Dynamics:", spoken)
        self.assertIn("Finance: Wants facts separated from assumptions.", spoken)
        self.assertIn("Operations: Wants more capacity.", spoken)

        passage_lead = (
            'Here is the passage for "The Polar Bear":\n'
            "- Lives in the Arctic.\n"
            "- Swims well."
        )
        self.assertEqual(
            prepare_tts_text(passage_lead),
            "Lives in the Arctic. Swims well.",
        )

        assuming_lead = (
            "Assuming you mean NorthStar, here are the facts:\n\n"
            "NorthStar was founded in 2011.\n\n"
            "Let me know if you need anything else."
        )
        self.assertEqual(
            prepare_tts_text(assuming_lead),
            "NorthStar was founded in 2011.",
        )

        single_reply = "You're welcome! Let me know if you need anything else."
        self.assertEqual(prepare_tts_text(single_reply), single_reply)

    def test_build_answer_footer_html_is_single_line_and_escaped(self):
        from src.frontend.components.chat import build_answer_footer_html

        html = build_answer_footer_html(
            [
                {"label": "DOC <1>", "url": "http://localhost:8000/doc?a=1&b=2"},
                {"label": "plain", "url": ""},
            ],
            'Say "hello" & <goodbye>',
        )
        self.assertNotIn("\n", html)
        self.assertIn("answer-footer-row", html)
        self.assertIn("DOC &lt;1&gt;", html)
        self.assertIn("http://localhost:8000/doc?a=1&amp;b=2", html)
        self.assertIn("<span>plain</span>", html)
        self.assertIn("tts-controls", html)
        self.assertIn("tts-play-btn", html)
        self.assertIn("tts-rewind-btn", html)
        self.assertIn("tts-forward-btn", html)
        self.assertIn("tts-stop-btn", html)
        self.assertIn("tts-speed-btn", html)
        self.assertIn(">0.9x</button>", html)
        self.assertIn('aria-label="Voice speed 0.9x"', html)
        self.assertLess(html.index("tts-speed-btn"), html.index("tts-rewind-btn"))
        self.assertLess(html.index("tts-rewind-btn"), html.index("tts-forward-btn"))
        self.assertLess(html.index("tts-forward-btn"), html.index("tts-stop-btn"))
        self.assertLess(html.index("tts-stop-btn"), html.index("tts-play-btn"))
        self.assertIn(
            'data-tts-text="Say &quot;hello&quot; &amp; &lt;goodbye&gt;"',
            html,
        )

        no_tts_html = build_answer_footer_html([{"label": "DOC 1", "url": ""}], "")
        self.assertIn("answer-source-line", no_tts_html)
        self.assertNotIn("tts-play-btn", no_tts_html)

        self.assertEqual(build_answer_footer_html([], ""), "")

    def test_build_answer_footer_html_shows_no_information_source_when_requested(self):
        from src.frontend.components.chat import build_answer_footer_html

        fallback_html = build_answer_footer_html(
            [],
            "I don't have enough information to answer that.",
            empty_source_label="no_information",
        )
        self.assertNotIn("\n", fallback_html)
        self.assertIn(
            "<em>Source: <span>no_information</span></em>", fallback_html
        )
        self.assertIn("tts-play-btn", fallback_html)

        plain_html = build_answer_footer_html([], "Hello")
        self.assertIn("answer-source-line--empty", plain_html)
        self.assertNotIn("no_information", plain_html)

        underscore_html = build_answer_footer_html(
            [], "Hello!", empty_source_label="__"
        )
        self.assertNotIn("\n", underscore_html)
        self.assertIn("<em>Source: <span>__</span></em>", underscore_html)
        self.assertIn("tts-play-btn", underscore_html)

    def test_build_user_question_html_is_single_line_and_escaped(self):
        from src.frontend.components.chat import build_user_question_html

        raw = 'Can you explain "A" & <B>?\r\nLine 2'
        html = build_user_question_html(raw)
        self.assertNotIn("\n", html)
        self.assertNotIn("\r", html)
        self.assertIn("user-question-block", html)
        self.assertIn(
            '<div class="user-question">Can you explain &quot;A&quot; &amp; &lt;B&gt;?&#10;Line 2</div>',
            html,
        )
        self.assertIn("user-reuse-btn", html)
        self.assertIn(
            'data-reuse-question="Can you explain &quot;A&quot; &amp; &lt;B&gt;?&#10;Line 2"',
            html,
        )


class LanguageAbilityEdgeCaseTests(unittest.TestCase):
    def test_supported_languages_return_fast_path_yes(self):
        from src.agent.rag.edge_cases import short_circuit_question
        from src.frontend.components.chat import split_answer_and_sources

        for prompt, expected in (
            ("Can you speak Vietnamese?", "Yes, I can speak Vietnamese!"),
            ("Can you speak French?", "Yes, I can speak French!"),
            ("Do you speak Japanese?", "Yes, I can speak Japanese!"),
            ("Can you speak Mandarin?", "Yes, I can speak Chinese!"),
        ):
            with self.subTest(prompt=prompt):
                result = short_circuit_question(prompt)
                self.assertIsNotNone(result)
                self.assertTrue(result["fast_path"])
                self.assertEqual(result["sources"], ["text_to_speech"])
                self.assertIn(expected, result["answer"])
                self.assertIn("Source: text_to_speech", result["answer"])
                _, sources, speakable = split_answer_and_sources(result["answer"])
                self.assertEqual(sources, [{"label": "text_to_speech", "url": ""}])
                self.assertNotIn("Source:", speakable)

    def test_unsupported_languages_explain_not_learned_yet(self):
        from src.agent.rag.edge_cases import short_circuit_question

        for prompt, language in (
            ("Can you speak Klingon?", "Klingon"),
            ("Can you speak Latin?", "Latin"),
            ("Could you speak Esperanto please?", "Esperanto"),
        ):
            with self.subTest(prompt=prompt):
                result = short_circuit_question(prompt)
                self.assertIsNotNone(result)
                self.assertTrue(result["fast_path"])
                self.assertEqual(result["sources"], ["text_to_speech"])
                self.assertIn(f"can't speak {language}", result["answer"])
                self.assertIn("learn it and update later", result["answer"])
                self.assertIn("Source: text_to_speech", result["answer"])

    def test_non_language_speak_questions_are_not_intercepted(self):
        from src.agent.rag.edge_cases import short_circuit_question

        for prompt in (
            "Can you speak faster?",
            "Can you speak about NorthStar?",
            "Can you speak to me?",
        ):
            with self.subTest(prompt=prompt):
                self.assertIsNone(short_circuit_question(prompt))


if __name__ == "__main__":
    unittest.main()
