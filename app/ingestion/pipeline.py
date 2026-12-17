"""End-to-end document ingestion pipeline with SHA-256 deduplication and SQLite registry.

Orchestrates:
1. Security validation (filename sanitization, allowlist, magic bytes, size limits).
2. SHA-256 deduplication against SQLite `doc_registry.db` (skipping redundant embedding).
3. Ephemeral in-memory page-level parsing (`.pdf`, `.docx`, `.txt`, `.md`).
4. Recursive metadata-aware chunking (`ChunkMetadata`).
5. Local ONNX embedding (`FastEmbed`) and synchronized persistence to ChromaDB + BM25 + SQLite.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterator, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings, settings
from app.core.exceptions import DuplicateDocumentError, FileValidationError, IngestionError
from app.core.logging_config import get_logger
from app.core.schemas import LOCAL_OWNER_ID
from app.core.security import compute_sha256, validate_uploaded_file
from app.ingestion.chunker import RecursiveCharacterChunker
from app.ingestion.loader import load_document_bytes
from app.retrieval.bm25_store import BM25Store
from app.retrieval.embeddings import EmbeddingProvider, get_embedding_service
from app.retrieval.vector_store import ChromaVectorStore

logger = get_logger("ingestion.pipeline")


class DocumentRecord(BaseModel):
    """Persisted metadata for an ingested document in SQLite `doc_registry.db`."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str = Field(..., description="SHA-256 hex digest of raw uploaded bytes.")
    filename: str = Field(..., description="Sanitized display filename.")
    extension: str = Field(..., description="Normalized lowercase extension.")
    mime_type: str = Field(..., description="Validated MIME type.")
    size_bytes: int = Field(..., ge=1, description="Original upload byte size.")
    page_count: int = Field(..., ge=1, description="Number of non-empty pages extracted.")
    chunk_count: int = Field(..., ge=1, description="Number of indexed chunks.")
    ingested_at: datetime = Field(..., description="UTC ingestion timestamp.")


class IngestionResult(BaseModel):
    """Summary returned after processing an uploaded document."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    filename: str
    status: Literal["ingested", "duplicate"]
    page_count: int
    chunk_count: int
    size_bytes: int
    latency_ms: float


_CREATE_DOCUMENTS_TABLE = """
    CREATE TABLE IF NOT EXISTS documents (
        owner_id TEXT NOT NULL,
        doc_id TEXT NOT NULL,
        filename TEXT NOT NULL,
        extension TEXT NOT NULL,
        mime_type TEXT NOT NULL,
        size_bytes INTEGER NOT NULL,
        page_count INTEGER NOT NULL,
        chunk_count INTEGER NOT NULL,
        ingested_at TEXT NOT NULL,
        PRIMARY KEY (owner_id, doc_id)
    )
"""


class DocumentRegistry:
    """SQLite-backed registry of each owner's documents, keyed by (owner, SHA-256)."""

    def __init__(self, *, db_path: Path | None = None) -> None:
        self.db_path: Path = db_path or settings.doc_registry_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(_CREATE_DOCUMENTS_TABLE)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(documents)")}
            if "owner_id" in columns:
                return
            # Registries from before per-user documents: SQLite can't change a primary key
            # in place, so rebuild. Nobody knows who uploaded these rows, so they go to the
            # local owner and stay hidden from every account.
            conn.execute("BEGIN")
            conn.execute("ALTER TABLE documents RENAME TO documents_legacy")
            conn.execute(_CREATE_DOCUMENTS_TABLE)
            conn.execute(
                """
                INSERT INTO documents (
                    owner_id, doc_id, filename, extension, mime_type,
                    size_bytes, page_count, chunk_count, ingested_at
                )
                SELECT ?, doc_id, filename, extension, mime_type,
                       size_bytes, page_count, chunk_count, ingested_at
                FROM documents_legacy
                """,
                (LOCAL_OWNER_ID,),
            )
            conn.execute("DROP TABLE documents_legacy")
            logger.warning("Migrated document registry; pre-existing documents have no user")

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> DocumentRecord:
        return DocumentRecord(
            doc_id=str(row["doc_id"]),
            filename=str(row["filename"]),
            extension=str(row["extension"]),
            mime_type=str(row["mime_type"]),
            size_bytes=int(row["size_bytes"]),
            page_count=int(row["page_count"]),
            chunk_count=int(row["chunk_count"]),
            ingested_at=datetime.fromisoformat(str(row["ingested_at"])),
        )

    def get(self, doc_id: str, *, owner_id: str = LOCAL_OWNER_ID) -> DocumentRecord | None:
        """Fetch `owner_id`'s document by SHA-256 `doc_id`, or None if absent."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE owner_id = ? AND doc_id = ?",
                (owner_id, doc_id),
            ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def exists(self, doc_id: str, *, owner_id: str = LOCAL_OWNER_ID) -> bool:
        """Return True when `owner_id` has already registered `doc_id`."""
        return self.get(doc_id, owner_id=owner_id) is not None

    def count_all(self) -> int:
        """Return the number of registered documents across every owner."""
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0])

    def list_documents(self, *, owner_id: str = LOCAL_OWNER_ID) -> list[DocumentRecord]:
        """Return `owner_id`'s documents ordered newest-first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM documents WHERE owner_id = ? ORDER BY ingested_at DESC",
                (owner_id,),
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def total_size_bytes(self, *, owner_id: str = LOCAL_OWNER_ID) -> int:
        """Return cumulative byte size of `owner_id`'s indexed documents."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(size_bytes), 0) AS total FROM documents WHERE owner_id = ?",
                (owner_id,),
            ).fetchone()
        return int(row["total"]) if row is not None else 0

    def register(self, record: DocumentRecord, *, owner_id: str = LOCAL_OWNER_ID) -> None:
        """Insert or update a document record for `owner_id`."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO documents (
                    owner_id, doc_id, filename, extension, mime_type,
                    size_bytes, page_count, chunk_count, ingested_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    owner_id,
                    record.doc_id,
                    record.filename,
                    record.extension,
                    record.mime_type,
                    record.size_bytes,
                    record.page_count,
                    record.chunk_count,
                    record.ingested_at.isoformat(),
                ),
            )

    def delete(self, doc_id: str, *, owner_id: str = LOCAL_OWNER_ID) -> bool:
        """Delete `owner_id`'s record for `doc_id`; returns True if a row was removed."""
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM documents WHERE owner_id = ? AND doc_id = ?", (owner_id, doc_id)
            )
        return cursor.rowcount > 0

    def clear(self, *, owner_id: str = LOCAL_OWNER_ID) -> None:
        """Remove all of `owner_id`'s document records from the registry."""
        with self._connect() as conn:
            conn.execute("DELETE FROM documents WHERE owner_id = ?", (owner_id,))


class IngestionPipeline:
    """Coordinates secure validation, deduplication, chunking, embedding, and indexing."""

    def __init__(
        self,
        *,
        vector_store: ChromaVectorStore | None = None,
        bm25_store: BM25Store | None = None,
        embedding_service: EmbeddingProvider | None = None,
        registry: DocumentRegistry | None = None,
        chunker: RecursiveCharacterChunker | None = None,
        cfg: Settings | None = None,
    ) -> None:
        self.cfg: Settings = cfg or settings
        # Uploads run on worker threads. Serializing writes keeps the three stores in step
        # and stops simultaneous uploads of one file from being indexed twice.
        self._write_lock = threading.Lock()
        self.vector_store: ChromaVectorStore = vector_store or ChromaVectorStore(
            persist_dir=self.cfg.chroma_db_path,
            collection_name=self.cfg.chroma_collection_name,
        )
        self.bm25_store: BM25Store = bm25_store or BM25Store(
            index_path=self.cfg.bm25_index_path,
        )
        self.embedding_service: EmbeddingProvider = embedding_service or get_embedding_service()
        self.registry: DocumentRegistry = registry or DocumentRegistry(
            db_path=self.cfg.doc_registry_db_path,
        )
        self.chunker: RecursiveCharacterChunker = chunker or RecursiveCharacterChunker(
            chunk_size=self.cfg.chunk_size,
            chunk_overlap=self.cfg.chunk_overlap,
        )

    def ingest_bytes(
        self,
        filename: str,
        content: bytes,
        *,
        owner_id: str = LOCAL_OWNER_ID,
        skip_duplicates: bool = True,
    ) -> IngestionResult:
        """Validate, deduplicate, parse, chunk, embed, and index an uploaded document.

        Deduplication and the workspace size limit both apply per owner.

        Args:
            filename: Original uploaded filename (sanitized internally).
            content: Raw uploaded bytes (processed in memory; never persisted raw).
            owner_id: User the document belongs to.
            skip_duplicates: When True, duplicate SHA-256 uploads return
                `IngestionResult(status="duplicate")` instead of raising.

        Raises:
            FileValidationError: If file fails security, MIME, size, or page validation.
            DuplicateDocumentError: If duplicate and `skip_duplicates=False`.
            IngestionError: If parsing, embedding, or indexing fails.
        """
        with self._write_lock:
            return self._ingest_locked(
                filename, content, owner_id=owner_id, skip_duplicates=skip_duplicates
            )

    def _ingest_locked(
        self, filename: str, content: bytes, *, owner_id: str, skip_duplicates: bool
    ) -> IngestionResult:
        start = time.perf_counter()

        # Pre-check hash so duplicate files do not trigger false workspace-full errors
        candidate_hash = compute_sha256(content) if content else ""
        existing = (
            self.registry.get(candidate_hash, owner_id=owner_id) if candidate_hash else None
        )
        workspace_bytes = (
            0 if existing is not None else self.registry.total_size_bytes(owner_id=owner_id)
        )

        validated = validate_uploaded_file(
            filename,
            content,
            current_workspace_bytes=workspace_bytes,
            cfg=self.cfg,
        )

        if existing is not None:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.info(
                "Duplicate document skipped via SHA-256 check",
                extra={
                    "doc_filename": validated.sanitized_filename,
                    "existing_filename": existing.filename,
                    "doc_id": existing.doc_id[:12],
                    "latency_ms": elapsed_ms,
                },
            )
            if not skip_duplicates:
                raise DuplicateDocumentError(
                    f"Duplicate upload detected for doc_id {existing.doc_id}.",
                    user_message=(
                        f"'{validated.sanitized_filename}' is identical to already-indexed "
                        f"'{existing.filename}' and was skipped."
                    ),
                    context={"doc_id": existing.doc_id, "existing_filename": existing.filename},
                )
            return IngestionResult(
                doc_id=existing.doc_id,
                filename=existing.filename,
                status="duplicate",
                page_count=existing.page_count,
                chunk_count=existing.chunk_count,
                size_bytes=existing.size_bytes,
                latency_ms=elapsed_ms,
            )

        pages = load_document_bytes(
            validated.sanitized_filename,
            content,
            extension=validated.extension,
            max_pdf_pages=self.cfg.max_pdf_pages,
        )

        ingested_at = datetime.now(tz=UTC)
        chunks = self.chunker.chunk_pages(
            pages,
            doc_id=validated.sha256,
            filename=validated.sanitized_filename,
            owner_id=owner_id,
            ingested_at=ingested_at,
        )
        if not chunks:
            raise IngestionError(
                f"Chunker produced zero chunks for {validated.sanitized_filename!r}.",
                user_message="No indexable text chunks could be created from this document.",
            )

        max_chunks = self.cfg.max_chunks_per_document
        if max_chunks and len(chunks) > max_chunks:
            raise FileValidationError(
                f"Document has {len(chunks)} chunks, exceeding the limit of {max_chunks}.",
                user_message=(
                    "This document is too long for this server. Please upload one with up to "
                    f"about {max_chunks * self.cfg.chunk_size // 1000},000 characters of text."
                ),
                context={"chunk_count": len(chunks), "max_chunks": max_chunks},
            )

        embeddings = self.embedding_service.embed_documents([c.text for c in chunks])

        # Synchronized write with rollback so ChromaDB, BM25, and SQLite remain consistent
        vector_written = False
        bm25_written = False
        try:
            self.vector_store.add_chunks(chunks, embeddings)
            vector_written = True

            self.bm25_store.add_chunks(chunks)
            bm25_written = True

            record = DocumentRecord(
                doc_id=validated.sha256,
                filename=validated.sanitized_filename,
                extension=validated.extension,
                mime_type=validated.mime_type,
                size_bytes=validated.size_bytes,
                page_count=len(pages),
                chunk_count=len(chunks),
                ingested_at=ingested_at,
            )
            self.registry.register(record, owner_id=owner_id)
        except Exception as exc:
            if bm25_written:
                self.bm25_store.delete_by_doc_id(validated.sha256, owner_id=owner_id)
            if vector_written:
                self.vector_store.delete_by_doc_id(validated.sha256, owner_id=owner_id)
            if isinstance(exc, IngestionError):
                raise
            raise IngestionError(
                f"Failed to index document {validated.sanitized_filename!r}: {exc}",
                user_message="Could not finish indexing this document. Please try again.",
            ) from exc

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info(
            "Document ingestion succeeded",
            extra={
                "doc_filename": validated.sanitized_filename,
                "doc_id": validated.sha256[:12],
                "page_count": len(pages),
                "chunk_count": len(chunks),
                "latency_ms": elapsed_ms,
            },
        )
        return IngestionResult(
            doc_id=validated.sha256,
            filename=validated.sanitized_filename,
            status="ingested",
            page_count=len(pages),
            chunk_count=len(chunks),
            size_bytes=validated.size_bytes,
            latency_ms=elapsed_ms,
        )

    def delete_document(self, doc_id: str, *, owner_id: str = LOCAL_OWNER_ID) -> bool:
        """Purge `owner_id`'s document from ChromaDB, BM25, and the SQLite registry."""
        with self._write_lock:
            self.vector_store.delete_by_doc_id(doc_id, owner_id=owner_id)
            self.bm25_store.delete_by_doc_id(doc_id, owner_id=owner_id)
            deleted = self.registry.delete(doc_id, owner_id=owner_id)
        logger.info(
            "Document deleted from workspace",
            extra={"doc_id": doc_id[:12], "existed_in_registry": deleted},
        )
        return deleted

    def clear_workspace(self, *, owner_id: str = LOCAL_OWNER_ID) -> None:
        """Delete all of `owner_id`'s documents, vectors, and BM25 entries."""
        with self._write_lock:
            self.vector_store.clear(owner_id=owner_id)
            self.bm25_store.clear(owner_id=owner_id)
            self.registry.clear(owner_id=owner_id)
        logger.info("Workspace cleared completely")

    def list_documents(self, *, owner_id: str = LOCAL_OWNER_ID) -> list[DocumentRecord]:
        """List `owner_id`'s indexed documents."""
        return self.registry.list_documents(owner_id=owner_id)
