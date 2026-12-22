"""Answer generation, citation validation, and confidence scoring."""

from src.agent.settings import MAX_TOKENS, RETRY_MAX_TOKENS, TEMPERATURE


def validate_answer(answer: str, sources: list[str]) -> bool:
    if not answer or "source:" not in answer.lower():
        return False
    cited = answer.lower().split("source:")[-1].strip().strip(".,\n\r ")
    return any(source.lower() in cited for source in sources)


def confidence_for(ok: bool, retrieved_count: int) -> float:
    if ok and retrieved_count >= 2:
        return 0.85
    if ok:
        return 0.70
    if retrieved_count:
        return 0.55
    return 0.0


def generate_answer(gateway, messages: list[dict], sources: list[str]) -> str:
    response = gateway.complete(
        messages=messages,
        max_tokens=MAX_TOKENS,
        temperature=TEMPERATURE,
    )
    answer = (response.choices[0].message.content or "").strip()

    if response.choices[0].finish_reason == "length" or not validate_answer(answer, sources):
        response = gateway.complete(
            messages=[
                *messages,
                {
                    "role": "user",
                    "content": (
                        "The previous response was incomplete. Provide the entire "
                        "answer now. Cover every requested point from the context, "
                        "finish every sentence, and end with the required Source line."
                    ),
                },
            ],
            max_tokens=RETRY_MAX_TOKENS,
            temperature=TEMPERATURE,
        )
        answer = (response.choices[0].message.content or "").strip()

    return answer
