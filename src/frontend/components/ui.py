"""Shared frontend rendering, assets, and browser integration."""

import base64
import json
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from src.agent.issue_logging import get_issue_logger

API_URL = "http://localhost:8000"
FRONTEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = Path(__file__).resolve().parents[3]
issue_logger = get_issue_logger()


@st.cache_resource
def request_store():
    return {}


@st.cache_data
def load_png_data_uri(path: str) -> str:
    image = Path(path).read_bytes()
    return f"data:image/png;base64,{base64.b64encode(image).decode('ascii')}"


@st.cache_data
def load_svg_data_uri(name: str) -> str:
    svg = (FRONTEND_DIR / "assets" / "icons" / f"{name}.svg").read_bytes()
    return f"data:image/svg+xml;base64,{base64.b64encode(svg).decode('ascii')}"


def _local_icon_css() -> str:
    icons = ("comment", "dark_mode", "light_mode", "close", "attach_file")
    vars_css = "\n".join(
        f'    --icon-{name.replace("_", "-")}: url("{load_svg_data_uri(name)}");'
        for name in icons
    )
    return f":root {{\n{vars_css}\n}}\n"


@st.cache_data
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


def configure_page() -> None:
    st.set_page_config(
        page_title="Bavatino - Let's Learn",
        page_icon=FRONTEND_DIR / "assets" / "favicon_io" / "favicon-32x32.png",
        layout="wide",
        initial_sidebar_state="auto",
    )
    favicon_path = FRONTEND_DIR / "assets" / "favicon_io" / "favicon-32x32.png"
    favicon_data_uri = load_png_data_uri(str(favicon_path))
    components.html(
        f"""
        <script>
        (function() {{
            const parentWin = window.parent;
            const theme = parentWin.localStorage.getItem('bavatino-theme') === 'dark'
                ? 'dark' : 'light';
            parentWin.document.documentElement.dataset.theme = theme;
            if (parentWin.document.body) parentWin.document.body.dataset.theme = theme;
            const favicon = parentWin.document.getElementById('bavatino-favicon')
                || parentWin.document.createElement('link');
            favicon.id = 'bavatino-favicon';
            favicon.rel = 'icon';
            favicon.type = 'image/png';
            favicon.href = '{favicon_data_uri}';
            parentWin.document.head.appendChild(favicon);
            const savedChatId = parentWin.localStorage.getItem('bavatino-active-chat');
            const url = new URL(parentWin.location.href);
            if (savedChatId && !url.searchParams.has('chat_id')) {{
                url.searchParams.set('chat_id', savedChatId);
                parentWin.location.replace(url);
            }}
            parentWin.__bavatinoReady?.();
        }})();
        </script>
        """,
        height=0,
    )
    css_path = FRONTEND_DIR / "styles" / "chatbot.css"
    st.markdown(
        f"<style>{_local_icon_css()}{css_path.read_text(encoding='utf-8')}</style>",
        unsafe_allow_html=True,
    )


def render_browser_bridge() -> None:
    components.html(
        """
        <script>
        (function() {
            const parentWin = window.parent;
            const doc = parentWin.document;
            const activeChatId = __ACTIVE_CHAT_ID__;
            if (activeChatId) {
                parentWin.localStorage.setItem('bavatino-active-chat', activeChatId);
                const url = new URL(parentWin.location.href);
                url.searchParams.set('chat_id', activeChatId);
                parentWin.history.replaceState(null, '', url);
            } else {
                parentWin.localStorage.removeItem('bavatino-active-chat');
                const url = new URL(parentWin.location.href);
                url.searchParams.delete('chat_id');
                parentWin.history.replaceState(null, '', url);
            }
            function syncThemeControl() {
                const dark = doc.documentElement.dataset.theme === 'dark';
                doc.querySelectorAll('.st-key-theme_toggle_toolbar button').forEach(button => {
                    button.setAttribute('aria-label', dark
                        ? 'Switch to light mode' : 'Switch to dark mode');
                    const icon = button.querySelector('[data-testid="stIconMaterial"]');
                    const name = dark ? 'light_mode' : 'dark_mode';
                    if (icon && icon.textContent !== name) icon.textContent = name;
                });
            }
            function applyTheme(theme) {
                doc.documentElement.dataset.theme = theme;
                doc.body.dataset.theme = theme;
                parentWin.localStorage.setItem('bavatino-theme', theme);
                syncThemeControl();
            }
            const savedTheme = doc.documentElement.dataset.theme
                || parentWin.localStorage.getItem('bavatino-theme')
                || 'light';
            applyTheme(savedTheme === 'dark' ? 'dark' : 'light');
            if (parentWin.__bavatinoThemeToggleHandler) {
                doc.body.removeEventListener(
                    'click', parentWin.__bavatinoThemeToggleHandler, true
                );
            }
            parentWin.__bavatinoThemeToggleHandler = (event) => {
                const button = event.target.closest?.(
                    '.st-key-theme_toggle_toolbar button'
                );
                if (!button) return;
                event.preventDefault();
                event.stopPropagation();
                event.stopImmediatePropagation();
                applyTheme(doc.documentElement.dataset.theme === 'dark'
                    ? 'light' : 'dark');
            };
            doc.body.addEventListener(
                'click', parentWin.__bavatinoThemeToggleHandler, true
            );
            doc.body.dataset.bavatinoThemeToggleBound = 'true';
            function bindUploadPopupTrigger() {
                if (parentWin.__bavatinoUploadPopupHandler) {
                    doc.body.removeEventListener(
                        'click', parentWin.__bavatinoUploadPopupHandler, true
                    );
                }
                parentWin.__bavatinoUploadPopupHandler = (event) => {
                    const uploadButton = event.target.closest?.(
                        '[data-testid="stChatInput"] button[aria-label="Upload files"]'
                    );
                    if (!uploadButton) return;
                    event.preventDefault();
                    event.stopPropagation();
                    event.stopImmediatePropagation();
                    const popupButtons = [
                        ...doc.querySelectorAll('.st-key-open_upload_popup button')
                    ].filter(button => button.isConnected);
                    const popupButton = popupButtons.at(-1);
                    if (!popupButton) return;
                    parentWin.setTimeout(() => popupButton.click(), 0);
                };
                doc.body.addEventListener(
                    'click', parentWin.__bavatinoUploadPopupHandler, true
                );
                doc.body.dataset.bavatinoUploadPopupBound = 'true';
            }
            bindUploadPopupTrigger();
            function positionWelcome() {
                if (!doc.querySelector('.main-header')) return;
                const main = doc.querySelector('.stMain');
                if (main) main.scrollTop = 0;
            }
            function alignComposerControls() {
                syncThemeControl();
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
            parentWin.requestAnimationFrame(alignComposerControls);
            positionWelcome();
            const timer = parentWin.setInterval(positionWelcome, 100);
            parentWin.setTimeout(() => parentWin.clearInterval(timer), 2500);
        })();
        </script>
        """.replace(
            "__ACTIVE_CHAT_ID__", json.dumps(st.session_state.current_chat_id)
        ),
        height=0,
    )
