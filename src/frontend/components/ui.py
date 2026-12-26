"""Shared frontend rendering, assets, and browser integration."""

import base64
import json
import os
import socket
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from src.agent.issue_logging import get_issue_logger

def _default_api_url() -> str:
    override = os.environ.get("LETSLEARN_API_URL")
    if override:
        return override.rstrip("/")
    try:
        if socket.gethostbyname("bavatini-api").startswith("127."):
            return "http://bavatini-api:8000"
    except OSError:
        pass
    return "http://localhost:8000"


API_URL = _default_api_url()
FRONTEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = Path(__file__).resolve().parents[3]
issue_logger = get_issue_logger()


@st.cache_resource(show_spinner=False)
def request_store():
    return {}


@st.cache_data(show_spinner=False)
def _load_png_data_uri_cached(path: str, mtime_ns: int) -> str:
    del mtime_ns
    image = Path(path).read_bytes()
    return f"data:image/png;base64,{base64.b64encode(image).decode('ascii')}"


def load_png_data_uri(path: str) -> str:
    file_path = Path(path)
    return _load_png_data_uri_cached(str(file_path), file_path.stat().st_mtime_ns)


@st.cache_data(show_spinner=False)
def load_suggestions(path: str):
    suggestions = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(suggestions, list) or not all(
        isinstance(item, dict)
        and all(
            isinstance(item.get(key), str) and item[key]
            for key in ("label", "question", "category")
        )
        for item in suggestions
    ):
        raise ValueError(
            "Suggestion data must contain label, question, and category strings"
        )
    return suggestions


def show_api_error(response, fallback: str) -> None:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    st.error(detail or fallback)


def _initial_theme() -> str:
    """Return the persisted theme from the request cookie, defaulting to light."""
    try:
        return (
            "dark"
            if st.context.cookies.get("bavatini-theme") == "dark"
            else "light"
        )
    except Exception:
        return "light"


def _initial_sidebar_state() -> str:
    """Default to a collapsed sidebar on mobile user agents."""
    try:
        user_agent = (st.context.headers.get("user-agent") or "").lower()
        if any(
            token in user_agent
            for token in ("mobile", "android", "iphone", "ipad", "ipod")
        ):
            return "collapsed"
    except Exception:
        pass
    return "expanded"


@st.cache_data(show_spinner=False)
def _splash_scene_data_uri(dark: bool) -> str:
    """Build a theme-aware SVG workspace scene with animated circuit line colors."""
    card_bg = "#211A2E" if dark else "#FFFFFF"
    card_border = "#3A304A" if dark else "#E2DDF0"
    muted_fill = "#312542" if dark else "#EDE7FF"
    track_fill = "#2B2043" if dark else "#F4F2F8"
    trace = "#4D3C68" if dark else "#D6CEE8"
    purple = "#C084FC" if dark else "#8B5CF6"
    violet = "#A855F7" if dark else "#7C3AED"
    blue = "#60A5FA" if dark else "#3B82F6"
    cyan = "#22D3EE" if dark else "#06B6D4"
    sky = "#67E8F9" if dark else "#38BDF8"
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 520" fill="none">
  <defs>
    <linearGradient id="accentBar" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{violet}"/>
      <stop offset="50%" stop-color="{blue}"/>
      <stop offset="100%" stop-color="{cyan}"/>
    </linearGradient>
    <linearGradient id="circuitFlow" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{purple}">
        <animate attributeName="stop-color" values="{purple};{blue};{cyan};{purple}" dur="2s" repeatCount="indefinite"/>
      </stop>
      <stop offset="50%" stop-color="{cyan}">
        <animate attributeName="stop-color" values="{cyan};{purple};{blue};{cyan}" dur="2s" repeatCount="indefinite"/>
      </stop>
      <stop offset="100%" stop-color="{sky}">
        <animate attributeName="stop-color" values="{sky};{violet};{cyan};{sky}" dur="2s" repeatCount="indefinite"/>
      </stop>
    </linearGradient>
    <linearGradient id="chartArea" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{cyan}" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="{cyan}" stop-opacity="0.02"/>
    </linearGradient>
    <filter id="cardShadow" x="-10%" y="-10%" width="120%" height="125%">
      <feDropShadow dx="0" dy="10" stdDeviation="12" flood-color="#1A083B" flood-opacity="{0.38 if dark else 0.09}"/>
    </filter>
  </defs>

  <!-- Base PCB-style 45-deg stepped circuit traces -->
  <g stroke="{trace}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">
    <path d="M332 132 V92 L316 76 V42"/>
    <path d="M346 132 V68 L334 56 V26"/>
    <path d="M374 132 V68 L386 56 V26"/>
    <path d="M388 132 V92 L404 76 V42"/>
    <path d="M318 132 V104 L298 84 V62"/>
    <path d="M402 132 V104 L422 84 V62"/>

    <path d="M332 388 V428 L316 444 V478"/>
    <path d="M346 388 V452 L334 464 V494"/>
    <path d="M374 388 V452 L386 464 V494"/>
    <path d="M388 388 V428 L404 444 V478"/>
    <path d="M318 388 V416 L298 436 V458"/>
    <path d="M402 388 V416 L422 436 V458"/>

    <path d="M210 218 H152 L126 192 H52"/>
    <path d="M210 234 H136 L112 210 H34"/>
    <path d="M210 252 H116 L96 272 H24"/>
    <path d="M210 272 H132 L104 300 H42"/>
    <path d="M210 290 H148 L120 318 H68"/>
    <path d="M210 306 H166 L142 330 H86"/>

    <path d="M510 218 H568 L594 192 H668"/>
    <path d="M510 234 H584 L608 210 H686"/>
    <path d="M510 252 H604 L624 272 H696"/>
    <path d="M510 272 H588 L616 300 H678"/>
    <path d="M510 290 H572 L600 318 H652"/>
    <path d="M510 306 H554 L578 330 H634"/>
  </g>

  <!-- Animated circuit line color & flowing energy pulses -->
  <g stroke="url(#circuitFlow)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="28 16">
    <animate attributeName="stroke-dashoffset" values="46;0" dur="1.2s" repeatCount="indefinite"/>
    <path d="M360 132 V24"/>
    <path d="M360 388 V496"/>
    <path d="M210 243 H126 L102 219 H72"/>
    <path d="M210 281 H140 L114 307 H84"/>
    <path d="M510 243 H594 L618 219 H648"/>
    <path d="M510 281 H580 L606 307 H636"/>
    <path d="M374 132 V68 L386 56 V26"/>
    <path d="M374 388 V452 L386 464 V494"/>
    <path d="M346 132 V68 L334 56 V26"/>
    <path d="M346 388 V452 L334 464 V494"/>
    <path d="M210 234 H136 L112 210 H34"/>
    <path d="M510 234 H584 L608 210 H686"/>
  </g>

  <!-- Terminal nodes -->
  <circle cx="360" cy="24" r="4.2" fill="{purple}">
    <animate attributeName="fill" values="{purple};{cyan};{purple}" dur="2.2s" repeatCount="indefinite"/>
    <animate attributeName="r" values="3.8;5.2;3.8" dur="1.6s" repeatCount="indefinite"/>
  </circle>
  <circle cx="334" cy="26" r="3" fill="{trace}"/>
  <circle cx="386" cy="26" r="3.2" fill="{cyan}">
    <animate attributeName="fill" values="{cyan};{purple};{cyan}" dur="2.2s" repeatCount="indefinite"/>
  </circle>
  <circle cx="316" cy="42" r="2.8" fill="{trace}"/>
  <circle cx="404" cy="42" r="2.8" fill="{trace}"/>

  <circle cx="360" cy="496" r="4.2" fill="{purple}">
    <animate attributeName="fill" values="{purple};{cyan};{purple}" dur="2.2s" repeatCount="indefinite"/>
    <animate attributeName="r" values="3.8;5.2;3.8" dur="1.6s" repeatCount="indefinite"/>
  </circle>
  <circle cx="334" cy="494" r="3" fill="{trace}"/>
  <circle cx="386" cy="494" r="3.2" fill="{cyan}">
    <animate attributeName="fill" values="{cyan};{purple};{cyan}" dur="2.2s" repeatCount="indefinite"/>
  </circle>
  <circle cx="316" cy="478" r="2.8" fill="{trace}"/>
  <circle cx="404" cy="478" r="2.8" fill="{trace}"/>

  <circle cx="52" cy="192" r="2.8" fill="{trace}"/>
  <circle cx="34" cy="210" r="3.2" fill="{purple}">
    <animate attributeName="fill" values="{purple};{cyan};{purple}" dur="2.2s" repeatCount="indefinite"/>
  </circle>
  <circle cx="72" cy="219" r="3.8" fill="{purple}">
    <animate attributeName="fill" values="{purple};{cyan};{purple}" dur="2.2s" repeatCount="indefinite"/>
    <animate attributeName="r" values="3.5;4.8;3.5" dur="1.6s" repeatCount="indefinite"/>
  </circle>
  <circle cx="24" cy="272" r="2.8" fill="{trace}"/>
  <circle cx="42" cy="300" r="3.2" fill="{purple}"/>
  <circle cx="84" cy="307" r="3.6" fill="{purple}">
    <animate attributeName="fill" values="{purple};{cyan};{purple}" dur="2.2s" repeatCount="indefinite"/>
  </circle>

  <circle cx="668" cy="192" r="2.8" fill="{trace}"/>
  <circle cx="686" cy="210" r="3.2" fill="{cyan}">
    <animate attributeName="fill" values="{cyan};{purple};{cyan}" dur="2.2s" repeatCount="indefinite"/>
  </circle>
  <circle cx="648" cy="219" r="3.8" fill="{cyan}">
    <animate attributeName="fill" values="{cyan};{purple};{cyan}" dur="2.2s" repeatCount="indefinite"/>
    <animate attributeName="r" values="3.5;4.8;3.5" dur="1.6s" repeatCount="indefinite"/>
  </circle>
  <circle cx="696" cy="272" r="2.8" fill="{trace}"/>
  <circle cx="678" cy="300" r="3.2" fill="{cyan}"/>
  <circle cx="636" cy="307" r="3.6" fill="{cyan}">
    <animate attributeName="fill" values="{cyan};{purple};{cyan}" dur="2.2s" repeatCount="indefinite"/>
  </circle>

  <!-- Circuit lines around the logo -->
  <g stroke="{trace}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">
    <path d="M360 190 V132 M346 194 V132 M374 194 V132"/>
    <path d="M360 330 V388 M346 326 V388 M374 326 V388"/>
    <path d="M302 234 H268 L244 210 H210"/>
    <path d="M298 252 H210"/>
    <path d="M300 272 H246 L224 294 H210"/>
    <path d="M306 290 H260 L236 314 H210"/>
    <path d="M418 234 H452 L476 210 H510"/>
    <path d="M422 252 H510"/>
    <path d="M420 272 H474 L496 294 H510"/>
    <path d="M414 290 H460 L484 314 H510"/>
    <path d="M402 212 L428 186 H468"/>
    <path d="M318 212 L292 186 H252"/>
  </g>
  <g stroke="url(#circuitFlow)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="22 14">
    <animate attributeName="stroke-dashoffset" values="36;0" dur="1.1s" repeatCount="indefinite"/>
    <path d="M360 190 V132"/>
    <path d="M360 330 V388"/>
    <path d="M302 234 H268 L244 210 H210"/>
    <path d="M298 252 H210"/>
    <path d="M300 272 H246 L224 294 H210"/>
    <path d="M418 234 H452 L476 210 H510"/>
    <path d="M422 252 H510"/>
    <path d="M420 272 H474 L496 294 H510"/>
    <path d="M402 212 L428 186 H468"/>
    <path d="M318 212 L292 186 H252"/>
  </g>
  <g fill="{cyan}">
    <circle cx="298" cy="252" r="3">
      <animate attributeName="fill" values="{purple};{cyan};{purple}" dur="2s" repeatCount="indefinite"/>
    </circle>
    <circle cx="422" cy="252" r="3">
      <animate attributeName="fill" values="{cyan};{purple};{cyan}" dur="2s" repeatCount="indefinite"/>
    </circle>
    <circle cx="252" cy="186" r="2.8" fill="{purple}"/>
    <circle cx="468" cy="186" r="2.8" fill="{cyan}"/>
    <circle cx="302" cy="234" r="2.8" fill="{purple}"/>
    <circle cx="418" cy="234" r="2.8" fill="{cyan}"/>
    <circle cx="300" cy="272" r="2.8" fill="{purple}"/>
    <circle cx="420" cy="272" r="2.8" fill="{cyan}"/>
  </g>

  <!-- Top-left analytics line chart card -->
  <g filter="url(#cardShadow)">
    <rect x="64" y="88" width="174" height="114" rx="12" fill="{card_bg}" stroke="{card_border}" stroke-width="1.2"/>
    <rect x="80" y="103" width="22" height="22" rx="6" fill="url(#accentBar)"/>
    <rect x="110" y="106" width="66" height="6" rx="3" fill="{muted_fill}"/>
    <rect x="110" y="116" width="44" height="5" rx="2.5" fill="{track_fill}"/>
    <path d="M82 178 L114 156 L146 164 L198 136 L220 142 V184 H82 Z" fill="url(#chartArea)"/>
    <path d="M82 178 L114 156 L146 164 L198 136" stroke="url(#accentBar)" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx="82" cy="178" r="3.5" fill="{cyan}"/>
    <circle cx="114" cy="156" r="3.5" fill="{purple}"/>
    <circle cx="146" cy="164" r="3.5" fill="{purple}"/>
    <circle cx="198" cy="136" r="3.5" fill="{cyan}"/>
  </g>

  <!-- Bottom-left bar + trend chart card -->
  <g filter="url(#cardShadow)">
    <rect x="64" y="320" width="174" height="114" rx="12" fill="{card_bg}" stroke="{card_border}" stroke-width="1.2"/>
    <rect x="80" y="334" width="76" height="6" rx="3" fill="{muted_fill}"/>
    <rect x="80" y="344" width="48" height="4" rx="2" fill="{track_fill}"/>
    <rect x="84" y="392" width="16" height="26" rx="3" fill="{track_fill}"/>
    <rect x="108" y="378" width="16" height="40" rx="3" fill="{muted_fill}"/>
    <rect x="132" y="384" width="16" height="34" rx="3" fill="{track_fill}"/>
    <rect x="156" y="366" width="16" height="52" rx="3" fill="{muted_fill}"/>
    <rect x="180" y="356" width="16" height="62" rx="3" fill="{muted_fill}"/>
    <path d="M92 400 L116 388 L140 394 L164 382 L188 364" stroke="url(#accentBar)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx="92" cy="400" r="3" fill="{purple}"/>
    <circle cx="116" cy="388" r="3" fill="{purple}"/>
    <circle cx="164" cy="382" r="3" fill="{purple}"/>
    <circle cx="188" cy="364" r="3" fill="{cyan}"/>
  </g>

  <!-- Top-right assistant feed card -->
  <g filter="url(#cardShadow)">
    <rect x="466" y="66" width="192" height="132" rx="12" fill="{card_bg}" stroke="{card_border}" stroke-width="1.2"/>
    <circle cx="488" cy="86" r="10" fill="url(#accentBar)"/>
    <rect x="506" y="81" width="104" height="7" rx="3.5" fill="{muted_fill}"/>
    <rect x="480" y="106" width="162" height="32" rx="8" fill="{track_fill}"/>
    <rect x="490" y="114" width="128" height="5" rx="2.5" fill="{muted_fill}"/>
    <rect x="490" y="124" width="96" height="5" rx="2.5" fill="{muted_fill}"/>
    <circle cx="488" cy="156" r="7" fill="{muted_fill}"/>
    <rect x="502" y="153" width="120" height="6" rx="3" fill="{track_fill}"/>
    <circle cx="488" cy="176" r="7" fill="{muted_fill}"/>
    <rect x="502" y="173" width="92" height="6" rx="3" fill="{track_fill}"/>
  </g>

  <!-- Bottom-right chat composer card -->
  <g filter="url(#cardShadow)">
    <rect x="466" y="316" width="192" height="128" rx="12" fill="{card_bg}" stroke="{card_border}" stroke-width="1.2"/>
    <circle cx="488" cy="336" r="10" fill="url(#accentBar)"/>
    <rect x="506" y="328" width="136" height="24" rx="7" fill="{track_fill}"/>
    <rect x="516" y="337" width="98" height="5" rx="2.5" fill="{muted_fill}"/>
    <rect x="494" y="360" width="148" height="28" rx="7" fill="{track_fill}"/>
    <rect x="504" y="368" width="118" height="5" rx="2.5" fill="{muted_fill}"/>
    <rect x="504" y="377" width="84" height="4" rx="2" fill="{muted_fill}"/>
    <rect x="480" y="398" width="164" height="30" rx="15" fill="{card_bg}" stroke="{card_border}" stroke-width="1.2"/>
    <circle cx="628" cy="413" r="10" fill="url(#accentBar)"/>
    <path d="M625 410l7 3-7 3v-2.2l3.5-.8-3.5-.8V410z" fill="#FFFFFF"/>
  </g>
</svg>"""
    return f"data:image/svg+xml;base64,{base64.b64encode(svg.encode('utf-8')).decode('ascii')}"


def _load_stylesheet(initial_theme: str) -> str:
    """Load chatbot.css with local splash logo, animated scene, and dark rules."""
    logo_wordmark = load_png_data_uri(
        str(FRONTEND_DIR / "assets" / "bavatini-wordmark.png")
    )
    scene_light = _splash_scene_data_uri(dark=False)
    scene_dark = _splash_scene_data_uri(dark=True)
    splash_vars = (
        ":root {\n"
        f'    --splash-logo: url("{logo_wordmark}");\n'
        f'    --splash-scene: url("{scene_light}");\n'
        "    --splash-grid: rgba(124, 58, 237, 0.045);\n"
        "}\n"
        ':root[data-theme="dark"], body[data-theme="dark"] {\n'
        f'    --splash-logo: url("{logo_wordmark}");\n'
        f'    --splash-scene: url("{scene_dark}");\n'
        "    --splash-grid: rgba(167, 139, 250, 0.07);\n"
        "}\n"
    )
    css = f"{(FRONTEND_DIR / 'styles' / 'chatbot.css').read_text(encoding='utf-8')}\n{splash_vars}"
    if initial_theme == "dark":
        css = css.replace(
            ':root[data-theme="dark"]',
            ':is(:root[data-theme="dark"], :root:not([data-theme]))',
        ).replace(
            'body[data-theme="dark"]',
            ':is(body[data-theme="dark"], body:not([data-theme]))',
        )
    return css


def configure_page() -> None:
    st.set_page_config(
        page_title="Bavatini - Let's Learn",
        page_icon=FRONTEND_DIR / "assets" / "favicon_io" / "favicon-32x32.png",
        layout="wide",
        initial_sidebar_state=_initial_sidebar_state(),
    )
    initial_theme = _initial_theme()
    st.markdown(
        f"<style>{_load_stylesheet(initial_theme)}</style>",
        unsafe_allow_html=True,
    )
    favicon_path = FRONTEND_DIR / "assets" / "favicon_io" / "favicon-32x32.png"
    favicon_data_uri = load_png_data_uri(str(favicon_path))
    components.html(
        f"""
        <script>
        (function() {{
            const parentWin = window.parent;
            const theme = parentWin.localStorage.getItem('bavatini-theme') === 'dark'
                ? 'dark' : 'light';
            parentWin.document.documentElement.dataset.theme = theme;
            if (parentWin.document.body) parentWin.document.body.dataset.theme = theme;
            parentWin.document.cookie = `bavatini-theme=${{theme}}; path=/; max-age=31536000; SameSite=Lax`;
            const favicon = parentWin.document.getElementById('bavatini-favicon')
                || parentWin.document.createElement('link');
            favicon.id = 'bavatini-favicon';
            favicon.rel = 'icon';
            favicon.type = 'image/png';
            favicon.href = '{favicon_data_uri}';
            parentWin.document.head.appendChild(favicon);
            const savedChatId = parentWin.localStorage.getItem('bavatini-active-chat');
            const url = new URL(parentWin.location.href);
            if (savedChatId && !url.searchParams.has('chat_id')) {{
                url.searchParams.set('chat_id', savedChatId);
                parentWin.location.replace(url);
            }}
            parentWin.__bavatiniReady?.();
        }})();
        </script>
        """,
        height=0,
    )


def render_browser_bridge() -> None:
    components.html(
        """
        <script>
        (function() {
            const parentWin = window.parent;
            const doc = parentWin.document;
            const activeChatId = __ACTIVE_CHAT_ID__;
            const ttsApiUrl = __API_URL__;
            if (activeChatId) {
                parentWin.localStorage.setItem('bavatini-active-chat', activeChatId);
                const url = new URL(parentWin.location.href);
                url.searchParams.set('chat_id', activeChatId);
                parentWin.history.replaceState(null, '', url);
            } else {
                parentWin.localStorage.removeItem('bavatini-active-chat');
                const url = new URL(parentWin.location.href);
                url.searchParams.delete('chat_id');
                parentWin.history.replaceState(null, '', url);
            }
            const MATERIAL_FALLBACK_SIGNS = {
                keyboard_double_arrow_right: '»',
                keyboard_double_arrow_left: '«',
                keyboard_arrow_down: '▾',
                keyboard_arrow_right: '▸',
                keyboard_arrow_up: '▴',
                close: '×',
                dark_mode: '☾',
                light_mode: '☀',
                attach_file: '+',
                comment: '+',
                search: '⌕',
                check: '✓',
                error: '!',
                warning: '!',
                info: 'i',
            };
            function replaceUnloadedMaterialIcons() {
                const fontLoaded = !doc.fonts
                    || doc.fonts.check('16px "Material Symbols Rounded"');
                doc.querySelectorAll('[data-testid="stIconMaterial"]').forEach(el => {
                    if (!el.dataset.materialName) {
                        const raw = (el.textContent || '').trim();
                        if (raw) el.dataset.materialName = raw;
                    }
                    const name = el.dataset.materialName;
                    if (!name) return;
                    if (fontLoaded) {
                        if (el.textContent !== name) el.textContent = name;
                    } else {
                        const fallback = MATERIAL_FALLBACK_SIGNS[name]
                            || name.charAt(0).toUpperCase();
                        if (el.textContent !== fallback) el.textContent = fallback;
                    }
                });
            }
            function syncThemeControl() {
                const dark = doc.documentElement.dataset.theme === 'dark';
                const themeLabel = dark
                    ? 'Switch to light mode' : 'Switch to dark mode';
                doc.querySelectorAll('.st-key-theme_toggle_toolbar button').forEach(button => {
                    if (button.getAttribute('aria-label') !== themeLabel) {
                        button.setAttribute('aria-label', themeLabel);
                    }
                    if (button.getAttribute('title') !== themeLabel) {
                        button.setAttribute('title', themeLabel);
                    }
                    const icon = button.querySelector('[data-testid="stIconMaterial"]');
                    const name = dark ? 'light_mode' : 'dark_mode';
                    if (icon && icon.textContent !== name) icon.textContent = name;
                });
                doc.querySelectorAll('.st-key-open_upload_popup button').forEach(button => {
                    if (button.getAttribute('aria-label') !== 'Upload documents') {
                        button.setAttribute('aria-label', 'Upload documents');
                    }
                    if (button.getAttribute('title') !== 'Upload documents') {
                        button.setAttribute('title', 'Upload documents');
                    }
                });
            }
            function applyTheme(theme) {
                doc.documentElement.dataset.theme = theme;
                doc.body.dataset.theme = theme;
                parentWin.localStorage.setItem('bavatini-theme', theme);
                doc.cookie = `bavatini-theme=${theme}; path=/; max-age=31536000; SameSite=Lax`;
                syncThemeControl();
            }
            const savedTheme = doc.documentElement.dataset.theme
                || parentWin.localStorage.getItem('bavatini-theme')
                || 'light';
            applyTheme(savedTheme === 'dark' ? 'dark' : 'light');
            if (parentWin.__bavatiniThemeToggleHandler) {
                doc.body.removeEventListener(
                    'click', parentWin.__bavatiniThemeToggleHandler, true
                );
            }
            parentWin.__bavatiniThemeToggleHandler = (event) => {
                const button = event.target.closest?.(
                    '.st-key-theme_toggle_toolbar button'
                );
                if (!button) return;
                event.preventDefault();
                event.stopPropagation();
                event.stopImmediatePropagation();
                doc.body.dataset.themeReady = 'true';
                applyTheme(doc.documentElement.dataset.theme === 'dark'
                    ? 'light' : 'dark');
            };
            doc.body.addEventListener(
                'click', parentWin.__bavatiniThemeToggleHandler, true
            );
            doc.body.dataset.bavatiniThemeToggleBound = 'true';
            const TTS_BASE_SPEED = 0.9;
            const TTS_DEFAULT_SPEED = 0.9;
            const TTS_SPEED_STORAGE_KEY = 'bavatini-tts-speed-v2';
            const TTS_SPEED_STEPS = [0.75, 0.9, 1, 1.25, 1.5, 1.75, 2];
            const TTS_SEEK_SECONDS = 10;
            function readSavedTtsSpeed() {
                const raw = Number(parentWin.localStorage.getItem(TTS_SPEED_STORAGE_KEY));
                return TTS_SPEED_STEPS.includes(raw) ? raw : TTS_DEFAULT_SPEED;
            }
            const ttsState = parentWin.__bavatiniTtsState || (
                parentWin.__bavatiniTtsState = {
                    audio: null,
                    controller: null,
                    activeText: null,
                    activeChatId: null,
                    isPaused: false,
                    speed: readSavedTtsSpeed(),
                    errorTimers: new WeakMap(),
                    cache: new Map(),
                }
            );
            if (!TTS_SPEED_STEPS.includes(ttsState.speed)) {
                ttsState.speed = readSavedTtsSpeed();
            }
            if (typeof ttsState.isPaused !== 'boolean') {
                ttsState.isPaused = false;
            }
            const TTS_LABELS = {
                idle: 'Listen to answer',
                loading: 'Loading audio\u2026 Click to cancel',
                playing: 'Pause reading',
                paused: 'Resume reading',
                error: 'Retry reading answer',
            };
            function formatTtsSpeed(speed) {
                return `${speed}x`;
            }
            function applyPlaybackRate(audio, speed) {
                if (!audio) return;
                audio.playbackRate = speed / TTS_BASE_SPEED;
                if ('preservesPitch' in audio) audio.preservesPitch = true;
                if ('mozPreservesPitch' in audio) audio.mozPreservesPitch = true;
                if ('webkitPreservesPitch' in audio) audio.webkitPreservesPitch = true;
            }
            function syncSpeedButtons() {
                const speedLabel = formatTtsSpeed(ttsState.speed);
                const ariaLabel = `Voice speed ${speedLabel}`;
                doc.querySelectorAll('.tts-speed-btn').forEach(button => {
                    if (button.textContent !== speedLabel) {
                        button.textContent = speedLabel;
                    }
                    if (button.getAttribute('aria-label') !== ariaLabel) {
                        button.setAttribute('aria-label', ariaLabel);
                    }
                });
            }
            function setTtsPlayerState(player, nextState, message = '') {
                if (!player) return;
                const prevTimer = ttsState.errorTimers.get(player);
                if (prevTimer) {
                    parentWin.clearTimeout(prevTimer);
                    ttsState.errorTimers.delete(player);
                }
                player.dataset.ttsState = nextState;
                const statusEl = player.querySelector('.tts-status-label');
                if (statusEl && statusEl.textContent !== message) {
                    statusEl.textContent = message;
                }
                const button = player.querySelector('.tts-play-btn');
                if (button) {
                    const label = TTS_LABELS[nextState] || TTS_LABELS.idle;
                    if (button.getAttribute('aria-label') !== label) {
                        button.setAttribute('aria-label', label);
                    }
                    if (button.getAttribute('title') !== label) {
                        button.setAttribute('title', label);
                    }
                }
            }
            function stopTts() {
                if (ttsState.controller) {
                    const ctrl = ttsState.controller;
                    ttsState.controller = null;
                    ctrl.abort();
                }
                if (ttsState.audio) {
                    const audio = ttsState.audio;
                    ttsState.audio = null;
                    audio.onended = null;
                    audio.onerror = null;
                    audio.pause();
                    audio.src = '';
                }
                ttsState.isPaused = false;
                ttsState.activeText = null;
                doc.querySelectorAll(
                    '.tts-player[data-tts-state="playing"], '
                    + '.tts-player[data-tts-state="paused"], '
                    + '.tts-player[data-tts-state="loading"]'
                ).forEach(player => setTtsPlayerState(player, 'idle', ''));
            }
            function showTtsError(player, message) {
                if (!player) return;
                setTtsPlayerState(player, 'error', message || 'Audio unavailable');
                const timer = parentWin.setTimeout(() => {
                    ttsState.errorTimers.delete(player);
                    if (player.dataset.ttsState === 'error') {
                        setTtsPlayerState(player, 'idle', '');
                    }
                }, 3500);
                ttsState.errorTimers.set(player, timer);
            }
            function seekTts(deltaSeconds) {
                if (!ttsState.audio) return;
                const current = Number.isFinite(ttsState.audio.currentTime)
                    ? ttsState.audio.currentTime : 0;
                let next = Math.max(0, current + deltaSeconds);
                if (
                    Number.isFinite(ttsState.audio.duration)
                    && ttsState.audio.duration > 0
                ) {
                    next = Math.min(ttsState.audio.duration, next);
                }
                ttsState.audio.currentTime = next;
            }
            function ensureTtsControls() {
                doc.querySelectorAll('.tts-player').forEach(player => {
                    const playBtn = player.querySelector('.tts-play-btn');
                    if (!playBtn) return;
                    let controls = player.querySelector('.tts-controls');
                    if (!controls) {
                        controls = doc.createElement('div');
                        controls.className = 'tts-controls';
                        player.appendChild(controls);
                    }
                    let speedBtn = controls.querySelector('.tts-speed-btn')
                        || player.querySelector('.tts-speed-btn');
                    if (!speedBtn) {
                        speedBtn = doc.createElement('button');
                        speedBtn.type = 'button';
                        speedBtn.className = 'tts-speed-btn';
                        speedBtn.title = 'Change voice speed';
                        const label = formatTtsSpeed(ttsState.speed);
                        speedBtn.textContent = label;
                        speedBtn.setAttribute('aria-label', `Voice speed ${label}`);
                    }
                    let rewindBtn = controls.querySelector('.tts-rewind-btn')
                        || player.querySelector('.tts-rewind-btn');
                    if (!rewindBtn) {
                        rewindBtn = doc.createElement('button');
                        rewindBtn.type = 'button';
                        rewindBtn.className = 'tts-rewind-btn';
                        rewindBtn.title = 'Rewind 10 seconds';
                        rewindBtn.setAttribute('aria-label', 'Rewind 10 seconds');
                        const icon = doc.createElement('span');
                        icon.className = 'tts-rewind-icon';
                        icon.setAttribute('aria-hidden', 'true');
                        rewindBtn.appendChild(icon);
                    }
                    let forwardBtn = controls.querySelector('.tts-forward-btn')
                        || player.querySelector('.tts-forward-btn');
                    if (!forwardBtn) {
                        forwardBtn = doc.createElement('button');
                        forwardBtn.type = 'button';
                        forwardBtn.className = 'tts-forward-btn';
                        forwardBtn.title = 'Forward 10 seconds';
                        forwardBtn.setAttribute('aria-label', 'Forward 10 seconds');
                        const icon = doc.createElement('span');
                        icon.className = 'tts-forward-icon';
                        icon.setAttribute('aria-hidden', 'true');
                        forwardBtn.appendChild(icon);
                    }
                    let stopBtn = controls.querySelector('.tts-stop-btn')
                        || player.querySelector('.tts-stop-btn');
                    if (!stopBtn) {
                        stopBtn = doc.createElement('button');
                        stopBtn.type = 'button';
                        stopBtn.className = 'tts-stop-btn';
                        stopBtn.title = 'Stop';
                        stopBtn.setAttribute('aria-label', 'Stop reading');
                        const icon = doc.createElement('span');
                        icon.className = 'tts-stop-icon';
                        icon.setAttribute('aria-hidden', 'true');
                        stopBtn.appendChild(icon);
                    }
                    if (
                        controls.children.length !== 5
                        || controls.children[0] !== speedBtn
                        || controls.children[1] !== rewindBtn
                        || controls.children[2] !== forwardBtn
                        || controls.children[3] !== stopBtn
                        || controls.children[4] !== playBtn
                    ) {
                        controls.appendChild(speedBtn);
                        controls.appendChild(rewindBtn);
                        controls.appendChild(forwardBtn);
                        controls.appendChild(stopBtn);
                        controls.appendChild(playBtn);
                    }
                });
            }
            function syncTtsButtons() {
                ensureTtsControls();
                syncSpeedButtons();
                if (!ttsState.activeText) return;
                const desiredState = ttsState.controller
                    ? 'loading'
                    : (ttsState.audio ? (ttsState.isPaused ? 'paused' : 'playing') : null);
                if (!desiredState) return;
                doc.querySelectorAll('.tts-play-btn').forEach(button => {
                    if ((button.dataset.ttsText || '').trim() !== ttsState.activeText) {
                        return;
                    }
                    const player = button.closest('.tts-player');
                    if (player && player.dataset.ttsState !== desiredState) {
                        setTtsPlayerState(player, desiredState, '');
                    }
                });
            }
            function playTtsUrl(player, text, objectUrl) {
                const audio = new parentWin.Audio(objectUrl);
                ttsState.audio = audio;
                ttsState.activeText = text;
                ttsState.isPaused = false;
                applyPlaybackRate(audio, ttsState.speed);
                setTtsPlayerState(player, 'playing', '');
                syncSpeedButtons();
                audio.onended = () => {
                    if (ttsState.audio === audio) stopTts();
                };
                audio.onerror = () => {
                    if (ttsState.audio === audio) {
                        stopTts();
                        showTtsError(player, 'Playback failed');
                    }
                };
                audio.play().catch(() => {
                    if (ttsState.audio === audio) {
                        stopTts();
                        showTtsError(player, 'Playback blocked');
                    }
                });
            }
            if (ttsState.activeChatId !== activeChatId) {
                stopTts();
                ttsState.activeChatId = activeChatId;
            }
            if (parentWin.__bavatiniTtsClickHandler) {
                doc.body.removeEventListener(
                    'click', parentWin.__bavatiniTtsClickHandler, true
                );
            }
            parentWin.__bavatiniTtsClickHandler = async (event) => {
                const rewindBtn = event.target.closest?.('.tts-rewind-btn');
                if (rewindBtn) {
                    event.preventDefault();
                    event.stopPropagation();
                    seekTts(-TTS_SEEK_SECONDS);
                    return;
                }
                const forwardBtn = event.target.closest?.('.tts-forward-btn');
                if (forwardBtn) {
                    event.preventDefault();
                    event.stopPropagation();
                    seekTts(TTS_SEEK_SECONDS);
                    return;
                }
                const stopBtn = event.target.closest?.('.tts-stop-btn');
                if (stopBtn) {
                    event.preventDefault();
                    event.stopPropagation();
                    stopTts();
                    return;
                }
                const speedBtn = event.target.closest?.('.tts-speed-btn');
                if (speedBtn) {
                    event.preventDefault();
                    event.stopPropagation();
                    const idx = TTS_SPEED_STEPS.indexOf(ttsState.speed);
                    ttsState.speed = TTS_SPEED_STEPS[(idx + 1) % TTS_SPEED_STEPS.length];
                    parentWin.localStorage.setItem(
                        TTS_SPEED_STORAGE_KEY, String(ttsState.speed)
                    );
                    if (ttsState.audio) {
                        applyPlaybackRate(ttsState.audio, ttsState.speed);
                    }
                    syncSpeedButtons();
                    return;
                }
                const button = event.target.closest?.('.tts-play-btn');
                if (!button) return;
                const player = button.closest('.tts-player');
                const text = (button.dataset.ttsText || '').trim();
                if (!player || !text) return;
                event.preventDefault();
                event.stopPropagation();
                if (player.dataset.ttsState === 'loading') {
                    stopTts();
                    return;
                }
                if (
                    player.dataset.ttsState === 'playing'
                    && ttsState.audio
                    && ttsState.activeText === text
                ) {
                    ttsState.audio.pause();
                    ttsState.isPaused = true;
                    setTtsPlayerState(player, 'paused', '');
                    return;
                }
                if (
                    player.dataset.ttsState === 'paused'
                    && ttsState.audio
                    && ttsState.activeText === text
                ) {
                    applyPlaybackRate(ttsState.audio, ttsState.speed);
                    ttsState.isPaused = false;
                    setTtsPlayerState(player, 'playing', '');
                    ttsState.audio.play().catch(() => {
                        stopTts();
                        showTtsError(player, 'Playback blocked');
                    });
                    return;
                }
                stopTts();
                ttsState.activeText = text;
                if (ttsState.cache.has(text)) {
                    playTtsUrl(player, text, ttsState.cache.get(text));
                    return;
                }
                const controller = new AbortController();
                ttsState.controller = controller;
                setTtsPlayerState(player, 'loading', '');
                try {
                    const response = await fetch(`${ttsApiUrl}/tts`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ text, speed: TTS_BASE_SPEED }),
                        signal: controller.signal,
                    });
                    if (ttsState.controller !== controller) return;
                    if (!response.ok) {
                        let detail = 'Audio unavailable';
                        try {
                            const payload = await response.json();
                            if (payload && payload.detail) detail = payload.detail;
                        } catch (_err) {}
                        ttsState.controller = null;
                        ttsState.activeText = null;
                        showTtsError(player, detail);
                        return;
                    }
                    const blob = await response.blob();
                    if (ttsState.controller !== controller) return;
                    ttsState.controller = null;
                    const objectUrl = parentWin.URL.createObjectURL(blob);
                    ttsState.cache.set(text, objectUrl);
                    if (ttsState.cache.size > 20) {
                        const oldestKey = ttsState.cache.keys().next().value;
                        const oldestUrl = ttsState.cache.get(oldestKey);
                        ttsState.cache.delete(oldestKey);
                        if (oldestUrl) parentWin.URL.revokeObjectURL(oldestUrl);
                    }
                    playTtsUrl(player, text, objectUrl);
                } catch (err) {
                    if (err && err.name === 'AbortError') return;
                    if (ttsState.controller === controller) {
                        ttsState.controller = null;
                        ttsState.activeText = null;
                        showTtsError(player, 'Cannot reach TTS service');
                    }
                }
            };
            doc.body.addEventListener(
                'click', parentWin.__bavatiniTtsClickHandler, true
            );
            function fillChatInput(text) {
                const textarea = doc.querySelector(
                    '[data-testid="stChatInputTextArea"], '
                    + '[data-testid="stChatInput"] textarea'
                );
                if (!textarea || textarea.disabled) return false;
                const descriptor = parentWin.HTMLTextAreaElement
                    && Object.getOwnPropertyDescriptor(
                        parentWin.HTMLTextAreaElement.prototype,
                        'value'
                    );
                if (descriptor && typeof descriptor.set === 'function') {
                    descriptor.set.call(textarea, text);
                } else {
                    textarea.value = text;
                }
                if (
                    textarea._valueTracker
                    && typeof textarea._valueTracker.setValue === 'function'
                ) {
                    textarea._valueTracker.setValue(text === '' ? ' ' : '');
                }
                textarea.dispatchEvent(
                    new parentWin.Event('input', { bubbles: true })
                );
                textarea.dispatchEvent(
                    new parentWin.Event('change', { bubbles: true })
                );
                textarea.focus();
                try {
                    textarea.setSelectionRange(text.length, text.length);
                } catch (_err) {}
                return true;
            }
            if (parentWin.__bavatiniReuseClickHandler) {
                doc.body.removeEventListener(
                    'click', parentWin.__bavatiniReuseClickHandler, true
                );
            }
            parentWin.__bavatiniReuseClickHandler = (event) => {
                const button = event.target.closest?.('.user-reuse-btn');
                if (!button) return;
                const question = button.dataset.reuseQuestion || '';
                if (!question.trim()) return;
                event.preventDefault();
                event.stopPropagation();
                fillChatInput(question);
                parentWin.navigator?.clipboard?.writeText?.(question)
                    ?.catch?.(() => {});
                button.dataset.reuseState = 'copied';
                if (button.__reuseTimer) {
                    parentWin.clearTimeout(button.__reuseTimer);
                }
                button.__reuseTimer = parentWin.setTimeout(() => {
                    delete button.dataset.reuseState;
                    button.__reuseTimer = null;
                }, 1100);
            };
            doc.body.addEventListener(
                'click', parentWin.__bavatiniReuseClickHandler, true
            );
            function positionWelcome() {
                if (!doc.querySelector('.main-header')) return;
                const main = doc.querySelector('.stMain');
                if (main) main.scrollTop = 0;
            }
            function syncDefaultSidebarState() {
                const mode = parentWin.innerWidth <= 768 ? 'mobile' : 'desktop';
                if (parentWin.__bavatiniSidebarBreakpoint === mode) return;
                const sidebar = doc.querySelector('[data-testid="stSidebar"]');
                if (!sidebar) return;
                parentWin.__bavatiniSidebarBreakpoint = mode;
                const expanded = sidebar.getAttribute('aria-expanded') === 'true';
                if (mode === 'mobile' && expanded) {
                    const collapseBtn = doc.querySelector(
                        '[data-testid="stSidebarCollapseButton"] button'
                    );
                    if (collapseBtn) collapseBtn.click();
                } else if (mode === 'desktop' && !expanded) {
                    const expandBtn = doc.querySelector(
                        '[data-testid="stExpandSidebarButton"] button, '
                        + '[data-testid="stSidebarCollapsedControl"] button, '
                        + '[data-testid="stExpandSidebarButton"]'
                    );
                    if (expandBtn) expandBtn.click();
                }
            }
            function alignComposerControls() {
                syncThemeControl();
                replaceUnloadedMaterialIcons();
                syncDefaultSidebarState();
                syncTtsButtons();
                const submitBtn = doc.querySelector(
                    '[data-testid="stChatInputSubmitButton"]'
                );
                const stopWrap = doc.querySelector('.st-key-stop_request');
                if (submitBtn && stopWrap) {
                    const rect = submitBtn.getBoundingClientRect();
                    if (rect.width && rect.height) {
                        stopWrap.style.position = 'fixed';
                        stopWrap.style.top = (rect.top + rect.height / 2) + 'px';
                        stopWrap.style.left = (rect.left + rect.width / 2) + 'px';
                        stopWrap.style.right = 'auto';
                        stopWrap.style.bottom = 'auto';
                        stopWrap.style.transform = 'translate(-50%, -50%)';
                        stopWrap.style.margin = '0';
                        stopWrap.style.zIndex = '102';
                    }
                }
                const drawer = doc.querySelector('.st-key-knowledge_upload_drawer');
                const sidebarForDrawer = doc.querySelector('[data-testid="stSidebar"]');
                if (drawer && sidebarForDrawer) {
                    const sidebarRect = sidebarForDrawer.getBoundingClientRect();
                    const left = sidebarRect.width > 0 && sidebarRect.right > 0
                        ? Math.round(sidebarRect.right) : 0;
                    const leftPx = left + 'px';
                    const widthPx = Math.max(parentWin.innerWidth - left, 0) + 'px';
                    if (drawer.style.left !== leftPx) drawer.style.left = leftPx;
                    if (drawer.style.width !== widthPx) drawer.style.width = widthPx;
                }
            }
            const observer = new MutationObserver(alignComposerControls);
            observer.observe(doc.body, { childList: true, subtree: true });
            const resizeObserver = new ResizeObserver(alignComposerControls);
            resizeObserver.observe(doc.body);
            const sidebarEl = doc.querySelector('[data-testid="stSidebar"]');
            if (sidebarEl) resizeObserver.observe(sidebarEl);
            parentWin.addEventListener('resize', alignComposerControls);
            parentWin.__stopBtnCleanup?.();
            parentWin.__stopBtnCleanup = function() {
                observer.disconnect();
                resizeObserver.disconnect();
                parentWin.removeEventListener('resize', alignComposerControls);
            };
            alignComposerControls();
            doc.fonts?.ready?.then(replaceUnloadedMaterialIcons);
            parentWin.requestAnimationFrame(() => {
                alignComposerControls();
                doc.documentElement.dataset.bavatiniReady = 'true';
            });
            positionWelcome();
            const timer = parentWin.setInterval(positionWelcome, 100);
            parentWin.setTimeout(() => parentWin.clearInterval(timer), 2500);
        })();
        </script>
        """.replace(
            "__ACTIVE_CHAT_ID__", json.dumps(st.session_state.current_chat_id)
        ).replace(
            "__API_URL__", json.dumps(API_URL)
        ),
        height=0,
    )
