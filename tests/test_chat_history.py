import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from streamlit.testing.v1 import AppTest

from src.api import chat_history


class ChatHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path_patch = patch.object(
            chat_history, "DATABASE_PATH", Path(self.temp_dir.name) / "history.sqlite3"
        )
        self.path_patch.start()
        self.logger_patch = patch("src.agent.issue_logging.get_issue_logger", return_value=Mock())
        self.logger_patch.start()
        self.addCleanup(self.temp_dir.cleanup)
        self.addCleanup(self.path_patch.stop)
        self.addCleanup(self.logger_patch.stop)
        self.app_path = str(Path(__file__).resolve().parents[1] / "src" / "frontend" / "index.py")

    def test_create_search_reopen_and_persist_conversations(self):
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps({
            "answer": "Test answer", "sources": ["billing"],
            "confidence": 0.8, "latency_ms": 10, "ok": True,
        }).encode()
        app = AppTest.from_file(self.app_path).run()
        self.assertIn("No chats yet.", app.caption[0].value)
        with patch("requests.post", return_value=response):
            app.chat_input[0].set_value("First question").run()
            app.button(key="new_chat").click().run()
            app.chat_input[0].set_value("Second question").run()
        self.assertFalse(app.exception)
        chats = chat_history.list_chats()
        self.assertEqual(len(chats), 2)
        first = next(chat for chat in chats if chat["title"] == "First question")
        self.assertEqual(chat_history.load_messages(first["id"])[1]["meta"]["sources"], ["billing"])

        app.text_input[0].set_value("first").run()
        self.assertEqual(len([b for b in app.button if b.key.startswith("history_")]), 1)
        app.button(key=f'history_{first["id"]}').click().run()
        self.assertEqual(app.session_state.messages[0]["content"], "First question")
        self.assertEqual(app.session_state.messages[1]["content"], "Test answer")

        fresh_app = AppTest.from_file(self.app_path).run()
        self.assertEqual(len([b for b in fresh_app.button if b.key.startswith("history_")]), 2)

    def test_storage_failure_is_visible_and_request_is_not_sent(self):
        app = AppTest.from_file(self.app_path).run()
        with patch.object(chat_history, "create_chat", side_effect=sqlite3.OperationalError("disk")), \
             patch("requests.post") as post:
            app.chat_input[0].set_value("First question").run()
        self.assertIn("Unable to access chat history", app.error[0].value)
        post.assert_not_called()

    def test_suggestion_uses_its_document_category(self):
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps({
            "answer": "Product overview", "sources": ["product_overview"],
            "confidence": 0.85, "latency_ms": 10, "ok": True,
        }).encode()
        app = AppTest.from_file(self.app_path).run()

        with patch("requests.post", return_value=response) as post:
            app.button(key="sug_0").click().run()

        self.assertFalse(app.exception)
        self.assertEqual(post.call_args.kwargs["json"]["category"], "product")
        self.assertIn("Let's Talk", post.call_args.kwargs["json"]["question"])


if __name__ == "__main__":
    unittest.main()
