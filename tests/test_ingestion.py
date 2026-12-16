"""Unit & integration tests for Phase 2 ingestion, chunking, embeddings, and indexing."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Sequence

import docx
import pymupdf
import pytest

from app.config import Settings
from app.core.exceptions import DuplicateDocumentError, FileValidationError, IngestionError
from app.core.schemas import ChunkMetadata
from app.ingestion.chunker import RecursiveCharacterChunker
from app.ingestion.loader import PageContent, load_document_bytes
from app.ingestion.pipeline import DocumentRegistry, IngestionPipeline
from app.retrieval.bm25_store import BM25Store
from app.retrieval.embeddings import FastEmbedService, get_embedding_service
from app.retrieval.vector_store import ChromaVectorStore


class FakeEmbeddingService:
    """Fast, deterministic 16-dim bag-of-trigrams embedder for isolated unit tests."""

    def __init__(self, dim: int = 16) -> None:
        self.dim = dim
        self.embed_doc_calls = 0

    def _vectorize(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = text.lower().split()
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = digest[0] % self.dim
            vec[idx] += 1.0
        norm = sum(v * v for v in vec) ** 0.5 or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.embed_doc_calls += 1
        return [self._vectorize(t) for t in texts]

    def embed_query(self, query: str) -> list[float]:
        return self._vectorize(query)


def _build_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    raw = doc.tobytes()
    doc.close()
    return raw


def _build_docx_with_table_and_break() -> bytes:
    document = docx.Document()
    document.add_paragraph("Executive Summary: DocTrace operates at zero cloud cost.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Latency"
    table.cell(1, 1).text = "120ms"
    document.add_page_break()
    document.add_paragraph("Appendix Page Two: Security controls and SHA-256 hashing.")
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


class TestDocumentLoader:
    """Verify page-level extraction across PDF, DOCX, TXT, and Markdown."""

    def test_pdf_preserves_exact_page_numbers_across_blank_pages(self) -> None:
        pdf_bytes = _build_pdf(
            [
                "Page one discusses hybrid retrieval.",
                "",  # Blank page 2
                "Page three discusses ONNX reranking.",
            ]
        )
        pages = load_document_bytes("report.pdf", pdf_bytes)
        assert len(pages) == 2
        assert pages[0].page_number == 1
        assert "hybrid retrieval" in pages[0].text
        assert pages[1].page_number == 3
        assert "ONNX reranking" in pages[1].text

    def test_pdf_rejects_excessive_page_count(self) -> None:
        pdf_bytes = _build_pdf([f"Page {i}" for i in range(1, 6)])
        with pytest.raises(FileValidationError, match="exceeds limit"):
            load_document_bytes("long.pdf", pdf_bytes, max_pdf_pages=3)

    def test_pdf_with_no_text_raises_ingestion_error(self) -> None:
        pdf_bytes = _build_pdf(["", ""])
        with pytest.raises(IngestionError, match="No extractable text"):
            load_document_bytes("scanned.pdf", pdf_bytes)

    def test_docx_extracts_paragraphs_tables_and_page_breaks(self) -> None:
        pages = load_document_bytes("proposal.docx", _build_docx_with_table_and_break())
        assert len(pages) == 2
        assert pages[0].page_number == 1
        assert "Executive Summary" in pages[0].text
        assert "Latency | 120ms" in pages[0].text
        assert pages[1].page_number == 2
        assert "Appendix Page Two" in pages[1].text

    def test_txt_and_markdown_extraction(self) -> None:
        md_bytes = "\ufeff# Title\r\n\r\nSection one.\fSection two.".encode("utf-8")
        pages = load_document_bytes("notes.md", md_bytes)
        assert len(pages) == 2
        assert pages[0].page_number == 1
        assert pages[0].text.startswith("# Title")
        assert pages[1].page_number == 2
        assert pages[1].text == "Section two."


class TestChunker:
    """Verify recursive chunking respects size/overlap and preserves ChunkMetadata."""

    def test_chunk_pages_attaches_schema_and_sequential_indices(self) -> None:
        long_p1 = " ".join([f"Sentence number {i} explains RAG architecture." for i in range(30)])
        long_p2 = "Page two describes citation verification and zero hallucinations."
        chunker = RecursiveCharacterChunker(chunk_size=250, chunk_overlap=50)

        chunks = chunker.chunk_pages(
            [PageContent(page_number=1, text=long_p1), PageContent(page_number=2, text=long_p2)],
            doc_id="f" * 64,
            filename="arch.pdf",
        )
        assert len(chunks) >= 4
        assert all(isinstance(c, ChunkMetadata) for c in chunks)
        assert all(len(c.text) <= 250 for c in chunks)
        assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
        assert chunks[0].page_number == 1
        assert chunks[-1].page_number == 2
        assert chunks[-1].filename == "arch.pdf"
        assert chunks[-1].char_count == len(chunks[-1].text)


class TestStoresAndPipeline:
    """Verify ChromaDB, BM25 persistence, SHA-256 deduplication, and deletion."""

    def _make_pipeline(
        self, tmp_path: Path, fake_embedder: FakeEmbeddingService | None = None
    ) -> tuple[IngestionPipeline, FakeEmbeddingService]:
        cfg = Settings(
            _env_file=None,  # type: ignore[call-arg]
            data_dir=tmp_path / "data",
            chunk_size=300,
            chunk_overlap=50,
        )
        embedder = fake_embedder or FakeEmbeddingService()
        pipeline = IngestionPipeline(
            vector_store=ChromaVectorStore(persist_dir=cfg.chroma_db_path),
            bm25_store=BM25Store(index_path=cfg.bm25_index_path),
            embedding_service=embedder,
            registry=DocumentRegistry(db_path=cfg.doc_registry_db_path),
            chunker=RecursiveCharacterChunker(
                chunk_size=cfg.chunk_size,
                chunk_overlap=cfg.chunk_overlap,
            ),
            cfg=cfg,
        )
        return pipeline, embedder

    def test_end_to_end_ingestion_dedup_search_and_delete(self, tmp_path: Path) -> None:
        pipeline, embedder = self._make_pipeline(tmp_path)

        pdf_bytes = _build_pdf(
            [
                "Error code ERR-5032 indicates upstream rate throttling on Gemini.",
                "Reciprocal Rank Fusion combines dense vectors and sparse BM25 scores.",
            ]
        )
        txt_bytes = b"Workspace policy: every answer must include verified inline citations."

        # 1. Ingest two documents
        res_pdf = pipeline.ingest_bytes("../uploads/manual.pdf", pdf_bytes)
        res_txt = pipeline.ingest_bytes("policy.txt", txt_bytes)

        assert res_pdf.status == "ingested"
        assert res_pdf.filename == "manual.pdf"
        assert res_pdf.page_count == 2
        assert res_pdf.chunk_count >= 2
        assert res_txt.status == "ingested"
        assert embedder.embed_doc_calls == 2
        assert pipeline.vector_store.count() == res_pdf.chunk_count + res_txt.chunk_count
        assert pipeline.bm25_store.count() == res_pdf.chunk_count + res_txt.chunk_count

        # 2. Duplicate upload skipped without re-embedding
        dup_res = pipeline.ingest_bytes("renamed_copy.pdf", pdf_bytes)
        assert dup_res.status == "duplicate"
        assert dup_res.doc_id == res_pdf.doc_id
        assert embedder.embed_doc_calls == 2  # No redundant embedding call

        # Strict mode raises DuplicateDocumentError
        with pytest.raises(DuplicateDocumentError):
            pipeline.ingest_bytes("renamed_copy.pdf", pdf_bytes, skip_duplicates=False)

        # 3. Verify BM25 exact error-code search & reload persistence from disk
        reloaded_bm25 = BM25Store(index_path=pipeline.bm25_store.index_path)
        bm25_hits = reloaded_bm25.search("ERR-5032 rate throttling", top_k=5)
        assert len(bm25_hits) >= 1
        assert bm25_hits[0].chunk.filename == "manual.pdf"
        assert bm25_hits[0].chunk.page_number == 1

        # 4. Verify ChromaDB dense search with doc_id filter
        q_vec = embedder.embed_query("verified inline citations policy")
        dense_hits = pipeline.vector_store.query(q_vec, top_k=5, doc_ids=[res_txt.doc_id])
        assert len(dense_hits) == 1
        assert dense_hits[0].chunk.doc_id == res_txt.doc_id

        # 5. Delete individual document purges ChromaDB, BM25, and SQLite registry
        assert pipeline.delete_document(res_pdf.doc_id) is True
        assert pipeline.vector_store.count() == res_txt.chunk_count
        assert pipeline.bm25_store.count() == res_txt.chunk_count
        assert len(pipeline.list_documents()) == 1

        # 6. Clear workspace empties everything
        pipeline.clear_workspace()
        assert pipeline.vector_store.count() == 0
        assert pipeline.bm25_store.count() == 0
        assert pipeline.list_documents() == []

    def test_overlong_document_is_rejected_before_embedding(self, tmp_path: Path) -> None:
        pipeline, embedder = self._make_pipeline(tmp_path)
        pipeline.cfg = pipeline.cfg.model_copy(update={"max_chunks_per_document": 2})
        with pytest.raises(FileValidationError):
            pipeline.ingest_bytes("long.txt", b"A sentence about citations. " * 500)
        assert embedder.embed_doc_calls == 0
        assert pipeline.list_documents() == []

    def test_rollback_keeps_stores_consistent_on_bm25_failure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pipeline, _ = self._make_pipeline(tmp_path)

        def _boom(chunks: Sequence[ChunkMetadata]) -> int:
            raise OSError("Simulated disk full")

        monkeypatch.setattr(pipeline.bm25_store, "add_chunks", _boom)

        with pytest.raises(IngestionError):
            pipeline.ingest_bytes("doc.txt", b"Rollback verification text.")

        # Vector store and SQLite registry must have rolled back cleanly
        assert pipeline.vector_store.count() == 0
        assert pipeline.bm25_store.count() == 0
        assert pipeline.list_documents() == []


class TestFastEmbedSingleton:
    """Verify real FastEmbed ONNX CPU model loads once and generates embeddings."""

    def test_singleton_and_cpu_embedding_generation(self) -> None:
        svc_a = get_embedding_service()
        svc_b = get_embedding_service()
        assert isinstance(svc_a, FastEmbedService)
        assert svc_a is svc_b

        doc_vecs = svc_a.embed_documents(["DocTrace verifies citations on CPU."])
        query_vec = svc_a.embed_query("How does DocTrace verify citations?")

        assert len(doc_vecs) == 1
        assert len(doc_vecs[0]) == 384  # BAAI/bge-small-en-v1.5 dimension
        assert len(query_vec) == 384
