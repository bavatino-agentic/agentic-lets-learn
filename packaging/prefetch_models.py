"""Download the embedding/reranker models into build/hf_cache so the installer works offline."""
import os
from pathlib import Path

cache = Path(__file__).resolve().parents[1] / "build" / "hf_cache"
cache.mkdir(parents=True, exist_ok=True)
os.environ["HF_HOME"] = str(cache)

from src.agent.settings import EMBED_MODEL, RERANKER_MODEL  # noqa: E402
from sentence_transformers import CrossEncoder, SentenceTransformer  # noqa: E402

SentenceTransformer(EMBED_MODEL)
CrossEncoder(RERANKER_MODEL)
print("Models cached in", cache)
