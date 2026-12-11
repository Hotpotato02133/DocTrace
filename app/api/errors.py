"""Maps the DocTrace domain exception hierarchy to safe HTTP JSON responses.

Every handler returns `ErrorResponse(detail=exc.user_message)` — never the internal
`message`, `context`, or a stack trace — so uploaded-file contents, prompts, or
infrastructure details can never leak to a client.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.schemas import ErrorResponse
from app.core.exceptions import (
    AuthenticationError,
    ConfigurationError,
    DocTraceError,
    DuplicateDocumentError,
    DuplicateUserError,
    FileValidationError,
    GenerationError,
    QuotaExhaustedError,
    RateLimitExceededError,
    RetrievalError,
)
from app.core.logging_config import get_logger

logger = get_logger("api.errors")


def _error_response(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=ErrorResponse(detail=detail).model_dump())


def register_exception_handlers(app: FastAPI) -> None:
    """Register most-specific-first handlers for the `DocTraceError` hierarchy."""

    @app.exception_handler(FileValidationError)
    async def _handle_file_validation(request: Request, exc: FileValidationError) -> JSONResponse:
        return _error_response(400, exc.user_message)

    @app.exception_handler(AuthenticationError)
    async def _handle_authentication(request: Request, exc: AuthenticationError) -> JSONResponse:
        return _error_response(401, exc.user_message)

    @app.exception_handler(DuplicateUserError)
    async def _handle_duplicate_user(request: Request, exc: DuplicateUserError) -> JSONResponse:
        return _error_response(409, exc.user_message)

    @app.exception_handler(DuplicateDocumentError)
    async def _handle_duplicate(request: Request, exc: DuplicateDocumentError) -> JSONResponse:
        return _error_response(409, exc.user_message)

    @app.exception_handler(RateLimitExceededError)
    async def _handle_rate_limit(request: Request, exc: RateLimitExceededError) -> JSONResponse:
        return _error_response(429, exc.user_message)

    @app.exception_handler(QuotaExhaustedError)
    async def _handle_quota_exhausted(request: Request, exc: QuotaExhaustedError) -> JSONResponse:
        return _error_response(503, exc.user_message)

    @app.exception_handler(GenerationError)
    async def _handle_generation(request: Request, exc: GenerationError) -> JSONResponse:
        return _error_response(502, exc.user_message)

    @app.exception_handler(RetrievalError)
    async def _handle_retrieval(request: Request, exc: RetrievalError) -> JSONResponse:
        return _error_response(502, exc.user_message)

    @app.exception_handler(ConfigurationError)
    async def _handle_configuration(request: Request, exc: ConfigurationError) -> JSONResponse:
        logger.error("Configuration error surfaced to a request", extra={"error": exc.message})
        return _error_response(500, exc.user_message)

    @app.exception_handler(DocTraceError)
    async def _handle_doctrace_error(request: Request, exc: DocTraceError) -> JSONResponse:
        logger.error(
            "Unhandled DocTraceError subtype",
            extra={"error_type": type(exc).__name__, "error": exc.message},
        )
        return _error_response(500, exc.user_message)

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Unexpected exception",
            extra={"error_type": type(exc).__name__},
            exc_info=exc,
        )
        return _error_response(500, "An unexpected error occurred. Please try again.")
