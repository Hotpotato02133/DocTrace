"""Structured JSON logging configuration with automatic secret redaction.

Produces machine-parseable JSON log lines capturing timestamps, log levels,
module names, latency, and retrieval metadata while scrubbing API keys and
blocking sensitive document bodies from logs.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from app.config import settings

# Patterns for secrets that must never appear in logs (e.g., Google AI Studio API keys)
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:AIza|AQ\.)[0-9A-Za-z_.\-]{20,}"),
    re.compile(r"(?i)(api[_-]?key|authorization|bearer|token)\s*[:=]\s*['\"]?([^\s,'\"\}]+)"),
)

# Extra field keys that may carry sensitive raw user text or secrets
_REDACTED_EXTRA_KEYS: frozenset[str] = frozenset(
    {
        "api_key",
        "gemini_api_key",
        "authorization",
        "token",
        "secret",
        "document_text",
        "chunk_text",
        "raw_text",
    }
)

_STANDARD_LOG_RECORD_ATTRS: frozenset[str] = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)


def redact_secrets(text: str) -> str:
    """Scrub known API key and bearer token patterns from a log string."""
    redacted = text
    redacted = _SECRET_PATTERNS[0].sub("[REDACTED_API_KEY]", redacted)
    redacted = _SECRET_PATTERNS[1].sub(r"\1=[REDACTED]", redacted)
    return redacted


class JSONFormatter(logging.Formatter):
    """Formats Python log records as single-line JSON objects with secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.fromtimestamp(record.created, tz=UTC).isoformat()
        raw_message = record.getMessage()

        payload: dict[str, Any] = {
            "timestamp": timestamp,
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(raw_message),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }

        # Attach structured extra fields (redacting any sensitive keys)
        extras: dict[str, Any] = {}
        for key, value in record.__dict__.items():
            if key in _STANDARD_LOG_RECORD_ATTRS or key.startswith("_"):
                continue
            if key.lower() in _REDACTED_EXTRA_KEYS:
                extras[key] = "[REDACTED]"
            elif isinstance(value, str):
                extras[key] = redact_secrets(value)
            else:
                extras[key] = value

        if extras:
            payload["extra"] = extras

        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))

        return json.dumps(payload, default=str, ensure_ascii=False)


def setup_logging(level: str | None = None) -> logging.Logger:
    """Configure root structured JSON logging for DocTrace.

    Idempotent: replaces existing root handlers so repeated calls (e.g. across
    test runs or a reloading dev server) do not produce duplicate log entries.
    """
    resolved_level_name = (level or settings.log_level).upper()
    resolved_level = getattr(logging, resolved_level_name, logging.INFO)

    root_logger = logging.getLogger()
    if (
        len(root_logger.handlers) == 1
        and isinstance(root_logger.handlers[0], logging.StreamHandler)
        and isinstance(root_logger.handlers[0].formatter, JSONFormatter)
    ):
        root_logger.handlers[0].setLevel(resolved_level)
        root_logger.setLevel(resolved_level)
    else:
        handler = logging.StreamHandler(stream=sys.stdout)
        handler.setFormatter(JSONFormatter())
        handler.setLevel(resolved_level)
        root_logger.handlers.clear()
        root_logger.addHandler(handler)
        root_logger.setLevel(resolved_level)

    # Quiet noisy third-party loggers in normal operation
    for noisy_logger in ("httpx", "httpcore", "urllib3", "chromadb", "onnxruntime"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)

    app_logger = logging.getLogger("doctrace")
    app_logger.setLevel(resolved_level)
    return app_logger


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger under `doctrace.*`."""
    if name.startswith("doctrace"):
        return logging.getLogger(name)
    return logging.getLogger(f"doctrace.{name}")
