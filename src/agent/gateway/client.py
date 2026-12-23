"""Single provider boundary for policy-checked LLM calls."""

import json
import re

_JSON_FENCE_PATTERN = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
_TRAILING_COMMA_PATTERN = re.compile(r",\s*([}\]])")


def _remove_trailing_commas(text: str) -> str:
    return _TRAILING_COMMA_PATTERN.sub(r"\1", text)


def parse_json_object(raw: str) -> dict:
    """Parse a JSON object from model output, tolerating fences or surrounding text."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("Empty JSON response")

    try:
        parsed = json.loads(text, strict=False)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
        return parsed[0]

    candidates = [match.group(1) for match in _JSON_FENCE_PATTERN.finditer(text)]
    candidates.append(text)

    decoder = json.JSONDecoder(strict=False)
    first_empty: dict | None = None
    for candidate in candidates:
        for variant in (candidate, _remove_trailing_commas(candidate)):
            pos = 0
            while True:
                idx = variant.find("{", pos)
                if idx == -1:
                    break
                try:
                    value, end_idx = decoder.raw_decode(variant, idx)
                except json.JSONDecodeError:
                    pos = idx + 1
                    continue
                if isinstance(value, dict):
                    if value:
                        return value
                    if first_empty is None:
                        first_empty = value
                pos = end_idx

    if first_empty is not None:
        return first_empty
    raise ValueError("Model did not return a valid JSON object")


class AIGateway:
    def __init__(self, client, model: str):
        self.client = client
        self.model = model

    def complete(
        self,
        messages: list[dict],
        max_tokens: int,
        temperature: float,
        response_format: dict | None = None,
    ):
        kwargs = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if response_format is not None:
            kwargs["response_format"] = response_format
        return self.client.chat.completions.create(**kwargs)
