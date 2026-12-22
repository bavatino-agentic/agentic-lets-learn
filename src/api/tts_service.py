import hashlib
import os
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import AsyncGenerator

import edge_tts

CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "tts_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def clean_markdown(text: str) -> str:
    """Strip Markdown, URLs, and code blocks so Bavatino reads smoothly."""
    text = re.sub(r"```[\s\S]*?```", " Code block omitted. ", text)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(r"[#*`_~>|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


class TTSProvider(ABC):
    @abstractmethod
    def media_type(self) -> str:
        pass

    @abstractmethod
    async def stream(self, text: str, voice: str, speed: float) -> AsyncGenerator[bytes, None]:
        pass


class EdgeTTSProvider(TTSProvider):
    """Phase 1: Free, zero-CPU Microsoft Neural voices (requires internet)."""

    def media_type(self) -> str:
        return "audio/mpeg"

    def _speed_to_rate(self, speed: float) -> str:
        # Edge-TTS expects percentage strings like "+25%" or "-15%"
        pct = round((speed - 1.0) * 100)
        return f"{pct:+d}%"

    async def stream(self, text: str, voice: str, speed: float) -> AsyncGenerator[bytes, None]:
        communicate = edge_tts.Communicate(
            text=text,
            voice=voice or "en-US-AriaNeural",  # e.g., en-US-GuyNeural, vi-VN-HoaiMyNeural
            rate=self._speed_to_rate(speed),
        )
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                yield chunk["data"]


class LocalTTSProvider(TTSProvider):
    """Phase 2 placeholder: drop in Kokoro-82M or Piper later."""

    def media_type(self) -> str:
        return "audio/wav"

    def stream(self, text: str, voice: str, speed: float) -> AsyncGenerator[bytes, None]:
        raise NotImplementedError("Swap in Kokoro-82M or Piper here when moving to local.")


def get_tts_provider() -> TTSProvider:
    backend = os.getenv("TTS_BACKEND", "edge").lower()
    if backend == "local":
        return LocalTTSProvider()
    return EdgeTTSProvider()