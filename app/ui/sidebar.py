"""Streamlit sidebar component: branding, theme toggle, uploader, and document manager.

Implements Blueprint §2 and §8 (Phase 4):
- DocTrace Light/Dark mode toggle with matching logo asset (`logo_light.png` / `logo_dark.png`).
- Multi-file drag-and-drop uploader (`.pdf`, `.docx`, `.txt`, `.md`) with per-session rate limiting.
- Live ingestion progress bar and clean user-friendly upload status feedback.
- Indexed document list with per-document "Delete" buttons, optional document scope filter,
  and workspace reset controls.
"""

from __future__ import annotations

import html
from typing import Sequence

import streamlit as st

from app.config import settings
from app.core.exceptions import DocTraceError
from app.core.logging_config import get_logger
from app.core.security import SessionRateLimiter
from app.ingestion.pipeline import DocumentRecord, IngestionPipeline, IngestionResult

logger = get_logger("ui.sidebar")


def format_file_size(size_bytes: int) -> str:
    """Format a byte count as a human-readable KB or MB string."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def build_ingestion_status_message(result: IngestionResult) -> tuple[str, str]:
    """Return `(level, message)` summary tuple for a completed `IngestionResult`."""
    if result.status == "duplicate":
        return (
            "info",
            f"Skipped **{result.filename}** (identical file already indexed).",
        )
    return (
        "success",
        f"Indexed **{result.filename}** — {result.page_count} page(s), "
        f"{result.chunk_count} chunk(s).",
    )


def _process_uploaded_files(
    uploaded_files: Sequence[st.runtime.uploaded_file_manager.UploadedFile],
    *,
    pipeline: IngestionPipeline,
    rate_limiter: SessionRateLimiter,
    session_id: str,
) -> list[tuple[str, str]]:
    """Validate, rate-limit, and ingest uploaded Streamlit files with a progress bar."""
    total = len(uploaded_files)
    progress_bar = st.progress(0, text=f"Preparing {total} document(s)...")
    status_messages: list[tuple[str, str]] = []

    for idx, uploaded in enumerate(uploaded_files, start=1):
        progress_bar.progress(
            (idx - 1) / total,
            text=f"Processing ({idx}/{total}): {uploaded.name}",
        )
        try:
            rate_limiter.check_and_record(session_id, "upload")
            raw_bytes = uploaded.getvalue()
            result = pipeline.ingest_bytes(uploaded.name, raw_bytes)
            status_messages.append(build_ingestion_status_message(result))
        except DocTraceError as exc:
            logger.warning(
                "Document upload rejected or failed",
                extra={"doc_filename": uploaded.name, "error_type": type(exc).__name__},
            )
            status_messages.append(("error", f"**{uploaded.name}**: {exc.user_message}"))
        except Exception as exc:
            logger.error(
                "Unexpected error during document upload",
                extra={"doc_filename": uploaded.name, "error_type": type(exc).__name__},
            )
            status_messages.append(
                (
                    "error",
                    f"**{uploaded.name}**: Could not process this file. Please try again.",
                )
            )

        progress_bar.progress(idx / total, text=f"Completed {idx}/{total}")

    progress_bar.empty()
    return status_messages


def _render_upload_feedback() -> None:
    """Display persisted feedback messages from the most recent upload batch."""
    feedback: list[tuple[str, str]] = st.session_state.pop("upload_feedback", [])
    for level, message in feedback:
        if level == "success":
            st.success(message)
        elif level == "info":
            st.info(message)
        else:
            st.error(message)


def _render_document_list(
    docs: Sequence[DocumentRecord],
    *,
    pipeline: IngestionPipeline,
) -> list[str] | None:
    """Render indexed workspace documents, Delete buttons, and optional scope filter."""
    st.subheader(f"Indexed Documents ({len(docs)})")

    if not docs:
        st.caption("No documents indexed yet. Upload files above to start researching.")
        return None

    total_bytes = sum(doc.size_bytes for doc in docs)
    total_chunks = sum(doc.chunk_count for doc in docs)
    usage_ratio = min(1.0, total_bytes / max(settings.max_workspace_size_bytes, 1))
    st.caption(
        f"Workspace: {format_file_size(total_bytes)} / "
        f"{settings.max_workspace_size_mb} MB · {total_chunks} chunks"
    )
    st.progress(usage_ratio)

    # Optional document scope filter for targeted cross-doc or single-doc questions
    doc_labels = {doc.doc_id: f"{doc.filename} ({doc.page_count}p)" for doc in docs}
    selected_ids = st.multiselect(
        "Search scope (optional)",
        options=[doc.doc_id for doc in docs],
        format_func=lambda did: doc_labels.get(did, did[:8]),
        placeholder="All indexed documents",
        help="Leave empty to search across every uploaded document.",
    )

    for doc in docs:
        col_info, col_del = st.columns([4, 1], vertical_alignment="center")
        with col_info:
            ext_badge = doc.extension.lstrip(".").upper()
            safe_doc_name = html.escape(doc.filename)
            st.markdown(
                f'<div class="doctrace-doc-item">'
                f'<div class="doctrace-doc-title" title="{safe_doc_name}">{safe_doc_name}</div>'
                f'<div class="doctrace-doc-meta">{ext_badge} · {doc.page_count}p · '
                f"{doc.chunk_count} chunks · {format_file_size(doc.size_bytes)}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )
        with col_del:
            if st.button(
                "🗑️",
                key=f"delete_doc_{doc.doc_id}",
                help=f"Delete {doc.filename}",
                width="stretch",
            ):
                try:
                    pipeline.delete_document(doc.doc_id)
                    st.session_state["upload_feedback"] = [
                        ("info", f"Removed **{doc.filename}** from workspace.")
                    ]
                    st.rerun()
                except DocTraceError as exc:
                    st.error(exc.user_message)

    st.divider()
    if st.button("Clear All Docs", width="stretch", help="Delete all indexed documents"):
        try:
            pipeline.clear_workspace()
            st.session_state["messages"] = []
            st.session_state["upload_feedback"] = [
                ("info", "Cleared all documents and chat history.")
            ]
            st.rerun()
        except DocTraceError as exc:
            st.error(exc.user_message)

    return selected_ids if selected_ids else None


def render_sidebar(
    *,
    pipeline: IngestionPipeline,
    rate_limiter: SessionRateLimiter,
    session_id: str,
) -> list[str] | None:
    """Render the DocTrace sidebar and return optional `doc_ids` search filter."""
    if "dark_mode" not in st.session_state:
        st.session_state["dark_mode"] = False
    if "uploader_nonce" not in st.session_state:
        st.session_state["uploader_nonce"] = 0

    with st.sidebar:
        logo_path = settings.logo_dark_path if st.session_state["dark_mode"] else settings.logo_light_path
        if logo_path.exists():
            st.image(str(logo_path), width="stretch")
        else:
            st.markdown(f"## {settings.app_name}")

        col_tag, col_theme = st.columns([3, 2], vertical_alignment="center")
        with col_tag:
            st.caption(settings.app_tagline)
        with col_theme:
            st.toggle("Dark", key="dark_mode", help="Switch Light / Dark theme")

        if st.button(
            "＋ New Chat",
            width="stretch",
            help="Start a fresh conversation while keeping your indexed documents",
        ):
            st.session_state["messages"] = []
            st.session_state.pop("pending_prompt", None)
            st.rerun()

        if not settings.has_gemini_api_key:
            st.warning(
                "GEMINI_API_KEY is not configured. Add it in `.env` or App Secrets to ask questions."
            )

        st.divider()
        st.subheader("Sources")
        allowed_types = [ext.lstrip(".") for ext in settings.allowed_extensions]
        uploaded_files = st.file_uploader(
            "Drag and drop files",
            type=allowed_types,
            accept_multiple_files=True,
            key=f"doctrace_uploader_{st.session_state['uploader_nonce']}",
            help=(
                f"Supported: {', '.join(settings.allowed_extensions)} · "
                f"Max {settings.max_file_size_mb} MB/file, "
                f"{settings.max_pdf_pages} PDF pages."
            ),
        )

        if uploaded_files:
            if st.button(
                f"Ingest & Index ({len(uploaded_files)})",
                type="primary",
                width="stretch",
            ):
                feedback = _process_uploaded_files(
                    uploaded_files,
                    pipeline=pipeline,
                    rate_limiter=rate_limiter,
                    session_id=session_id,
                )
                st.session_state["upload_feedback"] = feedback
                st.session_state["uploader_nonce"] += 1
                st.rerun()

        _render_upload_feedback()
        st.divider()

        docs = pipeline.list_documents()
        selected_doc_ids = _render_document_list(docs, pipeline=pipeline)

        st.divider()
        st.caption(
            f"LLM: `{settings.gemini_model}` · "
            f"Embed: `{settings.embedding_model}`"
        )

    return selected_doc_ids
