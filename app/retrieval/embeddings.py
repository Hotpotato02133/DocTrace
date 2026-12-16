"""Lightweight local CPU embeddings via FastEmbed (ONNX Runtime).

Uses a module-level `@lru_cache` singleton so the ONNX embedding model is loaded
into RAM only once per process (Blueprint Directive #4).
"""

from __future__ import annotations

import os
import time
from functools import lru_cache
from typing import Protocol, Sequence

from fastembed import TextEmbedding

from app.config import settings
from app.core.exceptions import RetrievalError
from app.core.logging_config import get_logger

logger = get_logger("retrieval.embeddings")


class EmbeddingProvider(Protocol):
    """Protocol implemented by embedding backends (enables deterministic test fakes)."""

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a batch of document chunk texts."""
        ...

    def embed_query(self, query: str) -> list[float]:
        """Embed a single user search query."""
        ...


@lru_cache(maxsize=2)
def _load_fastembed_model(
    model_name: str, cache_dir: str | None, threads: int | None
) -> TextEmbedding:
    """Load and cache the FastEmbed ONNX model singleton."""
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    start = time.perf_counter()
    logger.info("Loading FastEmbed ONNX model", extra={"model_name": model_name})
    kwargs: dict[str, str] = {}
    if cache_dir:
        kwargs["cache_dir"] = cache_dir
    model = TextEmbedding(
        model_name=model_name,
        threads=threads,
        enable_cpu_mem_arena=False,  # Return memory after each batch instead of hoarding it
        **kwargs,
    )
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(
        "FastEmbed ONNX model loaded",
        extra={"model_name": model_name, "load_ms": elapsed_ms},
    )
    return model


class FastEmbedService:
    """CPU-only ONNX embedding service backed by `fastembed`."""

    def __init__(
        self,
        *,
        model_name: str | None = None,
        cache_dir: str | None = None,
    ) -> None:
        self.model_name: str = model_name or settings.embedding_model
        self.cache_dir: str | None = cache_dir or os.environ.get("FASTEMBED_CACHE_PATH")

    @property
    def model(self) -> TextEmbedding:
        """Lazily obtain the cached ONNX `TextEmbedding` singleton."""
        try:
            return _load_fastembed_model(
                self.model_name, self.cache_dir, settings.onnx_threads or None
            )
        except Exception as exc:
            raise RetrievalError(
                f"Failed to initialize FastEmbed model {self.model_name!r}: {exc}",
                user_message="The local embedding engine could not start. Please try again.",
            ) from exc

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Generate dense vector embeddings for document passages."""
        if not texts:
            return []
        try:
            start = time.perf_counter()
            embed_fn = getattr(self.model, "passage_embed", self.model.embed)
            vectors = [
                vec.tolist()
                for vec in embed_fn(list(texts), batch_size=settings.embedding_batch_size)
            ]
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.info(
                "Embedded document chunks",
                extra={"count": len(vectors), "latency_ms": elapsed_ms},
            )
            return vectors
        except RetrievalError:
            raise
        except Exception as exc:
            raise RetrievalError(
                f"Failed to embed {len(texts)} document chunks: {exc}",
                user_message="Could not generate embeddings for this document.",
            ) from exc

    def embed_query(self, query: str) -> list[float]:
        """Generate a dense vector embedding for a search query."""
        cleaned = query.strip()
        if not cleaned:
            raise RetrievalError(
                "Attempted to embed an empty query.",
                user_message="Please enter a non-empty question.",
            )
        try:
            embed_fn = getattr(self.model, "query_embed", self.model.embed)
            vectors = list(embed_fn([cleaned]))
            return vectors[0].tolist()
        except RetrievalError:
            raise
        except Exception as exc:
            raise RetrievalError(
                f"Failed to embed search query: {exc}",
                user_message="Could not process your search query right now.",
            ) from exc


@lru_cache(maxsize=1)
def get_embedding_service() -> FastEmbedService:
    """Return the process-wide singleton `FastEmbedService`."""
    return FastEmbedService()
