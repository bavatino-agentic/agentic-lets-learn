"""Gemini vision OCR with schema-constrained dataset extraction."""

import base64
import json
import re
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError, field_validator

from src.agent.gateway.client import parse_json_object
from src.agent.issue_logging import get_issue_logger

issue_logger = get_issue_logger()


class EmptyDocumentExtractionError(ValueError):
    """Raised when a document contains no extractable text or Q&A content."""


class ExtractedSection(BaseModel):
    heading: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=20000)


class ExtractedQA(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    answer: str = Field(default="", max_length=20000)


class ExtractedDatasetDocument(BaseModel):
    record_key: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=300)
    category: str = Field(min_length=1, max_length=100)
    effective_date: str | None = None
    summary: str = ""
    sections: list[ExtractedSection] = Field(min_length=1, max_length=100)
    qa_pairs: list[ExtractedQA] = Field(default_factory=list, max_length=500)

    @field_validator("record_key")
    @classmethod
    def clean_record_key(cls, value: str) -> str:
        cleaned = re.sub(r"\s+", " ", value).strip()
        if not cleaned:
            raise ValueError("record_key cannot be blank")
        return cleaned


EXTRACTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "record_key": {
            "type": "string",
            "description": "Stable document or policy identifier used to match updates.",
        },
        "title": {"type": "string"},
        "category": {"type": "string"},
        "effective_date": {"type": ["string", "null"]},
        "summary": {"type": "string"},
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "heading": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["heading", "content"],
            },
        },
        "qa_pairs": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "question": {"type": "string"},
                    "answer": {"type": "string"},
                },
                "required": ["question", "answer"],
            },
        },
    },
    "required": [
        "record_key",
        "title",
        "category",
        "effective_date",
        "summary",
        "sections",
        "qa_pairs",
    ],
}

TEXT_MEDIA_TYPES = {"text/plain", "text/csv", "text/markdown"}
MAX_TEXT_INPUT = 120_000
_CORE_KEYS = {"record_key", "title", "sections", "qa_pairs", "summary"}
_RETRY_REMINDER = (
    "\n\nImportant: Return a single valid JSON object containing the exact keys "
    "record_key, title, category, effective_date, summary, sections, and qa_pairs. "
    "Properly escape all quotes and newlines inside JSON strings. "
    "Include at least one non-empty section whenever readable text is present."
)


def _extract_response_text(response) -> tuple[str, str | None]:
    choices = getattr(response, "choices", None) or []
    if not choices:
        return "", None
    choice = choices[0]
    finish_reason = getattr(choice, "finish_reason", None)
    message = getattr(choice, "message", None)
    content = getattr(message, "content", None) if message is not None else None
    if content is None:
        return "", finish_reason
    if isinstance(content, str):
        return content.strip(), finish_reason
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif isinstance(getattr(item, "text", None), str):
                parts.append(item.text)
        return "\n".join(parts).strip(), finish_reason
    return str(content).strip(), finish_reason


def _coerce_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        items = [_coerce_text(item) for item in value]
        return "\n".join(item for item in items if item)
    return str(value).strip()


def _split_text_chunks(text: str, max_length: int) -> list[str]:
    remaining = text.strip()
    if not remaining:
        return []
    if len(remaining) <= max_length:
        return [remaining]
    chunks: list[str] = []
    while remaining:
        if len(remaining) <= max_length:
            chunks.append(remaining)
            break
        split_at = remaining.rfind("\n", 0, max_length + 1)
        if split_at <= 0:
            split_at = remaining.rfind(" ", 0, max_length + 1)
        if split_at <= 0:
            split_at = max_length
        chunk = remaining[:split_at].strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[split_at:].strip()
    return chunks


def _normalize_extracted_payload(
    parsed: dict, filename: str, category: str
) -> dict:
    payload = parsed
    if not any(key in payload for key in _CORE_KEYS) and len(payload) == 1:
        only_value = next(iter(payload.values()))
        if isinstance(only_value, dict):
            payload = only_value

    stem = Path(filename).stem.strip() or "upload"
    record_key = re.sub(r"\s+", " ", _coerce_text(payload.get("record_key"))).strip()
    if not record_key:
        record_key = stem
    record_key = record_key[:200]

    title = _coerce_text(payload.get("title")) or record_key or stem
    title = title[:300]

    effective_date = _coerce_text(payload.get("effective_date")) or None
    summary = _coerce_text(payload.get("summary"))

    raw_qa_pairs = payload.get("qa_pairs")
    qa_pairs: list[dict] = []
    if isinstance(raw_qa_pairs, list):
        for item in raw_qa_pairs:
            if not isinstance(item, dict):
                continue
            question = _coerce_text(item.get("question"))[:2000]
            if not question:
                continue
            answer = _coerce_text(item.get("answer"))[:20000]
            qa_pairs.append({"question": question, "answer": answer})
            if len(qa_pairs) >= 500:
                break

    raw_sections = payload.get("sections")
    section_entries: list = []
    if isinstance(raw_sections, list):
        section_entries = raw_sections
    elif isinstance(raw_sections, str):
        section_entries = [raw_sections]

    sections: list[dict] = []
    for idx, item in enumerate(section_entries, start=1):
        if isinstance(item, dict):
            content = _coerce_text(item.get("content"))
            heading = _coerce_text(item.get("heading")) or title or f"Section {idx}"
        elif isinstance(item, str):
            content = item.strip()
            heading = title or f"Section {idx}"
        else:
            continue
        if not content:
            continue
        base_heading = heading[:200]
        chunks = _split_text_chunks(content, 20000)
        for part_idx, chunk in enumerate(chunks, start=1):
            if len(chunks) > 1:
                suffix = f" (part {part_idx})"
                part_heading = f"{base_heading[:200 - len(suffix)]}{suffix}"
            else:
                part_heading = base_heading
            sections.append({"heading": part_heading, "content": chunk})
            if len(sections) >= 100:
                break
        if len(sections) >= 100:
            break

    if not sections:
        if summary:
            sections.append({"heading": title[:200], "content": summary[:20000]})
        elif qa_pairs:
            combined_qa = "\n\n".join(
                f"{pair['question']}\n{pair['answer']}".strip() for pair in qa_pairs
            )[:20000]
            sections.append({"heading": title[:200], "content": combined_qa})
        else:
            raise EmptyDocumentExtractionError(
                "No extractable content found in this document."
            )

    return {
        "record_key": record_key,
        "title": title,
        "category": category,
        "effective_date": effective_date,
        "summary": summary,
        "sections": sections,
        "qa_pairs": qa_pairs,
    }


def _format_validation_reason(exc: Exception, finish_reason: str | None) -> str:
    if isinstance(exc, EmptyDocumentExtractionError):
        reason = "no extractable content"
    elif isinstance(exc, ValidationError):
        fields: list[str] = []
        for error in exc.errors()[:5]:
            loc = ".".join(str(part) for part in error.get("loc", ()))
            if loc and loc not in fields:
                fields.append(loc)
        reason = (
            f"validation failed on {', '.join(fields)}"
            if fields
            else "validation failed"
        )
    elif isinstance(exc, json.JSONDecodeError):
        reason = "invalid JSON"
    elif "Empty JSON response" in str(exc):
        reason = "empty response"
    else:
        reason = "invalid JSON"

    if finish_reason and finish_reason != "stop":
        reason = f"{reason}, finish_reason={finish_reason}"
    return reason


def _build_retry_user_content(user_content: str | list[dict]) -> str | list[dict]:
    if isinstance(user_content, str):
        return f"{user_content}{_RETRY_REMINDER}"
    return [*user_content, {"type": "text", "text": _RETRY_REMINDER.strip()}]


def extract_dataset_document(
    gateway,
    filename: str,
    media_type: str,
    content: bytes,
    category: str,
) -> ExtractedDatasetDocument:
    """Extract a document into structured body sections and Q&A pairs."""
    prompt = (
        "Extract this document into the supplied JSON schema using the structure: "
        "record_key, title, category, effective_date, summary, sections, and qa_pairs. "
        "Extract ONLY the body content verbatim into coherent sections (preserving "
        "body paragraphs, lists, and tables) and extract every question with its "
        "answer choices in proper reading order (e.g., a., b., c., d.) into qa_pairs. "
        "Do NOT include file/worksheet metadata, page headers, Name/Date blanks, "
        "series/unit banners, item/book codes, page numbers, copyright/publisher lines, "
        "or footers in summary, sections, or qa_pairs. The supplied filename is "
        "immutable source metadata and must be preserved exactly for upload identity; "
        "do not derive or rename a dataset filename in the output. Do not invent "
        "missing information. Use the filename stem as record_key only when the "
        "document has no stable policy, form, document, or record identifier. "
        f"Preserve the selected category exactly: {category!r}. Return only JSON."
    )
    if media_type in TEXT_MEDIA_TYPES or filename.lower().endswith(
        (".txt", ".csv", ".md")
    ):
        try:
            source_text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("The uploaded text document is not valid UTF-8.") from exc
        if len(source_text) > MAX_TEXT_INPUT:
            raise ValueError("The uploaded text exceeds the extraction limit.")
        user_content: str | list[dict] = f"{prompt}\n\nFilename: {filename}\n\n{source_text}"
    else:
        encoded = base64.b64encode(content).decode("ascii")
        user_content = [
            {"type": "text", "text": f"{prompt}\n\nFilename: {filename}"},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{media_type};base64,{encoded}",
                    "detail": "high",
                },
            },
        ]

    system_prompt = (
        "You are an OCR and structured-data extraction service. "
        "Extract ONLY the body content verbatim into sections and "
        "questions/answer choices into qa_pairs, keeping proper "
        "reading order. Exclude all file/worksheet metadata, page "
        "headers, Name/Date blanks, series/unit banners, item/book "
        "codes, page numbers, copyright/publisher lines, and footers. "
        "Preserve the uploaded filename exactly as source metadata; "
        "never change it or invent an output filename."
    )
    attempts = (
        (
            user_content,
            12000,
            0,
            {
                "type": "json_schema",
                "json_schema": {
                    "name": "dataset_document",
                    "strict": True,
                    "schema": EXTRACTION_SCHEMA,
                },
            },
        ),
        (
            _build_retry_user_content(user_content),
            16000,
            0.1,
            {"type": "json_object"},
        ),
    )

    last_exc: Exception | None = None
    last_reason = "invalid JSON"
    for attempt_index, (attempt_content, max_tokens, temperature, response_format) in enumerate(
        attempts, start=1
    ):
        response = gateway.complete(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": attempt_content},
            ],
            max_tokens=max_tokens,
            temperature=temperature,
            response_format=response_format,
        )
        raw, finish_reason = _extract_response_text(response)
        try:
            parsed = parse_json_object(raw)
            normalized = _normalize_extracted_payload(parsed, filename, category)
            document = ExtractedDatasetDocument.model_validate(normalized)
            document.category = category
            return document
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            last_exc = exc
            last_reason = _format_validation_reason(exc, finish_reason)
            if attempt_index == 1:
                issue_logger.warning(
                    "Dataset OCR attempt 1 failed (%s); retrying with json_object fallback",
                    last_reason,
                )

    if isinstance(last_exc, EmptyDocumentExtractionError):
        issue_logger.warning(
            "Dataset OCR extraction found no extractable content: %s", last_reason
        )
        raise ValueError("No extractable content found in this document.") from last_exc

    issue_logger.error("Dataset OCR extraction failed after retry: %s", last_reason)
    raise ValueError(
        f"Gemini extraction did not match the dataset schema ({last_reason})."
    ) from last_exc


def _strip_json_fence(value: str) -> str:
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", value, flags=re.DOTALL | re.I)
    return match.group(1) if match else value
