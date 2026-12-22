"""Helpers for the log contract: a scoped log context and a timed outbound call (MPL-1183)."""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import structlog

from mckesson_logging.contract import Category, Outcome

_failure_reported = False  # one stderr line per process when a log call from here fails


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


def _report_failure_once(exc: Exception) -> None:
    """Say once on stderr that a log call failed: the exception type only, never its message."""
    global _failure_reported
    if _failure_reported:
        return
    _failure_reported = True
    try:
        sys.stderr.write(
            f"mckesson_logging: a log call failed ({type(exc).__name__}); "
            "further failures are not reported\n"
        )
    except Exception:  # stderr closed or broken: nothing left to do
        pass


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
    - cancelled (``asyncio.CancelledError`` and other non-``Exception`` errors, not
      ``KeyboardInterrupt``/``SystemExit``): WARNING, ``outcome=failure``, ``error_type``.

    The helper's own keys (``outcome``, ``duration_ms``, ``error_type``, ``category``,
    ``retry_count``, ``target_system``, ``exc_info``) win over the same names in ``extra``.
    """
    extra: dict[str, object] = dict(fields)
    started = time.monotonic()

    def write(level: str, **own: Any) -> None:
        # One dict, the helper's keys last: a caller's ``outcome`` or ``retry_count`` in ``fields``
        # or in ``extra`` cannot clash with them (a clash would be a TypeError that hides the real
        # exception), it is overridden.
        entry = {
            **extra,
            "category": Category.INTEGRATION,
            "target_system": target_system,
            "retry_count": retry_count,
            "duration_ms": round((time.monotonic() - started) * 1000, 2),
            **own,
        }
        # the helper owns ``exc_info`` on every path: a caller's value never reaches the logger
        entry.pop("exc_info", None)
        if "exc_info" in own:
            entry["exc_info"] = own["exc_info"]
        if "event" in entry:  # the log call takes the event positionally; keep the value
            entry["call_event"] = entry.pop("event")
        try:
            getattr(logger, level)(event, **entry)
        except Exception as exc:  # a logging failure must never replace the caller's exception
            _report_failure_once(exc)

    try:
        yield extra
    except Exception as exc:
        if will_retry:
            write("warning", outcome=Outcome.RETRY, error_type=type(exc).__name__)
        else:
            write("error", outcome=Outcome.FAILURE, error_type=type(exc).__name__, exc_info=True)
        raise
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as exc:  # a cancelled call (asyncio.CancelledError): leave a line
        write("warning", outcome=Outcome.FAILURE, error_type=type(exc).__name__)
        raise
    write("info", outcome=Outcome.SUCCESS)
