"""Conversation and theme sidebar."""

from datetime import datetime

import streamlit as st

from src.api import chat_history
from src.frontend.components.state import history_call, stop_request
from src.frontend.components.ui import FRONTEND_DIR, load_png_data_uri


def render_sidebar() -> None:
    with st.sidebar:
        logo_light = FRONTEND_DIR / "assets" / "bavatino-logo.png"
        logo_dark = FRONTEND_DIR / "assets" / "bavatino-logo-white.png"
        st.markdown(
            '<div class="brand-logo-wrap">'
            f'<img class="brand-logo-light" src="{load_png_data_uri(str(logo_light))}" alt="Bavatino">'
            f'<img class="brand-logo-dark" src="{load_png_data_uri(str(logo_dark))}" alt="Bavatino">'
            "</div>",
            unsafe_allow_html=True,
        )
        search = st.text_input(
            "Find a conversation",
            placeholder="Find a conversation",
            label_visibility="collapsed",
        )
        chats = history_call(chat_history.list_chats)
        st.markdown(
            '<div class="chat-list-heading">'
            f"<span>My conversations ({len(chats)})</span></div>",
            unsafe_allow_html=True,
        )
        matching_chats = sorted(
            (
                chat
                for chat in chats
                if search.casefold() in chat["title"].casefold()
            ),
            key=lambda chat: datetime.fromisoformat(chat["updated_at"]).timestamp(),
            reverse=True,
        )
        if not matching_chats:
            empty_text = (
                "No matching conversations"
                if search
                else "No conversations yet"
            )
            st.markdown(
                f'<div class="chat-list-empty">{empty_text}</div>',
                unsafe_allow_html=True,
            )
        with st.container(key="chat_history_container"):
            for chat in matching_chats:
                updated = (
                    datetime.fromisoformat(chat["updated_at"])
                    .astimezone()
                    .strftime("%b %d, %Y · %H:%M:%S")
                )
                if st.button(
                    f'{chat["title"]}  \n*{updated}*',
                    key=f'history_{chat["id"]}',
                    type=(
                        "primary"
                        if chat["id"] == st.session_state.current_chat_id
                        else "secondary"
                    ),
                    use_container_width=True,
                ):
                    if st.session_state.active_request:
                        stop_request()
                    st.session_state.current_chat_id = chat["id"]
                    st.session_state.pending_question = None
                    st.session_state.pending_category = None
                    st.session_state.chat_error = None
                    st.session_state.knowledge_upload_open = False
                    st.rerun()
        with st.container(key="sidebar_footer"):
            if st.button(
                "New conversation",
                use_container_width=True,
                key="new_chat",
            ):
                if st.session_state.active_request:
                    stop_request()
                st.session_state.messages = []
                st.session_state.current_chat_id = None
                st.session_state.pending_question = None
                st.session_state.pending_category = None
                st.session_state.chat_error = None
                st.session_state.knowledge_upload_open = False
                st.rerun()
            st.markdown(
                '<div class="sidebar-copyright">'
                "Copyright © 2026 - All Right Reserved."
                "</div>",
                unsafe_allow_html=True,
            )

    with st.container(key="theme_toggle_toolbar"):
        st.button(
            "◐",
            key="toggle_theme",
            help="Switch theme",
        )
