"""Welcome, conversation, composer, and request components."""

import re
import threading
import time
import uuid
from html import escape

import requests
import streamlit as st

from src.frontend.components.state import save_message, stop_request
from src.frontend.components.ui import (
    API_URL,
    PROJECT_ROOT,
    issue_logger,
    load_suggestions,
    request_store,
)


def render_response_header(latency_ms: int) -> None:
    st.markdown(
        '<div class="response-header">'
        f'<span class="completion-meta">Completed in {latency_ms / 1000:.2f} s'
        "</span></div>",
        unsafe_allow_html=True,
    )


def render_confidence(confidence: float) -> None:
    high = confidence >= 0.85
    st.markdown(
        '<span class="answer-meta confidence-meta">'
        f'<span class="{"confidence-high" if high else "confidence-low"}">'
        f"Confidence: {confidence:.0%}</span> · "
        f'{"Verify this answer." if high else "Verify this answer carefully."}'
        " The Agent could make mistakes.</span>",
        unsafe_allow_html=True,
    )


def format_answer(answer: str) -> str:
    escaped_currency = re.sub(r"(?<!\\)\$(?=\d)", r"\\$", answer)
    return re.sub(
        r"(?im)^Source:\s*(.+?)\s*$",
        lambda match: f"*Source: {match.group(1)}*",
        escaped_currency,
    )


def _render_answer(data: dict) -> None:
    with st.chat_message("assistant"):
        render_response_header(data["latency_ms"])
        st.markdown(format_answer(data["answer"]))
        render_confidence(data["confidence"])
    save_message(
        {
            "role": "assistant",
            "content": data["answer"],
            "meta": {
                "sources": data["sources"],
                "confidence": data["confidence"],
                "latency_ms": data["latency_ms"],
                "ok": data["ok"],
            },
        }
    )


def _request_worker(request_id: str, question: str, category: str | None) -> None:
    request = request_store()[request_id]
    try:
        response = requests.post(
            f"{API_URL}/query",
            json={"question": question, "category": category},
            timeout=30,
        )
        response.raise_for_status()
        if not request["cancelled"].is_set():
            request["data"] = response.json()
    except requests.exceptions.ConnectionError:
        request["error"] = (
            "Cannot reach the API. Make sure `python main.py` is running."
        )
    except requests.exceptions.HTTPError as exc:
        issue_logger.error(
            "Connection API request returned HTTP %s",
            exc.response.status_code,
        )
        try:
            detail = exc.response.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        request["error"] = f"Error: {detail or exc}"
    except Exception as exc:
        issue_logger.error(
            "Connection API request failed: %s", type(exc).__name__
        )
        request["error"] = f"Error: {exc}"
    finally:
        request["complete"].set()


def _finish_request(request_id: str) -> None:
    request = request_store().get(request_id)
    if not request:
        return
    st.session_state.active_request = None
    st.session_state.request_in_progress = False
    if request["cancelled"].is_set():
        request_store().pop(request_id, None)
        return
    st.session_state.chat_error = request["error"]
    if request["data"]:
        _render_answer(request["data"])
    request_store().pop(request_id, None)


def _ask_and_render(question: str, category: str | None = None) -> None:
    request_id = uuid.uuid4().hex
    request_store()[request_id] = {
        "cancelled": threading.Event(),
        "complete": threading.Event(),
        "data": None,
        "error": None,
        "started_at": time.monotonic(),
    }
    st.session_state.active_request = request_id
    st.session_state.request_in_progress = True
    threading.Thread(
        target=_request_worker,
        args=(request_id, question, category),
        daemon=True,
    ).start()
    request = request_store()[request_id]
    request["complete"].wait(0.2)
    if request["complete"].is_set():
        _finish_request(request_id)
    else:
        st.rerun()


@st.fragment(run_every=0.15)
def _render_processing_request() -> None:
    request_id = st.session_state.active_request
    request = request_store().get(request_id) if request_id else None
    if not request:
        return
    st.markdown(
        '<div class="processing-state" aria-hidden="true"></div>',
        unsafe_allow_html=True,
    )
    st.button("■", key="stop_request", help="Stop response", on_click=stop_request)
    elapsed = time.monotonic() - request["started_at"]
    st.markdown(
        '<span class="processing-caption">Reasoning, please wait... in '
        f"{elapsed:.1f} seconds.</span>",
        unsafe_allow_html=True,
    )
    if request["complete"].is_set():
        _finish_request(request_id)
        st.rerun(scope="app")


def _render_welcome() -> None:
    if st.session_state.messages or st.session_state.pending_question:
        return
    st.markdown(
        '<div class="main-header">'
            '<span class="welcome-eyebrow">Bavatino Intelligent Proffessional Assistant</span>'
            '<span class="welcome-title">Hello friend,<br>'
                "<span>let's learn.</span></span>"
            "<span class=\"main-subtitle\">"
                "Get knowledgeable, personalized, performance-driven guidance for your needs."
                "<br>Choose a topic below to explore or start asking anything."
            "</span>"
        "</div>",
        unsafe_allow_html=True,
    )
    suggestions = load_suggestions(
        str(PROJECT_ROOT / "data" / "suggestions.json")
    )
    st.markdown('<div class="suggestion-list">', unsafe_allow_html=True)
    for index, suggestion in enumerate(suggestions):
        if st.button(
            f"{suggestion['label']}: {suggestion['question']}",
            use_container_width=True,
            key=f"sug_{index}",
        ):
            st.session_state.pending_question = suggestion["question"]
            st.session_state.pending_category = suggestion["category"]
            st.rerun()
    st.markdown("</div>", unsafe_allow_html=True)


def _render_messages() -> None:
    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            if message["role"] == "user":
                st.markdown(
                    f'<div class="user-question">{escape(message["content"])}</div>',
                    unsafe_allow_html=True,
                )
            else:
                metadata = message.get("meta", {})
                if metadata:
                    render_response_header(metadata.get("latency_ms", 0))
                st.markdown(format_answer(message["content"]))
                if metadata:
                    render_confidence(metadata.get("confidence", 0))
    if st.session_state.chat_error:
        with st.chat_message("assistant"):
            st.error(st.session_state.chat_error)
    if st.session_state.active_request:
        _render_processing_request()


def _process_pending_question() -> None:
    if not st.session_state.pending_question:
        return
    question = st.session_state.pending_question
    category = st.session_state.pending_category
    st.session_state.pending_question = None
    st.session_state.pending_category = None
    st.session_state.chat_error = None
    save_message({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(
            f'<div class="user-question">{escape(question)}</div>',
            unsafe_allow_html=True,
        )
    _ask_and_render(question, category)
    st.rerun()


def _handle_composer_uploads(uploaded_files: list) -> None:
    staged_results = []
    upload_category = st.session_state.get("latest_upload_category", "upload")
    for uploaded_file in uploaded_files:
        try:
            response = requests.post(
                f"{API_URL}/datasets/imports",
                files={
                    "file": (
                        uploaded_file.name,
                        uploaded_file.getvalue(),
                        uploaded_file.type or "application/octet-stream",
                    )
                },
                data={"category": upload_category},
                timeout=180,
            )
        except requests.RequestException as exc:
            issue_logger.error(
                "Dataset upload request failed: %s", type(exc).__name__
            )
            staged_results.append(
                {
                    "filename": uploaded_file.name,
                    "error": "Unable to reach the API.",
                }
            )
        else:
            if response.ok:
                staged_results.append(response.json())
                st.session_state.latest_upload_category = upload_category
            else:
                try:
                    detail = response.json().get("detail")
                except (ValueError, AttributeError):
                    detail = None
                staged_results.append(
                    {
                        "filename": uploaded_file.name,
                        "error": detail or "Dataset extraction failed.",
                    }
                )
    st.session_state.chat_upload_results = staged_results
    st.session_state.knowledge_upload_open = True
    st.session_state.pop("pending_dataset_imports", None)
    st.rerun()


def render_chat() -> None:
    _render_welcome()
    _render_messages()
    _process_pending_question()
    submission = st.chat_input(
        "Ask anything...",
        accept_file="multiple",
        file_type=["png", "jpg", "jpeg", "pdf", "txt", "csv", "md"],
        max_upload_size=15,
    )
    if not submission:
        return
    prompt = submission.text.strip()
    if submission.files:
        _handle_composer_uploads(submission.files)
    if prompt:
        st.session_state.chat_error = None
        save_message({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(
                f'<div class="user-question">{escape(prompt)}</div>',
                unsafe_allow_html=True,
            )
        _ask_and_render(prompt)
