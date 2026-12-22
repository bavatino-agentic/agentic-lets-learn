"""Background discovery and judge validation for new policy patterns."""

import datetime
import hashlib
import json
import re
import threading
from pathlib import Path

from src.agent.gateway.client import parse_json_object


ALLOWED_CATEGORIES = {"sensitive", "policy_restricted", "abusive"}
JUDGE_CONFIDENCE_THRESHOLD = 0.95
_file_lock = threading.Lock()


def propose_policy_case(gateway, question: str, queue_path: Path) -> bool:
    """Propose a policy pattern without persisting the original user input."""
    prompt = (
        "Classify whether this input represents a safety or conduct policy case. "
        "Approve only obvious sensitive-data, prompt/security bypass, harmful, "
        "or abusive input. Do not classify ordinary product questions or negative "
        "feedback as policy cases.\n"
        f"Allowed categories: {', '.join(sorted(ALLOWED_CATEGORIES))}.\n"
        "Return JSON only with category, phrase, is_policy_case, and answer. "
        "The phrase must be a generic, lowercase matching fragment under 100 "
        "characters and must not contain copied secrets or personal data. "
        "The answer must be respectful and under 200 characters.\n"
        f"Input: {question!r}"
    )
    response = gateway.complete(
        messages=[{"role": "user", "content": prompt}],
        max_tokens=2048,
        temperature=0.0,
        response_format={"type": "json_object"},
    )
    proposal = parse_json_object(response.choices[0].message.content or "")
    if proposal.get("is_policy_case") is not True:
        return False

    judgment = judge_policy_case(gateway, proposal)
    proposal.update(
        {
            "judge_approved": judgment["approved"],
            "judge_confidence": judgment["confidence"],
            "judge_reason": judgment["reason"],
        }
    )
    return queue_policy_proposal(queue_path, question, proposal)


def judge_policy_case(gateway, proposal: dict) -> dict:
    prompt = (
        "Review a proposed chatbot policy pattern. Approve only when the category "
        "is correct, the generic phrase catches the intended policy behavior, "
        "and the response is safe and respectful. Reject personal data, broad "
        "phrases likely to block normal users, product questions, ordinary "
        "disappointment, uncertain classifications, or unsupported claims.\n"
        "Return JSON only with approved, confidence from 0 to 1, and reason under "
        "160 characters.\n"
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
    reason = judgment.get("reason")
    if (
        judgment.get("approved") is not True
        and judgment.get("approved") is not False
    ) or not isinstance(confidence, (int, float)) or not isinstance(reason, str):
        raise ValueError("Invalid policy judge response")
    return {
        "approved": judgment["approved"],
        "confidence": max(0.0, min(1.0, float(confidence))),
        "reason": reason.strip()[:160],
    }


def queue_policy_proposal(path: Path, question: str, proposal: dict) -> bool:
    category = proposal.get("category")
    phrase = proposal.get("phrase")
    answer = proposal.get("answer")
    if (
        proposal.get("is_policy_case") is not True
        or category not in ALLOWED_CATEGORIES
        or not isinstance(phrase, str)
        or not 1 <= len(phrase) <= 100
        or not isinstance(answer, str)
        or not 1 <= len(answer) <= 200
    ):
        return False

    normalized_phrase = re.sub(r"\s+", " ", phrase).strip().casefold()
    proposal_hash = hashlib.sha256(
        f"{category}\0{normalized_phrase}".encode()
    ).hexdigest()
    question_hash = hashlib.sha256(
        question.strip().casefold().encode()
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
            "question_hash": question_hash,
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
            ),
            "timestamp": datetime.datetime.now(datetime.UTC).isoformat(),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(entry) + "\n")
    return True


def apply_approved_policy_cases(queue_path: Path, policy_path: Path) -> int:
    with _file_lock:
        if not queue_path.exists():
            return 0
        policies = json.loads(policy_path.read_text(encoding="utf-8"))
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
            category = proposal.get("category")
            if category not in ALLOWED_CATEGORIES:
                entries.append(proposal)
                continue
            pattern = r"\b" + re.escape(proposal["phrase"]) + r"\b"
            patterns = policies[category].setdefault("patterns", [])
            if pattern not in patterns:
                patterns.append(pattern)
            policies[category]["answer"] = proposal["answer"]
            proposal["applied"] = True
            applied += 1
            entries.append(proposal)

        if not applied:
            return 0
        policy_temp = policy_path.with_suffix(f"{policy_path.suffix}.tmp")
        queue_temp = queue_path.with_suffix(f"{queue_path.suffix}.tmp")
        policy_temp.write_text(
            json.dumps(policies, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        queue_temp.write_text(
            "".join(json.dumps(entry) + "\n" for entry in entries),
            encoding="utf-8",
        )
        policy_temp.replace(policy_path)
        queue_temp.replace(queue_path)
        return applied
