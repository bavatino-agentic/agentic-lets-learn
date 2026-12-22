"""Configuration-driven responses for common conversational inputs."""

import json
import re

from src.agent.settings import EDGE_CASES_FILE


_cache = None
_cache_mtime = None


def _load_config() -> dict:
    global _cache, _cache_mtime
    mtime = EDGE_CASES_FILE.stat().st_mtime_ns
    if _cache is None or mtime != _cache_mtime:
        try:
            _cache = json.loads(EDGE_CASES_FILE.read_text(encoding="utf-8"))
            _cache_mtime = mtime
        except (json.JSONDecodeError, OSError) as exc:
            raise ValueError(f"Unable to load edge-case configuration: {EDGE_CASES_FILE}") from exc
    return _cache


def short_circuit_question(question: str) -> dict | None:
    normalized = re.sub(r"\s+", " ", question).strip().casefold().rstrip(".!?")
    config = _load_config()

    for name in ("greetings", "thanks", "farewells"):
        if _matches_category(config[name], normalized):
            return _instant_response(_answer_for(config[name], normalized))

    for name in ("motivation", "disappointment"):
        if _matches_category(config[name], normalized):
            return _instant_response(_answer_for(config[name], normalized))

    alphanumeric = re.sub(r"[^a-z0-9]+", "", normalized)
    words = normalized.split()
    if len(alphanumeric) < 3 or len(words) > 2 and len(set(words)) == 1:
        return _instant_response(config["noise"]["answer"])

    if _matches_category(config["off_topic"], normalized):
        return _instant_response(_answer_for(config["off_topic"], normalized))
    return None


def _matches_category(category: dict, text: str) -> bool:
    return text in category.get("phrases", []) or _matches_patterns(
        text, category.get("patterns", [])
    )


def _answer_for(category: dict, text: str) -> str:
    return category.get("answers", {}).get(text, category["answer"])


def _matches_patterns(text: str, patterns: list[str]) -> bool:
    return any(re.search(pattern, text) for pattern in patterns)


def _instant_response(answer: str) -> dict:
    return {
        "answer": answer,
        "sources": [],
        "ok": True,
        "confidence": 1.0,
        "fast_path": True,
    }
