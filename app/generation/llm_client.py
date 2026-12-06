"""Google Gemini API client (`google-genai`) with streaming and `tenacity` backoff.

Handles transient `429 Too Many Requests` / `503 Service Unavailable` errors cleanly
using exponential backoff with jitter and translates SDK failures into safe,
user-friendly DocTrace domain exceptions (Blueprint §6.3 & Directive #5).
"""

from __future__ import annotations

import time
from functools import lru_cache
from typing import Iterator, Protocol

from google import genai
from google.genai import errors, types
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from app.config import Settings, settings
from app.core.exceptions import (
    ConfigurationError,
    GenerationError,
    QuotaExhaustedError,
)
from app.core.logging_config import get_logger

logger = get_logger("generation.llm_client")

_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})
_RETRYABLE_STATUS_NAMES: frozenset[str] = frozenset(
    {"RESOURCE_EXHAUSTED", "UNAVAILABLE", "INTERNAL", "DEADLINE_EXCEEDED"}
)


class LLMProvider(Protocol):
    """Protocol implemented by LLM clients (enables deterministic test fakes)."""

    def generate(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        """Generate a complete response string."""
        ...

    def generate_stream(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> Iterator[str]:
        """Yield response text deltas as they stream from the model."""
        ...


def _extract_status_code(exc: BaseException) -> int | None:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    return None


def _is_quota_error(exc: BaseException) -> bool:
    code = _extract_status_code(exc)
    status = str(getattr(exc, "status", "") or "").upper()
    return code == 429 or "RESOURCE_EXHAUSTED" in status


def _is_retryable_exception(exc: BaseException) -> bool:
    """Return True for transient Gemini rate-limit (429) or server (5xx) errors."""
    if isinstance(exc, errors.APIError):
        code = _extract_status_code(exc)
        status = str(getattr(exc, "status", "") or "").upper()
        return (code in _RETRYABLE_STATUS_CODES) or any(
            name in status for name in _RETRYABLE_STATUS_NAMES
        )
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    return False


def _log_retry_attempt(retry_state: RetryCallState) -> None:
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    code = _extract_status_code(exc) if exc else None
    logger.warning(
        "Retrying Gemini API call after transient error",
        extra={
            "attempt": retry_state.attempt_number,
            "status_code": code,
            "error_type": type(exc).__name__ if exc else None,
        },
    )


class GeminiClient:
    """Resilient Google Gemini API wrapper with streaming and exponential backoff."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        cfg: Settings | None = None,
        max_retries: int = 4,
        retry_initial_wait: float = 1.0,
        retry_max_wait: float = 16.0,
        client: genai.Client | None = None,
    ) -> None:
        self.cfg: Settings = cfg or settings
        self.model: str = model or self.cfg.gemini_model
        self._explicit_api_key: str | None = api_key
        self._max_retries: int = max(1, max_retries)
        self._retry_initial_wait: float = retry_initial_wait
        self._retry_max_wait: float = retry_max_wait
        self._client: genai.Client | None = client

    def _get_client(self) -> genai.Client:
        if self._client is not None:
            return self._client

        resolved_key = self._explicit_api_key
        if not resolved_key and self.cfg.has_gemini_api_key and self.cfg.gemini_api_key:
            resolved_key = self.cfg.gemini_api_key.get_secret_value()

        if not resolved_key:
            raise ConfigurationError(
                "GEMINI_API_KEY is missing or unset.",
                user_message=(
                    "Google Gemini API key is not configured. "
                    "Please add GEMINI_API_KEY to your .env file or Space Secrets."
                ),
            )

        self._client = genai.Client(api_key=resolved_key)
        return self._client

    def _build_config(
        self,
        *,
        system_instruction: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
    ) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature if temperature is not None else self.cfg.gemini_temperature,
            max_output_tokens=(
                max_output_tokens
                if max_output_tokens is not None
                else self.cfg.gemini_max_output_tokens
            ),
        )

    def _retrying(self) -> Retrying:
        return Retrying(
            stop=stop_after_attempt(self._max_retries),
            wait=wait_exponential_jitter(
                initial=self._retry_initial_wait,
                max=self._retry_max_wait,
            ),
            retry=retry_if_exception(_is_retryable_exception),
            before_sleep=_log_retry_attempt,
            reraise=True,
        )

    def _translate_exception(self, exc: Exception, *, operation: str) -> GenerationError:
        code = _extract_status_code(exc)
        logger.error(
            "Gemini API request failed",
            extra={
                "operation": operation,
                "model": self.model,
                "status_code": code,
                "error_type": type(exc).__name__,
            },
        )
        if _is_quota_error(exc):
            return QuotaExhaustedError(
                f"Gemini API quota exhausted ({code}) during {operation}.",
                context={"status_code": code, "model": self.model},
            )
        return GenerationError(
            f"Gemini API error ({type(exc).__name__}) during {operation}: {exc}",
            context={"status_code": code, "model": self.model},
        )

    def generate(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        """Generate a complete grounded response with automatic retry/backoff."""
        client = self._get_client()
        config = self._build_config(
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )

        start = time.perf_counter()
        try:
            response = None
            for attempt in self._retrying():
                with attempt:
                    response = client.models.generate_content(
                        model=self.model,
                        contents=prompt,
                        config=config,
                    )
        except ConfigurationError:
            raise
        except Exception as exc:
            raise self._translate_exception(exc, operation="generate") from exc

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        text = (getattr(response, "text", None) or "").strip()
        logger.info(
            "Gemini generation completed",
            extra={
                "model": self.model,
                "output_chars": len(text),
                "latency_ms": elapsed_ms,
            },
        )
        return text

    def generate_stream(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> Iterator[str]:
        """Stream response text chunks from Gemini with automatic startup retry/backoff."""
        client = self._get_client()
        config = self._build_config(
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )

        start = time.perf_counter()
        emitted_any = False
        total_chars = 0

        try:
            for attempt in self._retrying():
                with attempt:
                    stream = client.models.generate_content_stream(
                        model=self.model,
                        contents=prompt,
                        config=config,
                    )
                    for chunk in stream:
                        delta = getattr(chunk, "text", None)
                        if delta:
                            emitted_any = True
                            total_chars += len(delta)
                            yield delta
                    break
        except ConfigurationError:
            raise
        except Exception as exc:
            # If we already streamed partial tokens, surface a clean GenerationError
            if emitted_any:
                logger.error(
                    "Gemini stream interrupted mid-response",
                    extra={"model": self.model, "emitted_chars": total_chars},
                )
            raise self._translate_exception(exc, operation="generate_stream") from exc

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info(
            "Gemini streaming generation completed",
            extra={
                "model": self.model,
                "output_chars": total_chars,
                "latency_ms": elapsed_ms,
            },
        )


@lru_cache(maxsize=1)
def get_gemini_client() -> GeminiClient:
    """Return the process-wide singleton `GeminiClient`."""
    return GeminiClient()
