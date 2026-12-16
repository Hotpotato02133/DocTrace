"""Tests for the framework-agnostic RAG turn orchestration in `app.generation.orchestrator`."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest

from app.config import Settings
from app.core.exceptions import RateLimitExceededError
from app.core.security import SessionRateLimiter
from app.generation.orchestrator import run_rag_turn
from app.generation.prompts import REFUSAL_MESSAGE
from app.ingestion.chunker import RecursiveCharacterChunker
from app.ingestion.pipeline import DocumentRegistry, IngestionPipeline
from app.retrieval.bm25_store import BM25Store
from app.retrieval.hybrid_search import HybridSearchEngine
from app.retrieval.query_rewriter import QueryRewriter
from app.retrieval.vector_store import ChromaVectorStore
from tests.test_retrieval import DeterministicEmbedder, LexicalOverlapReranker


class _StreamingStubLLM:
    def __init__(self, deltas: list[str], rewrite_text: str = "rewritten query") -> None:
        self.deltas = deltas
        self.rewrite_text = rewrite_text
        self.prompts: list[str] = []

    def generate(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        return self.rewrite_text

    def generate_stream(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> Iterator[str]:
        self.prompts.append(prompt)
        yield from self.deltas


class TestRunRagTurn:
    """Verify end-to-end RAG turn orchestration used by the FastAPI backend."""

    def test_run_rag_turn_streams_verifies_citations_and_enforces_rate_limit(
        self, tmp_path: Path
    ) -> None:
        cfg = Settings(
            _env_file=None,  # type: ignore[call-arg]
            data_dir=tmp_path / "data",
            chunk_size=300,
            chunk_overlap=50,
            retrieval_top_k=5,
            rerank_top_n=2,
        )
        embedder = DeterministicEmbedder()
        vector_store = ChromaVectorStore(persist_dir=cfg.chroma_db_path)
        bm25_store = BM25Store(index_path=cfg.bm25_index_path)
        registry = DocumentRegistry(db_path=cfg.doc_registry_db_path)
        pipeline = IngestionPipeline(
            vector_store=vector_store,
            bm25_store=bm25_store,
            embedding_service=embedder,
            registry=registry,
            chunker=RecursiveCharacterChunker(chunk_size=300, chunk_overlap=50),
            cfg=cfg,
        )
        pipeline.ingest_bytes(
            "pricing.txt",
            b"The Pro plan costs $29 per user monthly with 99.9% uptime SLA.",
        )

        engine = HybridSearchEngine(
            vector_store=vector_store,
            bm25_store=bm25_store,
            embedding_service=embedder,
            reranker=LexicalOverlapReranker(),
            cfg=cfg,
        )
        llm = _StreamingStubLLM(
            deltas=[
                "The Pro plan is $29/month ",
                "[Source: pricing.txt, p. 1]. ",
                "Hallucinated claim [Source: ghost.pdf, p. 9].",
            ],
            rewrite_text="What does the Pro plan cost?",
        )
        rewriter = QueryRewriter(llm_client=llm)
        limiter = SessionRateLimiter(queries_per_minute=2, uploads_per_minute=2)

        streamed_snapshots: list[str] = []
        turn = run_rag_turn(
            "How much does it cost?",
            chat_history=[{"role": "user", "content": "Tell me about the Pro plan."}],
            search_engine=engine,
            query_rewriter=rewriter,
            llm_client=llm,
            rate_limiter=limiter,
            session_id="sess-orchestrator",
            on_delta=streamed_snapshots.append,
        )

        assert len(streamed_snapshots) == 3
        assert "[Source: pricing.txt, p. 1]" in turn.answer
        assert "ghost.pdf" not in turn.answer
        assert turn.hallucinated_citation_count == 1
        assert len(turn.verified_sources) == 1
        assert turn.verified_sources[0].filename == "pricing.txt"
        assert turn.standalone_query == "What does the Pro plan cost?"
        # The model sees no chat history, so it needs both wordings of a follow-up
        assert "Question: How much does it cost?" in llm.prompts[0]
        assert "it means: What does the Pro plan cost?" in llm.prompts[0]

        # Empty-index refusal path (returns REFUSAL_MESSAGE without error)
        pipeline.clear_workspace()
        refusal_turn = run_rag_turn(
            "What is the Pro plan?",
            chat_history=[],
            search_engine=engine,
            query_rewriter=rewriter,
            llm_client=llm,
            rate_limiter=limiter,
            session_id="sess-orchestrator",
        )
        assert refusal_turn.is_refusal is True
        assert refusal_turn.answer == REFUSAL_MESSAGE

        # Third query within same minute triggers RateLimitExceededError
        with pytest.raises(RateLimitExceededError):
            run_rag_turn(
                "One too many",
                chat_history=[],
                search_engine=engine,
                query_rewriter=rewriter,
                llm_client=llm,
                rate_limiter=limiter,
                session_id="sess-orchestrator",
            )
