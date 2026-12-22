import runpy
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.api import chat_history
from src.agent import issue_logging, settings


ROOT = Path(__file__).resolve().parents[1]


class ProjectStructureTests(unittest.TestCase):
    def test_imports_keep_project_data_paths(self):
        self.assertEqual(settings.BASE_DIR, ROOT)
        self.assertEqual(settings.PROMPTS_DIR, ROOT / "data" / "prompts")
        self.assertEqual(chat_history.DATABASE_PATH, ROOT / "data" / "chat_history.sqlite3")
        self.assertEqual(issue_logging.ISSUE_LOG_PATH, ROOT / "issue.log")

    def test_api_query_log_is_under_data(self):
        from src.api.conn import LOG_FILE

        self.assertEqual(LOG_FILE, ROOT / "data" / "query_log.jsonl")

    def test_main_starts_api_and_frontend(self):
        with patch.dict("os.environ", {"LLM_API_BASE_URL": "http://example.test", "LLM_MODEL": "test"}), \
             patch("dotenv.load_dotenv"), \
             patch("src.agent.issue_logging.get_issue_logger", return_value=Mock()), \
             patch("threading.Thread") as thread, \
             patch("urllib.request.urlopen"), \
             patch("time.sleep", side_effect=[None, KeyboardInterrupt]), \
             patch("webbrowser.open") as browser, \
             patch("subprocess.run", return_value=Mock(returncode=0)) as run, \
             patch("builtins.print"):
            launcher = runpy.run_path(str(ROOT / "main.py"), run_name="__main__")
            self.assertEqual(thread.call_count, 2)
            for call in thread.call_args_list:
                call.kwargs["target"]()

        self.assertEqual(run.call_args_list[0].args[0][:4], [
            sys.executable, "-m", "uvicorn", "src.api.conn:app",
        ])
        self.assertEqual(run.call_args_list[1].args[0][:5], [
            sys.executable, "-m", "streamlit", "run",
            str(ROOT / "src" / "frontend" / "index.py"),
        ])
        browser.assert_called_once_with("http://localhost:8501")


if __name__ == "__main__":
    unittest.main()
