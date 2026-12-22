"""Shared structured logging for all Python deployables (ADR-0005)."""

from mckesson_logging.access_denied import AccessDenied, register_access_denied_handler
from mckesson_logging.calls import log_context, timed_call
from mckesson_logging.config import (
    bind_request_context,
    clear_request_context,
    configure_logging,
    get_logger,
)
from mckesson_logging.contract import (
    ENVELOPE_FIELDS,
    LOG_SCHEMA_VERSION,
    ActorType,
    Category,
    Outcome,
    reserve_identity_fields,
)
from mckesson_logging.errors import (
    ACCESS_DENIED,
    CONTENT_UNAVAILABLE,
    ERROR_MESSAGES,
    INTERNAL_ERROR,
    error_envelope,
)
from mckesson_logging.masking import REDACTED, mask_text, scrub
from mckesson_logging.middleware import (
    REQUEST_ID_HEADER,
    CorrelationMiddleware,
    bind_user_context,
    correlation_headers,
)
from mckesson_logging.telemetry import init_telemetry

__all__ = [
    "ACCESS_DENIED",
    "CONTENT_UNAVAILABLE",
    "ENVELOPE_FIELDS",
    "ERROR_MESSAGES",
    "INTERNAL_ERROR",
    "LOG_SCHEMA_VERSION",
    "REDACTED",
    "REQUEST_ID_HEADER",
    "AccessDenied",
    "ActorType",
    "Category",
    "CorrelationMiddleware",
    "Outcome",
    "bind_request_context",
    "bind_user_context",
    "clear_request_context",
    "configure_logging",
    "correlation_headers",
    "error_envelope",
    "get_logger",
    "init_telemetry",
    "log_context",
    "mask_text",
    "register_access_denied_handler",
    "reserve_identity_fields",
    "scrub",
    "timed_call",
]
