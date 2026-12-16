"""Framework-agnostic singleton service container for the DocTrace FastAPI backend."""

from __future__ import annotations

from dataclasses import dataclass

from app.config import Settings, settings
from app.core.auth_store import AuthStore
from app.core.chat_history import ChatHistoryStore
from app.core.logging_config import get_logger
from app.core.security import SessionRateLimiter
from app.generation.llm_client import LLMProvider, get_gemini_client
from app.ingestion.chunker import RecursiveCharacterChunker
from app.ingestion.pipeline import DocumentRegistry, IngestionPipeline
from app.retrieval.bm25_store import BM25Store
from app.retrieval.embeddings import EmbeddingProvider, get_embedding_service
from app.retrieval.hybrid_search import HybridSearchEngine, RerankerProvider, get_reranker_service
from app.retrieval.query_rewriter import QueryRewriter
from app.retrieval.vector_store import ChromaVectorStore

logger = get_logger("api.services")


@dataclass(frozen=True)
class BackendServices:
    """Shared singleton service bundle initialized once during FastAPI lifespan."""

    cfg: Settings
    pipeline: IngestionPipeline
    search_engine: HybridSearchEngine
    query_rewriter: QueryRewriter
    llm_client: LLMProvider
    rate_limiter: SessionRateLimiter
    chat_history_store: ChatHistoryStore
    auth_store: AuthStore


def build_backend_services(
    *,
    cfg: Settings | None = None,
    embedding_service: EmbeddingProvider | None = None,
    reranker: RerankerProvider | None = None,
    llm_client: LLMProvider | None = None,
) -> BackendServices:
    """Instantiate shared ingestion, retrieval, generation, and history services."""
    active_cfg = cfg or settings
    active_cfg.ensure_data_dirs()

    active_embedder = embedding_service or get_embedding_service()
    active_reranker = reranker or get_reranker_service()
    active_llm = llm_client or get_gemini_client()

    vector_store = ChromaVectorStore(
        persist_dir=active_cfg.chroma_db_path,
        collection_name=active_cfg.chroma_collection_name,
    )
    bm25_store = BM25Store(index_path=active_cfg.bm25_index_path)
    registry = DocumentRegistry(db_path=active_cfg.doc_registry_db_path)
    chunker = RecursiveCharacterChunker(
        chunk_size=active_cfg.chunk_size,
        chunk_overlap=active_cfg.chunk_overlap,
    )

    pipeline = IngestionPipeline(
        vector_store=vector_store,
        bm25_store=bm25_store,
        embedding_service=active_embedder,
        registry=registry,
        chunker=chunker,
        cfg=active_cfg,
    )
    search_engine = HybridSearchEngine(
        vector_store=vector_store,
        bm25_store=bm25_store,
        embedding_service=active_embedder,
        reranker=active_reranker,
        cfg=active_cfg,
    )
    query_rewriter = QueryRewriter(llm_client=active_llm)
    rate_limiter = SessionRateLimiter(
        queries_per_minute=active_cfg.rate_limit_queries_per_minute,
        uploads_per_minute=active_cfg.rate_limit_uploads_per_minute,
        logins_per_minute=active_cfg.rate_limit_logins_per_minute,
        auth_per_address_per_minute=active_cfg.rate_limit_auth_per_address_per_minute,
        daily_queries=active_cfg.daily_query_limit,
    )
    chat_history_store = ChatHistoryStore(
        db_path=active_cfg.resolved_data_dir / "chat_history.db",
    )
    auth_store = AuthStore(db_path=active_cfg.resolved_data_dir / "auth.db")

    logger.info("Initialized DocTrace FastAPI backend services")
    return BackendServices(
        cfg=active_cfg,
        pipeline=pipeline,
        search_engine=search_engine,
        query_rewriter=query_rewriter,
        llm_client=active_llm,
        rate_limiter=rate_limiter,
        chat_history_store=chat_history_store,
        auth_store=auth_store,
    )
