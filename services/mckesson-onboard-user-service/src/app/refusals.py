"""One line for every request the service refuses before it reads anything (ADR-0005)."""

from __future__ import annotations

from mckesson_logging import get_logger

log = get_logger(__name__)


def log_refused(route: str, reason: str) -> None:
    """``request_refused``: which route and why; never the input (it may hold ids or names)."""
    log.warning("request_refused", route=route, reason=reason)
