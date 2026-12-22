
"""
conn.py — FastAPI backend connection
Serves the RAG pipeline over HTTP.
Run with: python main.py  (or directly: uvicorn src.api.conn:app --port 8000)
"""

import time
from pathlib import Path
import re

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from src.agent.issue_logging import get_issue_logger
from src.agent.feedback.review import queue_for_review
from src.agent.observability.queries import log_query
from src.agent.ingestion import ManualUploadStore, extract_dataset_document
from src.agent.rag_engine import get_engine
from src.agent.settings import REVIEW_FILE
from openai import APIConnectionError, APIStatusError
from typing import Optional

LOG_FILE = Path(__file__).resolve().parents[2] / "data" / "query_log.jsonl"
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


class ImportReviewRequest(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reviewer: str = Field(min_length=1, max_length=200)
    reason: str = Field(default="", max_length=2000)


# ── Endpoints ─────────────────────────────────────────────────────────────────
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
        "prompt_version":"v1",
    }


@app.get("/categories", summary="List available filter categories")
def categories():
    engine = get_engine()
    indexed = sorted(
        {chunk.get("category") for chunk in engine.chunks if chunk.get("category")}
    )
    return {
        "categories": indexed
        or ["product", "pricing", "features", "troubleshooting"]
    }


@app.post(
    "/datasets/imports",
    summary="OCR and stage a manual dataset upload for HR review",
)
async def create_dataset_import(
    file: UploadFile = File(...),
    category: str = Form(..., min_length=1, max_length=100),
):
    normalized_category = category.strip().casefold()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", normalized_category):
        raise HTTPException(
            status_code=422,
            detail="Category may contain only letters, digits, underscores, and hyphens.",
        )
    media_type = file.content_type or "application/octet-stream"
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
            file.filename or "upload", content, extracted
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
