"""The one set of errors every third-party integration raises (ADR-0011 D4).

A connector turns whatever a vendor says into one of these, so the runner decides what to do from
the class alone, never from a vendor's status code or message:

=====================  ==========================================  =============================
Class                  Meaning                                     The runner
=====================  ==========================================  =============================
``RetryableError``     a transient failure (5xx, 429, network)      retries with backoff
``PermanentError``     will never succeed (bad input, 4xx)          fails the call (a human task)
``AuthError``          credentials rejected                         fails the call, no retry
``UnexpectedResponse`` the vendor answered in a shape we can't read fails the call (a human task)
``OutcomeUnknown``     the vendor may have acted on the request     retries only if idempotent
=====================  ==========================================  =============================

"The vendor does not know the subject" is not an error. It is a normal answer (``not_found``) that a
connector returns as a result.

Messages and fields hold ids, codes and status numbers only. Never put a request or response value
in them: they end up in logs, and the values are personal data (ADR-0005).
"""

from __future__ import annotations

from typing import ClassVar


class IntegrationError(Exception):
    """Base of every error a connector or the transport raises."""

    # True when trying the same call again later can succeed. ``OutcomeUnknownError`` is False
    # here on purpose: whether it may be repeated depends on the operation, not on the error.
    retryable: ClassVar[bool] = False

    def __init__(
        self,
        message: str,
        *,
        adapter: str | None = None,
        operation: str | None = None,
        status_code: int | None = None,
        code: str | None = None,
        request_id: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.adapter = adapter
        self.operation = operation
        self.status_code = status_code
        # a short machine-readable reason ("connect_failed", "http_503"), not the vendor's text
        self.code = code
        # the vendor's own request id, when it gives one: the value its support asks for
        self.request_id = request_id
        # seconds the vendor asked us to wait, if it said
        self.retry_after = retry_after


class RetryableError(IntegrationError):
    """A transient failure: the vendor could not be reached or answered 5xx or 429."""

    retryable = True


class PermanentError(IntegrationError):
    """The vendor refused the request for a reason that repeating it cannot change."""


class AuthError(PermanentError):
    """The credentials are missing, wrong or expired (401, 403). Fix the secret; do not retry."""


class UnexpectedResponseError(PermanentError):
    """The vendor answered, but not in a shape the connector can read (a changed contract).

    Carry field *names* only in the message, never values (ADR-0011 D14).
    """


class OutcomeUnknownError(IntegrationError):
    """The request may have been processed, and the call must not be repeated blindly.

    Raised for an operation that is not idempotent when the answer was lost (a read timeout, a 5xx).
    The runner turns it into a human task instead of sending the request a second time.
    """
