"""Structured logging for the API: re-exported from the shared auth_core package."""

from __future__ import annotations

from auth_core.log import (
    bind_request_context,
    clear_request_context,
    configure_logging,
    get_logger,
)

__all__ = ["bind_request_context", "clear_request_context", "configure_logging", "get_logger"]
