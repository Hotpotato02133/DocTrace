"""Integration tests for the FastAPI backend (`app.api.main`).

Uses `app.dependency_overrides` to inject an isolated `BackendServices` bundle
(tmp_path-backed stores, deterministic embedder/reranker, a stub streaming LLM)
instead of letting the app's lifespan build the real heavy ONNX models — the
TestClient is used WITHOUT the `with` context manager specifically so lifespan
(and therefore the real `build_backend_services()`) never runs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_services
from app.api.main import app
from app.api.services import BackendServices
from app.config import Settings
from app.core.auth_store import AuthStore
from app.core.chat_history import ChatHistoryStore
from app.core.security import SessionRateLimiter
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


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    import json

    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_raw = line[len("data:") :].strip()
        events.append((event_name, json.loads(data_raw)))
    return events


def _build_services(
    tmp_path: Path,
    *,
    deltas: list[str] | None = None,
    rewrite_text: str = "rewritten query",
    queries_per_minute: int = 10,
    uploads_per_minute: int = 10,
) -> tuple[BackendServices, _StreamingStubLLM]:
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        data_dir=tmp_path / "data",
        chunk_size=300,
        chunk_overlap=50,
        retrieval_top_k=5,
        rerank_top_n=2,
    )
    cfg.ensure_data_dirs()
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
    engine = HybridSearchEngine(
        vector_store=vector_store,
        bm25_store=bm25_store,
        embedding_service=embedder,
        reranker=LexicalOverlapReranker(),
        cfg=cfg,
    )
    llm = _StreamingStubLLM(deltas=deltas or [], rewrite_text=rewrite_text)
    rewriter = QueryRewriter(llm_client=llm)
    rate_limiter = SessionRateLimiter(
        queries_per_minute=queries_per_minute, uploads_per_minute=uploads_per_minute
    )
    chat_history_store = ChatHistoryStore(db_path=cfg.resolved_data_dir / "chat_history.db")
    auth_store = AuthStore(db_path=cfg.resolved_data_dir / "auth.db")

    services = BackendServices(
        cfg=cfg,
        pipeline=pipeline,
        search_engine=engine,
        query_rewriter=rewriter,
        llm_client=llm,
        rate_limiter=rate_limiter,
        chat_history_store=chat_history_store,
        auth_store=auth_store,
    )
    return services, llm


DEFAULT_TEST_USER = {
    "email": "tester@example.com",
    "password": "testpass123",
    "display_name": "Tester",
}


@pytest.fixture
def client_factory():
    """Yield a factory that wires a `BackendServices` bundle into the app and signs up
    a default user, so the returned `TestClient`'s cookie jar already carries a valid
    session (every `/api/*` route except `/api/health` and `/api/auth/*` requires one)."""
    created_clients: list[TestClient] = []

    def _make(services: BackendServices, *, signup: bool = True) -> TestClient:
        app.dependency_overrides[get_services] = lambda: services
        test_client = TestClient(app)
        created_clients.append(test_client)
        if signup:
            response = test_client.post("/api/auth/signup", json=DEFAULT_TEST_USER)
            assert response.status_code == 200, response.text
        return test_client

    yield _make

    app.dependency_overrides.pop(get_services, None)
    for test_client in created_clients:
        test_client.close()


class TestDocumentsEndpoints:
    def test_upload_dedup_list_and_delete(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services)

        upload = client.post(
            "/api/documents",
            files=[
                ("files", ("pricing.txt", b"The Pro plan costs $29 per user monthly.", "text/plain")),
            ],
        )
        assert upload.status_code == 200
        body = upload.json()
        assert len(body["items"]) == 1
        assert body["items"][0]["status"] == "ingested"
        doc_id = body["items"][0]["result"]["doc_id"]

        # Re-uploading the identical bytes is reported as a duplicate, not an error
        dup = client.post(
            "/api/documents",
            files=[
                ("files", ("pricing.txt", b"The Pro plan costs $29 per user monthly.", "text/plain")),
            ],
        )
        assert dup.json()["items"][0]["status"] == "duplicate"

        listed = client.get("/api/documents")
        assert listed.status_code == 200
        assert len(listed.json()["documents"]) == 1
        assert listed.json()["documents"][0]["doc_id"] == doc_id

        deleted = client.delete(f"/api/documents/{doc_id}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client.get("/api/documents").json()["documents"] == []

    def test_upload_rejects_disallowed_extension_without_failing_whole_batch(
        self, tmp_path: Path, client_factory
    ) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services)

        response = client.post(
            "/api/documents",
            files=[
                ("files", ("notes.txt", b"Valid plain text content.", "text/plain")),
                ("files", ("malware.exe", b"MZ\x00\x00", "application/octet-stream")),
            ],
        )
        assert response.status_code == 200
        items = {item["filename"]: item for item in response.json()["items"]}
        assert items["notes.txt"]["status"] == "ingested"
        assert items["malware.exe"]["status"] == "error"
        assert items["malware.exe"]["error_message"]

    def test_clear_workspace(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services)
        client.post(
            "/api/documents",
            files=[("files", ("a.txt", b"Some document content here.", "text/plain"))],
        )
        assert len(client.get("/api/documents").json()["documents"]) == 1

        response = client.delete("/api/documents")
        assert response.status_code == 200
        assert response.json()["deleted"] is True
        assert client.get("/api/documents").json()["documents"] == []


class TestChatStream:
    def test_stream_emits_delta_and_done_with_verified_citations(
        self, tmp_path: Path, client_factory
    ) -> None:
        services, llm = _build_services(
            tmp_path,
            deltas=[
                "The Pro plan is $29/month ",
                "[Source: pricing.txt, p. 1]. ",
                "Hallucinated claim [Source: ghost.pdf, p. 9].",
            ],
            rewrite_text="What does the Pro plan cost?",
        )
        client = client_factory(services)
        services.pipeline.ingest_bytes(
            "pricing.txt",
            b"The Pro plan costs $29 per user monthly with 99.9% uptime SLA.",
            owner_id=client.get("/api/auth/me").json()["id"],
        )

        response = client.post(
            "/api/chat/stream",
            json={"question": "How much does it cost?", "conversation_id": "conv-1"},
        )
        assert response.status_code == 200
        events = _parse_sse(response.text)

        delta_events = [data for name, data in events if name == "delta"]
        done_events = [data for name, data in events if name == "done"]
        assert len(delta_events) == 3
        assert len(done_events) == 1

        done = done_events[0]
        assert "[Source: pricing.txt, p. 1]" in done["answer"]
        assert "ghost.pdf" not in done["answer"]
        assert done["hallucinated_citation_count"] == 1
        assert len(done["verified_sources"]) == 1
        assert done["verified_sources"][0]["filename"] == "pricing.txt"
        assert done["is_refusal"] is False

        # The turn should be persisted so it shows up in conversation history
        history = client.get("/api/conversations/conv-1")
        assert len(history.json()["messages"]) == 2

    def test_stream_refuses_on_empty_workspace(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services)

        response = client.post(
            "/api/chat/stream",
            json={"question": "What is in my documents?", "conversation_id": "conv-empty"},
        )
        assert response.status_code == 200
        events = _parse_sse(response.text)
        done = next(data for name, data in events if name == "done")
        assert done["is_refusal"] is True
        assert done["answer"] == REFUSAL_MESSAGE

    def test_stream_emits_error_event_on_rate_limit(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path, queries_per_minute=1)
        client = client_factory(services)
        services.pipeline.ingest_bytes(
            "pricing.txt",
            b"The Pro plan costs $29 per user monthly with 99.9% uptime SLA.",
            owner_id=client.get("/api/auth/me").json()["id"],
        )

        first = client.post(
            "/api/chat/stream",
            json={"question": "How much?", "conversation_id": "conv-rl"},
        )
        assert first.status_code == 200

        second = client.post(
            "/api/chat/stream",
            json={"question": "How much again?", "conversation_id": "conv-rl"},
        )
        assert second.status_code == 200
        events = _parse_sse(second.text)
        assert events[0][0] == "error"
        assert "rate limit" in events[0][1]["message"].lower()


class TestConversationsEndpoints:
    def test_list_get_and_delete_conversation(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services)
        user_id = client.get("/api/auth/me").json()["id"]
        services.chat_history_store.append_turn(
            "conv-x",
            user_id=user_id,
            user_content="Hello?",
            assistant_content="Hi there.",
        )

        listed = client.get("/api/conversations")
        assert len(listed.json()["conversations"]) == 1
        assert listed.json()["conversations"][0]["conversation_id"] == "conv-x"

        detail = client.get("/api/conversations/conv-x")
        assert len(detail.json()["messages"]) == 2

        deleted = client.delete("/api/conversations/conv-x")
        assert deleted.json()["deleted"] is True
        assert client.get("/api/conversations").json()["conversations"] == []


class TestHealthEndpoint:
    def test_health_reports_indexed_document_count(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services)
        services.pipeline.ingest_bytes("a.txt", b"Some document content for the health check.")

        response = client.get("/api/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["indexed_documents"] == 1
