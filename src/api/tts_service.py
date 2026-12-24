import hashlib
import os
import re
import time
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import AsyncGenerator

import edge_tts

CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "tts_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
DEFAULT_CACHE_MAX_MB = 50
DEFAULT_CACHE_MAX_FILES = 200
_STALE_TMP_SECONDS = 300
_MEDIA_EXTENSIONS = {"audio/mpeg": ".mp3", "audio/wav": ".wav"}
_CACHE_EXTENSIONS = {".mp3", ".wav", ".bin"}


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(value, minimum)


def get_cache_limits() -> tuple[int, int]:
    """Return (max_bytes, max_files) bounds for the on-disk TTS cache."""
    max_mb = _env_int("TTS_CACHE_MAX_MB", DEFAULT_CACHE_MAX_MB, minimum=0)
    max_files = _env_int("TTS_CACHE_MAX_FILES", DEFAULT_CACHE_MAX_FILES, minimum=0)
    return max_mb * 1024 * 1024, max_files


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


def cache_path_for(
    provider: TTSProvider,
    text: str,
    voice: str,
    speed: float,
    cache_dir: Path | None = None,
) -> Path:
    """Return the deterministic disk cache path for a synthesis request."""
    base_dir = CACHE_DIR if cache_dir is None else Path(cache_dir)
    key = f"{type(provider).__name__}|{provider.media_type()}|{voice}|{speed:.2f}|{text}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    ext = _MEDIA_EXTENSIONS.get(provider.media_type(), ".bin")
    return base_dir / f"{digest}{ext}"


def touch_cache_entry(path: Path) -> None:
    """Update access/modification timestamp for LRU eviction tracking."""
    try:
        os.utime(path, None)
    except OSError:
        pass


def prune_tts_cache(
    cache_dir: Path | None = None,
    max_bytes: int | None = None,
    max_files: int | None = None,
) -> tuple[int, int]:
    """Evict stale temp files and least-recently-used cache entries beyond bounds."""
    base_dir = CACHE_DIR if cache_dir is None else Path(cache_dir)
    if not base_dir.is_dir():
        return 0, 0
    default_bytes, default_files = get_cache_limits()
    eff_max_bytes = default_bytes if max_bytes is None else max(max_bytes, 0)
    eff_max_files = default_files if max_files is None else max(max_files, 0)

    now = time.time()
    removed = 0
    reclaimed = 0
    entries: list[tuple[int, int, Path]] = []
    for item in base_dir.iterdir():
        if not item.is_file():
            continue
        try:
            stat = item.stat()
        except OSError:
            continue
        if item.suffix == ".tmp":
            if now - stat.st_mtime >= _STALE_TMP_SECONDS:
                try:
                    item.unlink()
                    removed += 1
                    reclaimed += stat.st_size
                except OSError:
                    pass
            continue
        if item.suffix in _CACHE_EXTENSIONS:
            entries.append((stat.st_mtime_ns, stat.st_size, item))

    entries.sort(key=lambda entry: entry[0])
    total_bytes = sum(size for _, size, _ in entries)
    count = len(entries)
    for _, size, path in entries:
        if count <= eff_max_files and total_bytes <= eff_max_bytes:
            break
        try:
            path.unlink()
        except OSError:
            continue
        removed += 1
        reclaimed += size
        count -= 1
        total_bytes -= size
    return removed, reclaimed


def save_cache_bytes(
    target_path: Path,
    data: bytes,
    max_bytes: int | None = None,
    max_files: int | None = None,
) -> bool:
    """Atomically store completed TTS audio and prune the cache to configured bounds."""
    default_bytes, default_files = get_cache_limits()
    eff_max_bytes = default_bytes if max_bytes is None else max(max_bytes, 0)
    eff_max_files = default_files if max_files is None else max(max_files, 0)
    if not data or eff_max_files <= 0 or len(data) > eff_max_bytes:
        return False

    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, target_path)
    except OSError:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False

    prune_tts_cache(
        target_path.parent,
        max_bytes=eff_max_bytes,
        max_files=eff_max_files,
    )
    return True