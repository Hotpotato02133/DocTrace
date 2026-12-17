"""Persistent local ChromaDB vector store for dense chunk retrieval."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import chromadb
from chromadb.api.models.Collection import Collection

from app.config import settings
from app.core.exceptions import RetrievalError
from app.core.logging_config import get_logger
from app.core.schemas import LOCAL_OWNER_ID, ChunkMetadata

logger = get_logger("retrieval.vector_store")


@dataclass(frozen=True)
class SearchResult:
    """Unified retrieval hit returned by both dense (ChromaDB) and sparse (BM25) stores."""

    chunk: ChunkMetadata
    score: float
    source: str


class ChromaVectorStore:
    """Manages persistent ChromaDB storage, metadata filtering, and document deletion."""

    def __init__(
        self,
        *,
        persist_dir: Path | None = None,
        collection_name: str | None = None,
    ) -> None:
        self.persist_dir: Path = persist_dir or settings.chroma_db_path
        self.collection_name: str = collection_name or settings.chroma_collection_name
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(self.persist_dir))
        self._collection: Collection = self._get_or_create_collection()

    def _get_or_create_collection(self) -> Collection:
        return self._client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def add_chunks(
        self,
        chunks: Sequence[ChunkMetadata],
        embeddings: Sequence[Sequence[float]],
    ) -> int:
        """Upsert document chunks and their precomputed embeddings into ChromaDB."""
        if not chunks:
            return 0
        if len(chunks) != len(embeddings):
            raise RetrievalError(
                f"Chunk count ({len(chunks)}) does not match embedding count ({len(embeddings)}).",
                user_message="Internal indexing error while storing document vectors.",
            )

        ids = [chunk.chunk_id for chunk in chunks]
        documents = [chunk.text for chunk in chunks]
        metadatas = [chunk.to_chroma_metadata() for chunk in chunks]
        vector_list = [list(vec) for vec in embeddings]

        try:
            self._collection.upsert(
                ids=ids,
                documents=documents,
                metadatas=metadatas,  # type: ignore[arg-type]
                embeddings=vector_list,  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise RetrievalError(
                f"ChromaDB upsert failed: {exc}",
                user_message="Could not save indexed chunks to the local vector store.",
            ) from exc

        logger.info(
            "Upserted chunks into ChromaDB",
            extra={"collection": self.collection_name, "chunk_count": len(chunks)},
        )
        return len(chunks)

    def query(
        self,
        query_embedding: Sequence[float],
        *,
        owner_id: str = LOCAL_OWNER_ID,
        top_k: int | None = None,
        doc_ids: Sequence[str] | None = None,
    ) -> list[SearchResult]:
        """Return up to `top_k` of `owner_id`'s most similar chunks with cosine scores."""
        total = self.count()
        if total == 0:
            return []

        k = min(top_k or settings.retrieval_top_k, total)
        where_filter: dict[str, Any] = {"owner_id": owner_id}
        if doc_ids:
            unique_ids = list(dict.fromkeys(doc_ids))
            where_filter = {"$and": [where_filter, {"doc_id": {"$in": unique_ids}}]}

        try:
            raw = self._collection.query(
                query_embeddings=[list(query_embedding)],  # type: ignore[arg-type]
                n_results=k,
                where=where_filter,
                include=["documents", "metadatas", "distances"],
            )
        except Exception as exc:
            raise RetrievalError(
                f"ChromaDB query failed: {exc}",
                user_message="Vector search failed while searching your documents.",
            ) from exc

        ids_list = (raw.get("ids") or [[]])[0]
        docs_list = (raw.get("documents") or [[]])[0]
        metas_list = (raw.get("metadatas") or [[]])[0]
        dists_list = (raw.get("distances") or [[]])[0]

        results: list[SearchResult] = []
        for chunk_id, text, meta, distance in zip(ids_list, docs_list, metas_list, dists_list):
            if text is None or meta is None:
                continue
            chunk = ChunkMetadata(
                chunk_id=str(meta.get("chunk_id", chunk_id)),
                doc_id=str(meta["doc_id"]),
                owner_id=str(meta["owner_id"]),
                filename=str(meta["filename"]),
                page_number=int(meta["page_number"]),
                chunk_index=int(meta["chunk_index"]),
                text=text,
                char_count=int(meta.get("char_count", len(text))),
                ingested_at=datetime.fromisoformat(str(meta["ingested_at"])),
            )
            # Cosine distance in ChromaDB is in [0, 2]; convert to similarity in [-1, 1]
            similarity = max(0.0, 1.0 - float(distance))
            results.append(SearchResult(chunk=chunk, score=similarity, source="dense"))

        return results

    def delete_by_doc_id(self, doc_id: str, *, owner_id: str = LOCAL_OWNER_ID) -> int:
        """Delete `owner_id`'s chunks for `doc_id` and return the count removed."""
        try:
            existing = self._collection.get(
                where={"$and": [{"owner_id": owner_id}, {"doc_id": doc_id}]}, include=[]
            )
            ids = existing.get("ids") or []
            if not ids:
                return 0
            self._collection.delete(ids=ids)
            logger.info(
                "Deleted document chunks from ChromaDB",
                extra={"doc_id": doc_id[:12], "deleted_chunks": len(ids)},
            )
            return len(ids)
        except Exception as exc:
            raise RetrievalError(
                f"ChromaDB delete failed for doc_id {doc_id}: {exc}",
                user_message="Could not remove document vectors from storage.",
            ) from exc

    def clear(self, *, owner_id: str = LOCAL_OWNER_ID) -> None:
        """Delete every vector belonging to `owner_id`."""
        try:
            self._collection.delete(where={"owner_id": owner_id})
            logger.info("Cleared owner's vectors", extra={"collection": self.collection_name})
        except Exception as exc:
            raise RetrievalError(
                f"Failed to clear ChromaDB collection: {exc}",
                user_message="Could not clear vector storage.",
            ) from exc

    def count(self) -> int:
        """Return total number of chunks stored in the collection."""
        return int(self._collection.count())
