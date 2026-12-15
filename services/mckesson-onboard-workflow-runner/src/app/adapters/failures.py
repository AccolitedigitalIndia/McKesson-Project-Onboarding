"""What the executor does with an error from a real system (ADR-0010 D4).

A connector raises the shared ``IntegrationError`` classes. The executor knows two kinds of
failure: one it tries again (any exception; a ``PermanentFailure`` excepted) and one it gives up on
at once (``PermanentFailure``). This maps one onto the other, so the executor never reads a vendor's
status code:

* ``RetryableError``: tried again later, by the outbox's backoff;
* ``OutcomeUnknownError`` or a timeout: tried again only if the operation is idempotent, else
  given up (the request may already have been acted on);
* every other class (refused request, rejected credentials, unreadable answer): given up.

The label (class and short code) is what is kept and shown. It never holds a value.
"""

from __future__ import annotations

from integration_core import IntegrationError, OutcomeUnknownError, RetryableError

from app.adapters.base import VendorUnavailable
from app.executor.base import VendorFailure

TIMEOUT_LABEL = "TimeoutError: operation_timeout"


def label_of(exc: IntegrationError) -> str:
    return f"{type(exc).__name__}: {exc.code}" if exc.code else type(exc).__name__


def to_executor_error(exc: IntegrationError, *, idempotent: bool) -> Exception:
    """The exception the executor should see for this integration error."""
    label = label_of(exc)
    if isinstance(exc, RetryableError):
        return VendorUnavailable(label)
    if isinstance(exc, OutcomeUnknownError):
        return VendorUnavailable(label) if idempotent else VendorFailure(label)
    return VendorFailure(label)


def timeout_error(*, idempotent: bool) -> Exception:
    """The call ran past the operation's timeout: the request may have been acted on."""
    return VendorUnavailable(TIMEOUT_LABEL) if idempotent else VendorFailure(TIMEOUT_LABEL)
