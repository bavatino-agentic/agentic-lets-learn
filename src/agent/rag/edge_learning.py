"""Background discovery of candidate conversational edge cases."""

import datetime
import hashlib
import json
import re
import threading
from pathlib import Path

from src.agent.gateway.client import parse_json_object

ALLOWED_CATEGORIES = {
    "greetings",
    "thanks",
    "farewells",
    "motivation",
    "disappointment",
    "off_topic",
}
JUDGE_CONFIDENCE_THRESHOLD = 0.9
_file_lock = threading.Lock()
_LEARN_IT_PATTERN = re.compile(r"\blearn\s+it\b", re.IGNORECASE)


def parse_learn_it_command(question: str) -> dict | None:
    """Extract a user-requested phrase and optional answer from a Learn it command."""
    marker = _LEARN_IT_PATTERN.search(question)
    if not marker:
        return None

    trailing_content = question[marker.end():]
    content = trailing_content if trailing_content.strip() else question[:marker.start()]
    content = content.lstrip(" \t\r\n:;,-.!?").rstrip()
    content = re.sub(
        r"^(?:please|can you|could you)(?:\s+|$)",
        "",
        content,
        flags=re.IGNORECASE,
    )
    if not content:
        return None

    answer_match = re.fullmatch(
        r"(.+?)\s*(?:=>|->|\||;|\n)\s*"
        r"(?:(?:answer|response|reply)\s*[:=]\s*)?(.+)",
        content,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not answer_match:
        answer_match = re.fullmatch(
            r"(.+?)\s+(?:answer|response|reply)\s*[:=]\s*(.+)",
            content,
            flags=re.IGNORECASE | re.DOTALL,
        )

    phrase = _strip_wrapping_quotes(
        (answer_match.group(1) if answer_match else content).strip()
    )
    answer = (
        _strip_wrapping_quotes(answer_match.group(2).strip())
        if answer_match
        else None
    )
    if not phrase:
        return None
    return {"phrase": phrase, "answer": answer}


def _strip_wrapping_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1].strip()
    return value


def propose_edge_case(
    gateway,
    question: str,
    queue_path: Path,
    suggested_answer: str | None = None,
) -> bool:
    """Classify a candidate, then ask an independent model-as-judge to review it."""
    prompt = (
        "Classify whether this end-user input is a conversational edge case that "
        "should bypass product-document retrieval. Do not classify product questions, "
        "account requests, or questions that need facts as edge cases.\n"
        f"Allowed categories: {', '.join(sorted(ALLOWED_CATEGORIES))}.\n"
        "Return JSON only with keys: category, phrase, is_edge_case, answer. "
        "Use null for category/answer and false for is_edge_case when uncertain. "
        "Keep phrase normalized, lowercase, and under 120 characters. Keep answer "
        "supportive, concise, and under 200 characters.\n"
        + (
            f"The user explicitly suggested this answer; preserve its meaning: "
            f"{suggested_answer!r}\n"
            if suggested_answer
            else ""
        )
        + f"Input: {question!r}"
    )
    response = gateway.complete(
        messages=[{"role": "user", "content": prompt}],
        max_tokens=2048,
        temperature=0.0,
        response_format={"type": "json_object"},
    )
    content = (response.choices[0].message.content or "").strip()
    proposal = parse_json_object(content)
    if proposal.get("is_edge_case") is not True:
        return False
    if suggested_answer is not None:
        proposal["answer"] = suggested_answer.strip()

    judgment = judge_edge_case(gateway, question, proposal)
    proposal.update(
        {
            "judge_approved": judgment["approved"],
            "judge_confidence": judgment["confidence"],
            "judge_reason": judgment["reason"],
        }
    )
    return queue_edge_case_proposal(queue_path, question, proposal)


def judge_edge_case(gateway, question: str, proposal: dict) -> dict:
    """Independently approve only safe conversational edge-case proposals."""
    prompt = (
        "Review a proposed chatbot edge case. Approve only if it is clearly "
        "conversational or obvious off-topic input that should not use product "
        "documentation. Reject product questions, factual requests, account or "
        "billing operations, harmful content, vague classifications, and answers "
        "that make unsupported claims. The phrase must represent the original "
        "question without losing meaning, and the category must match.\n"
        "Return JSON only with approved (boolean), confidence (number 0 to 1), "
        "and reason (string under 160 characters).\n"
        f"Original input: {question!r}\n"
        f"Proposal: {json.dumps(proposal, ensure_ascii=False)}"
    )
    response = gateway.complete(
        messages=[{"role": "user", "content": prompt}],
        max_tokens=2048,
        temperature=0.0,
        response_format={"type": "json_object"},
    )
    judgment = parse_json_object(response.choices[0].message.content or "")
    confidence = judgment.get("confidence")
    approved = judgment.get("approved") is True
    reason = judgment.get("reason")
    if not isinstance(confidence, (int, float)) or not isinstance(reason, str):
        raise ValueError("Invalid edge-case judge response")
    return {
        "approved": approved,
        "confidence": max(0.0, min(1.0, float(confidence))),
        "reason": reason.strip()[:160],
    }


def queue_edge_case_proposal(path: Path, question: str, proposal: dict) -> bool:
    category = proposal.get("category")
    phrase = proposal.get("phrase")
    answer = proposal.get("answer")
    if (
        proposal.get("is_edge_case") is not True
        or category not in ALLOWED_CATEGORIES
        or not isinstance(phrase, str)
        or not 1 <= len(phrase) <= 120
        or not isinstance(answer, str)
        or not 1 <= len(answer) <= 200
    ):
        return False

    normalized_phrase = re.sub(r"\s+", " ", phrase).strip().casefold().rstrip(".!?")
    proposal_hash = hashlib.sha256(
        f"{category}\0{normalized_phrase}".encode()
    ).hexdigest()
    with _file_lock:
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    if json.loads(line).get("proposal_hash") == proposal_hash:
                        return False
                except json.JSONDecodeError:
                    continue

        entry = {
            "proposal_hash": proposal_hash,
            "question": question,
            "category": category,
            "phrase": normalized_phrase,
            "answer": answer.strip(),
            "judge_approved": proposal.get("judge_approved"),
            "judge_confidence": proposal.get("judge_confidence"),
            "judge_reason": proposal.get("judge_reason"),
            "approved": (
                proposal.get("judge_approved") is True
                and isinstance(proposal.get("judge_confidence"), (int, float))
                and proposal["judge_confidence"] >= JUDGE_CONFIDENCE_THRESHOLD
            ) if proposal.get("judge_approved") is not None else None,
            "timestamp": datetime.datetime.now(datetime.UTC).isoformat(),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(entry) + "\n")
        return True


def apply_approved_edge_cases(queue_path: Path, config_path: Path) -> int:
    """Apply reviewed proposals with approved=true to the JSON configuration."""
    with _file_lock:
        if not queue_path.exists():
            return 0
        config = json.loads(config_path.read_text(encoding="utf-8"))
        applied = 0
        entries = []
        for line in queue_path.read_text(encoding="utf-8").splitlines():
            try:
                proposal = json.loads(line)
            except json.JSONDecodeError:
                continue
            if proposal.get("approved") is not True or proposal.get("applied") is True:
                entries.append(proposal)
                continue

            category = proposal["category"]
            phrase = proposal["phrase"]
            if category not in ALLOWED_CATEGORIES:
                entries.append(proposal)
                continue
            config[category].setdefault("phrases", [])
            if phrase not in config[category]["phrases"]:
                config[category]["phrases"].append(phrase)
            config[category].setdefault("answers", {})[phrase] = proposal["answer"]
            config[category]["answer"] = proposal["answer"]
            proposal["applied"] = True
            applied += 1
            entries.append(proposal)

        if not applied:
            return 0
        config_temp = config_path.with_suffix(f"{config_path.suffix}.tmp")
        queue_temp = queue_path.with_suffix(f"{queue_path.suffix}.tmp")
        config_temp.write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        queue_temp.write_text(
            "".join(json.dumps(entry) + "\n" for entry in entries),
            encoding="utf-8",
        )
        config_temp.replace(config_path)
        queue_temp.replace(queue_path)
        return applied
