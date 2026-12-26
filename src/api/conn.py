
"""
conn.py — FastAPI backend connection
Serves the RAG pipeline over HTTP.
Run with: python main.py  (or directly: uvicorn src.api.conn:app --port 8000)
"""

import asyncio
import time
from pathlib import Path
import re

from aiohttp import ClientError
from edge_tts.exceptions import EdgeTTSException
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from src.agent.issue_logging import get_issue_logger
from src.agent.feedback.review import queue_for_review
from src.agent.observability.queries import log_query
from src.agent.ingestion import ManualUploadStore, extract_dataset_document
from src.agent.ingestion.ocr import ExtractedDatasetDocument
from src.agent.rag_engine import get_engine
from src.agent.settings import PROMPT_VERSION, REVIEW_FILE
from src.api import tts_service
from src.api.tts_service import clean_markdown, get_tts_provider
from openai import APIConnectionError, APIStatusError
from typing import Optional

from src.paths import DATA_DIR

LOG_FILE = DATA_DIR / "query_log.jsonl"
issue_logger = get_issue_logger()
upload_store = ManualUploadStore()
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
ALLOWED_UPLOAD_TYPES = {
    "image/png",
    "image/jpeg",
    "application/pdf",
    "text/plain",
    "text/csv",
    "text/markdown",
}
_EXTENSION_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".md": "text/markdown",
}
_GENERIC_UPLOAD_TYPES = {
    "",
    "application/octet-stream",
    "text/x-markdown",
    "application/vnd.ms-excel",
}

app = FastAPI(
    title       = "Let's Talk AI Assistant",
    description = "Support connection APIs for Let's Talk documentation.",
    version     = "1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def log_request_issues(request, call_next):
    try:
        response = await call_next(request)
    except Exception as e:
        issue_logger.error("API request failed: %s", type(e).__name__)
        raise
    if response.status_code >= 400:
        issue_logger.error("API request returned HTTP %s", response.status_code)
    return response

# ── Startup: initialise engine once ──────────────────────────────────────────
@app.on_event("startup")
def startup():
    try:
        get_engine()   # builds/loads index on first call
    except Exception as e:
        issue_logger.error("API startup failed: %s", type(e).__name__)
        raise


# ── Schemas ───────────────────────────────────────────────────────────────────
class QueryRequest(BaseModel):

    question: str = Field(..., min_length=1, max_length=500, description="User question")
    category: Optional[str] = None

class QueryResponse(BaseModel):
    answer:     str
    sources:    list
    ok:         bool
    confidence: float
    latency_ms: int
    file_attachment: Optional[dict] = None
    source_links: dict[str, dict] = Field(default_factory=dict)
    clarification_options: list[dict] = Field(default_factory=list)


class ImportReviewRequest(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reviewer: str = Field(min_length=1, max_length=200)
    reason: str = Field(default="", max_length=2000)


class BatchImportReviewRequest(BaseModel):
    import_ids: list[str] = Field(min_length=1, max_length=200)
    decision: str = Field(pattern="^(approve|reject)$")
    reviewer: str = Field(min_length=1, max_length=200)
    reason: str = Field(default="", max_length=2000)


class UpdateImportExtractedRequest(BaseModel):
    extracted: ExtractedDatasetDocument
    editor: str = Field(default="reviewer", min_length=1, max_length=120)


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    voice: str = Field(default="auto", min_length=1, max_length=100)  # auto = detect en/vi/fr/ja/zh
    speed: float = Field(default=0.9, ge=0.5, le=2.0)


# ── Endpoints ─────────────────────────────────────────────────────────────────
@app.post(
    "/tts",
    summary="Convert text to speech",
    responses={200: {"content": {"audio/mpeg": {}}}},
)
async def text_to_speech(req: TTSRequest):
    text = clean_markdown(req.text)
    if not text:
        raise HTTPException(status_code=422, detail="Text contains no speakable content.")

    try:
        voice = tts_service.resolve_voice(req.voice, text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    provider = get_tts_provider()
    cache_path = tts_service.cache_path_for(provider, text, voice, req.speed)
    try:
        if cache_path.is_file() and cache_path.stat().st_size > 0:
            tts_service.touch_cache_entry(cache_path)
            return FileResponse(
                cache_path,
                media_type=provider.media_type(),
                headers={"X-TTS-Cache": "HIT"},
            )
    except OSError:
        pass

    audio = None
    try:
        audio = provider.stream(text, voice, req.speed)
        first_chunk = await anext(audio)
    except StopAsyncIteration as exc:
        raise HTTPException(status_code=502, detail="The TTS service returned no audio.") from exc
    except NotImplementedError as exc:
        issue_logger.error("Configured TTS backend is not implemented")
        raise HTTPException(status_code=503, detail="The configured TTS backend is not available.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid TTS voice or settings.") from exc
    except (ClientError, EdgeTTSException, asyncio.TimeoutError) as exc:
        issue_logger.error("TTS service failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="The TTS service is unavailable.") from exc

    max_cache_bytes, _ = tts_service.get_cache_limits()

    async def stream_audio():
        buffer = bytearray()
        cacheable = len(first_chunk) <= max_cache_bytes
        if cacheable:
            buffer.extend(first_chunk)
        completed = False
        try:
            yield first_chunk
            async for chunk in audio:
                if cacheable:
                    if len(buffer) + len(chunk) <= max_cache_bytes:
                        buffer.extend(chunk)
                    else:
                        cacheable = False
                        buffer.clear()
                yield chunk
            completed = True
        except (ClientError, EdgeTTSException, asyncio.TimeoutError) as exc:
            issue_logger.error("TTS audio stream failed: %s", type(exc).__name__)
            raise
        finally:
            await audio.aclose()
            if completed and cacheable and buffer:
                try:
                    tts_service.save_cache_bytes(cache_path, bytes(buffer))
                except OSError:
                    pass

    return StreamingResponse(
        stream_audio(),
        media_type=provider.media_type(),
        headers={"X-TTS-Cache": "MISS"},
    )


@app.post("/query", response_model=QueryResponse, summary="Ask a question")
def query(req: QueryRequest):
    engine = get_engine()
    t0     = time.time()

    try:
        result = engine.query(req.question, category=req.category)
    except APIConnectionError as e:
        issue_logger.error("LLM API connection failed: %s", type(e).__name__)
        raise HTTPException(
            status_code=503,
            detail="The configured LLM API is unavailable. Check LLM_API_BASE_URL and network connectivity.",
        ) from e
    except APIStatusError as e:
        issue_logger.error("LLM API returned HTTP %s", e.status_code)
        if e.status_code == 404:
            raise HTTPException(
                status_code=503,
                detail=(
                    f"LLM model '{engine.model}' or API endpoint was not found. "
                    f"Check LLM_MODEL and LLM_API_BASE_URL. Provider message: {e.message}"
                ),
            ) from e
        raise HTTPException(
            status_code=502,
            detail=f"LLM API request failed: {e.message}",
        ) from e
    except Exception as e:
        issue_logger.error("API query failed: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail=str(e))

    ms = int((time.time() - t0) * 1000)

    if result.get("moderated"):
        queue_for_review(REVIEW_FILE, "[moderated input]", result)
    else:
        log_query(LOG_FILE, req.question, result, ms, engine.model, req.category)
        queue_for_review(REVIEW_FILE, req.question, result)

    return QueryResponse(**result, latency_ms=ms)


@app.get("/health", summary="Health check")
def health():
    engine = get_engine()
    return {
        "status":        "ok",
        "model":         engine.model,
        "chunks_indexed":len(engine.chunks),
        "prompt_version": PROMPT_VERSION,
    }


@app.get("/categories", summary="List available filter categories")
def categories(scope: str | None = None):
    upload_categories: set[str] = set()
    record_root = upload_store.dataset_dir / "records"
    if record_root.exists():
        for entry in record_root.iterdir():
            if entry.is_dir() and entry.name:
                upload_categories.add(entry.name)
    for item in upload_store.list_imports():
        if item.get("status") == "rejected":
            continue
        category = (item.get("extracted") or {}).get("category")
        if category:
            upload_categories.add(category)
    if scope in {"upload", "records", "record"}:
        return {"categories": sorted(upload_categories)}
    engine = get_engine()
    indexed_categories = {
        chunk.get("category") for chunk in engine.chunks if chunk.get("category")
    }
    ordered = sorted(upload_categories) + sorted(indexed_categories - upload_categories)
    return {
        "categories": ordered
        or ["product", "features"]
    }


def _normalize_upload_category(category: str) -> str:
    normalized_category = category.strip().casefold()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", normalized_category):
        raise HTTPException(
            status_code=422,
            detail="Category may contain only letters, digits, underscores, and hyphens.",
        )
    return normalized_category


def _resolve_upload_media_type(
    filename: str | None, content_type: str | None
) -> str:
    raw = (content_type or "").split(";", 1)[0].strip().lower()
    if raw in ALLOWED_UPLOAD_TYPES:
        return raw
    if raw in _GENERIC_UPLOAD_TYPES and filename:
        return _EXTENSION_MEDIA_TYPES.get(
            Path(filename).suffix.lower(), raw or "application/octet-stream"
        )
    return raw or "application/octet-stream"


async def _stage_uploaded_file(
    file: UploadFile, normalized_category: str
) -> dict:
    media_type = _resolve_upload_media_type(file.filename, file.content_type)
    if media_type not in ALLOWED_UPLOAD_TYPES:
        raise HTTPException(
            status_code=415,
            detail="Upload PNG, JPEG, PDF, TXT, CSV, or Markdown files.",
        )
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=422, detail="The uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The upload exceeds 15 MB.")

    try:
        extracted = extract_dataset_document(
            get_engine().gateway,
            file.filename or "upload",
            media_type,
            content,
            normalized_category,
        )
        return upload_store.create_import(
            file.filename or "upload",
            content,
            extracted,
            media_type=media_type,
        )
    except ValueError as exc:
        issue_logger.error("Dataset OCR extraction failed: %s", type(exc).__name__)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (APIConnectionError, APIStatusError) as exc:
        issue_logger.error("Dataset OCR provider call failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="The OCR service is unavailable. Verify the configured Gemini API.",
        ) from exc
    except Exception as exc:
        issue_logger.error("Dataset import failed: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Unable to stage the upload.") from exc


@app.post(
    "/datasets/imports",
    summary="OCR and stage a manual dataset upload for HR review",
)
async def create_dataset_import(
    file: UploadFile = File(...),
    category: str = Form(..., min_length=1, max_length=100),
):
    normalized_category = _normalize_upload_category(category)
    return await _stage_uploaded_file(file, normalized_category)


@app.post(
    "/datasets/imports/batch",
    summary="OCR and stage multiple manual dataset uploads for review",
)
async def create_dataset_imports_batch(
    files: list[UploadFile] = File(...),
    category: str = Form(..., min_length=1, max_length=100),
):
    if not files:
        raise HTTPException(status_code=422, detail="At least one file is required.")
    normalized_category = _normalize_upload_category(category)
    results: list[dict] = []
    succeeded = 0
    failed = 0
    for file in files:
        filename = file.filename or "upload"
        try:
            staged = await _stage_uploaded_file(file, normalized_category)
        except HTTPException as exc:
            failed += 1
            results.append(
                {
                    "filename": filename,
                    "ok": False,
                    "status_code": exc.status_code,
                    "error": exc.detail,
                }
            )
        else:
            succeeded += 1
            results.append(
                {
                    "filename": filename,
                    "ok": True,
                    "import": staged,
                }
            )
    return {
        "total": len(results),
        "succeeded": succeeded,
        "failed": failed,
        "results": results,
    }


@app.post(
    "/datasets/imports/review-batch",
    summary="Approve or reject multiple extracted dataset records",
)
def review_dataset_imports_batch(request: BatchImportReviewRequest):
    unique_ids = list(dict.fromkeys(request.import_ids))
    results: list[dict] = []
    succeeded = 0
    failed = 0
    for import_id in unique_ids:
        try:
            reviewed = upload_store.review(
                import_id,
                request.decision,
                request.reviewer,
                request.reason,
            )
        except KeyError:
            failed += 1
            results.append(
                {
                    "import_id": import_id,
                    "ok": False,
                    "status_code": 404,
                    "error": "Dataset import not found.",
                }
            )
        except ValueError as exc:
            failed += 1
            results.append(
                {
                    "import_id": import_id,
                    "ok": False,
                    "status_code": 409,
                    "error": str(exc),
                }
            )
        else:
            succeeded += 1
            results.append(
                {
                    "import_id": import_id,
                    "ok": True,
                    "import": reviewed,
                }
            )

    warning = None
    if request.decision == "approve" and succeeded > 0:
        try:
            get_engine().refresh_knowledge()
        except Exception as exc:
            issue_logger.error(
                "Approved dataset index refresh failed: %s", type(exc).__name__
            )
            warning = (
                "The import was approved, but the knowledge index could not be "
                "refreshed. It will refresh before the next question."
            )

    return {
        "decision": request.decision,
        "total": len(results),
        "succeeded": succeeded,
        "failed": failed,
        "results": results,
        "warning": warning,
    }


@app.get("/datasets/imports", summary="List manual dataset imports")
def list_dataset_imports(status: str | None = None):
    if status and status not in {"pending", "approved", "rejected"}:
        raise HTTPException(status_code=422, detail="Invalid import status.")
    return {"imports": upload_store.list_imports(status)}


@app.get("/datasets/imports/{import_id}", summary="Read a staged dataset import")
def get_dataset_import(import_id: str):
    result = upload_store.get_import(import_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Dataset import not found.")
    return result


@app.put(
    "/datasets/imports/{import_id}",
    summary="Update extracted content of a pending dataset import",
)
def update_dataset_import_extracted(
    import_id: str, request: UpdateImportExtractedRequest
):
    normalized_category = _normalize_upload_category(request.extracted.category)
    updated_doc = request.extracted.model_copy(
        update={"category": normalized_category}
    )
    try:
        return upload_store.update_extracted(
            import_id, updated_doc, request.editor
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Dataset import not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get(
    "/datasets/imports/{import_id}/file",
    summary="Serve the original uploaded file linked to an extracted record",
)
def get_dataset_import_file(import_id: str):
    file_info = upload_store.get_import_file(import_id)
    if file_info is None:
        raise HTTPException(status_code=404, detail="Uploaded file not found.")
    safe_header_name = re.sub(r'["\r\n]+', "_", file_info["filename"])
    return FileResponse(
        path=file_info["original_path"],
        media_type=file_info["media_type"],
        headers={"Content-Disposition": f'inline; filename="{safe_header_name}"'},
    )


@app.post(
    "/datasets/imports/{import_id}/review",
    summary="Approve or reject an extracted dataset record",
)
def review_dataset_import(import_id: str, request: ImportReviewRequest):
    try:
        result = upload_store.review(
            import_id,
            request.decision,
            request.reviewer,
            request.reason,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Dataset import not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    if request.decision == "approve":
        try:
            get_engine().refresh_knowledge()
        except Exception as exc:
            issue_logger.error("Approved dataset index refresh failed: %s", type(exc).__name__)
            result["warning"] = (
                "The import was approved, but the knowledge index could not be "
                "refreshed. It will refresh before the next question."
            )
    return result


@app.get("/datasets/metrics", summary="Read dataset ingestion metrics")
def dataset_metrics():
    return upload_store.metrics()


@app.get("/datasets/audit", summary="Read the dataset approval audit log")
def dataset_audit(limit: int = 100):
    return {"events": upload_store.list_audit_events(limit)}
