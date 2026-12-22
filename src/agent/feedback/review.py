"""Persist low-confidence reviews and turn corrections into evaluation cases."""

import datetime
import json
import hashlib
from pathlib import Path


def _append_jsonl(path: Path, entry: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(entry) + "\n")


def queue_for_review(path: Path, question: str, result: dict, threshold: float = 0.70) -> bool:
    if result["confidence"] >= threshold or result.get("fast_path"):
        return False
    question_hash = hashlib.sha256(question.strip().casefold().encode()).hexdigest()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                if json.loads(line).get("question_hash") == question_hash:
                    return False
            except json.JSONDecodeError:
                continue
    _append_jsonl(
        path,
        {
            "question_hash": question_hash,
            "question": question,
            "draft": result["answer"],
            "sources": result["sources"],
            "confidence": result["confidence"],
            "reviewed": False,
            "timestamp": datetime.datetime.now(datetime.UTC).isoformat(),
        },
    )
    return True


def save_feedback(
    path: Path,
    question: str,
    draft: str,
    decision: str,
    correction: str = "",
) -> None:
    if decision not in {"approve", "edit", "reject"}:
        raise ValueError("decision must be approve, edit, or reject")
    _append_jsonl(
        path,
        {
            "question": question,
            "draft": draft,
            "decision": decision,
            "correction": correction,
            "timestamp": datetime.datetime.now(datetime.UTC).isoformat(),
        },
    )


def feedback_to_golden(path: Path) -> list[dict]:
    if not path.exists():
        return []
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        if entry["decision"] in {"edit", "reject"} and entry["correction"]:
            cases.append(
                {
                    "question": entry["question"],
                    "answer_contains": [entry["correction"][:60]],
                    "relevant_doc": "human_correction",
                    "note": f'Added from feedback {entry["timestamp"][:10]}',
                }
            )
    return cases


def export_approved_corrections(
    feedback_path: Path,
    output_path: Path,
) -> int:
    """Export human-approved corrections as a RAG dataset document."""
    if not feedback_path.exists():
        return 0
    sections = []
    for line in feedback_path.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        if entry["decision"] != "edit" or not entry["correction"]:
            continue
        sections.append(
            f"Question: {entry['question']}\nAnswer: {entry['correction']}"
        )
    if not sections:
        return 0
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = "Human-Reviewed Product Answers\n\n" + "\n\n".join(sections) + "\n"
    if output_path.exists() and output_path.read_text(encoding="utf-8") == content:
        return len(sections)
    output_path.write_text(content, encoding="utf-8")
    return len(sections)
