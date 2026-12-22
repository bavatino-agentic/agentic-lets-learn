"""Structured query observability."""

import datetime
import json
from pathlib import Path


def log_query(
    path: Path,
    question: str,
    result: dict,
    latency_ms: int,
    model: str,
    category: str | None = None,
) -> None:
    entry = {
        "ts": datetime.datetime.now(datetime.UTC).isoformat(),
        "question": question,
        "category": category,
        "answer": result["answer"][:300],
        "sources": result["sources"],
        "ok": result["ok"],
        "confidence": result["confidence"],
        "latency_ms": latency_ms,
        "model": model,
    }
    with path.open("a", encoding="utf-8") as log_file:
        log_file.write(json.dumps(entry) + "\n")
