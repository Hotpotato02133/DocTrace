"""Metadata-aware recursive character text chunker.

Splits extracted document pages into overlapping chunks while preserving exact
source metadata (`ChunkMetadata`: `doc_id`, `filename`, `page_number`, `chunk_index`,
`char_count`, and `ingested_at`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Sequence

from app.config import settings
from app.core.logging_config import get_logger
from app.core.schemas import LOCAL_OWNER_ID, ChunkMetadata
from app.ingestion.loader import PageContent

logger = get_logger("ingestion.chunker")

DEFAULT_SEPARATORS: tuple[str, ...] = (
    "\n\n",
    "\n",
    ". ",
    "? ",
    "! ",
    "; ",
    ", ",
    " ",
    "",
)


class RecursiveCharacterChunker:
    """Splits text recursively along natural semantic boundaries with overlap."""

    def __init__(
        self,
        *,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
        separators: Sequence[str] = DEFAULT_SEPARATORS,
    ) -> None:
        self.chunk_size: int = chunk_size if chunk_size is not None else settings.chunk_size
        self.chunk_overlap: int = (
            chunk_overlap if chunk_overlap is not None else settings.chunk_overlap
        )
        if self.chunk_size <= 0:
            raise ValueError("chunk_size must be positive.")
        if self.chunk_overlap < 0 or self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be >= 0 and strictly less than chunk_size.")
        self.separators: tuple[str, ...] = tuple(separators)

    def split_text(self, text: str) -> list[str]:
        """Split a single text block into chunks respecting `chunk_size` and `chunk_overlap`."""
        cleaned = text.strip()
        if not cleaned:
            return []
        if len(cleaned) <= self.chunk_size:
            return [cleaned]
        return self._recursive_split(cleaned, self.separators)

    def _recursive_split(self, text: str, separators: tuple[str, ...]) -> list[str]:
        if len(text) <= self.chunk_size:
            return [text]

        # Select the first separator present in the text
        chosen_sep = ""
        remaining_seps: tuple[str, ...] = ()
        for idx, sep in enumerate(separators):
            if sep == "":
                chosen_sep = ""
                remaining_seps = ()
                break
            if sep in text:
                chosen_sep = sep
                remaining_seps = separators[idx + 1 :]
                break

        if chosen_sep == "":
            return self._hard_slice(text)

        # Keep sentence punctuation attached to the preceding piece for clean citations
        keep_suffix = chosen_sep in (". ", "? ", "! ", "; ", ", ")
        raw_parts = text.split(chosen_sep)
        pieces: list[str] = []
        for idx, part in enumerate(raw_parts):
            if keep_suffix and idx < len(raw_parts) - 1:
                piece = f"{part}{chosen_sep.rstrip()}"
            else:
                piece = part
            piece = piece.strip()
            if piece:
                pieces.append(piece)

        joiner = " " if keep_suffix else chosen_sep
        return self._merge_pieces(pieces, joiner, remaining_seps)

    def _hard_slice(self, text: str) -> list[str]:
        """Fallback fixed-window slicing when no natural separator fits."""
        chunks: list[str] = []
        step = self.chunk_size - self.chunk_overlap
        start = 0
        length = len(text)
        while start < length:
            end = min(start + self.chunk_size, length)
            segment = text[start:end].strip()
            if segment:
                chunks.append(segment)
            if end >= length:
                break
            start += step
        return chunks

    def _merge_pieces(
        self,
        pieces: list[str],
        joiner: str,
        remaining_seps: tuple[str, ...],
    ) -> list[str]:
        """Pack smaller pieces into chunks up to `chunk_size` with trailing overlap."""
        # First recursively break down any single piece larger than chunk_size
        normalized_pieces: list[str] = []
        for piece in pieces:
            if len(piece) <= self.chunk_size:
                normalized_pieces.append(piece)
            elif remaining_seps:
                normalized_pieces.extend(self._recursive_split(piece, remaining_seps))
            else:
                normalized_pieces.extend(self._hard_slice(piece))

        chunks: list[str] = []
        current_parts: list[str] = []
        current_len = 0
        joiner_len = len(joiner)

        for piece in normalized_pieces:
            piece_len = len(piece)
            projected = piece_len if not current_parts else current_len + joiner_len + piece_len

            if projected <= self.chunk_size:
                current_parts.append(piece)
                current_len = projected
                continue

            if current_parts:
                chunks.append(joiner.join(current_parts).strip())

            # Carry trailing pieces into the next chunk to satisfy chunk_overlap
            overlap_parts: list[str] = []
            overlap_len = 0
            if self.chunk_overlap > 0 and current_parts:
                for prev in reversed(current_parts):
                    candidate_len = (
                        len(prev) if not overlap_parts else overlap_len + joiner_len + len(prev)
                    )
                    if candidate_len > self.chunk_overlap:
                        break
                    # Ensure adding the new piece won't immediately overflow chunk_size
                    if candidate_len + joiner_len + piece_len > self.chunk_size:
                        break
                    overlap_parts.insert(0, prev)
                    overlap_len = candidate_len

                # If no whole previous piece fit, carry the tail characters of the last chunk
                if not overlap_parts and chunks:
                    max_tail = min(self.chunk_overlap, self.chunk_size - piece_len - joiner_len)
                    if max_tail > 0:
                        tail = chunks[-1][-max_tail:].lstrip()
                        if tail:
                            overlap_parts = [tail]
                            overlap_len = len(tail)

            current_parts = [*overlap_parts, piece]
            current_len = (
                piece_len if not overlap_parts else overlap_len + joiner_len + piece_len
            )

        if current_parts:
            final = joiner.join(current_parts).strip()
            if final:
                chunks.append(final)

        return chunks

    def chunk_pages(
        self,
        pages: Sequence[PageContent],
        *,
        doc_id: str,
        filename: str,
        owner_id: str = LOCAL_OWNER_ID,
        ingested_at: datetime | None = None,
    ) -> list[ChunkMetadata]:
        """Chunk extracted pages and attach the canonical `ChunkMetadata` schema."""
        timestamp = ingested_at or datetime.now(tz=UTC)
        results: list[ChunkMetadata] = []
        chunk_index = 0

        for page in pages:
            page_chunks = self.split_text(page.text)
            for text in page_chunks:
                results.append(
                    ChunkMetadata(
                        doc_id=doc_id,
                        owner_id=owner_id,
                        filename=filename,
                        page_number=page.page_number,
                        chunk_index=chunk_index,
                        text=text,
                        char_count=len(text),
                        ingested_at=timestamp,
                    )
                )
                chunk_index += 1

        logger.info(
            "Document chunking completed",
            extra={
                "doc_filename": filename,
                "doc_id": doc_id[:12],
                "page_count": len(pages),
                "chunk_count": len(results),
            },
        )
        return results
