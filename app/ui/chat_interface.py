"""Streamlit chat interface: streaming Gemini responses, citation badges, and Verified Sources.

Implements Blueprint §2, §3, and §8 (Phase 4):
- History-aware query condensation (`QueryRewriter`) -> Hybrid retrieval + ONNX reranking.
- Live streaming response from Google Gemini (`GeminiClient.generate_stream`).
- Citation verification (`verify_citations`) stripping any hallucinated sources.
- Emerald `#10B981` pill-badge rendering for `[Source: filename, p. X]` citations with XSS escaping.
- Expandable **Verified Sources** drawer below each assistant message showing exact snippets.
"""

from __future__ import annotations

import html
from typing import Any, Callable, Mapping, Sequence

import streamlit as st
from pydantic import BaseModel, ConfigDict, Field

from app.core.chat_history import ChatHistoryStore
from app.core.exceptions import DocTraceError
from app.core.logging_config import get_logger
from app.core.security import SessionRateLimiter
from app.generation.citation_parser import (
    CITATION_PATTERN,
    VerifiedSource,
    verify_citations,
)
from app.generation.llm_client import LLMProvider
from app.generation.prompts import (
    GROUNDED_SYSTEM_PROMPT,
    REFUSAL_MESSAGE,
    build_grounded_user_prompt,
)
from app.retrieval.hybrid_search import HybridSearchEngine
from app.retrieval.query_rewriter import QueryRewriter

logger = get_logger("ui.chat_interface")

SUGGESTED_PROMPTS: tuple[tuple[str, str], ...] = (
    ("Summarize key findings", "Summarize the key findings across my uploaded documents."),
    ("Key metrics & dates", "List all important numbers, metrics, and dates mentioned."),
    ("Compare sources", "Compare the main points and differences across my documents."),
)


class ChatTurnResult(BaseModel):
    """Structured output of a single DocTrace RAG conversation turn."""

    model_config = ConfigDict(extra="forbid")

    answer: str
    verified_sources: list[VerifiedSource] = Field(default_factory=list)
    standalone_query: str
    is_refusal: bool = False
    hallucinated_citation_count: int = 0


def format_citations_html(text: str) -> str:
    """Escape raw HTML in LLM output and style verified `[Source: ...]` tags as Emerald pills."""
    escaped = html.escape(text, quote=False)

    def _badge_replacer(match: Any) -> str:
        filename = match.group("filename").strip()
        page = match.group("page").strip()
        return (
            f'<span class="doctrace-citation-pill">'
            f"Source: {filename}, p. {page}"
            f"</span>"
        )

    return CITATION_PATTERN.sub(_badge_replacer, escaped)


def run_rag_turn(
    question: str,
    *,
    chat_history: Sequence[Mapping[str, str]],
    search_engine: HybridSearchEngine,
    query_rewriter: QueryRewriter,
    llm_client: LLMProvider,
    rate_limiter: SessionRateLimiter,
    session_id: str,
    doc_ids: Sequence[str] | None = None,
    on_delta: Callable[[str], None] | None = None,
) -> ChatTurnResult:
    """Execute one rate-limited, citation-verified RAG turn.

    Separated from Streamlit widget calls so the full chat orchestration can be
    tested deterministically without launching a browser.
    """
    cleaned_question = question.strip()
    rate_limiter.check_and_record(session_id, "query")

    standalone_query = query_rewriter.rewrite(cleaned_question, chat_history=chat_history)
    retrieved = search_engine.search(standalone_query, doc_ids=doc_ids)

    if not retrieved:
        logger.info("No chunks retrieved; returning deterministic refusal")
        if on_delta is not None:
            on_delta(REFUSAL_MESSAGE)
        return ChatTurnResult(
            answer=REFUSAL_MESSAGE,
            verified_sources=[],
            standalone_query=standalone_query,
            is_refusal=True,
            hallucinated_citation_count=0,
        )

    prompt = build_grounded_user_prompt(cleaned_question, retrieved)
    chunks_buffer: list[str] = []
    for delta in llm_client.generate_stream(
        prompt,
        system_instruction=GROUNDED_SYSTEM_PROMPT,
    ):
        chunks_buffer.append(delta)
        if on_delta is not None:
            on_delta("".join(chunks_buffer))

    raw_answer = "".join(chunks_buffer).strip() or REFUSAL_MESSAGE
    audit = verify_citations(raw_answer, retrieved)

    return ChatTurnResult(
        answer=audit.cleaned_answer or REFUSAL_MESSAGE,
        verified_sources=audit.verified_sources,
        standalone_query=standalone_query,
        is_refusal=audit.is_refusal,
        hallucinated_citation_count=len(audit.hallucinated_citations),
    )


def render_verified_sources_drawer(sources: Sequence[VerifiedSource]) -> None:
    """Render the expandable Verified Sources accordion beneath an assistant reply."""
    if not sources:
        return

    label = f"Verified Sources ({len(sources)})"
    with st.expander(label, expanded=False):
        for idx, src in enumerate(sources, start=1):
            safe_name = html.escape(src.filename)
            safe_snippet = html.escape(src.snippet)
            score_badge = (
                f' · <span class="doctrace-score-tag">relevance {src.score:.2f}</span>'
                if src.score is not None
                else ""
            )
            st.markdown(
                f'<div class="doctrace-source-card">'
                f'<div class="doctrace-source-header">'
                f'<span class="doctrace-citation-pill">#{idx} · {safe_name}, p. {src.page_number}</span>'
                f"{score_badge}"
                f"</div>"
                f'<div class="doctrace-source-snippet">{safe_snippet}</div>'
                f"</div>",
                unsafe_allow_html=True,
            )


def _render_assistant_message(
    content: str,
    *,
    sources: Sequence[VerifiedSource] | Sequence[Mapping[str, Any]] = (),
    standalone_query: str | None = None,
    original_question: str | None = None,
) -> None:
    """Render a verified assistant answer with pill badges and Verified Sources drawer."""
    st.markdown(format_citations_html(content), unsafe_allow_html=True)

    if (
        standalone_query
        and original_question
        and standalone_query.strip().lower() != original_question.strip().lower()
    ):
        st.caption(f"Searched as: *{standalone_query}*")

    parsed_sources = [
        s if isinstance(s, VerifiedSource) else VerifiedSource.model_validate(s)
        for s in sources
    ]
    render_verified_sources_drawer(parsed_sources)


def render_welcome_banner(has_documents: bool) -> str | None:
    """Display Gemini-style greeting and interactive prompt chips when chat is empty."""
    if has_documents:
        st.markdown(
            """
            <div class="doctrace-hero">
                <div class="doctrace-hero-title">Hello, Researcher</div>
                <div class="doctrace-hero-subtitle">
                    What would you like to verify in your documents today?
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        cols = st.columns(len(SUGGESTED_PROMPTS))
        for idx, (label, full_prompt) in enumerate(SUGGESTED_PROMPTS):
            with cols[idx]:
                if st.button(
                    f"✦ {label}",
                    key=f"suggested_prompt_{idx}",
                    width="stretch",
                    help=full_prompt,
                ):
                    return full_prompt
        return None

    st.markdown(
        """
        <div class="doctrace-hero">
            <div class="doctrace-hero-title">Meet DocTrace</div>
            <div class="doctrace-hero-subtitle">
                Ask complex questions across your documents. Every claim is grounded in your
                sources with verifiable inline citations.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown(
            """
            <div class="doctrace-step-card">
                <div class="doctrace-step-num">Step 1</div>
                <div class="doctrace-step-title">Upload Sources</div>
                <div class="doctrace-step-desc">
                    Drop <code>.pdf</code>, <code>.docx</code>, <code>.txt</code>, or
                    <code>.md</code> files in the sidebar.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            """
            <div class="doctrace-step-card">
                <div class="doctrace-step-num">Step 2</div>
                <div class="doctrace-step-title">Hybrid Indexing</div>
                <div class="doctrace-step-desc">
                    Files are chunked locally with dense vectors, BM25 keywords, and ONNX reranking.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            """
            <div class="doctrace-step-card">
                <div class="doctrace-step-num">Step 3</div>
                <div class="doctrace-step-title">Ask &amp; Verify</div>
                <div class="doctrace-step-desc">
                    Inspect inline <code>[Source: file, p. X]</code> pills and verbatim snippets.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    return None


def render_chat_interface(
    *,
    search_engine: HybridSearchEngine,
    query_rewriter: QueryRewriter,
    llm_client: LLMProvider,
    rate_limiter: SessionRateLimiter,
    session_id: str,
    has_documents: bool,
    selected_doc_ids: Sequence[str] | None = None,
    chat_history_store: ChatHistoryStore | None = None,
    conversation_id: str | None = None,
) -> None:
    """Render conversation history and handle new user questions with live streaming."""
    if "messages" not in st.session_state:
        st.session_state["messages"] = []

    messages: list[dict[str, Any]] = st.session_state["messages"]

    clicked_prompt: str | None = None
    if not messages:
        clicked_prompt = render_welcome_banner(has_documents=has_documents)
    else:
        for idx, msg in enumerate(messages):
            role = msg["role"]
            avatar = "✨" if role == "assistant" else "👤"
            with st.chat_message(role, avatar=avatar):
                if role == "assistant":
                    prev_user = (
                        messages[idx - 1]["content"]
                        if idx > 0 and messages[idx - 1]["role"] == "user"
                        else None
                    )
                    _render_assistant_message(
                        msg["content"],
                        sources=msg.get("sources", []),
                        standalone_query=msg.get("standalone_query"),
                        original_question=prev_user,
                    )
                else:
                    st.markdown(msg["content"])

    prompt_placeholder = (
        "Ask DocTrace about your documents..."
        if has_documents
        else "Upload and index at least one document in the sidebar first..."
    )
    typed_question = st.chat_input(prompt_placeholder, disabled=not has_documents)
    pending_question = st.session_state.pop("pending_prompt", None)
    user_question = typed_question or clicked_prompt or pending_question
    if not user_question or not user_question.strip():
        return

    prior_history = [
        {"role": str(m["role"]), "content": str(m["content"])}
        for m in messages
    ]

    with st.chat_message("user", avatar="👤"):
        st.markdown(user_question)
    messages.append({"role": "user", "content": user_question})

    with st.chat_message("assistant", avatar="✨"):
        stream_placeholder = st.empty()

        def _on_delta(partial_text: str) -> None:
            stream_placeholder.markdown(
                format_citations_html(f"{partial_text} ▌"),
                unsafe_allow_html=True,
            )

        try:
            with st.spinner("Searching documents and verifying citations..."):
                turn = run_rag_turn(
                    user_question,
                    chat_history=prior_history,
                    search_engine=search_engine,
                    query_rewriter=query_rewriter,
                    llm_client=llm_client,
                    rate_limiter=rate_limiter,
                    session_id=session_id,
                    doc_ids=selected_doc_ids,
                    on_delta=_on_delta,
                )

            stream_placeholder.empty()
            _render_assistant_message(
                turn.answer,
                sources=turn.verified_sources,
                standalone_query=turn.standalone_query,
                original_question=user_question,
            )
            serialized_sources = [s.model_dump(mode="json") for s in turn.verified_sources]
            messages.append(
                {
                    "role": "assistant",
                    "content": turn.answer,
                    "sources": serialized_sources,
                    "standalone_query": turn.standalone_query,
                }
            )
            if chat_history_store is not None and conversation_id:
                chat_history_store.append_turn(
                    conversation_id,
                    user_content=user_question,
                    assistant_content=turn.answer,
                    sources=serialized_sources,
                    standalone_query=turn.standalone_query,
                )
                if not prior_history:
                    st.rerun()
        except DocTraceError as exc:
            stream_placeholder.empty()
            logger.warning(
                "Chat query handled with DocTraceError",
                extra={"error_type": type(exc).__name__},
            )
            st.error(exc.user_message)
            messages.append(
                {
                    "role": "assistant",
                    "content": exc.user_message,
                    "sources": [],
                }
            )
        except Exception as exc:
            stream_placeholder.empty()
            logger.error(
                "Unexpected error during chat query",
                extra={"error_type": type(exc).__name__},
            )
            fallback_msg = (
                "Something went wrong while answering your question. Please try again."
            )
            st.error(fallback_msg)
            messages.append(
                {
                    "role": "assistant",
                    "content": fallback_msg,
                    "sources": [],
                }
            )
