import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import requests
from fastapi.testclient import TestClient
from openai import NotFoundError
from streamlit.testing.v1 import AppTest

from src.api import chat_history
from src.agent import issue_logging


class IssueLoggingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.log_path = Path(cls.temp_dir.name) / "issue.log"
        cls.path_patch = patch.object(issue_logging, "ISSUE_LOG_PATH", cls.log_path)
        cls.path_patch.start()
        cls.history_patch = patch.object(
            chat_history, "DATABASE_PATH", Path(cls.temp_dir.name) / "chat_history.sqlite3"
        )
        cls.history_patch.start()
        cls.logger = logging.getLogger("lets_talk.issues")
        for handler in cls.logger.handlers[:]:
            cls.logger.removeHandler(handler)
            handler.close()
        from src.api import conn as api
        cls.api = api

    @classmethod
    def tearDownClass(cls):
        for handler in cls.logger.handlers[:]:
            cls.logger.removeHandler(handler)
            handler.close()
        cls.path_patch.stop()
        cls.history_patch.stop()
        cls.temp_dir.cleanup()

    def test_api_logs_provider_failure_without_request_content(self):
        response = httpx.Response(404, request=httpx.Request("POST", "https://example.test"))
        error = NotFoundError("sensitive provider detail", response=response, body=None)
        engine = unittest.mock.Mock()
        engine.model = "test-model"
        engine.query.side_effect = error
        with patch.object(self.api, "get_engine", return_value=engine):
            with TestClient(self.api.app) as client:
                result = client.post("/query", json={"question": "private question"})
        self.assertEqual(result.status_code, 503)
        self.assertIn("sensitive provider detail", result.json()["detail"])
        log = self.log_path.read_text(encoding="utf-8")
        self.assertIn("LLM API returned HTTP 404", log)
        self.assertIn("API request returned HTTP 503", log)
        self.assertNotIn("private question", log)
        self.assertNotIn("sensitive provider detail", log)

    def test_api_writes_query_log_to_configured_path(self):
        log_path = Path(self.temp_dir.name) / "query_log.jsonl"
        engine = unittest.mock.Mock()
        engine.model = "test-model"
        engine.query.return_value = {
            "answer": "Test answer", "sources": [], "ok": True, "confidence": 0.9,
        }
        with patch.object(self.api, "get_engine", return_value=engine), \
             patch.object(self.api, "LOG_FILE", log_path), \
             patch.object(self.api, "queue_for_review"):
            with TestClient(self.api.app) as client:
                result = client.post("/query", json={"question": "Test question"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(json.loads(log_path.read_text(encoding="utf-8"))["question"], "Test question")

    def test_chatbot_logs_http_failure_without_response_details(self):
        response = requests.Response()
        response.status_code = 503
        response.url = "http://localhost:8000/query"
        response._content = b'{"detail":"sensitive provider detail"}'
        app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "src" / "frontend" / "index.py")
        ).run()
        with patch("requests.post", return_value=response):
            app.chat_input[0].set_value("private question").run()
        self.assertFalse(app.exception)
        self.assertIn("sensitive provider detail", app.error[0].value)
        log = self.log_path.read_text(encoding="utf-8")
        self.assertIn("Chatbot API request returned HTTP 503", log)
        self.assertNotIn("private question", log)
        self.assertNotIn("sensitive provider detail", log)


if __name__ == "__main__":
    unittest.main()
