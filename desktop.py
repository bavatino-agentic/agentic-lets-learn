"""Lets Learn desktop launcher (Windows / macOS) - Powered by Bavatini.

Starts the FastAPI backend and the Streamlit UI as child processes of this same
executable, opens the browser, and shows a compact control window styled to
match Bavatini's web theme (Light & Dark modes, Bavatini logo, rounded controls).
First launch asks for the LLM provider settings and stores them in the user's .env.

Also works from source:  python desktop.py
"""

from __future__ import annotations

import ctypes
import multiprocessing
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

from src.paths import APP_HOME, APP_NAME, APP_VERSION, BUNDLE_DIR, ENV_FILE, FROZEN, LOG_DIR, seed_user_data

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

# ── Theme tokens aligned with src/frontend/styles/chatbot.css ────────────────
_FONT_FAMILY = (
    "Segoe UI" if sys.platform == "win32"
    else ("SF Pro Text" if sys.platform == "darwin" else "TkDefaultFont")
)
_ASSETS_DIR = BUNDLE_DIR / "src" / "frontend" / "assets"
_THEME_PREF_FILE = APP_HOME / ".launcher_theme"
_GRADIENT_STOPS = ("#7C3AED", "#5E3CB8", "#38BDF8")  # --brand-purple -> --sidebar-gradient-mid -> --brand-cyan

THEMES: dict[str, dict[str, str]] = {
    "light": {
        "canvas": "#F4F2F8",
        "surface": "#FFFFFF",
        "line": "#E2DDF0",
        "text": "#22143D",
        "muted": "#6B5A86",
        "brand_deep": "#2C0D65",
        "accent": "#7C3AED",
        "accent_hover": "#6D28D9",
        "accent_disabled": "#C4B5FD",
        "accent_soft": "#EDE7FF",
        "accent_soft_hover": "#DFD5FB",
        "cyan": "#38BDF8",
        "success": "#1E8C3A",
        "warn": "#D97706",
        "err": "#DC2626",
        "danger_bg": "#FEE2E2",
        "danger_hover": "#FECACA",
        "danger_border": "#FCA5A5",
        "danger_text": "#B91C1C",
        "logo": "bavatini-logo.png",
        "toggle_icon": "☾",
    },
    "dark": {
        "canvas": "#120E1B",
        "surface": "#211A2E",
        "line": "#3A304A",
        "text": "#F5F0FF",
        "muted": "#B8ABC9",
        "brand_deep": "#EEE7FF",
        "accent": "#7C3AED",
        "accent_hover": "#6D28D9",
        "accent_disabled": "#493D5B",
        "accent_soft": "#312542",
        "accent_soft_hover": "#403054",
        "cyan": "#67D4FF",
        "success": "#4ADE80",
        "warn": "#F6D46B",
        "err": "#FF9AA5",
        "danger_bg": "#341B29",
        "danger_hover": "#472336",
        "danger_border": "#6B314A",
        "danger_text": "#FF9AA5",
        "logo": "bavatini-logo-white.png",
        "toggle_icon": "☀",
    },
}


def _host_resolves_local(host: str) -> bool:
    """Return True if host resolves to a loopback (127.x.x.x) address."""
    try:
        return socket.gethostbyname(host).startswith("127.")
    except OSError:
        return False


def _detect_initial_theme() -> str:
    """Load saved launcher theme or match the Windows app theme preference."""
    try:
        if _THEME_PREF_FILE.is_file():
            saved = _THEME_PREF_FILE.read_text(encoding="utf-8").strip().lower()
            if saved in THEMES:
                return saved
    except OSError:
        pass
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return "light" if value else "dark"
        except OSError:
            pass
    return "light"


def _save_theme_preference(theme_name: str) -> None:
    try:
        APP_HOME.mkdir(parents=True, exist_ok=True)
        _THEME_PREF_FILE.write_text(theme_name, encoding="utf-8")
    except OSError:
        pass


def _enable_dpi_awareness() -> None:
    """Enable sharp High-DPI rendering on Windows before creating any Tk window."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _apply_windows_titlebar_theme(win, dark: bool) -> None:
    """Sync the native Windows 10/11 titlebar with the active light/dark theme."""
    if sys.platform != "win32":
        return
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (Win11 / older Win10)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
    except Exception:
        pass


def _apply_window_icon(win) -> None:
    """Replace the default Tk feather icon with the Bavatini app icon."""
    import tkinter as tk

    ico_path = _ASSETS_DIR / "favicon_io" / "favicon.ico"
    png_path = _ASSETS_DIR / "favicon_io" / "favicon-32x32.png"
    if sys.platform == "win32" and ico_path.is_file():
        try:
            win.iconbitmap(default=str(ico_path))
        except Exception:
            pass
    if png_path.is_file():
        try:
            img = tk.PhotoImage(file=str(png_path))
            win.iconphoto(True, img)
            win._icon_img = img  # prevent garbage collection
        except Exception:
            pass


def _load_brand_logo(theme_name: str, max_width: int = 220):
    """Load and scale the light or white Bavatini logo PNG for Tk header display."""
    logo_path = _ASSETS_DIR / THEMES[theme_name]["logo"]
    if not logo_path.is_file():
        return None
    try:
        from PIL import Image, ImageTk

        img = Image.open(logo_path).convert("RGBA")
        w, h = img.size
        if w > max_width:
            scale = max_width / w
            img = img.resize((max_width, max(1, round(h * scale))), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(img)
    except Exception:
        return None


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _interpolate_color(c1: str, c2: str, t: float) -> str:
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    r = round(r1 + (r2 - r1) * t)
    g = round(g1 + (g2 - g1) * t)
    b = round(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


def _draw_gradient_bar(canvas, stops: tuple[str, ...] = _GRADIENT_STOPS) -> None:
    """Draw a smooth horizontal brand gradient bar across a Tk Canvas."""
    canvas.delete("all")
    width = max(canvas.winfo_width(), canvas.winfo_reqwidth(), 1)
    height = max(canvas.winfo_height(), int(canvas["height"]), 1)
    segments = max(len(stops) - 1, 1)
    for x in range(width):
        pos = (x / max(width - 1, 1)) * segments
        idx = min(int(pos), segments - 1)
        local_t = pos - idx
        color = _interpolate_color(stops[idx], stops[idx + 1], local_t)
        canvas.create_line(x, 0, x, height, fill=color)


def _rounded_rect_points(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    return [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]


def _make_rounded_button(
    parent,
    text: str,
    command,
    bg: str,
    fg: str,
    hover_bg: str,
    border: str = "",
    disabled_bg: str = "",
    disabled_fg: str = "#FFFFFF",
    height: int = 40,
    radius: int = 10,
    font_size: int = 10,
    bold: bool = True,
    surface_bg: str = "#FFFFFF",
    enabled: bool = True,
    width: int | None = None,
):
    """Canvas-backed rounded button with smooth borders, hover, and disabled states."""
    import tkinter as tk

    kwargs = {"height": height, "bg": surface_bg, "highlightthickness": 0, "bd": 0}
    if width is not None:
        kwargs["width"] = width
    canvas = tk.Canvas(parent, **kwargs)
    state = {
        "text": text,
        "bg": bg,
        "fg": fg,
        "hover_bg": hover_bg,
        "border": border,
        "disabled_bg": disabled_bg or bg,
        "disabled_fg": disabled_fg,
        "surface_bg": surface_bg,
        "enabled": enabled,
        "hovered": False,
    }

    def render(_event=None) -> None:
        w = max(canvas.winfo_width(), int(canvas["width"]) if width else 120, 40)
        h = max(canvas.winfo_height(), height)
        canvas.configure(bg=state["surface_bg"])
        canvas.delete("all")
        if state["enabled"]:
            fill = state["hover_bg"] if state["hovered"] else state["bg"]
            text_color = state["fg"]
        else:
            fill = state["disabled_bg"]
            text_color = state["disabled_fg"]
        outline = state["border"] if state["border"] else fill
        pts = _rounded_rect_points(1, 1, w - 1, h - 1, min(radius, h / 2))
        canvas.create_polygon(pts, smooth=True, fill=fill, outline=outline, width=1)
        weight = "bold" if bold else "normal"
        canvas.create_text(w / 2, h / 2, text=state["text"], fill=text_color, font=(_FONT_FAMILY, font_size, weight))
        canvas.configure(cursor="hand2" if state["enabled"] else "arrow")

    def on_enter(_event):
        state["hovered"] = True
        render()

    def on_leave(_event):
        state["hovered"] = False
        render()

    def on_click(_event):
        if state["enabled"] and callable(command):
            command()

    canvas.bind("<Configure>", render)
    canvas.bind("<Enter>", on_enter)
    canvas.bind("<Leave>", on_leave)
    canvas.bind("<ButtonRelease-1>", on_click)

    def set_enabled(flag: bool) -> None:
        state["enabled"] = bool(flag)
        render()

    def apply_style(
        *,
        bg: str | None = None,
        fg: str | None = None,
        hover_bg: str | None = None,
        border: str | None = None,
        disabled_bg: str | None = None,
        disabled_fg: str | None = None,
        surface_bg: str | None = None,
        text: str | None = None,
    ) -> None:
        if bg is not None:
            state["bg"] = bg
        if fg is not None:
            state["fg"] = fg
        if hover_bg is not None:
            state["hover_bg"] = hover_bg
        if border is not None:
            state["border"] = border
        if disabled_bg is not None:
            state["disabled_bg"] = disabled_bg
        if disabled_fg is not None:
            state["disabled_fg"] = disabled_fg
        if surface_bg is not None:
            state["surface_bg"] = surface_bg
        if text is not None:
            state["text"] = text
        render()

    canvas.set_enabled = set_enabled
    canvas.apply_style = apply_style
    canvas.render_btn = render
    render()
    return canvas


def _center_window(win, min_width: int = 420, parent=None) -> None:
    """Size a Tk window to fit its content cleanly (no clipping) and center it."""
    win.update_idletasks()
    w = max(min_width, win.winfo_reqwidth())
    h = win.winfo_reqheight()
    if parent is not None and parent.winfo_viewable():
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
    else:
        x = (win.winfo_screenwidth() - w) // 2
        y = (win.winfo_screenheight() - h) // 2
    x = max(0, x)
    y = max(0, y)
    win.geometry(f"{w}x{h}+{x}+{y}")
    win.minsize(w, h)


def _resize_to_content(win, min_width: int = 420) -> None:
    """Grow/shrink window height to fit updated content without moving it."""
    win.update_idletasks()
    w = max(min_width, win.winfo_reqwidth(), win.winfo_width())
    h = win.winfo_reqheight()
    x = win.winfo_x()
    y = win.winfo_y()
    win.geometry(f"{w}x{h}+{x}+{y}")
    win.minsize(w, h)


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
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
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


def _detect_preset(base_url: str) -> str:
    url = base_url.strip().rstrip("/").lower()
    for name, (preset_url, _model) in PRESETS.items():
        if url == preset_url.rstrip("/").lower():
            return name
    return "Custom"


def show_settings(parent=None, theme_name: str | None = None) -> bool:
    """Modal dialog to edit LLM settings styled to match Bavatini's theme."""
    import tkinter as tk
    from tkinter import messagebox, ttk

    if parent is None:
        _enable_dpi_awareness()

    active_theme = theme_name if theme_name in THEMES else _detect_initial_theme()
    t = THEMES[active_theme]

    env = _read_env()
    existing_base = env.get("LLM_API_BASE_URL", PRESETS["Google Gemini"][0])
    initial_preset = _detect_preset(existing_base) if env.get("LLM_API_BASE_URL") else "Google Gemini"

    root = tk.Toplevel(parent) if parent else tk.Tk()
    root.title(f"{APP_NAME} - Settings")
    root.configure(bg=t["canvas"])
    root.resizable(False, False)
    _apply_window_icon(root)

    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure(
        "Bav.TCombobox",
        fieldbackground=t["canvas"],
        background=t["surface"],
        foreground=t["text"],
        bordercolor=t["line"],
        arrowcolor=t["muted"],
        padding=6,
    )
    style.map(
        "Bav.TCombobox",
        fieldbackground=[("readonly", t["canvas"])],
        foreground=[("readonly", t["text"])],
        bordercolor=[("focus", t["accent"])],
    )
    style.configure(
        "Bav.TEntry",
        fieldbackground=t["canvas"],
        foreground=t["text"],
        insertcolor=t["text"],
        bordercolor=t["line"],
        padding=6,
    )
    style.map("Bav.TEntry", bordercolor=[("focus", t["accent"])])

    outer = tk.Frame(root, bg=t["canvas"], padx=20, pady=20)
    outer.pack(fill="both", expand=True)

    card_wrap = tk.Frame(outer, bg=t["surface"], highlightbackground=t["line"], highlightthickness=1)
    card_wrap.pack(fill="both", expand=True)

    grad_bar = tk.Canvas(card_wrap, height=4, bd=0, highlightthickness=0, bg=t["accent"])
    grad_bar.pack(fill="x")
    grad_bar.bind("<Configure>", lambda _e: _draw_gradient_bar(grad_bar))

    card = tk.Frame(card_wrap, bg=t["surface"], padx=22, pady=18)
    card.pack(fill="both", expand=True)

    tk.Label(
        card,
        text="AI Provider Settings",
        bg=t["surface"],
        fg=t["brand_deep"],
        font=(_FONT_FAMILY, 13, "bold"),
        anchor="w",
    ).grid(row=0, column=0, columnspan=2, sticky="w")
    tk.Label(
        card,
        text="Connect an OpenAI-compatible API endpoint.",
        bg=t["surface"],
        fg=t["muted"],
        font=(_FONT_FAMILY, 9),
        anchor="w",
    ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 14))

    preset = tk.StringVar(value=initial_preset)
    base = tk.StringVar(value=existing_base)
    model = tk.StringVar(value=env.get("LLM_MODEL", PRESETS["Google Gemini"][1]))
    key = tk.StringVar(value=env.get("LLM_API_KEY", ""))
    show_key = tk.BooleanVar(value=False)
    saved = {"ok": False}

    def apply_preset(_=None):
        chosen = preset.get()
        if chosen not in PRESETS:
            return
        base.set(PRESETS[chosen][0])
        model.set(PRESETS[chosen][1])
        if chosen.startswith("Ollama"):
            key.set("ollama")

    label_opts = {"bg": t["surface"], "fg": t["text"], "font": (_FONT_FAMILY, 9, "bold"), "anchor": "w"}

    tk.Label(card, text="Provider", **label_opts).grid(row=2, column=0, sticky="w", pady=(0, 9), padx=(0, 14))
    box = ttk.Combobox(
        card,
        textvariable=preset,
        values=[*PRESETS, "Custom"],
        state="readonly",
        width=40,
        style="Bav.TCombobox",
        font=(_FONT_FAMILY, 9),
    )
    box.bind("<<ComboboxSelected>>", apply_preset)
    box.grid(row=2, column=1, sticky="ew", pady=(0, 9))

    tk.Label(card, text="API base URL", **label_opts).grid(row=3, column=0, sticky="w", pady=(0, 9), padx=(0, 14))
    ttk.Entry(card, textvariable=base, width=42, style="Bav.TEntry", font=(_FONT_FAMILY, 9)).grid(
        row=3, column=1, sticky="ew", pady=(0, 9)
    )

    tk.Label(card, text="API key", **label_opts).grid(row=4, column=0, sticky="w", pady=(0, 9), padx=(0, 14))
    key_row = tk.Frame(card, bg=t["surface"])
    key_row.grid(row=4, column=1, sticky="ew", pady=(0, 9))
    key_entry = ttk.Entry(key_row, textvariable=key, width=34, show="*", style="Bav.TEntry", font=(_FONT_FAMILY, 9))
    key_entry.pack(side="left", fill="x", expand=True)

    def toggle_key():
        key_entry.configure(show="" if show_key.get() else "*")

    tk.Checkbutton(
        key_row,
        text="Show",
        variable=show_key,
        command=toggle_key,
        bg=t["surface"],
        fg=t["muted"],
        activebackground=t["surface"],
        activeforeground=t["text"],
        selectcolor=t["canvas"],
        font=(_FONT_FAMILY, 9),
        cursor="hand2",
    ).pack(side="left", padx=(8, 0))

    tk.Label(card, text="Model", **label_opts).grid(row=5, column=0, sticky="w", pady=(0, 4), padx=(0, 14))
    ttk.Entry(card, textvariable=model, width=42, style="Bav.TEntry", font=(_FONT_FAMILY, 9)).grid(
        row=5, column=1, sticky="ew", pady=(0, 4)
    )

    card.columnconfigure(1, weight=1)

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

    buttons = tk.Frame(outer, bg=t["canvas"])
    buttons.pack(fill="x", pady=(14, 0))

    save_btn = _make_rounded_button(
        buttons,
        text="Save",
        command=save,
        bg=t["accent"],
        fg="#FFFFFF",
        hover_bg=t["accent_hover"],
        surface_bg=t["canvas"],
        height=36,
        width=108,
        font_size=9,
    )
    save_btn.pack(side="right")

    cancel_btn = _make_rounded_button(
        buttons,
        text="Cancel",
        command=root.destroy,
        bg=t["surface"],
        fg=t["text"],
        hover_bg=t["accent_soft_hover"],
        border=t["line"],
        surface_bg=t["canvas"],
        height=36,
        width=96,
        font_size=9,
        bold=False,
    )
    cancel_btn.pack(side="right", padx=(0, 8))

    root.bind("<Return>", lambda _e: save())
    root.bind("<Escape>", lambda _e: root.destroy())

    _center_window(root, min_width=490, parent=parent)
    _apply_windows_titlebar_theme(root, dark=(active_theme == "dark"))
    _draw_gradient_bar(grad_bar)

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
        with urllib.request.urlopen(f"{PREFERRED_UI_URL}_stcore/health", timeout=1.5) as resp:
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
    from tkinter import messagebox

    seed_user_data()

    if _port_open(UI_PORT) or _port_open(API_PORT):  # already running -> just open it
        webbrowser.open(resolve_ui_url())
        return

    _enable_dpi_awareness()
    theme_state = {"name": _detect_initial_theme()}

    if not _is_configured() and not show_settings(theme_name=theme_state["name"]):
        return

    services = Services()
    services.start()
    active_url = {"value": PREFERRED_UI_URL}
    ready = {"value": False}
    status_state = {"kind": "warn", "message": "Starting… first launch may take a minute.", "url": ""}

    root = tk.Tk()
    root.title(APP_NAME)
    root.resizable(False, False)
    _apply_window_icon(root)

    outer = tk.Frame(root, padx=20, pady=20)
    outer.pack(fill="both", expand=True)

    card_wrap = tk.Frame(outer, highlightthickness=1)
    card_wrap.pack(fill="both", expand=True)

    grad_bar = tk.Canvas(card_wrap, height=4, bd=0, highlightthickness=0)
    grad_bar.pack(fill="x")
    grad_bar.bind("<Configure>", lambda _e: _draw_gradient_bar(grad_bar))

    card = tk.Frame(card_wrap, padx=24, pady=18)
    card.pack(fill="both", expand=True)

    # Top row with theme toggle aligned right
    top_row = tk.Frame(card)
    top_row.pack(fill="x")

    def toggle_theme() -> None:
        next_theme = "dark" if theme_state["name"] == "light" else "light"
        theme_state["name"] = next_theme
        _save_theme_preference(next_theme)
        apply_theme()

    toggle_btn = _make_rounded_button(
        top_row,
        text="☾",
        command=toggle_theme,
        bg="#EDE7FF",
        fg="#22143D",
        hover_bg="#DFD5FB",
        border="#E2DDF0",
        height=28,
        width=32,
        radius=8,
        font_size=11,
        bold=False,
    )
    toggle_btn.pack(side="right")

    # Branded header: Bavatini logo + Lets Learn eyebrow badge
    logo_lbl = tk.Label(card, bd=0)
    logo_lbl.pack(pady=(0, 8))

    eyebrow_lbl = tk.Label(
        card,
        text=f"  {APP_NAME.upper()}  ",
        font=(_FONT_FAMILY, 8, "bold"),
        padx=8,
        pady=3,
    )
    eyebrow_lbl.pack(pady=(0, 4))

    subtitle_lbl = tk.Label(
        card,
        text=f"v{APP_VERSION}  ·  Intelligent Professional Assistant",
        font=(_FONT_FAMILY, 8),
    )
    subtitle_lbl.pack(pady=(0, 14))

    # Status pill
    status_box = tk.Frame(card, highlightthickness=1, padx=14, pady=10)
    status_box.pack(fill="x", pady=(0, 16))

    status_row = tk.Frame(status_box)
    status_row.pack()
    dot_lbl = tk.Label(status_row, text="●", font=(_FONT_FAMILY, 10))
    dot_lbl.pack(side="left", padx=(0, 6))
    status_lbl = tk.Label(status_row, text=status_state["message"], font=(_FONT_FAMILY, 9))
    status_lbl.pack(side="left")

    url_lbl = tk.Label(status_box, text="", font=(_FONT_FAMILY, 9, "underline"), cursor="hand2")
    url_lbl.bind("<Button-1>", lambda _e: ready["value"] and webbrowser.open(active_url["value"]))

    # Primary action button
    open_btn = _make_rounded_button(
        card,
        text="Open in browser",
        command=lambda: webbrowser.open(active_url["value"]),
        bg="#7C3AED",
        fg="#FFFFFF",
        hover_bg="#6D28D9",
        disabled_bg="#C4B5FD",
        disabled_fg="#FFFFFF",
        height=40,
        radius=10,
        font_size=10,
        enabled=False,
    )
    open_btn.pack(fill="x", pady=(0, 10))

    # Secondary actions row
    btn_row = tk.Frame(card)
    btn_row.pack(fill="x")
    btn_row.columnconfigure(0, weight=1, uniform="secondary")
    btn_row.columnconfigure(1, weight=1, uniform="secondary")

    def open_settings() -> None:
        if show_settings(root, theme_name=theme_state["name"]):
            set_open_enabled(False)
            set_status("warn", "Restarting with new settings…")
            root.update()
            services.stop()
            services.start()
            threading.Thread(target=wait_and_open, args=(False,), daemon=True).start()

    settings_btn = _make_rounded_button(
        btn_row,
        text="Settings",
        command=open_settings,
        bg="#EDE7FF",
        fg="#22143D",
        hover_bg="#DFD5FB",
        border="#E2DDF0",
        height=36,
        radius=10,
        font_size=9,
    )
    settings_btn.grid(row=0, column=0, sticky="ew", padx=(0, 5))

    def quit_app() -> None:
        set_open_enabled(False)
        set_status("warn", "Shutting down…")
        root.update()
        services.stop()
        root.destroy()

    quit_btn = _make_rounded_button(
        btn_row,
        text="Quit",
        command=quit_app,
        bg="#FEE2E2",
        fg="#B91C1C",
        hover_bg="#FECACA",
        border="#FCA5A5",
        height=36,
        radius=10,
        font_size=9,
    )
    quit_btn.grid(row=0, column=1, sticky="ew", padx=(5, 0))

    def status_color(kind: str) -> str:
        t = THEMES[theme_state["name"]]
        if kind == "ok":
            return t["success"]
        if kind == "err":
            return t["err"]
        return t["warn"]

    def apply_theme() -> None:
        t = THEMES[theme_state["name"]]
        root.configure(bg=t["canvas"])
        outer.configure(bg=t["canvas"])
        card_wrap.configure(bg=t["surface"], highlightbackground=t["line"])
        card.configure(bg=t["surface"])
        top_row.configure(bg=t["surface"])

        toggle_btn.apply_style(
            text=t["toggle_icon"],
            bg=t["accent_soft"],
            fg=t["text"],
            hover_bg=t["accent_soft_hover"],
            border=t["line"],
            surface_bg=t["surface"],
        )

        logo_img = _load_brand_logo(theme_state["name"], max_width=220)
        if logo_img is not None:
            logo_lbl.configure(image=logo_img, text="", bg=t["surface"])
            logo_lbl.image = logo_img  # prevent garbage collection
        else:
            logo_lbl.configure(
                image="",
                text="Bavatini®",
                bg=t["surface"],
                fg=t["brand_deep"],
                font=(_FONT_FAMILY, 18, "bold"),
            )

        eyebrow_lbl.configure(bg=t["accent_soft"], fg=t["accent"])
        subtitle_lbl.configure(bg=t["surface"], fg=t["muted"])

        status_box.configure(bg=t["accent_soft"], highlightbackground=t["line"])
        status_row.configure(bg=t["accent_soft"])
        dot_lbl.configure(bg=t["accent_soft"], fg=status_color(status_state["kind"]))
        status_lbl.configure(bg=t["accent_soft"], fg=t["text"])
        url_lbl.configure(bg=t["accent_soft"], fg=t["accent"] if theme_state["name"] == "light" else t["cyan"])

        open_btn.apply_style(
            bg=t["accent"],
            fg="#FFFFFF",
            hover_bg=t["accent_hover"],
            disabled_bg=t["accent_disabled"],
            disabled_fg="#FFFFFF",
            surface_bg=t["surface"],
        )
        btn_row.configure(bg=t["surface"])
        settings_btn.apply_style(
            bg=t["accent_soft"],
            fg=t["text"],
            hover_bg=t["accent_soft_hover"],
            border=t["line"],
            surface_bg=t["surface"],
        )
        quit_btn.apply_style(
            bg=t["danger_bg"],
            fg=t["danger_text"],
            hover_bg=t["danger_hover"],
            border=t["danger_border"],
            surface_bg=t["surface"],
        )

        _draw_gradient_bar(grad_bar)
        _apply_windows_titlebar_theme(root, dark=(theme_state["name"] == "dark"))

    def set_status(kind: str, message: str, url_text: str = "") -> None:
        status_state["kind"] = kind
        status_state["message"] = message
        status_state["url"] = url_text
        dot_lbl.configure(fg=status_color(kind))
        status_lbl.configure(text=message)
        if url_text:
            url_lbl.configure(text=url_text)
            if not url_lbl.winfo_ismapped():
                url_lbl.pack(pady=(4, 0))
        else:
            url_lbl.pack_forget()
        _resize_to_content(root, min_width=420)

    def set_open_enabled(enabled: bool) -> None:
        ready["value"] = enabled
        open_btn.set_enabled(enabled)

    root.protocol("WM_DELETE_WINDOW", quit_app)

    def wait_and_open(open_browser: bool = True) -> None:
        ok = _wait_ready(services)
        if ok:
            url = resolve_ui_url()
            active_url["value"] = url
            root.after(0, lambda: (set_status("ok", "Running", url), set_open_enabled(True)))
            if open_browser:
                webbrowser.open(url)
        else:
            def on_fail():
                set_open_enabled(False)
                set_status("err", "Failed to start. Check logs.")
                messagebox.showerror(APP_NAME, f"The app failed to start. See logs in:\n{LOG_DIR}", parent=root)

            root.after(0, on_fail)

    apply_theme()
    _center_window(root, min_width=420)
    _draw_gradient_bar(grad_bar)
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
