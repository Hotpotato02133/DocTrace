"""Multi-format document loader with accurate page-level text extraction.

Supports `.pdf` (via PyMuPDF / `fitz`), `.docx` (via `python-docx`), `.txt`, and `.md`.
Parses directly from in-memory byte streams so raw uploaded files never persist on disk.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import docx
import pymupdf
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.config import settings
from app.core.exceptions import FileValidationError, IngestionError
from app.core.logging_config import get_logger

logger = get_logger("ingestion.loader")

_EXCESSIVE_BLANK_LINES = re.compile(r"\n{3,}")
_TRAILING_LINE_SPACES = re.compile(r"[ \t]+\n")


@dataclass(frozen=True)
class PageContent:
    """Extracted text for a single logical page of a document."""

    page_number: int
    text: str


def _normalize_text(text: str) -> str:
    """Normalize line endings and excessive whitespace while preserving paragraph breaks."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = _TRAILING_LINE_SPACES.sub("\n", normalized)
    normalized = _EXCESSIVE_BLANK_LINES.sub("\n\n", normalized)
    return normalized.strip()


def _extract_pdf_pages(content: bytes, *, max_pdf_pages: int) -> list[PageContent]:
    """Extract page-by-page text from a PDF buffer while enforcing page limits."""
    try:
        doc = pymupdf.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise IngestionError(
            f"PyMuPDF failed to open PDF stream: {exc}",
            user_message="Could not open this PDF file. It may be encrypted or corrupted.",
        ) from exc

    try:
        if doc.is_encrypted and not doc.authenticate(""):
            raise FileValidationError(
                "Password-protected PDF rejected.",
                user_message="Password-protected PDFs are not supported. Please unlock it first.",
            )

        page_count = doc.page_count
        if page_count == 0:
            raise IngestionError(
                "PDF contains zero pages.",
                user_message="This PDF document appears to be empty.",
            )

        if page_count > max_pdf_pages:
            raise FileValidationError(
                f"PDF page count {page_count} exceeds limit {max_pdf_pages}.",
                user_message=(
                    f"This PDF has {page_count} pages, exceeding the maximum limit of "
                    f"{max_pdf_pages} pages."
                ),
                context={"page_count": page_count, "max_pages": max_pdf_pages},
            )

        pages: list[PageContent] = []
        for idx in range(page_count):
            raw_text = doc.load_page(idx).get_text("text")
            cleaned = _normalize_text(raw_text)
            if cleaned:
                pages.append(PageContent(page_number=idx + 1, text=cleaned))
        return pages
    finally:
        doc.close()


def _iter_docx_blocks(document: DocxDocument) -> Iterator[Paragraph | Table]:
    """Yield paragraphs and tables from a DOCX body in document reading order."""
    body = document.element.body
    if body is None:
        return
    for child in body.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, document)
        elif isinstance(child, CT_Tbl):
            yield Table(child, document)


def _paragraph_has_page_break(paragraph: Paragraph) -> bool:
    """Detect explicit Word page breaks (`w:br w:type='page'` or `page_break_before`)."""
    if paragraph.paragraph_format.page_break_before:
        return True
    for br in paragraph._element.iter(qn("w:br")):
        if br.get(qn("w:type")) == "page":
            return True
    return False


def _extract_docx_pages(content: bytes) -> list[PageContent]:
    """Extract paragraphs and tables from a DOCX buffer, honoring explicit page breaks."""
    try:
        document = docx.Document(io.BytesIO(content))
    except Exception as exc:
        raise IngestionError(
            f"python-docx failed to parse DOCX stream: {exc}",
            user_message="Could not read this DOCX file. It may be corrupted.",
        ) from exc

    pages: list[PageContent] = []
    current_page = 1
    buffer: list[str] = []

    def _flush() -> None:
        if not buffer:
            return
        joined = _normalize_text("\n\n".join(buffer))
        if joined:
            pages.append(PageContent(page_number=current_page, text=joined))
        buffer.clear()

    for block in _iter_docx_blocks(document):
        if isinstance(block, Paragraph):
            has_break = _paragraph_has_page_break(block)
            text = block.text.strip()
            if has_break:
                if buffer:
                    _flush()
                    current_page += 1
                elif pages:
                    current_page += 1
            if text:
                buffer.append(text)
        else:
            row_lines: list[str] = []
            for row in block.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                if any(cells):
                    row_lines.append(" | ".join(cells))
            if row_lines:
                buffer.append("\n".join(row_lines))

    _flush()
    return pages


def _extract_text_pages(content: bytes) -> list[PageContent]:
    """Extract text from UTF-8 `.txt` or `.md` buffers (splitting on form-feed if present)."""
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestionError(
            f"Failed to decode text file as UTF-8: {exc}",
            user_message="This text file is not valid UTF-8 and could not be read.",
        ) from exc

    raw_sections = decoded.split("\f")
    pages: list[PageContent] = []
    for idx, section in enumerate(raw_sections, start=1):
        cleaned = _normalize_text(section)
        if cleaned:
            pages.append(PageContent(page_number=idx, text=cleaned))
    return pages


def load_document_bytes(
    filename: str,
    content: bytes,
    *,
    extension: str | None = None,
    max_pdf_pages: int | None = None,
) -> list[PageContent]:
    """Parse an uploaded document buffer into non-empty `PageContent` segments.

    Args:
        filename: Sanitized document filename.
        content: Raw document bytes (validated beforehand via `validate_uploaded_file`).
        extension: Optional normalized lowercase extension (inferred from `filename` if omitted).
        max_pdf_pages: Optional override for maximum PDF page count.

    Raises:
        FileValidationError: If the extension is unsupported or a PDF exceeds page limits.
        IngestionError: If parsing fails or no extractable text is found.
    """
    ext = (extension or Path(filename).suffix).lower()
    pdf_limit = max_pdf_pages if max_pdf_pages is not None else settings.max_pdf_pages

    if ext == ".pdf":
        pages = _extract_pdf_pages(content, max_pdf_pages=pdf_limit)
    elif ext == ".docx":
        pages = _extract_docx_pages(content)
    elif ext in (".txt", ".md"):
        pages = _extract_text_pages(content)
    else:
        raise FileValidationError(
            f"Unsupported extension passed to loader: {ext}",
            user_message=f"Unsupported file format '{ext}'.",
        )

    if not pages:
        raise IngestionError(
            f"No extractable text found in document {filename!r}.",
            user_message=(
                "No readable text was found in this document. If this is a scanned PDF, "
                "please run OCR before uploading."
            ),
            context={"filename": filename, "extension": ext},
        )

    logger.info(
        "Document text extracted",
        extra={"doc_filename": filename, "extension": ext, "pages_extracted": len(pages)},
    )
    return pages
