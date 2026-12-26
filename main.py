"""
main.py — Single entry point
Starts the FastAPI backend and Streamlit frontend together.
Usage: python main.py
"""

import atexit
import socket
import subprocess
import sys
import time
import os
import webbrowser
from pathlib import Path

try:
    from dotenv import load_dotenv
except ModuleNotFoundError as exc:
    if exc.name != "dotenv":
        raise

    project_dir = Path(__file__).resolve().parent
    venv_python = project_dir / ".venv" / (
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
API_HOST       = "bavatini-api"
UI_HOST        = "bavatini-lets-learn"
API_URL        = f"http://{API_HOST}:{API_PORT}"
PREFERRED_URL  = f"http://{UI_HOST}/"
FRONTEND_URL   = f"http://{UI_HOST}:{STREAMLIT_PORT}/"

print("\n" +"=" * 55)
print("  Let's Cook - Powered by Intelligent Professional Assistant")
print("=" * 55 + "\n")

_child_processes: list[subprocess.Popen] = []


def _is_port_in_use(port: int) -> bool:
    """Return True if a local process is already accepting connections on port."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def shutdown_processes() -> None:
    """Terminate any running API/UI child processes started by this launcher."""
    while _child_processes:
        proc = _child_processes.pop()
        if proc.poll() is not None:
            continue
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        except OSError:
            pass


atexit.register(shutdown_processes)


def start_api() -> subprocess.Popen:
    """Start the FastAPI backend."""
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn",
            "src.api.conn:app",
            "--host", "0.0.0.0",
            "--port", str(API_PORT),
            "--log-level", "warning",  # quiet — only show warnings+
        ],
        cwd=str(project_dir),
    )
    _child_processes.append(proc)
    return proc


def _host_resolves_local(host: str) -> bool:
    """Return True if host resolves to a loopback (127.x.x.x) address."""
    try:
        return socket.gethostbyname(host).startswith("127.")
    except OSError:
        return False


def start_streamlit() -> subprocess.Popen:
    """Start the Streamlit frontend."""
    cmd = [
        sys.executable, "-m", "src.frontend.server",
        str(project_dir / "src" / "frontend" / "index.py"),
        "--server.port", str(STREAMLIT_PORT),
        "--server.headless", "true",
        "--browser.gatherUsageStats", "false",
        "--client.toolbarMode", "viewer",
    ]
    if _host_resolves_local(UI_HOST):
        cmd.extend(["--browser.serverAddress", UI_HOST])
    proc = subprocess.Popen(cmd, cwd=str(project_dir))
    _child_processes.append(proc)
    return proc


def _resolve_api_url() -> str:
    """Return http://bavatini-api:8000 when the hostname resolves locally, else localhost."""
    if _host_resolves_local(API_HOST):
        return API_URL
    return f"http://localhost:{API_PORT}"


def _resolve_frontend_url() -> str:
    """Return http://<UI_HOST>/ when hosts + port 80 forwarding are active, else fallback."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"{PREFERRED_URL}_stcore/health", timeout=1.5) as resp:
            if resp.status == 200:
                return PREFERRED_URL
    except Exception:
        pass
    if _host_resolves_local(UI_HOST):
        return FRONTEND_URL
    return f"http://localhost:{STREAMLIT_PORT}/"


def wait_for_api(api_proc: subprocess.Popen, timeout=60):
    """Wait until the API is responding or its process exits."""
    import urllib.request
    start = time.time()
    while time.time() - start < timeout:
        if api_proc.poll() is not None:
            issue_logger.error("API server exited with status %s", api_proc.returncode)
            return False
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{API_PORT}/health", timeout=2)
            return True
        except Exception:
            time.sleep(1)
    return False


# ── Ensure ports are free so we never connect to a stale server ───────────────
busy_ports = [port for port in (API_PORT, STREAMLIT_PORT) if _is_port_in_use(port)]
if busy_ports:
    ports_label = ", ".join(str(port) for port in busy_ports)
    issue_logger.error("Launcher aborted: port(s) already in use: %s", ports_label)
    print(
        f"ERROR: Port(s) {ports_label} already in use by an existing process.\n"
        "Stop the old server(s) first so the latest code loads cleanly, then run python main.py again."
    )
    sys.exit(1)

try:
    # ── Start API process ─────────────────────────────────────────────────────
    print("Starting API server...")
    api_proc = start_api()

    # ── Wait for API to be ready ──────────────────────────────────────────────
    print("Building or loading document index (first run may take ~30 seconds)...")
    if not wait_for_api(api_proc, timeout=120):
        issue_logger.error("API server did not become ready within 120 seconds")
        print("ERROR: API did not start in time. Check for errors above.")
        sys.exit(1)

    api_url = _resolve_api_url()
    print(f"API ready at {api_url}")
    print(f"API docs at {api_url}/docs")

    # ── Start Streamlit process ───────────────────────────────────────────────
    print()
    print("Starting chatbot UI...")
    ui_proc = start_streamlit()

    # ── Verify Streamlit did not exit immediately ─────────────────────────────
    time.sleep(1.5)
    if ui_proc.poll() is not None:
        issue_logger.error("Chatbot UI exited with status %s", ui_proc.returncode)
        print(f"ERROR: Chatbot UI failed to start (exit code {ui_proc.returncode}). Check errors above.")
        sys.exit(1)

    frontend_url = _resolve_frontend_url()
    api_url = _resolve_api_url()
    print("\n" + "=" * 55)
    print(f"  Chatbot:  {frontend_url}")
    print(f"  API docs: {api_url}/docs")
    print("\n     *Press Ctrl+C to stop.")
    print("=" * 55 + "\n")

    webbrowser.open(frontend_url)

    # ── Keep running ──────────────────────────────────────────────────────────
    while True:
        if api_proc.poll() is not None:
            issue_logger.error("API server exited with status %s", api_proc.returncode)
            print(f"ERROR: API server stopped unexpectedly (exit code {api_proc.returncode}).")
            sys.exit(1)
        if ui_proc.poll() is not None:
            issue_logger.error("Chatbot UI exited with status %s", ui_proc.returncode)
            print(f"ERROR: Chatbot UI stopped unexpectedly (exit code {ui_proc.returncode}).")
            sys.exit(1)
        time.sleep(1)
except KeyboardInterrupt:
    print("\nShutting down. See you next time.")
finally:
    shutdown_processes()