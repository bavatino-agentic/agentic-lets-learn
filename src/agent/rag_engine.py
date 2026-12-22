"""Compatibility facade for the modular RAG implementation."""

from src.agent.models.llm import get_llm_client, get_model_name
from src.agent.rag.documents import dataset_checksum, format_context, load_chunks
from src.agent.rag.generation import validate_answer
from src.agent.rag.pipeline import RAGPipeline
from src.agent.settings import (
    BASE_DIR,
    CHECKSUM_PATH,
    CHROMA_PATH,
    CHUNKS_PATH,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    COLLECTION_NAME,
    DATA_DIR,
    DATASET_DIR,
    EMBED_MODEL,
    INDEX_DIR,
    MAX_TOKENS,
    PROMPTS_DIR,
    PROMPT_VERSION,
    RERANKER_MODEL,
    RETRY_MAX_TOKENS,
    TEMPERATURE,
    TOP_K,
    TOP_K_RETRIEVE,
)


class RAGEngine(RAGPipeline):
    """Backward-compatible entry point retained for existing imports."""

    @property
    def db(self):
        return self.database

    def format_context(self, chunks: list[dict]) -> str:
        return format_context(chunks)

    def validate(self, answer: str, sources: list[str]) -> bool:
        return validate_answer(answer, sources)


_dataset_checksum = dataset_checksum
_load_chunks = load_chunks
_engine: RAGEngine | None = None


def get_engine() -> RAGEngine:
    global _engine
    if _engine is None:
        _engine = RAGEngine()
    return _engine
