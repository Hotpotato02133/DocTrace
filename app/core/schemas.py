"""Shared Pydantic data models for DocTrace ingestion, retrieval, and generation."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


# Owner used by single-user callers (scripts, the eval harness). API routes always pass
# the authenticated user's id; forgetting to do so yields no documents, never another
# user's documents.
LOCAL_OWNER_ID: str = "local"


class ChunkMetadata(BaseModel):
    """Canonical chunk schema stored in ChromaDB and the BM25 index (Blueprint §5.2)."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str = Field(
        default_factory=lambda: str(uuid4()),
        min_length=1,
        description="UUID v4 identifier for this chunk.",
    )
    doc_id: str = Field(
        ...,
        min_length=1,
        description="SHA-256 hex digest identifying the parent source document.",
    )
    owner_id: str = Field(
        default=LOCAL_OWNER_ID,
        min_length=1,
        description="Id of the user who uploaded the parent document.",
    )
    filename: str = Field(
        ...,
        min_length=1,
        description="Sanitized display filename of the source document.",
    )
    page_number: int = Field(
        ...,
        ge=1,
        description="1-based source page number (1 for non-paginated formats).",
    )
    chunk_index: int = Field(
        ...,
        ge=0,
        description="0-based sequential chunk index within the parent document.",
    )
    text: str = Field(
        ...,
        min_length=1,
        description="Extracted verbatim chunk text.",
    )
    char_count: int | None = Field(
        default=None,
        ge=1,
        description="Character length of `text`; auto-computed when omitted.",
    )
    ingested_at: datetime = Field(
        default_factory=lambda: datetime.now(tz=UTC),
        description="UTC ingestion timestamp (ISO 8601).",
    )

    @model_validator(mode="after")
    def _populate_char_count(self) -> ChunkMetadata:
        if self.char_count is None:
            self.char_count = len(self.text)
        return self

    def to_chroma_metadata(self) -> dict[str, str | int]:
        """Serialize non-text metadata fields for ChromaDB storage."""
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "owner_id": self.owner_id,
            "filename": self.filename,
            "page_number": self.page_number,
            "chunk_index": self.chunk_index,
            "char_count": self.char_count or len(self.text),
            "ingested_at": self.ingested_at.isoformat(),
        }
