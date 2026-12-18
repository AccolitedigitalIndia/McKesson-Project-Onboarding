"""Helpers for the log contract: a scoped log context and a timed outbound call (MPL-1183)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import structlog

from mckesson_logging.contract import Category, Outcome


@contextmanager
def log_context(**fields: object) -> Iterator[None]:
    """Bind fields (``onboarding_id``, ``tenant_id``) to every log line written inside the block.

    For work that is not an HTTP request (a job, a scheduled event, an outbox row): there is no
    request middleware to bind them. The previous values come back when the block ends. ``None``
    values are skipped.
    """
    bound = {k: v for k, v in fields.items() if v is not None}
    with structlog.contextvars.bound_contextvars(**bound):
        yield


@contextmanager
def timed_call(
    logger: Any,
    event: str,
    *,
    target_system: str,
    retry_count: int = 0,
    will_retry: bool = False,
    **fields: object,
) -> Iterator[dict[str, object]]:
    """Log one call to an outside system: its outcome, duration and how often it was retried.

    ``with timed_call(log, "okta_user_fetched", target_system="okta", retry_count=n) as extra:``
    writes one line when the block ends. Put result details in ``extra`` (they go under
    ``attributes``). The exception is always re-raised, so the caller still handles it.

    - success: INFO, ``outcome=success``.
    - failure and ``will_retry``: WARNING, ``outcome=retry`` (processing can carry on).
    - failure, no retry left: ERROR, ``outcome=failure`` with the exception (it cannot go further).
    """
    extra: dict[str, object] = dict(fields)
    started = time.monotonic()
    common: dict[str, Any] = {
        "category": Category.INTEGRATION,
        "target_system": target_system,
        "retry_count": retry_count,
    }
    try:
        yield extra
    except Exception as exc:
        duration_ms = round((time.monotonic() - started) * 1000, 2)
        if will_retry:
            logger.warning(
                event,
                outcome=Outcome.RETRY,
                error_type=type(exc).__name__,
                duration_ms=duration_ms,
                **common,
                **extra,
            )
        else:
            logger.error(
                event,
                outcome=Outcome.FAILURE,
                error_type=type(exc).__name__,
                duration_ms=duration_ms,
                exc_info=True,
                **common,
                **extra,
            )
        raise
    logger.info(
        event,
        outcome=Outcome.SUCCESS,
        duration_ms=round((time.monotonic() - started) * 1000, 2),
        **common,
        **extra,
    )
