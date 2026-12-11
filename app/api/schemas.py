"""Pydantic request and response schemas for the DocTrace FastAPI API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.chat_history import ConversationSummary
from app.generation.citation_parser import VerifiedSource
from app.ingestion.pipeline import DocumentRecord, IngestionResult


class HealthResponse(BaseModel):
    """Health & readiness status for the DocTrace backend."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    app_name: str
    gemini_model: str
    has_gemini_api_key: bool
    indexed_documents: int


class DocumentListResponse(BaseModel):
    """Workspace document inventory and storage quota usage."""

    model_config = ConfigDict(extra="forbid")

    documents: list[DocumentRecord]
    total_size_bytes: int
    max_workspace_size_bytes: int
    max_file_size_bytes: int


class UploadOutcomeItem(BaseModel):
    """Per-file outcome returned from batch document upload."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    status: Literal["ingested", "duplicate", "error"]
    result: IngestionResult | None = None
    error_message: str | None = None


class BatchUploadResponse(BaseModel):
    """Aggregated result for `POST /api/documents`."""

    model_config = ConfigDict(extra="forbid")

    items: list[UploadOutcomeItem]


class DeleteResponse(BaseModel):
    """Response returned when deleting a document, conversation, or workspace."""

    model_config = ConfigDict(extra="forbid")

    deleted: bool


class ConversationListResponse(BaseModel):
    """List of persisted conversation summaries."""

    model_config = ConfigDict(extra="forbid")

    conversations: list[ConversationSummary]


class ConversationMessageDTO(BaseModel):
    """Single message within a persisted conversation."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str
    sources: list[VerifiedSource] = Field(default_factory=list)
    standalone_query: str | None = None


class ConversationDetailResponse(BaseModel):
    """Full chronological message history for a conversation."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    messages: list[dict[str, Any]]


class ChatRequest(BaseModel):
    """Payload for `POST /api/chat/stream`."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=1, max_length=4000)
    conversation_id: str = Field(..., min_length=1, max_length=128)
    doc_ids: list[str] | None = None


class ErrorResponse(BaseModel):
    """Safe user-facing error payload (never leaks stack traces or secrets)."""

    model_config = ConfigDict(extra="forbid")

    detail: str
