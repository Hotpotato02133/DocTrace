"""Persistent sparse BM25 keyword index for exact-term hybrid retrieval.

Complementing dense embeddings, BM25 excels at exact identifiers, error codes,
dates, acronyms, and proper nouns. Persisted as atomic JSON to avoid unsafe
pickle deserialization.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Sequence

from rank_bm25 import BM25Okapi

from app.config import settings
from app.core.exceptions import RetrievalError
from app.core.logging_config import get_logger
from app.core.schemas import LOCAL_OWNER_ID, ChunkMetadata
from app.retrieval.vector_store import SearchResult

logger = get_logger("retrieval.bm25_store")

# Match alphanumeric tokens including internal hyphens/dots/underscores (e.g., ERR-404, v2.5)
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9]+(?:[-._][A-Za-z0-9]+)*")


def tokenize(text: str) -> list[str]:
    """Tokenize text into lowercase terms preserving technical codes and acronyms."""
    raw_tokens = _TOKEN_PATTERN.findall(text.lower())
    tokens: list[str] = []
    for tok in raw_tokens:
        tokens.append(tok)
        # Also index split sub-tokens for hyphen/underscore terms so either form matches
        if "-" in tok or "_" in tok:
            for part in re.split(r"[-_]+", tok):
                if part and part != tok:
                    tokens.append(part)
    return tokens


class BM25Store:
    """Disk-persisted BM25Okapi index synchronized with ChromaDB chunk metadata."""

    def __init__(self, *, index_path: Path | None = None) -> None:
        self.index_path: Path = index_path or settings.bm25_index_path
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._chunks: list[ChunkMetadata] = []
        self._tokenized_corpus: list[list[str]] = []
        self._bm25: BM25Okapi | None = None
        self._load()

    def _rebuild_index(self) -> None:
        if not self._chunks:
            self._tokenized_corpus = []
            self._bm25 = None
            return
        self._tokenized_corpus = [tokenize(chunk.text) for chunk in self._chunks]
        self._bm25 = BM25Okapi(self._tokenized_corpus)

    def _load(self) -> None:
        if not self.index_path.exists():
            return
        try:
            raw_text = self.index_path.read_text(encoding="utf-8")
            items = json.loads(raw_text)
            self._chunks = [ChunkMetadata.model_validate(item) for item in items]
            self._rebuild_index()
            logger.info(
                "Loaded BM25 index from disk",
                extra={"chunk_count": len(self._chunks)},
            )
        except Exception as exc:
            raise RetrievalError(
                f"Failed to load BM25 index from {self.index_path}: {exc}",
                user_message="Could not load the local keyword search index.",
            ) from exc

    def _save(self) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [chunk.model_dump(mode="json") for chunk in self._chunks]
        serialized = json.dumps(payload, ensure_ascii=False)

        # Atomic write via temporary file in the same directory
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.index_path.parent,
                prefix=".bm25_",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_file.write(serialized)
                tmp_path = Path(tmp_file.name)
            os.replace(tmp_path, self.index_path)
        except Exception as exc:
            if tmp_path and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise RetrievalError(
                f"Failed to persist BM25 index to {self.index_path}: {exc}",
                user_message="Could not save the local keyword search index.",
            ) from exc

    def add_chunks(self, chunks: Sequence[ChunkMetadata]) -> int:
        """Add or update chunks in the BM25 index and persist to disk."""
        if not chunks:
            return 0
        with self._lock:
            incoming_ids = {chunk.chunk_id for chunk in chunks}
            self._chunks = [c for c in self._chunks if c.chunk_id not in incoming_ids]
            self._chunks.extend(chunks)
            self._rebuild_index()
            self._save()
            logger.info(
                "Updated BM25 index",
                extra={"added_chunks": len(chunks), "total_chunks": len(self._chunks)},
            )
            return len(chunks)

    def search(
        self,
        query: str,
        *,
        owner_id: str = LOCAL_OWNER_ID,
        top_k: int | None = None,
        doc_ids: Sequence[str] | None = None,
    ) -> list[SearchResult]:
        """Return `owner_id`'s `top_k` highest-scoring keyword matches (score > 0)."""
        with self._lock:
            if not self._chunks or self._bm25 is None:
                return []

            query_tokens = tokenize(query)
            if not query_tokens:
                return []

            k = top_k or settings.retrieval_top_k
            allowed_docs = set(doc_ids) if doc_ids else None
            scores = self._bm25.get_scores(query_tokens)

            scored_hits: list[tuple[float, ChunkMetadata]] = []
            for chunk, score in zip(self._chunks, scores):
                numeric_score = float(score)
                if numeric_score <= 0.0 or chunk.owner_id != owner_id:
                    continue
                if allowed_docs is not None and chunk.doc_id not in allowed_docs:
                    continue
                scored_hits.append((numeric_score, chunk))

        scored_hits.sort(key=lambda item: item[0], reverse=True)
        return [
            SearchResult(chunk=chunk, score=score, source="bm25")
            for score, chunk in scored_hits[:k]
        ]

    def delete_by_doc_id(self, doc_id: str, *, owner_id: str = LOCAL_OWNER_ID) -> int:
        """Purge `owner_id`'s BM25 entries for `doc_id` and persist to disk."""
        with self._lock:
            before = len(self._chunks)
            self._chunks = [
                c for c in self._chunks if c.doc_id != doc_id or c.owner_id != owner_id
            ]
            removed = before - len(self._chunks)
            if removed > 0:
                self._rebuild_index()
                self._save()
                logger.info(
                    "Deleted document entries from BM25 index",
                    extra={"doc_id": doc_id[:12], "deleted_chunks": removed},
                )
            return removed

    def clear(self, *, owner_id: str = LOCAL_OWNER_ID) -> None:
        """Remove every BM25 entry belonging to `owner_id` and persist to disk."""
        with self._lock:
            self._chunks = [c for c in self._chunks if c.owner_id != owner_id]
            self._rebuild_index()
            self._save()
            logger.info("Cleared owner's BM25 entries")

    def count(self) -> int:
        """Return the number of chunks currently indexed in BM25."""
        with self._lock:
            return len(self._chunks)
