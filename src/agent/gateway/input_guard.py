"""Deterministic policy checks before any AI operation."""

import json
import re

from src.agent.settings import POLICIES_FILE


POLICY_CATEGORIES = ("sensitive", "policy_restricted", "abusive")
_cache = None
_cache_mtime = None


def _load_policies() -> dict:
    global _cache, _cache_mtime
    mtime = POLICIES_FILE.stat().st_mtime_ns
    if _cache is None or mtime != _cache_mtime:
        try:
            _cache = json.loads(POLICIES_FILE.read_text(encoding="utf-8"))
            _cache_mtime = mtime
        except (json.JSONDecodeError, OSError) as exc:
            raise ValueError(f"Unable to load AI policies: {POLICIES_FILE}") from exc
    return _cache


def guard_input(question: str) -> dict | None:
    config = _load_policies()
    normalized = re.sub(r"\s+", " ", question).strip().casefold()
    for name in POLICY_CATEGORIES:
        category = config.get(name)
        if not category:
            continue
        if normalized.rstrip(".!?") in category.get("phrases", []) or any(
            re.search(pattern, normalized)
            for pattern in category.get("patterns", [])
        ):
            return _blocked_response(name, category["answer"])
    return None


def _blocked_response(reason: str, answer: str) -> dict:
    return {
        "answer": answer,
        "sources": [],
        "ok": False,
        "confidence": 0.0,
        "fast_path": True,
        "moderated": True,
        "moderation_reason": reason,
    }
