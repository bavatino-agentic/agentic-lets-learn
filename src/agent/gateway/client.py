"""Single provider boundary for policy-checked LLM calls."""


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
