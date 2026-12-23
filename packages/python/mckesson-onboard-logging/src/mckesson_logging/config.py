"""structlog configuration shared by every Python deployable (ADR-0005).

JSON to stdout (12-factor), plus a JSON-lines file in a repo checkout (see ``log_file_path``).
Request context via contextvars, PII masking as the last processor.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any, cast

import structlog
from opentelemetry import trace
from structlog.processors import CallsiteParameter, CallsiteParameterAdder
from structlog.stdlib import ProcessorFormatter

from mckesson_logging.contract import (
    reserve_identity_fields,
    resolve_explicit_aliases,
    shape_contract,
)
from mckesson_logging.masking import redact_sensitive

_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")

_LEVEL_ALIASES = {
    "debug": "DEBUG",
    "info": "INFO",
    "warn": "WARNING",
    "warning": "WARNING",
    "error": "ERROR",
    "critical": "CRITICAL",
    "fatal": "CRITICAL",
}


def _add_static_fields(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    event_dict.setdefault("service", os.getenv("SERVICE_NAME", "api"))
    event_dict.setdefault("env", os.getenv("ENVIRONMENT", "unknown"))
    event_dict.setdefault("version", os.getenv("APP_VERSION", "0.1.0"))
    return event_dict


def _add_trace_context(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """Add trace_id / span_id from the active OpenTelemetry span (no-op when none)."""
    ctx = trace.get_current_span().get_span_context()
    if ctx.is_valid:
        event_dict.setdefault("trace_id", format(ctx.trace_id, "032x"))
        event_dict["span_id"] = format(ctx.span_id, "016x")
    return event_dict


LOG_FILE_NAME = "onboard_logs.txt"
_FALSE_VALUES = {"false", "0", "no", "off"}


def _repo_root() -> Path | None:
    """The repo checkout this package lives in, or None (e.g. inside a container image)."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "pnpm-workspace.yaml").is_file():
            return parent
    return None


def log_file_path() -> Path | None:
    """Where backend logs are written, or None when file logging is off.

    On by default when running from a repo checkout: ``<repo root>/logs/onboard_logs.txt``. In a
    container image there is no repo root, so logging stays stdout-only. ``LOG_DIR`` picks another
    directory; ``LOG_TO_FILE=false`` turns file logging off (the test suites do this).
    """
    if os.getenv("LOG_TO_FILE", "true").strip().lower() in _FALSE_VALUES:
        return None
    configured = os.getenv("LOG_DIR", "").strip()
    if configured:
        directory = Path(configured).expanduser()
    else:
        root = _repo_root()
        if root is None:
            return None
        directory = root / "logs"
    return directory / LOG_FILE_NAME


_EXTRA_FIELDS = frozenset({"case_uid", "action_id", "scheduled_event_id"})


def _file_handler(shared_processors: list[Any]) -> logging.Handler | None:
    """JSON-lines file handler (always JSON, even when the terminal uses the console renderer).

    A plain append handler, not a rotating one: bff-customer and bff-internal share the file, and
    rotating a file that another process has open fails on Windows. The ``service`` field tells the
    two apart. The file grows until you delete it; ``logs/`` is git-ignored.
    """
    path = log_file_path()
    if path is None:
        return None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(path, mode="a", encoding="utf-8", delay=True)
    except OSError as exc:
        sys.stderr.write(f"mckesson_logging: file logging disabled, cannot use {path}: {exc}\n")
        return None
    handler.setFormatter(
        ProcessorFormatter(
            processor=structlog.processors.JSONRenderer(),
            foreign_pre_chain=shared_processors,
        )
    )
    return handler


def configure_logging(level: str | None = None) -> None:
    """Configure structlog with JSON output. Level from arg, else ``LOG_LEVEL``, else INFO.

    ``SERVICE_NAME``, ``ENVIRONMENT`` and ``APP_VERSION`` populate the ``service``, ``env`` and
    ``version`` fields. ``LOG_FORMAT=console`` switches to a human-readable renderer for local dev.
    """
    raw_level = (level or os.getenv("LOG_LEVEL") or "INFO").strip().lower()
    log_level = _LEVEL_ALIASES.get(raw_level, "INFO")
    numeric_level = getattr(logging, log_level, logging.INFO)

    shared_processors: list[Any] = [
        reserve_identity_fields,  # a caller's service=/filename= is data, not the envelope
        resolve_explicit_aliases,  # before the context is merged: sees only the call's fields
        structlog.contextvars.merge_contextvars,
        _add_static_fields,
        _add_trace_context,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        # ids passed as `extra=` by a stdlib logger (the Temporal workflow logger): only these, so a
        # library's own extras (uvicorn's color_message) do not appear
        structlog.stdlib.ExtraAdder(allow=_EXTRA_FIELDS),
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
        shape_contract,  # the log contract; before masking, so attributes are masked too
        redact_sensitive,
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
    for old in root.handlers:
        if isinstance(old, logging.FileHandler):
            old.close()  # reconfiguring (tests, reload) must not leak the previous file handle
    root.handlers = [handler]
    file_handler = _file_handler(shared_processors)
    if file_handler is not None:
        root.addHandler(file_handler)
    root.setLevel(numeric_level)

    # uvicorn installs its own plain-text handlers (propagate=False) before the app is imported, so
    # its startup/shutdown/error/access lines would bypass JSON formatting, masking and request
    # context. Drop them and let those loggers flow through the root handler.
    for name in _UVICORN_LOGGERS:
        uvicorn_logger = logging.getLogger(name)
        access_disabled = (
            name == "uvicorn.access"
            and not uvicorn_logger.handlers
            and not uvicorn_logger.propagate
        )
        if access_disabled:
            # `--no-access-log`: uvicorn decides per connection via hasHandlers(), so attaching this
            # logger to the root handler would silently turn access logging back on. Leave it off.
            continue
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a structlog logger. Use ``get_logger(__name__)`` at module level."""
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))


def bind_request_context(**kwargs: Any) -> None:
    """Bind key/value pairs into the current request's log context."""
    structlog.contextvars.bind_contextvars(**kwargs)


def clear_request_context() -> None:
    """Clear the current request's log context."""
    structlog.contextvars.clear_contextvars()
