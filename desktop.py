"""Lets Learn desktop launcher (Windows / macOS) - Powered by Bavatini.

Starts the FastAPI backend and the Streamlit UI as child processes of this same
executable, opens the browser, and shows a small control window (Open / Settings / Quit).
First launch asks for the LLM provider settings and stores them in the user's .env.

Also works from source:  python desktop.py
"""

from __future__ import annotations

import multiprocessing
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

from src.paths import APP_HOME, APP_NAME, BUNDLE_DIR, ENV_FILE, FROZEN, LOG_DIR, seed_user_data

API_PORT = 8000
UI_PORT = 8501
API_HOST = "bavatini-api"
UI_HOST = "bavatini-lets-learn"
API_URL = f"http://{API_HOST}:{API_PORT}"
PREFERRED_UI_URL = f"http://{UI_HOST}/"
FRONTEND_URL = f"http://{UI_HOST}:{UI_PORT}/"
FALLBACK_UI_URL = f"http://localhost:{UI_PORT}/"

# Use models bundled with the installer (no download needed on first run).
_models = BUNDLE_DIR / "hf_cache"
if _models.exists():
    os.environ.setdefault("HF_HOME", str(_models))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


def _host_resolves_local(host: str) -> bool:
    """Return True if host resolves to a loopback (127.x.x.x) address."""
    try:
        return socket.gethostbyname(host).startswith("127.")
    except OSError:
        return False


# ── worker modes (this executable re-invoked as a child) ─────────────────────
def run_worker(kind: str) -> None:
    seed_user_data()
    from dotenv import load_dotenv

    load_dotenv(ENV_FILE)
    if kind == "api":
        import uvicorn
        from src.api.conn import app

        uvicorn.run(app, host="127.0.0.1", port=API_PORT, log_level="warning")
    else:
        from src.frontend import server

        args = [
            str(BUNDLE_DIR / "src" / "frontend" / "index.py"),
            "--global.developmentMode", "false",
            "--server.port", str(UI_PORT),
            "--server.address", "127.0.0.1",
            "--server.headless", "true",
            "--browser.gatherUsageStats", "false",
            "--client.toolbarMode", "viewer",
        ]
        if _host_resolves_local(UI_HOST):
            args.extend(["--browser.serverAddress", UI_HOST])
        server.main(args)


# ── configuration ────────────────────────────────────────────────────────────
def _read_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, val = line.partition("=")
                values[key.strip()] = val.strip()
    return values


def _is_configured() -> bool:
    env = _read_env()
    return bool(env.get("LLM_API_BASE_URL") and env.get("LLM_MODEL") and env.get("LLM_API_KEY"))


PRESETS = {
    "Google Gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-3.5-flash"),
    "OpenAI": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "Ollama (local)": ("http://localhost:11434/v1", "qwen2.5:1.5b"),
}


def show_settings(parent=None) -> bool:
    """Modal dialog to edit LLM settings. Returns True if saved."""
    import tkinter as tk
    from tkinter import messagebox, ttk

    env = _read_env()
    root = tk.Toplevel(parent) if parent else tk.Tk()
    root.title(f"{APP_NAME} - Settings")
    root.resizable(False, False)
    frm = ttk.Frame(root, padding=16)
    frm.grid()

    preset = tk.StringVar(value="Google Gemini")
    base = tk.StringVar(value=env.get("LLM_API_BASE_URL", PRESETS["Google Gemini"][0]))
    model = tk.StringVar(value=env.get("LLM_MODEL", PRESETS["Google Gemini"][1]))
    key = tk.StringVar(value=env.get("LLM_API_KEY", ""))
    saved = {"ok": False}

    def apply_preset(_=None):
        base.set(PRESETS[preset.get()][0])
        model.set(PRESETS[preset.get()][1])
        if preset.get().startswith("Ollama"):
            key.set("ollama")

    ttk.Label(frm, text="Connect an AI provider (OpenAI-compatible API)").grid(columnspan=2, pady=(0, 8))
    rows = [("Provider", None), ("API base URL", base), ("API key", key), ("Model", model)]
    for i, (label, var) in enumerate(rows, start=1):
        ttk.Label(frm, text=label).grid(row=i, column=0, sticky="w", pady=3)
        if var is None:
            box = ttk.Combobox(frm, textvariable=preset, values=list(PRESETS), state="readonly", width=45)
            box.bind("<<ComboboxSelected>>", apply_preset)
            box.grid(row=i, column=1)
        else:
            ttk.Entry(frm, textvariable=var, width=48, show="*" if label == "API key" else "").grid(row=i, column=1)

    def save():
        if not (base.get().strip() and model.get().strip() and key.get().strip()):
            messagebox.showerror(APP_NAME, "All fields are required.", parent=root)
            return
        values = _read_env()
        values.update(
            LLM_API_BASE_URL=base.get().strip(), LLM_API_KEY=key.get().strip(), LLM_MODEL=model.get().strip()
        )
        APP_HOME.mkdir(parents=True, exist_ok=True)
        ENV_FILE.write_text("\n".join(f"{k}={v}" for k, v in values.items()) + "\n", encoding="utf-8")
        saved["ok"] = True
        root.destroy()

    buttons = ttk.Frame(frm)
    buttons.grid(row=6, columnspan=2, pady=(12, 0), sticky="e")
    ttk.Button(buttons, text="Cancel", command=root.destroy).pack(side="right", padx=4)
    ttk.Button(buttons, text="Save", command=save).pack(side="right")

    if parent:
        root.transient(parent)
        root.grab_set()
        parent.wait_window(root)
    else:
        root.mainloop()
    return saved["ok"]


# ── process management ───────────────────────────────────────────────────────
def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def _spawn(kind: str) -> subprocess.Popen:
    cmd = [sys.executable, "--worker", kind] if FROZEN else [sys.executable, __file__, "--worker", kind]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    cwd = BUNDLE_DIR if kind == "ui" else APP_HOME
    with open(LOG_DIR / f"{kind}.log", "a", encoding="utf-8") as log:
        return subprocess.Popen(cmd, stdout=log, stderr=log, creationflags=flags, cwd=str(cwd))


class Services:
    def __init__(self) -> None:
        self.procs: list[subprocess.Popen] = []

    def start(self) -> None:
        self.procs = [_spawn("api"), _spawn("ui")]

    def stop(self) -> None:
        for p in self.procs:
            if p.poll() is None:
                p.terminate()
        for p in self.procs:
            try:
                p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                p.kill()
        self.procs = []

    def alive(self) -> bool:
        return bool(self.procs) and all(p.poll() is None for p in self.procs)


def resolve_ui_url() -> str:
    """Return http://<UI_HOST>/ when hosts + port 80 forwarding are active, else fallback."""
    try:
        with urllib.request.urlopen(f"{PREFERRED_URL}_stcore/health", timeout=1.5) as resp:
            if resp.status == 200:
                return PREFERRED_UI_URL
    except Exception:
        pass
    if _host_resolves_local(UI_HOST):
        return FRONTEND_URL
    return FALLBACK_UI_URL


def _wait_ready(services: Services, timeout: int = 300) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not services.alive():
            return False
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{API_PORT}/health", timeout=2)
            if _port_open(UI_PORT):
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def main() -> None:
    import tkinter as tk
    from tkinter import messagebox, ttk

    seed_user_data()

    if _port_open(UI_PORT) or _port_open(API_PORT):  # already running -> just open it
        webbrowser.open(resolve_ui_url())
        return

    if not _is_configured() and not show_settings():
        return

    services = Services()
    services.start()
    active_url = {"value": PREFERRED_UI_URL}

    root = tk.Tk()
    root.title(APP_NAME)
    root.geometry("320x170")
    root.resizable(False, False)
    status = tk.StringVar(value="Starting... first launch may take a minute.")
    frm = ttk.Frame(root, padding=16)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text=f"{APP_NAME} - Powered by Bavatini", font=("", 12, "bold")).pack(pady=(0, 6))
    ttk.Label(frm, textvariable=status, wraplength=280).pack(pady=(0, 10))
    open_btn = ttk.Button(frm, text="Open in browser", command=lambda: webbrowser.open(active_url["value"]), state="disabled")
    open_btn.pack(fill="x", pady=2)

    def settings():
        if show_settings(root):
            status.set("Restarting with new settings...")
            root.update()
            services.stop()
            services.start()
            threading.Thread(target=wait_and_open, args=(False,), daemon=True).start()

    ttk.Button(frm, text="Settings", command=settings).pack(fill="x", pady=2)

    def quit_app():
        status.set("Shutting down...")
        root.update()
        services.stop()
        root.destroy()

    ttk.Button(frm, text="Quit", command=quit_app).pack(fill="x", pady=2)
    root.protocol("WM_DELETE_WINDOW", quit_app)

    def wait_and_open(open_browser: bool = True) -> None:
        ok = _wait_ready(services)
        if ok:
            url = resolve_ui_url()
            active_url["value"] = url
            root.after(0, lambda: (status.set(f"Running at {url}"), open_btn.config(state="normal")))
            if open_browser:
                webbrowser.open(url)
        else:
            root.after(
                0,
                lambda: messagebox.showerror(APP_NAME, f"The app failed to start. See logs in:\n{LOG_DIR}"),
            )

    threading.Thread(target=wait_and_open, daemon=True).start()
    root.mainloop()
    services.stop()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if len(sys.argv) >= 3 and sys.argv[1] == "--worker":
        try:
            run_worker(sys.argv[2])
        except BaseException:
            import traceback
            traceback.print_exc()
            sys.exit(1)
    else:
        main()
