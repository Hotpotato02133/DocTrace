"""Phase 1 foundation tests: config, logging, exceptions, schemas, and CPU-only env."""

from __future__ import annotations

import importlib.util
import json
import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings, settings
from app.core.chat_history import ChatHistoryStore, derive_conversation_title
from app.core.exceptions import (
    ConfigurationError,
    DocTraceError,
    DuplicateDocumentError,
    FileValidationError,
    GenerationError,
    IngestionError,
    QuotaExhaustedError,
    RateLimitExceededError,
    RetrievalError,
    SecurityError,
)
from app.core.logging_config import JSONFormatter, get_logger, redact_secrets, setup_logging
from app.core.schemas import ChunkMetadata


class TestSettings:
    """Validate blueprint defaults and cross-field constraints in `app.config`."""

    def test_blueprint_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        cfg = Settings(_env_file=None)  # type: ignore[call-arg]
        assert cfg.app_name == "DocTrace"
        assert cfg.app_tagline == "Answers you can verify."
        assert cfg.gemini_model == "gemini-3.5-flash-lite"
        assert cfg.embedding_model == "BAAI/bge-small-en-v1.5"
        assert cfg.reranker_model == "ms-marco-MiniLM-L-12-v2"
        assert cfg.chunk_size == 800
        assert cfg.chunk_overlap == 150
        assert cfg.retrieval_top_k == 10
        assert cfg.rerank_top_n == 4
        assert cfg.max_file_size_mb == 15
        assert cfg.max_workspace_size_mb == 50
        assert cfg.max_pdf_pages == 200
        assert cfg.rate_limit_queries_per_minute == 10
        assert cfg.rate_limit_uploads_per_minute == 5
        assert cfg.allowed_extensions == (".pdf", ".txt", ".md", ".docx")
        assert cfg.has_gemini_api_key is False

    def test_placeholder_api_key_treated_as_unset(self) -> None:
        cfg = Settings(
            _env_file=None,  # type: ignore[call-arg]
            gemini_api_key="your_google_ai_studio_api_key_here",  # type: ignore[arg-type]
        )
        assert cfg.gemini_api_key is None
        assert cfg.has_gemini_api_key is False

    def test_valid_api_key_masked_in_repr(self) -> None:
        secret = "AIzaSyFakeTestKey1234567890abcdef"
        cfg = Settings(_env_file=None, gemini_api_key=secret)  # type: ignore[call-arg, arg-type]
        assert cfg.has_gemini_api_key is True
        assert secret not in repr(cfg)

    def test_invalid_chunk_overlap_rejected(self) -> None:
        with pytest.raises(ValidationError, match="chunk_overlap"):
            Settings(_env_file=None, chunk_size=500, chunk_overlap=500)  # type: ignore[call-arg]

    def test_invalid_rerank_top_n_rejected(self) -> None:
        with pytest.raises(ValidationError, match="rerank_top_n"):
            Settings(_env_file=None, retrieval_top_k=5, rerank_top_n=8)  # type: ignore[call-arg]

    def test_ensure_data_dirs_creates_paths(self, tmp_path: Path) -> None:
        cfg = Settings(_env_file=None, data_dir=tmp_path / "doctrace_data")  # type: ignore[call-arg]
        cfg.ensure_data_dirs()
        assert cfg.resolved_data_dir.is_dir()
        assert cfg.chroma_db_path.is_dir()
        assert cfg.doc_registry_db_path.name == "doc_registry.db"
        assert cfg.bm25_index_path.name == "bm25_index.json"

    def test_brand_logo_assets_exist(self) -> None:
        assert settings.logo_light_path.is_file()
        assert settings.logo_dark_path.is_file()


class TestExceptions:
    """Validate custom exception hierarchy and safe user-facing messages."""

    def test_hierarchy_and_user_messages(self) -> None:
        err = FileValidationError(
            "Internal MIME check failed: application/x-executable",
            context={"filename": "payload.exe"},
        )
        assert isinstance(err, SecurityError)
        assert isinstance(err, DocTraceError)
        assert "payload.exe" not in err.user_message
        assert err.context["filename"] == "payload.exe"

        assert issubclass(RateLimitExceededError, SecurityError)
        assert issubclass(DuplicateDocumentError, IngestionError)
        assert issubclass(QuotaExhaustedError, GenerationError)
        assert issubclass(RetrievalError, DocTraceError)
        assert issubclass(ConfigurationError, DocTraceError)


class TestLoggingConfig:
    """Validate JSON structured logs and secret/document redaction."""

    def test_json_formatter_redacts_secrets_and_document_text(self) -> None:
        formatter = JSONFormatter()
        record = logging.LogRecord(
            name="doctrace.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=10,
            msg="Called Gemini with key AIzaSyD0987654321abcdefghijk123456",
            args=(),
            exc_info=None,
        )
        record.api_key = "AIzaSyD0987654321abcdefghijk123456"
        record.document_text = "Confidential salary table"
        record.latency_ms = 42.5

        formatted = formatter.format(record)
        parsed = json.loads(formatted)

        assert parsed["level"] == "INFO"
        assert "AIzaSy" not in parsed["message"]
        assert "[REDACTED_API_KEY]" in parsed["message"]
        assert parsed["extra"]["api_key"] == "[REDACTED]"
        assert parsed["extra"]["document_text"] == "[REDACTED]"
        assert parsed["extra"]["latency_ms"] == 42.5

    def test_redact_secrets_helper(self) -> None:
        text = "Authorization=Bearer_super_secret_token"
        assert "super_secret_token" not in redact_secrets(text)
        aq_key = "AQ.Ab8RN6FakeTestKey1234567890abcdefXYZ"
        assert aq_key not in redact_secrets(f"Using key {aq_key}")
        assert "[REDACTED_API_KEY]" in redact_secrets(f"Using key {aq_key}")

    def test_setup_logging_idempotent(self) -> None:
        setup_logging("INFO")
        setup_logging("DEBUG")
        root = logging.getLogger()
        assert len(root.handlers) == 1
        assert get_logger("ingestion").name == "doctrace.ingestion"


class TestChunkMetadataSchema:
    """Validate canonical ChunkMetadata schema (Blueprint §5.2)."""

    def test_chunk_metadata_auto_char_count_and_chroma_dict(self) -> None:
        chunk = ChunkMetadata(
            doc_id="a" * 64,
            filename="research_paper.pdf",
            page_number=4,
            chunk_index=12,
            text="Extracted chunk content...",
        )
        assert chunk.char_count == len("Extracted chunk content...")
        chroma_meta = chunk.to_chroma_metadata()
        assert chroma_meta["filename"] == "research_paper.pdf"
        assert chroma_meta["page_number"] == 4
        assert chroma_meta["chunk_index"] == 12
        assert chroma_meta["char_count"] == len("Extracted chunk content...")
        assert "text" not in chroma_meta


class TestChatHistoryStore:
    """Validate SQLite-backed conversation persistence in `app.core.chat_history`."""

    def test_title_derivation_handles_blank_and_long_input(self) -> None:
        assert derive_conversation_title("   ") == "New conversation"
        long_q = "How does DocTrace handle prompt injection and citation verification in detail?"
        title = derive_conversation_title(long_q, max_length=30)
        assert len(title) <= 30
        assert title.endswith("…")

    def test_crud_round_trip(self, tmp_path: Path) -> None:
        store = ChatHistoryStore(db_path=tmp_path / "chat_history.db")
        store.append_turn(
            "conv-1",
            user_id="user-1",
            user_content="What is the upload limit?",
            assistant_content="15 MB per file [Source: guide.txt, p. 1].",
            sources=[
                {
                    "filename": "guide.txt",
                    "page_number": 1,
                    "chunk_id": "c1",
                    "doc_id": "d1",
                    "snippet": "15 MB",
                }
            ],
            standalone_query="What is the upload limit?",
        )
        convs = store.list_conversations("user-1")
        assert len(convs) == 1
        assert convs[0].conversation_id == "conv-1"
        assert convs[0].message_count == 2

        msgs = store.get_messages("conv-1", "user-1")
        assert len(msgs) == 2
        assert msgs[0]["role"] == "user"
        assert msgs[1]["sources"][0]["filename"] == "guide.txt"

        assert store.get_messages("conv-1", "other-user") == []
        assert store.delete_conversation("conv-1", "other-user") is False
        assert store.delete_conversation("conv-1", "user-1") is True
        assert store.list_conversations("user-1") == []


class TestEnvironmentConstraints:
    """Ensure no heavy GPU dependencies (PyTorch) are installed (Blueprint Directive #2)."""

    def test_no_pytorch_installed(self) -> None:
        assert importlib.util.find_spec("torch") is None
        assert importlib.util.find_spec("onnxruntime") is not None
        assert importlib.util.find_spec("fastembed") is not None
        assert importlib.util.find_spec("flashrank") is not None
        assert importlib.util.find_spec("chromadb") is not None
        assert importlib.util.find_spec("google.genai") is not None
