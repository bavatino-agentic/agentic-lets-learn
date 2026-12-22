"""OpenAI-compatible language model configuration."""

import os

from openai import OpenAI


def get_llm_client() -> OpenAI:
    base_url = os.environ.get("LLM_API_BASE_URL")
    api_key = os.environ.get("LLM_API_KEY")
    if not base_url:
        raise EnvironmentError(
            "No LLM API base URL found. Set LLM_API_BASE_URL in your .env file."
        )
    return OpenAI(base_url=base_url, api_key=api_key or "not-required")


def get_model_name() -> str:
    model = os.environ.get("LLM_MODEL")
    if not model:
        raise EnvironmentError(
            "No LLM model configured. Set LLM_MODEL in your .env file."
        )
    return model
