"""
main.py — Single entry point
Starts the FastAPI backend and Streamlit frontend together.
Usage: python main.py
"""

import subprocess
import sys
import time
import os
import threading
import webbrowser
from pathlib import Path

try:
    from dotenv import load_dotenv
except ModuleNotFoundError as exc:
    if exc.name != "dotenv":
        raise

    project_dir = Path(__file__).resolve().parent
    venv_python = project_dir / ".genai_venv" / (
        "Scripts/python.exe" if os.name == "nt" else "bin/python"
    )
    current_python = Path(sys.executable).resolve()

    if venv_python.exists() and current_python != venv_python.resolve():
        print(f"Switching to project virtual environment: {venv_python}", flush=True)
        result = subprocess.run(
            [str(venv_python), str(Path(__file__).resolve()), *sys.argv[1:]]
        )
        sys.exit(result.returncode)

    print(
        "ERROR: Missing dependency 'python-dotenv'. "
        "Install the project dependencies with:\n"
        f'  "{venv_python}" -m pip install -r "{project_dir / "requirements.txt"}"'
    )
    sys.exit(1)

from src.agent.issue_logging import get_issue_logger

issue_logger = get_issue_logger()

# ── Load environment variables from .env ──────────────────────────────────────
project_dir = Path(__file__).resolve().parent
load_dotenv(project_dir / ".env")

# ── Check LLM configuration ───────────────────────────────────────────────────
llm_base_url = os.environ.get("LLM_API_BASE_URL")
llm_model = os.environ.get("LLM_MODEL")
if not llm_base_url or not llm_model:
    issue_logger.error("Launcher configuration is incomplete: LLM_API_BASE_URL or LLM_MODEL missing")
    print(
        "\nERROR: LLM API configuration is incomplete."
        + "Set LLM_API_BASE_URL and LLM_MODEL in .env:"
        + "  LLM_API_BASE_URL=https://your-provider.example/v1"
        + "  LLM_API_KEY=your_api_key_here"
        + "  LLM_MODEL=your-model-name"
    )
    sys.exit(1)

# ── Configuration ─────────────────────────────────────────────────────────────
API_PORT       = 8000
STREAMLIT_PORT = 8501
API_URL        = f"http://localhost:{API_PORT}"
FRONTEND_URL   = f"http://localhost:{STREAMLIT_PORT}"

print("\n" +"=" * 55)
print("  Let's Learn - Agentic Learning Platform")
print("=" * 55 + "\n")

def run_api():
    """Start the FastAPI backend."""
    result = subprocess.run([
        sys.executable, "-m", "uvicorn",
        "src.api.conn:app",
        "--host", "0.0.0.0",
        "--port", str(API_PORT),
        "--log-level", "warning",  # quiet — only show warnings+
    ])
    if result.returncode:
        issue_logger.error("API server exited with status %s", result.returncode)


def run_streamlit():
    """Start the Streamlit frontend."""
    result = subprocess.run([
        sys.executable, "-m", "streamlit", "run",
        str(Path(__file__).resolve().parent / "src" / "frontend" / "index.py"),
        "--server.port", str(STREAMLIT_PORT),
        "--server.headless", "true",
        "--browser.gatherUsageStats", "false",
    ])
    if result.returncode:
        issue_logger.error("Chatbot UI exited with status %s", result.returncode)


def wait_for_api(timeout=60):
    """Wait until the API is responding."""
    import urllib.request
    import urllib.error
    start = time.time()
    while time.time() - start < timeout:
        try:
            urllib.request.urlopen(f"{API_URL}/health", timeout=2)
            return True
        except Exception:
            time.sleep(1)
    return False


# ── Start API in background thread ────────────────────────────────────────────
print("Starting API server...")
api_thread = threading.Thread(target=run_api, daemon=True)
api_thread.start()

# ── Wait for API to be ready ──────────────────────────────────────────────────
print("Building or loading document index (first run may take ~30 seconds)...")
if not wait_for_api(timeout=120):
    issue_logger.error("API server did not become ready within 120 seconds")
    print("ERROR: API did not start in time. Check for errors above.")
    sys.exit(1)

print(f"API ready at {API_URL}")
print(f"API docs at {API_URL}/docs")

# ── Start Streamlit in background thread ──────────────────────────────────────
print()
print("Starting chatbot UI...")
ui_thread = threading.Thread(target=run_streamlit, daemon=True)
ui_thread.start()

# ── Wait a moment then open browser ──────────────────────────────────────────
time.sleep(1)
print("\n"+ "=" * 55)
print(f"  Chatbot:  {FRONTEND_URL}")
print(f"  API docs: {API_URL}/docs")
print("\n     *Press Ctrl+C to stop.")
print("=" * 55 + "\n")


webbrowser.open(FRONTEND_URL)

# ── Keep running ──────────────────────────────────────────────────────────────
try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print("\nShutting down. See you next time.")