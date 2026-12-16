"""Centralized application configuration using Pydantic BaseSettings.

All paths, model names, retrieval hyperparameters, security limits, and API keys
are resolved from environment variables / `.env` through this single source of truth.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, computed_field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Brand & Runtime ---
    app_name: str = Field(default="DocTrace", description="Application display name.")
    app_tagline: str = Field(
        default="Answers you can verify.",
        description="Application tagline.",
    )
    environment: Literal["development", "staging", "production"] = Field(
        default="development",
        description="Deployment environment mode.",
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        description="Root structured log level.",
    )

    # --- Cloud LLM (Google AI Studio / Gemini API) ---
    gemini_api_key: SecretStr | None = Field(
        default=None,
        description="Google AI Studio API key (loaded from GEMINI_API_KEY).",
    )
    gemini_model: str = Field(
        default="gemini-3.5-flash-lite",
        description="Gemini model identifier for query rewriting and grounded generation.",
    )
    gemini_temperature: float = Field(
        default=0.1,
        ge=0.0,
        le=2.0,
        description="Low temperature for strict factual grounding.",
    )
    gemini_max_output_tokens: int = Field(
        default=2048,
        ge=128,
        le=8192,
        description="Maximum output tokens per Gemini response.",
    )

    # --- Local CPU ONNX Models ---
    embedding_model: str = Field(
        default="BAAI/bge-small-en-v1.5",
        description="FastEmbed ONNX embedding model name.",
    )
    reranker_model: str = Field(
        default="ms-marco-MiniLM-L-12-v2",
        description="FlashRank ONNX cross-encoder reranker model name.",
    )

    embedding_batch_size: int = Field(
        default=4,
        ge=1,
        le=256,
        description="Chunks embedded at once. Memory grows with this; speed barely changes.",
    )
    rerank_batch_size: int = Field(
        default=4,
        ge=1,
        le=100,
        description="Candidate chunks scored at once by the reranker; bounds peak memory.",
    )
    onnx_threads: int = Field(
        default=0,
        ge=0,
        le=64,
        description=(
            "Threads per ONNX model (0 = one per core). Set to 1 in containers with a CPU "
            "quota: ONNX Runtime counts the host's cores, and the surplus threads fight over "
            "the quota, making inference several times slower."
        ),
    )

    # --- Chunking & Hybrid Retrieval ---
    chunk_size: int = Field(
        default=800,
        ge=100,
        le=4000,
        description="Maximum characters per document chunk.",
    )
    chunk_overlap: int = Field(
        default=150,
        ge=0,
        le=1000,
        description="Character overlap between consecutive chunks.",
    )
    retrieval_top_k: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Number of candidates fetched from each retriever (dense + BM25).",
    )
    rerank_top_n: int = Field(
        default=4,
        ge=1,
        le=20,
        description="Final number of reranked chunks supplied to the LLM context.",
    )
    rrf_k: int = Field(
        default=60,
        ge=1,
        le=200,
        description="Reciprocal Rank Fusion constant k.",
    )

    # --- Security, File Upload & Quota Limits ---
    allowed_extensions: tuple[str, ...] = Field(
        default=(".pdf", ".txt", ".md", ".docx"),
        description="Strict allowlist of uploadable document extensions.",
    )
    max_file_size_mb: int = Field(
        default=15,
        ge=1,
        le=100,
        description="Maximum size per uploaded file in megabytes.",
    )
    max_workspace_size_mb: int = Field(
        default=50,
        ge=1,
        le=500,
        description="Maximum cumulative size per workspace in megabytes.",
    )
    max_pdf_pages: int = Field(
        default=200,
        ge=1,
        le=2000,
        description="Maximum allowed page count per PDF upload.",
    )
    max_chunks_per_document: int = Field(
        default=0,
        ge=0,
        description=(
            "Longest document accepted, in chunks (0 = unlimited). File size says little about "
            "text length, and indexing time grows with text, so slow hosts should set this."
        ),
    )
    rate_limit_queries_per_minute: int = Field(
        default=10,
        ge=1,
        le=120,
        description="Maximum chat queries allowed per session per minute.",
    )
    rate_limit_uploads_per_minute: int = Field(
        default=5,
        ge=1,
        le=60,
        description="Maximum document uploads allowed per session per minute.",
    )

    rate_limit_logins_per_minute: int = Field(
        default=10,
        ge=1,
        le=120,
        description="Maximum login attempts allowed per email address per minute.",
    )
    rate_limit_auth_per_address_per_minute: int = Field(
        default=30,
        ge=1,
        le=600,
        description="Maximum login + signup attempts per client IP address per minute.",
    )

    # --- Public Demo ---
    demo_mode: bool = Field(
        default=False,
        description="Allow one-click guest accounts and show the 'demo data resets' notice.",
    )
    daily_query_limit: int = Field(
        default=0,
        ge=0,
        description=(
            "Questions allowed per 24 hours across all users, protecting a shared Gemini "
            "quota (0 = unlimited). Counted in memory, so a restart resets it."
        ),
    )

    # --- Local Storage Paths ---
    data_dir: Path = Field(
        default=Path("data"),
        description="Root directory for local persistent storage (gitignored).",
    )
    chroma_collection_name: str = Field(
        default="doctrace_chunks",
        min_length=3,
        max_length=63,
        description="ChromaDB collection name for indexed document chunks.",
    )

    # --- UI & Brand Assets ---
    assets_dir: Path = Field(
        default=PROJECT_ROOT / "assets",
        description="Directory containing DocTrace brand assets.",
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        description="Allowed CORS origins for decoupled frontend development.",
    )
    serve_frontend_dist: bool = Field(
        default=True,
        description="Serve built React SPA static assets from `frontend/dist` when present.",
    )

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def _empty_key_to_none(cls, value: str | SecretStr | None) -> str | SecretStr | None:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped or stripped == "your_google_ai_studio_api_key_here":
                return None
            return stripped
        return value

    @model_validator(mode="after")
    def _validate_cross_field_constraints(self) -> Settings:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(
                f"chunk_overlap ({self.chunk_overlap}) must be strictly less than "
                f"chunk_size ({self.chunk_size})."
            )
        if self.rerank_top_n > self.retrieval_top_k:
            raise ValueError(
                f"rerank_top_n ({self.rerank_top_n}) cannot exceed "
                f"retrieval_top_k ({self.retrieval_top_k})."
            )
        if self.max_file_size_mb > self.max_workspace_size_mb:
            raise ValueError(
                f"max_file_size_mb ({self.max_file_size_mb}) cannot exceed "
                f"max_workspace_size_mb ({self.max_workspace_size_mb})."
            )
        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def resolved_data_dir(self) -> Path:
        """Absolute path to the persistent data directory."""
        return self.data_dir if self.data_dir.is_absolute() else PROJECT_ROOT / self.data_dir

    @computed_field  # type: ignore[prop-decorator]
    @property
    def chroma_db_path(self) -> Path:
        """Absolute path to the persistent ChromaDB directory."""
        return self.resolved_data_dir / "chroma_db"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def bm25_index_path(self) -> Path:
        """Absolute path to the serialized BM25 index file."""
        return self.resolved_data_dir / "bm25_index.json"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def doc_registry_db_path(self) -> Path:
        """Absolute path to the SQLite document registry & hash store."""
        return self.resolved_data_dir / "doc_registry.db"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def max_file_size_bytes(self) -> int:
        """Maximum allowed upload size in bytes."""
        return self.max_file_size_mb * 1024 * 1024

    @computed_field  # type: ignore[prop-decorator]
    @property
    def max_workspace_size_bytes(self) -> int:
        """Maximum allowed cumulative workspace size in bytes."""
        return self.max_workspace_size_mb * 1024 * 1024

    @computed_field  # type: ignore[prop-decorator]
    @property
    def logo_light_path(self) -> Path:
        """Absolute path to the light-mode DocTrace logo."""
        return self.assets_dir / "logo_light.png"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def logo_dark_path(self) -> Path:
        """Absolute path to the dark-mode DocTrace logo."""
        return self.assets_dir / "logo_dark.png"

    @property
    def has_gemini_api_key(self) -> bool:
        """Return True when a non-placeholder Gemini API key is configured."""
        return self.gemini_api_key is not None and bool(self.gemini_api_key.get_secret_value())

    def ensure_data_dirs(self) -> None:
        """Create local storage directories if they do not already exist."""
        self.resolved_data_dir.mkdir(parents=True, exist_ok=True)
        self.chroma_db_path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached singleton instance of application settings."""
    return Settings()


settings: Settings = get_settings()
