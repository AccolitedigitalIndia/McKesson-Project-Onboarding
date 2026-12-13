"""Logging entry point for the API.

Implementation lives in the shared `mckesson-onboard-logging` package (ADR-0005); this module keeps
the
`from app.logging import get_logger` import path stable for existing call sites.
"""

from mckesson_logging import (
    bind_request_context,
    clear_request_context,
    configure_logging,
    get_logger,
)

__all__ = ["bind_request_context", "clear_request_context", "configure_logging", "get_logger"]
