"""Chat-history-aware query condenser powered by Gemini Flash.

Rewrites conversational follow-up questions (e.g., "What did it say about pricing?")
into self-contained retrieval queries before hybrid search runs (Blueprint §3.2).
Skips the LLM call when there is no prior chat history to conserve latency and quota.
"""

from __future__ import annotations

import re
import time
from typing import Mapping, Sequence

from app.core.logging_config import get_logger
from app.generation.llm_client import LLMProvider, get_gemini_client
from app.generation.prompts import (
    QUERY_REWRITE_SYSTEM_PROMPT,
    build_query_rewrite_prompt,
)

logger = get_logger("retrieval.query_rewriter")

_PREFIX_CLEANUP = re.compile(
    r"^(?:standalone\s+search\s+query|rewritten\s+query|search\s+query)\s*:\s*",
    re.IGNORECASE,
)


class QueryRewriter:
    """Condenses follow-up chat questions into standalone search queries."""

    def __init__(
        self,
        *,
        llm_client: LLMProvider | None = None,
        max_history_turns: int = 6,
    ) -> None:
        self._llm_client: LLMProvider = llm_client or get_gemini_client()
        self._max_history_turns: int = max(1, max_history_turns)

    def rewrite(
        self,
        question: str,
        chat_history: Sequence[Mapping[str, str]] | None = None,
    ) -> str:
        """Return a standalone retrieval query for `question` given `chat_history`.

        Falls back gracefully to the original `question` if there is no prior
        history or if the cloud rewrite call fails.
        """
        original = question.strip()
        if not original:
            return ""

        non_empty_history = [
            msg for msg in (chat_history or []) if (msg.get("content") or "").strip()
        ]
        if not non_empty_history:
            return original

        prompt = build_query_rewrite_prompt(
            original,
            non_empty_history,
            max_turns=self._max_history_turns,
        )

        start = time.perf_counter()
        try:
            raw_rewritten = self._llm_client.generate(
                prompt,
                system_instruction=QUERY_REWRITE_SYSTEM_PROMPT,
                temperature=0.0,
                max_output_tokens=128,
            )
        except Exception as exc:
            logger.warning(
                "Query rewrite failed; falling back to original question",
                extra={"error_type": type(exc).__name__},
            )
            return original

        cleaned = _PREFIX_CLEANUP.sub("", raw_rewritten.strip()).strip().strip("\"'")
        # Use only the first line in case the model added trailing notes
        cleaned = cleaned.splitlines()[0].strip() if cleaned else ""

        if not cleaned:
            return original

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info(
            "Query rewritten using chat history",
            extra={
                "history_turns": len(non_empty_history),
                "changed": cleaned.lower() != original.lower(),
                "latency_ms": elapsed_ms,
            },
        )
        return cleaned
