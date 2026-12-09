"""Shared structured logging for all Python deployables (ADR-0005)."""

from onboard_logging.access_denied import AccessDenied, register_access_denied_handler
from onboard_logging.config import (
    bind_request_context,
    clear_request_context,
    configure_logging,
    get_logger,
)
from onboard_logging.errors import (
    ACCESS_DENIED,
    CONTENT_UNAVAILABLE,
    ERROR_MESSAGES,
    INTERNAL_ERROR,
    error_envelope,
)
from onboard_logging.masking import REDACTED, mask_text, scrub
from onboard_logging.middleware import (
    REQUEST_ID_HEADER,
    CorrelationMiddleware,
    bind_user_context,
    correlation_headers,
)
from onboard_logging.telemetry import init_telemetry

__all__ = [
    "ACCESS_DENIED",
    "CONTENT_UNAVAILABLE",
    "ERROR_MESSAGES",
    "INTERNAL_ERROR",
    "REDACTED",
    "REQUEST_ID_HEADER",
    "AccessDenied",
    "CorrelationMiddleware",
    "bind_request_context",
    "bind_user_context",
    "clear_request_context",
    "configure_logging",
    "correlation_headers",
    "error_envelope",
    "get_logger",
    "init_telemetry",
    "mask_text",
    "register_access_denied_handler",
    "scrub",
]
