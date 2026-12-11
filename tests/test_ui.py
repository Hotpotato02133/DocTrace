"""Phase 4 tests: UI helpers, RAG turn orchestration, citation badges, and Streamlit AppTest."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
from streamlit.testing.v1 import AppTest

from app.config import Settings
from app.core.chat_history import ChatHistoryStore, derive_conversation_title
from app.core.exceptions import RateLimitExceededError
from app.core.security import SessionRateLimiter
from app.generation.prompts import REFUSAL_MESSAGE
from app.ingestion.chunker import RecursiveCharacterChunker
from app.ingestion.pipeline import DocumentRegistry, IngestionPipeline, IngestionResult
from app.retrieval.bm25_store import BM25Store
from app.retrieval.hybrid_search import HybridSearchEngine
from app.retrieval.query_rewriter import QueryRewriter
from app.retrieval.vector_store import ChromaVectorStore
from app.ui.chat_interface import format_citations_html, run_rag_turn
from app.ui.sidebar import build_ingestion_status_message, format_file_size
from tests.test_retrieval import DeterministicEmbedder, LexicalOverlapReranker


class _StreamingStubLLM:
    def __init__(self, deltas: list[str], rewrite_text: str = "rewritten query") -> None:
        self.deltas = deltas
        self.rewrite_text = rewrite_text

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
        yield from self.deltas


class TestSidebarHelpers:
    """Verify formatting and upload status message helpers in `app.ui.sidebar`."""

    def test_format_file_size(self) -> None:
        assert format_file_size(512) == "512 B"
        assert format_file_size(2048) == "2.0 KB"
        assert format_file_size(3 * 1024 * 1024) == "3.00 MB"

    def test_build_ingestion_status_message(self) -> None:
        ingested = IngestionResult(
            doc_id="a" * 64,
            filename="report.pdf",
            status="ingested",
            page_count=4,
            chunk_count=12,
            size_bytes=10240,
            latency_ms=55.0,
        )
        level, msg = build_ingestion_status_message(ingested)
        assert level == "success"
        assert "report.pdf" in msg
        assert "4 page(s)" in msg

        duplicate = ingested.model_copy(update={"status": "duplicate"})
        level_d, msg_d = build_ingestion_status_message(duplicate)
        assert level_d == "info"
        assert "already indexed" in msg_d


class TestChatFormattingAndOrchestration:
    """Verify citation pill rendering, XSS neutralization, and end-to-end RAG turns."""

    def test_format_citations_html_styles_pills_and_escapes_xss(self) -> None:
        raw = (
            "Revenue grew 18% [Source: Q4_Report.pdf, p. 4]. "
            "<script>alert('xss')</script>"
        )
        rendered = format_citations_html(raw)
        assert '<span class="doctrace-citation-pill">Source: Q4_Report.pdf, p. 4</span>' in rendered
        assert "<script>" not in rendered
        assert "&lt;script&gt;" in rendered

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
            session_id="sess-ui",
            on_delta=streamed_snapshots.append,
        )

        assert len(streamed_snapshots) == 3
        assert "[Source: pricing.txt, p. 1]" in turn.answer
        assert "ghost.pdf" not in turn.answer
        assert turn.hallucinated_citation_count == 1
        assert len(turn.verified_sources) == 1
        assert turn.verified_sources[0].filename == "pricing.txt"
        assert turn.standalone_query == "What does the Pro plan cost?"

        # Empty-index refusal path (returns REFUSAL_MESSAGE without error)
        pipeline.clear_workspace()
        refusal_turn = run_rag_turn(
            "What is the Pro plan?",
            chat_history=[],
            search_engine=engine,
            query_rewriter=rewriter,
            llm_client=llm,
            rate_limiter=limiter,
            session_id="sess-ui",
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
                session_id="sess-ui",
            )


class TestStreamlitAppSmoke:
    """Smoke-test `app/main.py` using Streamlit's official `AppTest` harness."""

    def test_app_renders_light_and_dark_modes_cleanly(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import app.generation.llm_client as llm_mod
        import app.main as main_mod
        import app.retrieval.embeddings as emb_mod
        import app.retrieval.hybrid_search as hs_mod

        embedder = DeterministicEmbedder()
        reranker = LexicalOverlapReranker()
        llm = _StreamingStubLLM(
            deltas=["The upload limit is 15 MB per file [Source: guide.txt, p. 1]."],
            rewrite_text="What is the upload limit?",
        )

        monkeypatch.setattr(emb_mod, "get_embedding_service", lambda: embedder)
        monkeypatch.setattr(hs_mod, "get_reranker_service", lambda: reranker)
        monkeypatch.setattr(llm_mod, "get_gemini_client", lambda: llm)
        main_mod.get_app_services.clear()

        isolated_data_dir = str(tmp_path / "app_data")
        app_path = str(Path(__file__).resolve().parent.parent / "app" / "main.py")
        at = AppTest.from_file(app_path, default_timeout=15)
        at.session_state["data_dir_override"] = isolated_data_dir
        at.run()
        assert not at.exception
        assert len(at.sidebar.toggle) == 1

        # Toggle Dark Mode and re-run to ensure zero UI/CSS exceptions
        at.sidebar.toggle[0].set_value(True).run()
        assert not at.exception
        assert at.session_state["dark_mode"] is True

        # Ingest a sample document into the AppTest's isolated services and test prompt chip + chat
        app_services = main_mod.get_app_services(isolated_data_dir)
        app_services.pipeline.ingest_bytes(
            "guide.txt",
            b"DocTrace enforces a 15 MB per-file upload limit for security.",
        )
        at.run()
        assert not at.exception
        assert len(at.chat_input) == 1

        # Clicking a suggested prompt chip submits the query automatically
        chip_buttons = [b for b in at.button if b.key == "suggested_prompt_0"]
        assert len(chip_buttons) == 1
        chip_buttons[0].click().run()
        assert not at.exception
        assert len(at.session_state["messages"]) == 2
        assert "[Source: guide.txt, p. 1]" in at.session_state["messages"][1]["content"]
        assert len(at.session_state["messages"][1]["sources"]) == 1

        # Follow-up typed question via chat_input also works
        at.chat_input[0].set_value("What is the upload limit?").run()
        assert not at.exception
        assert len(at.session_state["messages"]) == 4

        # Clicking "New chat" clears active messages while preserving history in sidebar
        first_conv_id = at.session_state["active_conversation_id"]
        new_chat_btns = [b for b in at.sidebar.button if "New chat" in b.label]
        assert len(new_chat_btns) == 1
        new_chat_btns[0].click().run()
        assert not at.exception
        assert at.session_state["messages"] == []
        assert at.session_state["active_conversation_id"] != first_conv_id
        assert len(app_services.pipeline.list_documents()) == 1

        # Previous conversation appears in sidebar history and restores messages on click
        saved_btn = [b for b in at.sidebar.button if b.key == f"select_chat_{first_conv_id}"]
        assert len(saved_btn) == 1
        saved_btn[0].click().run()
        assert not at.exception
        assert at.session_state["active_conversation_id"] == first_conv_id
        assert len(at.session_state["messages"]) == 4
        main_mod.get_app_services.clear()

    def test_chat_history_store_crud_and_title_truncation(self, tmp_path: Path) -> None:
        store = ChatHistoryStore(db_path=tmp_path / "chat_history.db")
        assert derive_conversation_title("   ") == "New conversation"
        long_q = "How does DocTrace handle prompt injection and citation verification in detail?"
        title = derive_conversation_title(long_q, max_length=30)
        assert len(title) <= 30
        assert title.endswith("…")

        store.append_turn(
            "conv-1",
            user_content="What is the upload limit?",
            assistant_content="15 MB per file [Source: guide.txt, p. 1].",
            sources=[{"filename": "guide.txt", "page_number": 1, "chunk_id": "c1", "doc_id": "d1", "snippet": "15 MB"}],
            standalone_query="What is the upload limit?",
        )
        convs = store.list_conversations()
        assert len(convs) == 1
        assert convs[0].conversation_id == "conv-1"
        assert convs[0].message_count == 2

        msgs = store.get_messages("conv-1")
        assert len(msgs) == 2
        assert msgs[0]["role"] == "user"
        assert msgs[1]["sources"][0]["filename"] == "guide.txt"

        assert store.delete_conversation("conv-1") is True
        assert store.list_conversations() == []

    def test_theme_css_covers_dark_and_light_widgets(self) -> None:
        from app.main import DARK_THEME, LIGHT_THEME, build_theme_css

        light_css = build_theme_css(False)
        dark_css = build_theme_css(True)

        assert LIGHT_THEME["surface"] in light_css
        assert DARK_THEME["surface"] in dark_css
        assert "stBottomBlockContainer" in dark_css
        assert "stChatInputTextArea" in dark_css
        assert "stFileUploaderDropzone" in dark_css
        assert "doctrace-hero-title" in dark_css
        assert "stMainBlockContainer" in dark_css
        assert "section[data-testid=\"stSidebar\"] *" not in dark_css
