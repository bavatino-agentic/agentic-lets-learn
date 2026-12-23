"""Welcome, conversation, composer, and request components."""

import re
import threading
import time
import uuid
from html import escape

import requests
import streamlit as st

from src.agent.settings import SUGGESTIONS_FILE
from src.frontend.components.state import save_message, stop_request
from src.frontend.components.ui import (
    API_URL,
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


def _normalize_source_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").casefold()).strip()


def _lookup_source_link(doc_id: str, source_links: dict[str, dict]) -> dict | None:
    if doc_id in source_links:
        return source_links[doc_id]
    normalized = _normalize_source_key(doc_id)
    if not normalized:
        return None
    for key, link in source_links.items():
        if _normalize_source_key(key) == normalized:
            return link
    return None


@st.cache_data(ttl=60, show_spinner=False)
def _load_approved_source_index() -> dict[str, dict]:
    try:
        response = requests.get(
            f"{API_URL}/datasets/imports",
            params={"status": "approved"},
            timeout=2,
        )
        response.raise_for_status()
        imports = response.json().get("imports", [])
    except (requests.RequestException, ValueError, AttributeError):
        return {}
    index: dict[str, dict] = {}
    for item in imports:
        filename = item.get("filename") or ""
        url = item.get("file_url") or (
            f"/datasets/imports/{item['id']}/file" if item.get("id") else ""
        )
        if not filename or not url:
            continue
        stem = re.sub(r"\.[^.]+$", "", filename)
        link = {
            "import_id": item.get("id", ""),
            "filename": filename,
            "record_key": item.get("record_key") or "",
            "title": (item.get("extracted") or {}).get("title", stem),
            "media_type": item.get("media_type", ""),
            "url": url,
        }
        for candidate in (stem, filename, item.get("record_key", ""), link["title"]):
            norm = _normalize_source_key(candidate)
            if norm and norm not in index:
                index[norm] = link
    return index


def _resolve_legacy_source_links(sources: list[str]) -> dict[str, dict]:
    if not sources:
        return {}
    index = _load_approved_source_index()
    if not index:
        return {}
    links: dict[str, dict] = {}
    for doc_id in sources:
        if not isinstance(doc_id, str):
            continue
        match = index.get(_normalize_source_key(doc_id))
        if match:
            links[doc_id] = match
    return links


_STRUCTURED_MD_LINE_PATTERN = re.compile(
    r"^(?:```|\||>|#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|(?:[-*_]\s*){3,}$)"
)


def _preserve_markdown_line_breaks(text: str) -> str:
    """Turn single-newline prose breaks into Markdown paragraphs without breaking structured blocks."""
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    result: list[str] = []
    in_code_fence = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            result.append(line)
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            result.append(line)
            continue
        if (
            result
            and stripped
            and result[-1].strip()
            and not _STRUCTURED_MD_LINE_PATTERN.match(stripped)
            and not _STRUCTURED_MD_LINE_PATTERN.match(result[-1].strip())
        ):
            result.append("")
        result.append(line)
    return "\n".join(result)


def format_answer(answer: str, source_links: dict | None = None) -> str:
    escaped_currency = re.sub(r"(?<!\\)\$(?=\d)", r"\\$", answer)
    spaced_answer = _preserve_markdown_line_breaks(escaped_currency)

    def _replace_source_line(match: re.Match) -> str:
        raw_sources = match.group(1)
        tokens = re.findall(r"\[[^\]]+\]|[^,]+", raw_sources)
        formatted_items: list[str] = []
        for token in tokens:
            item = token.strip()
            if not item:
                continue
            if "](" in item:
                if item not in formatted_items:
                    formatted_items.append(item)
                continue
            display = item[1:-1].strip() if item.startswith("[") and item.endswith("]") else item
            doc_id = display.split("|", 1)[0].strip()
            link = _lookup_source_link(doc_id, source_links) if source_links else None
            if link and link.get("url"):
                url = link["url"]
                if url.startswith("/"):
                    url = f"{API_URL}{url}"
                label = (link.get("record_key") or doc_id).strip()
                safe_label = label.replace("[", r"\[").replace("]", r"\]")
                formatted = f"[{safe_label}]({url})"
            else:
                formatted = doc_id
            if formatted and formatted not in formatted_items:
                formatted_items.append(formatted)
        return f"*Source: {', '.join(formatted_items)}*"

    return re.sub(
        r"(?im)^Source:\s*(.+?)\s*$",
        _replace_source_line,
        spaced_answer,
    )


def _render_file_attachment(attachment: dict) -> None:
    if not attachment or not attachment.get("url"):
        return
    file_url = f"{API_URL}{attachment['url']}"
    filename = attachment.get("filename", "document")
    media_type = attachment.get("media_type", "")
    st.link_button(f"Open {filename} in new tab", file_url)
    if media_type == "application/pdf":
        st.iframe(file_url, height=560)
    elif media_type.startswith("image/"):
        st.image(file_url, caption=filename)
    elif media_type.startswith("text/"):
        try:
            response = requests.get(file_url, timeout=10)
            response.raise_for_status()
            text_content = response.text
        except requests.RequestException:
            st.warning(f"Unable to preview {filename}. Use the link above to open it.")
            return
        if media_type == "text/markdown" or filename.lower().endswith(".md"):
            st.markdown(text_content)
        else:
            language = "csv" if filename.lower().endswith(".csv") else "text"
            st.code(text_content, language=language)


def _render_clarification_options(options: list[dict], message_index: int) -> None:
    for opt_idx, option in enumerate(options):
        label = option.get("label") or option.get("question") or ""
        prompt = option.get("question") or label
        if not label or not prompt:
            continue
        if st.button(
            label,
            key=f"clarify_{message_index}_{opt_idx}",
            use_container_width=True,
        ):
            st.session_state.pending_question = prompt
            st.session_state.pending_category = option.get("category")
            st.rerun()


def _render_answer(data: dict) -> None:
    attachment = data.get("file_attachment")
    source_links = data.get("source_links") or {}
    clarification_options = data.get("clarification_options") or []
    with st.chat_message("assistant"):
        render_response_header(data["latency_ms"])
        st.markdown(format_answer(data["answer"], source_links))
        if attachment:
            _render_file_attachment(attachment)
        if not clarification_options:
            render_confidence(data["confidence"])
    meta = {
        "sources": data["sources"],
        "confidence": data["confidence"],
        "latency_ms": data["latency_ms"],
        "ok": data["ok"],
    }
    if attachment:
        meta["file_attachment"] = attachment
    if source_links:
        meta["source_links"] = source_links
    if clarification_options:
        meta["clarification_options"] = clarification_options
    save_message(
        {
            "role": "assistant",
            "content": data["answer"],
            "meta": meta,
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
    suggestions = load_suggestions(str(SUGGESTIONS_FILE))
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
    last_index = len(st.session_state.messages) - 1
    for message_index, message in enumerate(st.session_state.messages):
        with st.chat_message(message["role"]):
            if message["role"] == "user":
                st.markdown(
                    f'<div class="user-question">{escape(message["content"])}</div>',
                    unsafe_allow_html=True,
                )
            else:
                metadata = message.get("meta", {})
                clarification_options = metadata.get("clarification_options") or []
                if metadata:
                    render_response_header(metadata.get("latency_ms", 0))
                source_links = metadata.get("source_links") or _resolve_legacy_source_links(
                    metadata.get("sources", [])
                )
                st.markdown(format_answer(message["content"], source_links))
                if metadata.get("file_attachment"):
                    _render_file_attachment(metadata["file_attachment"])
                if (
                    clarification_options
                    and message_index == last_index
                    and not st.session_state.active_request
                ):
                    _render_clarification_options(clarification_options, message_index)
                if metadata and not clarification_options:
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


def render_chat() -> None:
    _render_welcome()
    _render_messages()
    _process_pending_question()
    submission = st.chat_input("Ask anything...")
    if not submission:
        return
    prompt = submission.strip()
    if prompt:
        st.session_state.chat_error = None
        save_message({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(
                f'<div class="user-question">{escape(prompt)}</div>',
                unsafe_allow_html=True,
            )
        _ask_and_render(prompt)
        st.rerun()
