"""Gemini vision OCR with schema-constrained dataset extraction."""

import base64
import json
import re

from pydantic import BaseModel, Field, ValidationError, field_validator


class ExtractedSection(BaseModel):
    heading: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=20000)


class ExtractedQA(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    answer: str = Field(min_length=1, max_length=20000)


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
            "minItems": 1,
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


def extract_dataset_document(
    gateway,
    filename: str,
    media_type: str,
    content: bytes,
    category: str,
) -> ExtractedDatasetDocument:
    """Extract a normalized document without allowing invented fields."""
    prompt = (
        "Extract this document into the supplied JSON schema. Preserve the source "
        "meaning, headings, dates, questions, and answers. The supplied filename "
        "is immutable source metadata and must be preserved exactly for upload "
        "identity; do not derive or rename a dataset filename in the output. Do "
        "not invent missing information. Use the filename stem as record_key only "
        "when the document has no stable policy, form, document, or record "
        "identifier. Split the text into coherent sections and preserve the "
        f"selected category exactly: {category!r}. Return only JSON."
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

    response = gateway.complete(
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an OCR and structured-data extraction service. "
                    "Transcribe only visible or supplied evidence and apply the JSON "
                    "schema. Preserve the uploaded filename exactly as source metadata; "
                    "never change it or invent an output filename."
                ),
            },
            {"role": "user", "content": user_content},
        ],
        max_tokens=12000,
        temperature=0,
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "dataset_document",
                "strict": True,
                "schema": EXTRACTION_SCHEMA,
            },
        },
    )
    raw = (response.choices[0].message.content or "").strip()
    try:
        parsed = json.loads(_strip_json_fence(raw))
        document = ExtractedDatasetDocument.model_validate(parsed)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValueError("Gemini extraction did not match the dataset schema.") from exc

    document.category = category
    return document


def _strip_json_fence(value: str) -> str:
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", value, flags=re.DOTALL | re.I)
    return match.group(1) if match else value
