"""Structured logging configuration for the API.

Based on starter-framework #24. Provides:
- JSON-formatted structured logs via structlog
- Request-scoped context binding via contextvars
- LOG_LEVEL configuration from environment

Known H1 gap: _redact_sensitive operates on event-dict keys only.
Exception tracebacks are rendered to a single string via format_exc_info
and include local variable values. If an exception occurs in code with a
secret in scope (e.g., api_key = os.getenv("ANTHROPIC_API_KEY")), the
traceback text may contain the secret. Addressing this requires either a
traceback-aware scrubber or routing tracebacks to an error-tracking
service with dedicated PII handling (e.g., Sentry).
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any, cast

import structlog
from structlog.processors import CallsiteParameter, CallsiteParameterAdder
from structlog.stdlib import ProcessorFormatter

_SERVICE_NAME = os.getenv("SERVICE_NAME", "api")

_REDACT_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "client_secret",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "jwt",
        "bearer",
        "authorization",
        "cookie",
        "set_cookie",
        "x_api_key",
        "api_key",
        "anthropic_api_key",
        "credit_card",
        "ssn",
        "private_key",
    }
)


def _scrub(value: Any) -> Any:
    """Recursively replace values whose keys match _REDACT_KEYS."""
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if k.lower().replace("-", "_") in _REDACT_KEYS else _scrub(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub(item) for item in value)
    return value


def _redact_sensitive(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], _scrub(event_dict))


def _add_service(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    event_dict.setdefault("service", _SERVICE_NAME)
    return event_dict


def configure_logging(level: str | None = None) -> None:
    """Configure structlog with JSON output and contextvars support."""
    _LEVEL_ALIASES = {
        "debug": "DEBUG",
        "info": "INFO",
        "warn": "WARNING",
        "warning": "WARNING",
        "error": "ERROR",
        "critical": "CRITICAL",
        "fatal": "CRITICAL",
    }
    raw_level = (level or os.getenv("LOG_LEVEL") or "INFO").strip().lower()
    log_level = _LEVEL_ALIASES.get(raw_level, "INFO")
    numeric_level = getattr(logging, log_level, logging.INFO)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        _add_service,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        CallsiteParameterAdder(
            parameters=[
                CallsiteParameter.FILENAME,
                CallsiteParameter.LINENO,
                CallsiteParameter.FUNC_NAME,
            ]
        ),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        _redact_sensitive,
    ]

    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    use_json = os.getenv("LOG_FORMAT", "json").lower() == "json"
    formatter = ProcessorFormatter(
        processor=(
            structlog.processors.JSONRenderer()
            if use_json
            else structlog.dev.ConsoleRenderer(colors=True)
        ),
        foreign_pre_chain=shared_processors,
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(numeric_level)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a structlog logger."""
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))


def bind_request_context(**kwargs: Any) -> None:
    """Bind key/value pairs into the current request's log context."""
    structlog.contextvars.bind_contextvars(**kwargs)


def clear_request_context() -> None:
    """Clear the current request's log context. Call in a finally block."""
    structlog.contextvars.clear_contextvars()
