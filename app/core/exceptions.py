"""Custom exception hierarchy for DocTrace.

Every domain exception separates an internal technical detail message (for structured
server logs) from a safe, user-friendly `user_message` suitable for UI display,
preventing raw stack traces or sensitive secrets from leaking to end users.
"""

from __future__ import annotations

from typing import Any


class DocTraceError(Exception):
    """Base exception for all DocTrace application errors."""

    default_user_message: str = "An unexpected error occurred. Please try again."

    def __init__(
        self,
        message: str,
        *,
        user_message: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message: str = message
        self.user_message: str = user_message or self.default_user_message
        self.context: dict[str, Any] = context or {}


class ConfigurationError(DocTraceError):
    """Raised when required application configuration or secrets are missing/invalid."""

    default_user_message = (
        "DocTrace is not fully configured. Please verify your environment settings."
    )


class SecurityError(DocTraceError):
    """Base exception for security, validation, and guardrail violations."""

    default_user_message = "This action was blocked by DocTrace security controls."


class FileValidationError(SecurityError):
    """Raised when an uploaded file fails extension, MIME/magic-byte, size, or page checks."""

    default_user_message = (
        "The uploaded file could not be accepted. Please upload a valid PDF, DOCX, TXT, "
        "or Markdown file within size and page limits."
    )


class RateLimitExceededError(SecurityError):
    """Raised when a session exceeds its per-minute query or upload quota."""

    default_user_message = (
        "You have reached the temporary rate limit. Please wait a moment and try again."
    )


class AuthenticationError(SecurityError):
    """Raised on bad login credentials, or a missing/invalid/expired session."""

    default_user_message = "Please sign in to continue."


class DuplicateUserError(SecurityError):
    """Raised when signing up with an email that is already registered."""

    default_user_message = "An account with this email already exists."


class IngestionError(DocTraceError):
    """Raised when document parsing, chunking, or indexing fails."""

    default_user_message = (
        "We could not process this document. Please check that the file is readable and try again."
    )


class DuplicateDocumentError(IngestionError):
    """Raised when an uploaded file matches an already-indexed SHA-256 hash."""

    default_user_message = "This document has already been uploaded to your workspace."


class RetrievalError(DocTraceError):
    """Raised when dense search, BM25 lookup, RRF fusion, or ONNX reranking fails."""

    default_user_message = (
        "Unable to search your documents right now. Please retry your question."
    )


class GenerationError(DocTraceError):
    """Raised when the cloud LLM call fails or exhausts retries."""

    default_user_message = (
        "DocTrace could not reach the language model service right now. "
        "Please wait a moment and try again."
    )


class QuotaExhaustedError(GenerationError):
    """Raised when Google AI Studio free-tier RPM/RPD quota is exhausted."""

    default_user_message = (
        "The AI service is temporarily busy due to rate limits. "
        "Please wait a few seconds before sending your next question."
    )
