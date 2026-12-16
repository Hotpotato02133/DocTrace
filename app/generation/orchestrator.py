"""Framework-agnostic RAG turn orchestration used by the FastAPI backend.

Executes one rate-limited, citation-verified conversational turn:
history-aware query rewriting -> hybrid retrieval -> grounded streaming
generation -> citation verification. Progress is reported incrementally via
the `on_delta` callback rather than a direct return, so a caller such as
`app/api/routes/chat.py` can stream it over SSE.
"""

from __future__ import annotations

from typing import Callable, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field

from app.core.logging_config import get_logger
from app.core.schemas import LOCAL_OWNER_ID
from app.core.security import SessionRateLimiter
from app.generation.citation_parser import VerifiedSource, verify_citations
from app.generation.llm_client import LLMProvider
from app.generation.prompts import GROUNDED_SYSTEM_PROMPT, REFUSAL_MESSAGE, build_grounded_user_prompt
from app.retrieval.hybrid_search import HybridSearchEngine
from app.retrieval.query_rewriter import QueryRewriter

logger = get_logger("generation.orchestrator")


class ChatTurnResult(BaseModel):
    """Structured output of a single DocTrace RAG conversation turn."""

    model_config = ConfigDict(extra="forbid")

    answer: str
    verified_sources: list[VerifiedSource] = Field(default_factory=list)
    standalone_query: str
    is_refusal: bool = False
    hallucinated_citation_count: int = 0


def run_rag_turn(
    question: str,
    *,
    chat_history: Sequence[Mapping[str, str]],
    search_engine: HybridSearchEngine,
    query_rewriter: QueryRewriter,
    llm_client: LLMProvider,
    rate_limiter: SessionRateLimiter,
    session_id: str,
    owner_id: str = LOCAL_OWNER_ID,
    doc_ids: Sequence[str] | None = None,
    on_delta: Callable[[str], None] | None = None,
) -> ChatTurnResult:
    """Execute one rate-limited, citation-verified RAG turn.

    Pure orchestration with no transport dependency: progress streams
    incrementally through `on_delta`, so a caller can forward it as SSE.
    Only documents belonging to `owner_id` are searched.
    """
    cleaned_question = question.strip()
    rate_limiter.check_and_record(session_id, "query")
    rate_limiter.check_daily_query_budget()

    standalone_query = query_rewriter.rewrite(cleaned_question, chat_history=chat_history)
    retrieved = search_engine.search(standalone_query, owner_id=owner_id, doc_ids=doc_ids)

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

    prompt = build_grounded_user_prompt(
        cleaned_question, retrieved, standalone_query=standalone_query
    )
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
