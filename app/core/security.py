"""Security controls: file validation, filename sanitization, rate limiting, and prompt guards.

Enforces Blueprint §6.1–§6.3:
- Strict file extension allowlist + magic-byte / structural validation (including DOCX zip-bomb checks).
- Per-file (15 MB), per-workspace (50 MB), and PDF page count (200) limits.
- Path-traversal-safe filename sanitization.
- Per-session sliding-window rate limiter for queries and uploads.
- Context-escaping helper to prevent XML tag breakout in untrusted document snippets.
"""

from __future__ import annotations

import hashlib
import io
import re
import threading
import time
import zipfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from app.config import Settings, settings
from app.core.exceptions import FileValidationError, RateLimitExceededError
from app.core.logging_config import get_logger

logger = get_logger("security")

# Magic byte prefixes of disallowed binary formats when masquerading as .txt / .md
_BINARY_SIGNATURES: tuple[bytes, ...] = (
    b"MZ",                  # Windows PE / EXE / DLL
    b"\x7fELF",             # Linux ELF executable
    b"\xca\xfe\xba\xbe",    # Mach-O / Java class
    b"PK\x03\x04",          # ZIP / Office / JAR
    b"%PDF-",               # PDF masquerading as text
    b"\x89PNG\r\n\x1a\n",   # PNG image
    b"\xff\xd8\xff",        # JPEG image
    b"GIF87a",              # GIF image
    b"GIF89a",              # GIF image
    b"\x1f\x8b",            # GZIP archive
    b"Rar!\x1a\x07",        # RAR archive
    b"7z\xbc\xaf\x27\x1c",  # 7-Zip archive
)

# Maximum uncompressed bytes allowed inside a DOCX archive (zip-bomb defense: 50 MB)
_MAX_DOCX_UNCOMPRESSED_BYTES: int = 50 * 1024 * 1024
_MAX_DOCX_COMPRESSION_RATIO: float = 100.0

_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._\- ]+")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_CLOSING_CONTEXT_TAG = re.compile(r"</\s*context\s*>", re.IGNORECASE)
_OPENING_CONTEXT_TAG = re.compile(r"<\s*context\b[^>]*>", re.IGNORECASE)


@dataclass(frozen=True)
class ValidatedFile:
    """Result of validating an uploaded file payload."""

    sanitized_filename: str
    extension: str
    size_bytes: int
    sha256: str
    mime_type: str


def compute_sha256(content: bytes) -> str:
    """Compute lowercase hexadecimal SHA-256 hash of raw file bytes."""
    return hashlib.sha256(content).hexdigest()


def sanitize_filename(filename: str) -> str:
    """Strip directory traversal, control characters, and unsafe symbols from a filename.

    Raises:
        FileValidationError: If the filename is empty or resolves to an invalid name.
    """
    if not filename or not filename.strip():
        raise FileValidationError(
            "Empty filename provided.",
            user_message="The uploaded file has an invalid or empty filename.",
        )

    # Remove control characters and normalize Windows/POSIX path separators
    cleaned = _CONTROL_CHARS.sub("", filename).strip()
    cleaned = cleaned.replace("\\", "/")

    # Extract only the final path component to neutralize '../' or absolute paths
    base = cleaned.rsplit("/", maxsplit=1)[-1]
    base = base.strip().lstrip(".")

    # Strip any residual path-traversal sequences or unsafe characters
    base = base.replace("..", "_")
    base = _UNSAFE_FILENAME_CHARS.sub("_", base)
    base = re.sub(r"\s+", " ", base).strip(" ._")

    if not base or "." not in base:
        raise FileValidationError(
            f"Filename sanitized to invalid name: {filename!r}",
            user_message="The uploaded filename is invalid. Please rename the file and try again.",
        )

    # Cap filename length while keeping the extension intact
    path = Path(base)
    ext = path.suffix.lower()
    stem = path.stem[:120].strip(" ._")
    if not stem or not ext:
        raise FileValidationError(
            f"Filename missing stem or extension after sanitization: {filename!r}",
            user_message="The uploaded filename is invalid. Please rename the file and try again.",
        )

    return f"{stem}{ext}"


def _validate_pdf_bytes(content: bytes) -> str:
    """Verify PDF magic header."""
    if not content.lstrip()[:5] == b"%PDF-":
        raise FileValidationError(
            "File with .pdf extension does not contain valid %PDF- magic bytes.",
            user_message="This PDF file appears corrupted or invalid.",
        )
    return "application/pdf"


def _validate_docx_bytes(content: bytes) -> str:
    """Verify DOCX ZIP magic bytes, required OOXML members, and zip-bomb bounds."""
    if not content.startswith(b"PK\x03\x04"):
        raise FileValidationError(
            "File with .docx extension does not have ZIP PK magic bytes.",
            user_message="This DOCX file appears corrupted or is not a valid Word document.",
        )

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise FileValidationError(
                    "ZIP archive missing required DOCX XML entries.",
                    user_message="This file is not a valid .docx Word document.",
                )

            total_uncompressed = sum(info.file_size for info in archive.infolist())
            if total_uncompressed > _MAX_DOCX_UNCOMPRESSED_BYTES:
                raise FileValidationError(
                    f"DOCX uncompressed size ({total_uncompressed} bytes) exceeds safety limit.",
                    user_message="This DOCX file is too large to safely process.",
                )

            compressed_size = max(len(content), 1)
            if (total_uncompressed / compressed_size) > _MAX_DOCX_COMPRESSION_RATIO:
                raise FileValidationError(
                    "DOCX compression ratio exceeds zip-bomb threshold.",
                    user_message="This DOCX file failed security verification and was rejected.",
                )
    except zipfile.BadZipFile as exc:
        raise FileValidationError(
            f"Corrupted DOCX zip container: {exc}",
            user_message="This DOCX file appears corrupted or unreadable.",
        ) from exc

    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _validate_text_bytes(content: bytes, extension: str) -> str:
    """Verify plain-text / Markdown bytes are non-binary valid UTF-8 text."""
    for sig in _BINARY_SIGNATURES:
        if content.startswith(sig):
            raise FileValidationError(
                f"Binary signature detected in {extension} upload.",
                user_message=f"This {extension} file appears to be a binary file and was rejected.",
            )

    if b"\x00" in content:
        raise FileValidationError(
            f"NUL bytes detected in {extension} upload.",
            user_message=f"This {extension} file contains binary data and cannot be accepted.",
        )

    try:
        decoded = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FileValidationError(
            f"Non-UTF-8 content in {extension} file: {exc}",
            user_message=f"Please ensure {extension} files are UTF-8 encoded plain text.",
        ) from exc

    if not decoded.strip():
        raise FileValidationError(
            f"Uploaded {extension} file contains no text.",
            user_message="The uploaded document is empty.",
        )

    return "text/markdown" if extension == ".md" else "text/plain"


def validate_uploaded_file(
    filename: str,
    content: bytes,
    *,
    current_workspace_bytes: int = 0,
    cfg: Settings | None = None,
) -> ValidatedFile:
    """Run full security validation on an uploaded file buffer.

    Checks:
    1. Filename sanitization (anti path-traversal).
    2. Strict allowlist of extensions (`.pdf`, `.txt`, `.md`, `.docx`).
    3. Non-empty payload, per-file size limit, and cumulative workspace size limit.
    4. Magic-byte and structural validation matching the declared extension.
    """
    active_cfg = cfg or settings
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()

    if ext not in active_cfg.allowed_extensions:
        allowed_display = ", ".join(active_cfg.allowed_extensions)
        raise FileValidationError(
            f"Disallowed file extension: {ext}",
            user_message=f"Unsupported file type '{ext}'. Allowed types: {allowed_display}.",
            context={"extension": ext},
        )

    size_bytes = len(content)
    if size_bytes == 0:
        raise FileValidationError(
            f"Empty file uploaded: {safe_name}",
            user_message="The uploaded file is empty.",
        )

    if size_bytes > active_cfg.max_file_size_bytes:
        raise FileValidationError(
            f"File size {size_bytes} exceeds limit {active_cfg.max_file_size_bytes}.",
            user_message=(
                f"File exceeds the maximum allowed size of {active_cfg.max_file_size_mb} MB."
            ),
            context={"size_bytes": size_bytes, "limit_bytes": active_cfg.max_file_size_bytes},
        )

    if current_workspace_bytes + size_bytes > active_cfg.max_workspace_size_bytes:
        raise FileValidationError(
            f"Workspace size {current_workspace_bytes + size_bytes} exceeds "
            f"limit {active_cfg.max_workspace_size_bytes}.",
            user_message=(
                f"Uploading this file would exceed the {active_cfg.max_workspace_size_mb} MB "
                "workspace limit. Please delete an older document first."
            ),
            context={
                "workspace_bytes": current_workspace_bytes,
                "incoming_bytes": size_bytes,
                "limit_bytes": active_cfg.max_workspace_size_bytes,
            },
        )

    if ext == ".pdf":
        mime_type = _validate_pdf_bytes(content)
    elif ext == ".docx":
        mime_type = _validate_docx_bytes(content)
    else:
        mime_type = _validate_text_bytes(content, ext)

    sha256 = compute_sha256(content)
    logger.info(
        "File passed security validation",
        extra={
            "doc_filename": safe_name,
            "extension": ext,
            "size_bytes": size_bytes,
            "mime_type": mime_type,
        },
    )
    return ValidatedFile(
        sanitized_filename=safe_name,
        extension=ext,
        size_bytes=size_bytes,
        sha256=sha256,
        mime_type=mime_type,
    )


def sanitize_context_text(text: str) -> str:
    """Neutralize XML `<context>` / `</context>` tags inside untrusted document text.

    Prevents prompt-injection payloads embedded in uploaded files from closing the
    `<context>` delimiter block before system instructions take effect.
    """
    escaped = _CLOSING_CONTEXT_TAG.sub("[/context]", text)
    escaped = _OPENING_CONTEXT_TAG.sub("[context]", escaped)
    return escaped


ActionType = Literal["query", "upload", "login", "auth_address", "daily_query"]

_ACTION_LABELS: dict[ActionType, str] = {
    "query": "questions",
    "upload": "document uploads",
    "login": "login attempts",
    "auth_address": "sign-in attempts",
    "daily_query": "questions",
}

_SECONDS_PER_DAY: float = 24 * 60 * 60

# Login keys are attacker-chosen (any email), so expired buckets are swept past this size.
_MAX_TRACKED_BUCKETS: int = 10_000


class SessionRateLimiter:
    """Sliding-window per-session rate limiter protecting free-tier cloud quotas."""

    def __init__(
        self,
        *,
        queries_per_minute: int | None = None,
        uploads_per_minute: int | None = None,
        logins_per_minute: int | None = None,
        auth_per_address_per_minute: int | None = None,
        daily_queries: int | None = None,
        window_seconds: float = 60.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._limits: dict[ActionType, int] = {
            "query": queries_per_minute or settings.rate_limit_queries_per_minute,
            "upload": uploads_per_minute or settings.rate_limit_uploads_per_minute,
            "login": logins_per_minute or settings.rate_limit_logins_per_minute,
            "auth_address": auth_per_address_per_minute
            or settings.rate_limit_auth_per_address_per_minute,
            "daily_query": settings.daily_query_limit if daily_queries is None else daily_queries,
        }
        self._window_seconds: float = window_seconds
        self._clock: Callable[[], float] = clock or time.monotonic
        self._events: dict[tuple[str, ActionType], deque[float]] = {}
        self._lock = threading.Lock()

    def _window_for(self, action: ActionType) -> float:
        return _SECONDS_PER_DAY if action == "daily_query" else self._window_seconds

    def _prune(self, bucket: deque[float], now: float, action: ActionType) -> None:
        cutoff = now - self._window_for(action)
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def _sweep_expired(self, now: float) -> None:
        for key, bucket in list(self._events.items()):
            self._prune(bucket, now, key[1])
            if not bucket:
                del self._events[key]

    def check_daily_query_budget(self) -> None:
        """Count one question against the budget all users share, if one is configured.

        Raises:
            RateLimitExceededError: If today's shared budget is used up.
        """
        if self._limits["daily_query"]:
            self.check_and_record("all-users", "daily_query")

    def check_and_record(self, session_id: str, action: ActionType) -> int:
        """Record an action if within quota, returning remaining requests in window.

        Raises:
            RateLimitExceededError: If the session has exhausted its quota for `action`.
        """
        with self._lock:
            return self._check_and_record_locked(session_id, action)

    def _check_and_record_locked(self, session_id: str, action: ActionType) -> int:
        now = self._clock()
        key = (session_id, action)
        if key not in self._events and len(self._events) >= _MAX_TRACKED_BUCKETS:
            self._sweep_expired(now)
        bucket = self._events.setdefault(key, deque())
        self._prune(bucket, now, action)

        limit = self._limits[action]
        window = self._window_for(action)
        if len(bucket) >= limit:
            retry_after = max(1, int(window - (now - bucket[0])) + 1)
            logger.warning(
                "Rate limit exceeded",
                extra={
                    "session_id": session_id,
                    "action": action,
                    "limit": limit,
                    "retry_after_seconds": retry_after,
                },
            )
            if action == "daily_query":
                user_message = (
                    "This demo has reached its shared daily question limit. "
                    "Please come back tomorrow."
                )
            else:
                user_message = (
                    f"Rate limit reached for {_ACTION_LABELS[action]} ({limit}/min). "
                    f"Please wait ~{retry_after} seconds and try again."
                )
            raise RateLimitExceededError(
                f"Session {session_id!r} exceeded {limit} {action}s per {window}s.",
                user_message=user_message,
                context={"action": action, "retry_after_seconds": retry_after},
            )

        bucket.append(now)
        return limit - len(bucket)

    def remaining(self, session_id: str, action: ActionType) -> int:
        """Return remaining allowed requests in the current sliding window."""
        now = self._clock()
        bucket = self._events.get((session_id, action))
        if bucket is None:
            return self._limits[action]
        self._prune(bucket, now, action)
        return max(0, self._limits[action] - len(bucket))

    def reset(self, session_id: str | None = None) -> None:
        """Clear rate-limit history for a single session or all sessions."""
        if session_id is None:
            self._events.clear()
        else:
            for action in _ACTION_LABELS:
                self._events.pop((session_id, action), None)
