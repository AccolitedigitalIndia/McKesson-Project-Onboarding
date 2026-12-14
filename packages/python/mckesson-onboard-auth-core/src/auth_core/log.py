"""Logging for auth-core: re-exported from the shared `mckesson-onboard-logging` package (ADR-0005).

There is one logging implementation. auth-core keeps this module so its own imports
(`from auth_core.log import get_logger`) stay stable.
"""

from __future__ import annotations

from mckesson_logging import (
    bind_request_context,
    clear_request_context,
    configure_logging,
    get_logger,
)

__all__ = ["bind_request_context", "clear_request_context", "configure_logging", "get_logger"]
