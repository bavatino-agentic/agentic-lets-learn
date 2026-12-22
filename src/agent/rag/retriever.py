"""Hybrid BM25/semantic retrieval with reciprocal rank fusion."""

import re

from rank_bm25 import BM25Okapi

from src.agent.settings import (
    HYBRID_CANDIDATE_K,
    MIN_RERANK_SCORE,
    RRF_K,
    TOP_K,
)


class Retriever:
    def __init__(self, collection, encoder, reranker, chunks):
        self.collection = collection
        self.encoder = encoder
        self.reranker = reranker
        self.chunks = chunks
        self._chunk_map = {
            f"{chunk['doc_id']}_{chunk['chunk_idx']}": chunk
            for chunk in chunks
        }
        self._bm25 = BM25Okapi([_tokenize(chunk["text"]) for chunk in chunks])

    def retrieve(self, query: str, category: str | None = None) -> list[dict]:
        semantic_ids = self._semantic_search(query, category)
        bm25_ids = self._bm25_search(query, category)
        fused_ids = reciprocal_rank_fusion([semantic_ids, bm25_ids])
        candidate_ids = fused_ids[:HYBRID_CANDIDATE_K]
        candidates = [
            {"text": self._chunk_map[chunk_id]["text"], "meta": self._chunk_map[chunk_id]}
            for chunk_id in candidate_ids
            if chunk_id in self._chunk_map
        ]

        if not candidates:
            return []
        scores = self.reranker.predict(
            [(query, candidate["text"]) for candidate in candidates]
        )
        ranked = sorted(zip(scores, candidates), key=lambda pair: pair[0], reverse=True)
        if float(ranked[0][0]) < MIN_RERANK_SCORE:
            return []
        return [
            candidate
            for score, candidate in ranked[:TOP_K]
            if float(score) >= MIN_RERANK_SCORE
        ]

    def _semantic_search(self, query: str, category: str | None) -> list[str]:
        query_embedding = self.encoder.encode([query]).tolist()
        where = {"category": category} if category else None
        result = self.collection.query(
            query_embeddings=query_embedding,
            n_results=min(HYBRID_CANDIDATE_K, len(self.chunks)),
            where=where,
        )
        return result["ids"][0]

    def _bm25_search(self, query: str, category: str | None) -> list[str]:
        scores = self._bm25.get_scores(_tokenize(query))
        ranked = sorted(
            zip(scores, self.chunks),
            key=lambda pair: pair[0],
            reverse=True,
        )
        if category:
            ranked = [
                pair for pair in ranked
                if pair[1].get("category") == category
            ]
        return [
            f"{chunk['doc_id']}_{chunk['chunk_idx']}"
            for score, chunk in ranked[:HYBRID_CANDIDATE_K]
            if float(score) > 0
        ]


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:['-][a-z0-9]+)?", text.casefold())


def reciprocal_rank_fusion(rankings: list[list[str]], k: int = RRF_K) -> list[str]:
    fused = {}
    for ranking in rankings:
        for rank, document_id in enumerate(ranking, start=1):
            fused[document_id] = fused.get(document_id, 0.0) + 1 / (k + rank)
    if not fused:
        return []
    return sorted(fused, key=fused.get, reverse=True)
