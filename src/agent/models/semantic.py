"""Factories for local embedding and reranking models."""

from sentence_transformers import CrossEncoder, SentenceTransformer

from src.agent.settings import EMBED_MODEL, RERANKER_MODEL


def create_encoder() -> SentenceTransformer:
    return SentenceTransformer(EMBED_MODEL)


def create_reranker() -> CrossEncoder:
    return CrossEncoder(RERANKER_MODEL)
