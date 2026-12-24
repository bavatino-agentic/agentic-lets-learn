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


_SOURCE_LINE_PATTERN = re.compile(r"(?im)^Source:\s*(.+?)\s*$")
_SOURCE_TOKEN_PATTERN = re.compile(r"\[[^\]]+\]\([^)]+\)|\[[^\]]+\]|[^,]+")
_MD_LINK_PATTERN = re.compile(r"^\[([^\]]+)\]\(([^)]+)\)$")


def _parse_source_items(
    raw_sources: str,
    source_links: dict | None = None,
) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for token in _SOURCE_TOKEN_PATTERN.findall(raw_sources or ""):
        item = token.strip()
        if not item:
            continue
        md_match = _MD_LINK_PATTERN.match(item)
        if md_match:
            label = md_match.group(1).strip()
            url = md_match.group(2).strip()
        else:
            display = (
                item[1:-1].strip()
                if item.startswith("[") and item.endswith("]")
                else item
            )
            doc_id = display.split("|", 1)[0].strip()
            link = _lookup_source_link(doc_id, source_links) if source_links else None
            if link and link.get("url"):
                url = link["url"]
                if url.startswith("/"):
                    url = f"{API_URL}{url}"
                label = (link.get("record_key") or doc_id).strip()
            else:
                label = doc_id
                url = ""
        key = (label, url)
        if label and key not in seen:
            seen.add(key)
            items.append({"label": label, "url": url})
    return items


def format_answer(answer: str, source_links: dict | None = None) -> str:
    escaped_currency = re.sub(r"(?<!\\)\$(?=\d)", r"\\$", answer)
    spaced_answer = _preserve_markdown_line_breaks(escaped_currency)

    def _replace_source_line(match: re.Match) -> str:
        formatted_items: list[str] = []
        for entry in _parse_source_items(match.group(1), source_links):
            label = entry["label"]
            url = entry["url"]
            if url:
                safe_label = label.replace("[", r"\[").replace("]", r"\]")
                formatted_items.append(f"[{safe_label}]({url})")
            else:
                formatted_items.append(label)
        return f"*Source: {', '.join(formatted_items)}*"

    return _SOURCE_LINE_PATTERN.sub(_replace_source_line, spaced_answer)


_LIST_OR_BLOCK_PREFIX = re.compile(
    r"^\s*(?:[-*+•]\s+|\d+[.)]\s+|#{1,6}\s+|```|>)"
)
_LEADING_TRANSITION_PATTERN = re.compile(
    r"^(?:(?:sure|certainly|of course|absolutely|yes|here(?:'s| is| are)|"
    r"below (?:is|are)|the following|"
    r"based on (?:the )?(?:provided |available )?(?:context|documents?|documentation|information)|"
    r"according to (?:the )?(?:provided |available )?(?:context|documents?|documentation)|"
    r"assuming\b|to answer your question|key points(?: to remember)?|the key\b|"
    r"in summary|to summarize)\b)",
    re.IGNORECASE,
)
_TRAILING_FILLER_PATTERN = re.compile(
    r"^(?:let me know if\b|please let me know\b|feel free to\b|"
    r"if you (?:need|want|would like|have)\b|hope this helps\b|would you like\b|"
    r"do you want me to\b|note:|please note\b|assumptions?:|assuming\b|"
    r"disclaimer:)",
    re.IGNORECASE,
)


def _extract_main_speech_content(body_raw: str) -> str:
    """Drop leading transition/assumption lines and trailing filler paragraphs."""
    normalized = (body_raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return ""
    blocks = [block.strip() for block in re.split(r"\n\s*\n", normalized) if block.strip()]
    if not blocks:
        return ""

    first_lines = blocks[0].splitlines()
    if (
        len(first_lines) >= 2
        and not _LIST_OR_BLOCK_PREFIX.match(first_lines[0])
        and _LIST_OR_BLOCK_PREFIX.match(first_lines[1])
    ):
        lead_line = first_lines[0].strip()
        if lead_line.endswith(":") or (
            len(lead_line) <= 220 and _LEADING_TRANSITION_PATTERN.match(lead_line)
        ):
            blocks = [lead_line, "\n".join(first_lines[1:]).strip(), *blocks[1:]]

    while len(blocks) > 1:
        first = blocks[0]
        if _LIST_OR_BLOCK_PREFIX.match(first):
            break
        if first.endswith(":") or (
            len(first) <= 220 and _LEADING_TRANSITION_PATTERN.match(first)
        ):
            blocks.pop(0)
        else:
            break

    while len(blocks) > 1:
        last = blocks[-1]
        if _LIST_OR_BLOCK_PREFIX.match(last):
            break
        if _TRAILING_FILLER_PATTERN.match(last):
            blocks.pop()
        else:
            break

    if not blocks:
        return normalized
    return "\n\n".join(blocks)


def prepare_tts_text(text: str, max_length: int = 5000) -> str:
    """Normalize main answer Markdown into a single-line string for speech."""
    main_text = _extract_main_speech_content(text)
    if not main_text:
        return ""
    cleaned = re.sub(r"```[\s\S]*?```", " Code block omitted. ", main_text)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = cleaned.replace(r"\$", "$")
    cleaned = re.sub(r"[#*`_~>|]", "", cleaned)

    segments: list[str] = []
    for block in re.split(r"\n\s*\n", cleaned):
        current: list[str] = []
        for raw_line in block.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            bullet_match = re.match(r"^(?:[-*+•]\s+|\d+[.)]\s+)(.*)$", line)
            if bullet_match:
                if current:
                    segments.append(" ".join(current))
                    current = []
                item_text = bullet_match.group(1).strip()
                if item_text:
                    current.append(item_text)
            else:
                current.append(line)
        if current:
            segments.append(" ".join(current))

    normalized_segments: list[str] = []
    for index, seg in enumerate(segments):
        seg = re.sub(r"\s+", " ", seg).strip()
        if not seg:
            continue
        if index < len(segments) - 1 and seg[-1] not in ".!?:;,":
            seg = f"{seg}."
        normalized_segments.append(seg)

    speech = re.sub(r"\s+", " ", " ".join(normalized_segments)).strip()
    if len(speech) <= max_length:
        return speech
    clipped = speech[:max_length]
    sentence_end = max(clipped.rfind("."), clipped.rfind("!"), clipped.rfind("?"))
    if sentence_end >= max_length // 2:
        return clipped[: sentence_end + 1].strip()
    word_end = clipped.rfind(" ")
    if word_end > 0:
        return clipped[:word_end].strip()
    return clipped.strip()


def split_answer_and_sources(
    answer: str,
    source_links: dict | None = None,
) -> tuple[str, list[dict[str, str]], str]:
    """Separate body Markdown, parsed source items, and speakable TTS text."""
    source_items: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for match in _SOURCE_LINE_PATTERN.finditer(answer or ""):
        for entry in _parse_source_items(match.group(1), source_links):
            key = (entry["label"], entry["url"])
            if key not in seen:
                seen.add(key)
                source_items.append(entry)
    body_raw = _SOURCE_LINE_PATTERN.sub("", answer or "")
    body_raw = re.sub(r"\n{3,}", "\n\n", body_raw).strip()
    body_markdown = format_answer(body_raw, source_links) if body_raw else ""
    speakable_text = prepare_tts_text(body_raw)
    return body_markdown, source_items, speakable_text


def build_answer_footer_html(
    source_items: list[dict[str, str]],
    speakable_text: str,
    empty_source_label: str = "",
) -> str:
    """Build single-line HTML aligning Source links left and TTS button right."""
    if not source_items and not speakable_text and not empty_source_label:
        return ""
    if source_items:
        rendered_sources: list[str] = []
        for entry in source_items:
            safe_label = escape(entry["label"])
            if entry["url"]:
                safe_url = escape(entry["url"], quote=True)
                rendered_sources.append(
                    f'<a href="{safe_url}" target="_blank" '
                    f'rel="noopener noreferrer">{safe_label}</a>'
                )
            else:
                rendered_sources.append(f"<span>{safe_label}</span>")
        source_html = (
            '<div class="answer-source-line"><em>Source: '
            f'{", ".join(rendered_sources)}</em></div>'
        )
    elif empty_source_label:
        source_html = (
            '<div class="answer-source-line"><em>Source: '
            f"<span>{escape(empty_source_label)}</span></em></div>"
        )
    else:
        source_html = (
            '<div class="answer-source-line answer-source-line--empty" '
            'aria-hidden="true"></div>'
        )
    tts_html = ""
    if speakable_text:
        safe_tts_text = escape(speakable_text, quote=True)
        tts_html = (
            '<div class="tts-player" data-tts-state="idle">'
            '<span class="tts-status-label" aria-live="polite"></span>'
            '<div class="tts-controls">'
            '<button type="button" class="tts-speed-btn" '
            'aria-label="Voice speed 0.9x" title="Change voice speed">0.9x</button>'
            '<button type="button" class="tts-rewind-btn" '
            'aria-label="Rewind 10 seconds" title="Rewind 10 seconds">'
            '<span class="tts-rewind-icon" aria-hidden="true"></span>'
            "</button>"
            '<button type="button" class="tts-forward-btn" '
            'aria-label="Forward 10 seconds" title="Forward 10 seconds">'
            '<span class="tts-forward-icon" aria-hidden="true"></span>'
            "</button>"
            '<button type="button" class="tts-stop-btn" '
            'aria-label="Stop reading" title="Stop">'
            '<span class="tts-stop-icon" aria-hidden="true"></span>'
            "</button>"
            '<button type="button" class="tts-play-btn" '
            f'data-tts-text="{safe_tts_text}" '
            'aria-label="Listen to answer" title="Listen to answer">'
            '<span class="tts-btn-icon" aria-hidden="true"></span>'
            "</button>"
            "</div></div>"
        )
    return f'<div class="answer-footer-row">{source_html}{tts_html}</div>'


def render_answer_footer(
    source_items: list[dict[str, str]],
    speakable_text: str,
    empty_source_label: str = "",
) -> None:
    html = build_answer_footer_html(
        source_items,
        speakable_text,
        empty_source_label=empty_source_label,
    )
    if html:
        st.markdown(html, unsafe_allow_html=True)


def build_user_question_html(content: str) -> str:
    """Build single-line HTML for a user message bubble and reuse button."""
    normalized = (content or "").replace("\r\n", "\n").replace("\r", "\n")
    text_html = escape(normalized).replace("\n", "&#10;")
    attr_html = escape(normalized, quote=True).replace("\n", "&#10;")
    return (
        '<div class="user-question-block">'
        f'<div class="user-question">{text_html}</div>'
        '<div class="user-question-actions">'
        '<button type="button" class="user-reuse-btn"'
        f' data-reuse-question="{attr_html}"'
        ' title="Copy question to chat input"'
        ' aria-label="Copy question to chat input">'
        '<span class="user-reuse-icon" aria-hidden="true"></span>'
        "</button>"
        "</div>"
        "</div>"
    )


def render_user_question(content: str) -> None:
    st.markdown(build_user_question_html(content), unsafe_allow_html=True)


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
        body_markdown, source_items, speakable_text = split_answer_and_sources(
            data["answer"], source_links
        )
        if body_markdown:
            st.markdown(body_markdown)
        if attachment:
            _render_file_attachment(attachment)
        empty_source_label = (
            "no_information"
            if (not clarification_options and data.get("ok") is False)
            else "__"
        )
        render_answer_footer(
            source_items,
            speakable_text,
            empty_source_label=empty_source_label,
        )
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
                render_user_question(message["content"])
            else:
                metadata = message.get("meta", {})
                clarification_options = metadata.get("clarification_options") or []
                if metadata:
                    render_response_header(metadata.get("latency_ms", 0))
                source_links = metadata.get("source_links") or _resolve_legacy_source_links(
                    metadata.get("sources", [])
                )
                body_markdown, source_items, speakable_text = split_answer_and_sources(
                    message["content"], source_links
                )
                if body_markdown:
                    st.markdown(body_markdown)
                if metadata.get("file_attachment"):
                    _render_file_attachment(metadata["file_attachment"])
                if (
                    clarification_options
                    and message_index == last_index
                    and not st.session_state.active_request
                ):
                    _render_clarification_options(clarification_options, message_index)
                empty_source_label = (
                    "no_information"
                    if (
                        bool(metadata)
                        and metadata.get("ok") is False
                        and not clarification_options
                    )
                    else "__"
                )
                render_answer_footer(
                    source_items,
                    speakable_text,
                    empty_source_label=empty_source_label,
                )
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
        render_user_question(question)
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
            render_user_question(prompt)
        _ask_and_render(prompt)
        st.rerun()
