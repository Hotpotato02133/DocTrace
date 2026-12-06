"""Inline citation extraction, verification, and hallucination stripping.

Parses `[Source: filename, p. X]` citations produced by the LLM, checks every cited
`(filename, page_number)` pair against the actually retrieved chunk metadata, strips
any unverified/hallucinated citations, and builds structured `VerifiedSource` records
for the UI's expandable **Verified Sources** drawer (Blueprint §3.1 & §6.2).
"""

from __future__ import annotations

import re
from typing import Sequence

from pydantic import BaseModel, ConfigDict, Field

from app.core.logging_config import get_logger
from app.core.schemas import ChunkMetadata
from app.generation.prompts import REFUSAL_MESSAGE
from app.retrieval.hybrid_search import RankedChunk

logger = get_logger("generation.citation_parser")

# Matches `[Source: filename.pdf, p. 4]` (case-insensitive, tolerating `page 4` / `p.4`)
CITATION_PATTERN: re.Pattern[str] = re.compile(
    r"\[\s*Source\s*:\s*(?P<filename>[^,\[\]]+?)\s*,\s*(?:p\.?|page)\s*(?P<page>\d+)\s*\]",
    re.IGNORECASE,
)

# Cleanup whitespace left behind when stripping a hallucinated citation tag
_SPACE_BEFORE_PUNCT = re.compile(r"[ \t]+([.,;:!?])")
_MULTI_SPACES = re.compile(r"[ \t]{2,}")


class CitationMatch(BaseModel):
    """Represents a single inline citation found in an LLM response."""

    model_config = ConfigDict(extra="forbid")

    raw_tag: str
    normalized_tag: str
    filename: str
    page_number: int = Field(..., ge=1)
    is_verified: bool
    chunk_ids: list[str] = Field(default_factory=list)


class VerifiedSource(BaseModel):
    """Verbatim source passage backing one or more verified inline citations."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    page_number: int = Field(..., ge=1)
    chunk_id: str
    doc_id: str
    snippet: str
    score: float | None = None


class CitationVerificationResult(BaseModel):
    """Structured audit result of verifying an LLM answer against retrieved chunks."""

    model_config = ConfigDict(extra="forbid")

    original_answer: str
    cleaned_answer: str
    verified_citations: list[CitationMatch] = Field(default_factory=list)
    hallucinated_citations: list[CitationMatch] = Field(default_factory=list)
    verified_sources: list[VerifiedSource] = Field(default_factory=list)
    is_refusal: bool = False

    @property
    def has_hallucinated_citations(self) -> bool:
        """Return True if at least one citation did not match retrieved context."""
        return len(self.hallucinated_citations) > 0


def _unwrap_item(item: ChunkMetadata | RankedChunk) -> tuple[ChunkMetadata, float | None]:
    if isinstance(item, RankedChunk):
        return item.chunk, item.final_score
    return item, None


def _tidy_after_strip(text: str) -> str:
    """Clean residual double spaces or orphaned spaces before punctuation."""
    lines: list[str] = []
    for line in text.splitlines():
        fixed = _MULTI_SPACES.sub(" ", line)
        fixed = _SPACE_BEFORE_PUNCT.sub(r"\1", fixed)
        lines.append(fixed.strip())
    return "\n".join(lines).strip()


def verify_citations(
    answer: str,
    retrieved_chunks: Sequence[ChunkMetadata | RankedChunk],
) -> CitationVerificationResult:
    """Extract and validate every `[Source: filename, p. X]` tag in `answer`.

    - Verified citations are normalized to canonical `[Source: <exact_filename>, p. <X>]`.
    - Hallucinated citations (unknown filename or unretrieved page number) are flagged in
      `hallucinated_citations` and stripped from `cleaned_answer`.
    - Matching chunks are collected in order of first citation into `verified_sources`.
    """
    # Build lookup index keyed by (lowercase_filename, page_number)
    chunk_index: dict[tuple[str, int], list[tuple[ChunkMetadata, float | None]]] = {}
    for item in retrieved_chunks:
        chunk, score = _unwrap_item(item)
        key = (chunk.filename.strip().lower(), chunk.page_number)
        chunk_index.setdefault(key, []).append((chunk, score))

    verified_citations: list[CitationMatch] = []
    hallucinated_citations: list[CitationMatch] = []
    verified_sources: list[VerifiedSource] = []
    seen_source_chunk_ids: set[str] = set()

    def _replace_match(match: re.Match[str]) -> str:
        raw_tag = match.group(0)
        cited_filename = match.group("filename").strip().strip("\"'")
        cited_page = int(match.group("page"))
        lookup_key = (cited_filename.lower(), cited_page)

        matched_entries = chunk_index.get(lookup_key)
        if matched_entries:
            canonical_filename = matched_entries[0][0].filename
            normalized_tag = f"[Source: {canonical_filename}, p. {cited_page}]"
            chunk_ids = [c.chunk_id for c, _ in matched_entries]

            verified_citations.append(
                CitationMatch(
                    raw_tag=raw_tag,
                    normalized_tag=normalized_tag,
                    filename=canonical_filename,
                    page_number=cited_page,
                    is_verified=True,
                    chunk_ids=chunk_ids,
                )
            )
            for chunk, score in matched_entries:
                if chunk.chunk_id not in seen_source_chunk_ids:
                    seen_source_chunk_ids.add(chunk.chunk_id)
                    verified_sources.append(
                        VerifiedSource(
                            filename=chunk.filename,
                            page_number=chunk.page_number,
                            chunk_id=chunk.chunk_id,
                            doc_id=chunk.doc_id,
                            snippet=chunk.text,
                            score=score,
                        )
                    )
            return normalized_tag

        normalized_tag = f"[Source: {cited_filename}, p. {cited_page}]"
        hallucinated_citations.append(
            CitationMatch(
                raw_tag=raw_tag,
                normalized_tag=normalized_tag,
                filename=cited_filename,
                page_number=cited_page,
                is_verified=False,
                chunk_ids=[],
            )
        )
        return ""

    replaced = CITATION_PATTERN.sub(_replace_match, answer)
    cleaned_answer = _tidy_after_strip(replaced) if hallucinated_citations else replaced.strip()
    is_refusal = REFUSAL_MESSAGE.lower() in cleaned_answer.lower()

    if hallucinated_citations:
        logger.warning(
            "Stripped hallucinated inline citations from LLM response",
            extra={
                "verified_count": len(verified_citations),
                "hallucinated_count": len(hallucinated_citations),
            },
        )
    else:
        logger.info(
            "Verified inline citations",
            extra={
                "verified_count": len(verified_citations),
                "unique_sources": len(verified_sources),
                "is_refusal": is_refusal,
            },
        )

    return CitationVerificationResult(
        original_answer=answer,
        cleaned_answer=cleaned_answer,
        verified_citations=verified_citations,
        hallucinated_citations=hallucinated_citations,
        verified_sources=verified_sources,
        is_refusal=is_refusal,
    )
