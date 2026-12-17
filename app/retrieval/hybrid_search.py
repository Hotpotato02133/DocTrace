"""Hybrid search engine combining ChromaDB dense retrieval, BM25 sparse search, RRF, and FlashRank.

Pipeline:
1. Fetch top-K candidates from ChromaDB (semantic vector similarity).
2. Fetch top-K candidates from BM25Store (exact keyword / code matching).
3. Merge and deduplicate candidates via Reciprocal Rank Fusion (RRF).
4. Rerank merged candidates with FlashRank ONNX cross-encoder (`ms-marco-MiniLM-L-12-v2`)
   cached as a process-wide singleton, returning the top-N highest-precision chunks.
"""

from __future__ import annotations

import os
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol, Sequence

import onnxruntime as ort
from flashrank import Ranker, RerankRequest
from flashrank.Config import model_file_map
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings, settings
from app.core.exceptions import RetrievalError
from app.core.logging_config import get_logger
from app.core.schemas import LOCAL_OWNER_ID, ChunkMetadata
from app.retrieval.bm25_store import BM25Store
from app.retrieval.embeddings import EmbeddingProvider, get_embedding_service
from app.retrieval.vector_store import ChromaVectorStore, SearchResult

logger = get_logger("retrieval.hybrid_search")


class RankedChunk(BaseModel):
    """Retrieved document chunk annotated with RRF and optional cross-encoder rerank scores."""

    model_config = ConfigDict(extra="forbid")

    chunk: ChunkMetadata
    rrf_score: float = Field(..., ge=0.0)
    rerank_score: float | None = Field(default=None)
    dense_rank: int | None = Field(default=None, ge=1)
    bm25_rank: int | None = Field(default=None, ge=1)

    @property
    def final_score(self) -> float:
        """Primary ranking score (rerank score when available, otherwise RRF score)."""
        return self.rerank_score if self.rerank_score is not None else self.rrf_score


class RerankerProvider(Protocol):
    """Protocol implemented by reranker backends (enables fast deterministic unit test fakes)."""

    def rerank(
        self,
        query: str,
        candidates: Sequence[RankedChunk],
        *,
        top_n: int,
    ) -> list[RankedChunk]:
        """Score and order `candidates` against `query`, returning up to `top_n` chunks."""
        ...


def reciprocal_rank_fusion(
    dense_results: Sequence[SearchResult],
    bm25_results: Sequence[SearchResult],
    *,
    rrf_k: int | None = None,
) -> list[RankedChunk]:
    """Merge dense and sparse retrieval lists using Reciprocal Rank Fusion (RRF).

    Score formula per chunk `c`: `sum(1 / (rrf_k + rank_i(c)))` using 1-based ranks.
    Chunks appearing near the top of both lists are boosted naturally without needing
    score calibration between cosine similarity and unbounded BM25 scores.
    """
    k = rrf_k if rrf_k is not None else settings.rrf_k
    if k <= 0:
        raise ValueError("rrf_k must be a positive integer.")

    chunks_by_id: dict[str, ChunkMetadata] = {}
    scores_by_id: dict[str, float] = {}
    dense_ranks: dict[str, int] = {}
    bm25_ranks: dict[str, int] = {}

    for rank, hit in enumerate(dense_results, start=1):
        cid = hit.chunk.chunk_id
        chunks_by_id[cid] = hit.chunk
        scores_by_id[cid] = scores_by_id.get(cid, 0.0) + (1.0 / (k + rank))
        dense_ranks.setdefault(cid, rank)

    for rank, hit in enumerate(bm25_results, start=1):
        cid = hit.chunk.chunk_id
        chunks_by_id[cid] = hit.chunk
        scores_by_id[cid] = scores_by_id.get(cid, 0.0) + (1.0 / (k + rank))
        bm25_ranks.setdefault(cid, rank)

    fused = [
        RankedChunk(
            chunk=chunks_by_id[cid],
            rrf_score=score,
            dense_rank=dense_ranks.get(cid),
            bm25_rank=bm25_ranks.get(cid),
        )
        for cid, score in scores_by_id.items()
    ]
    fused.sort(
        key=lambda item: (
            -item.rrf_score,
            item.dense_rank if item.dense_rank is not None else 10**9,
            item.bm25_rank if item.bm25_rank is not None else 10**9,
            item.chunk.chunk_index,
        )
    )
    return fused


@lru_cache(maxsize=2)
def _load_flashrank_model(model_name: str, cache_dir: str, threads: int) -> Ranker:
    """Load and cache the FlashRank ONNX cross-encoder singleton."""
    start = time.perf_counter()
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    logger.info("Loading FlashRank ONNX reranker", extra={"model_name": model_name})
    ranker = Ranker(model_name=model_name, cache_dir=cache_dir, log_level="WARNING")
    # FlashRank exposes no session options, so swap in a session that has them.
    options = ort.SessionOptions()
    options.enable_cpu_mem_arena = False  # Return memory after each batch
    if threads:
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
    ranker.session = ort.InferenceSession(
        str(ranker.model_dir / model_file_map[model_name]), sess_options=options
    )
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(
        "FlashRank ONNX reranker loaded",
        extra={"model_name": model_name, "load_ms": elapsed_ms},
    )
    return ranker


class FlashRankReranker:
    """CPU-only ONNX cross-encoder reranker backed by `flashrank`."""

    def __init__(
        self,
        *,
        model_name: str | None = None,
        cache_dir: str | None = None,
    ) -> None:
        self.model_name: str = model_name or settings.reranker_model
        default_cache = str(Path(tempfile.gettempdir()) / "flashrank_cache")
        self.cache_dir: str = (
            cache_dir or os.environ.get("FLASHRANK_CACHE_DIR") or default_cache
        )

    @property
    def ranker(self) -> Ranker:
        """Lazily obtain the cached ONNX `Ranker` singleton."""
        try:
            return _load_flashrank_model(self.model_name, self.cache_dir, settings.onnx_threads)
        except Exception as exc:
            raise RetrievalError(
                f"Failed to initialize FlashRank model {self.model_name!r}: {exc}",
                user_message="The local reranking engine could not start. Please try again.",
            ) from exc

    def rerank(
        self,
        query: str,
        candidates: Sequence[RankedChunk],
        *,
        top_n: int,
    ) -> list[RankedChunk]:
        """Rerank RRF candidates using FlashRank cross-encoder scores."""
        if not candidates or top_n <= 0:
            return []

        by_id: dict[str, RankedChunk] = {c.chunk.chunk_id: c for c in candidates}
        passages: list[dict[str, Any]] = [
            {"id": c.chunk.chunk_id, "text": c.chunk.text}
            for c in candidates
        ]

        try:
            start = time.perf_counter()
            # One passage at a time. The model is dynamically quantized, so within a batch
            # each score shifts with the other passages; alone, it depends only on the query
            # and passage. This also keeps peak memory flat.
            ranker = self.ranker
            ranked_raw: list[dict[str, Any]] = []
            for passage in passages:
                ranked_raw.extend(ranker.rerank(RerankRequest(query=query, passages=[passage])))
            ranked_raw.sort(key=lambda item: float(item["score"]), reverse=True)
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        except RetrievalError:
            raise
        except Exception as exc:
            raise RetrievalError(
                f"FlashRank reranking failed: {exc}",
                user_message="Could not rank the retrieved passages. Please try again.",
            ) from exc

        results: list[RankedChunk] = []
        for item in ranked_raw[:top_n]:
            cid = str(item["id"])
            original = by_id.get(cid)
            if original is None:
                continue
            results.append(
                original.model_copy(update={"rerank_score": float(item["score"])})
            )

        logger.info(
            "Reranked candidate chunks",
            extra={
                "candidate_count": len(candidates),
                "returned_count": len(results),
                "top_score": round(results[0].rerank_score, 4)
                if results and results[0].rerank_score is not None
                else None,
                "latency_ms": elapsed_ms,
            },
        )
        return results


@lru_cache(maxsize=1)
def get_reranker_service() -> FlashRankReranker:
    """Return the process-wide singleton `FlashRankReranker`."""
    return FlashRankReranker()


class HybridSearchEngine:
    """Orchestrates dense + BM25 search, RRF fusion, and ONNX cross-encoder reranking."""

    def __init__(
        self,
        *,
        vector_store: ChromaVectorStore | None = None,
        bm25_store: BM25Store | None = None,
        embedding_service: EmbeddingProvider | None = None,
        reranker: RerankerProvider | None = None,
        cfg: Settings | None = None,
    ) -> None:
        self.cfg: Settings = cfg or settings
        self.vector_store: ChromaVectorStore = vector_store or ChromaVectorStore(
            persist_dir=self.cfg.chroma_db_path,
            collection_name=self.cfg.chroma_collection_name,
        )
        self.bm25_store: BM25Store = bm25_store or BM25Store(
            index_path=self.cfg.bm25_index_path,
        )
        self.embedding_service: EmbeddingProvider = embedding_service or get_embedding_service()
        self.reranker: RerankerProvider = reranker or get_reranker_service()

    def search(
        self,
        query: str,
        *,
        owner_id: str = LOCAL_OWNER_ID,
        top_k: int | None = None,
        top_n: int | None = None,
        doc_ids: Sequence[str] | None = None,
    ) -> list[RankedChunk]:
        """Run hybrid retrieval (Chroma + BM25 -> RRF -> FlashRank) over `owner_id`'s docs."""
        cleaned = query.strip()
        if not cleaned:
            raise RetrievalError(
                "Empty query passed to HybridSearchEngine.search.",
                user_message="Please enter a question to search your documents.",
            )

        k = top_k if top_k is not None else self.cfg.retrieval_top_k
        n = top_n if top_n is not None else self.cfg.rerank_top_n

        start = time.perf_counter()
        query_embedding = self.embedding_service.embed_query(cleaned)
        dense_hits = self.vector_store.query(
            query_embedding, owner_id=owner_id, top_k=k, doc_ids=doc_ids
        )
        bm25_hits = self.bm25_store.search(
            cleaned, owner_id=owner_id, top_k=k, doc_ids=doc_ids
        )

        if not dense_hits and not bm25_hits:
            logger.info("Hybrid search returned zero candidates")
            return []

        fused = reciprocal_rank_fusion(dense_hits, bm25_hits, rrf_k=self.cfg.rrf_k)
        reranked = self.reranker.rerank(cleaned, fused, top_n=n)

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info(
            "Hybrid search completed",
            extra={
                "dense_hits": len(dense_hits),
                "bm25_hits": len(bm25_hits),
                "fused_count": len(fused),
                "returned_count": len(reranked),
                "latency_ms": elapsed_ms,
            },
        )
        return reranked
