"""The error classes: which are retryable and which carry what."""

from __future__ import annotations

import pytest

from integration_core.errors import (
    AuthError,
    IntegrationError,
    OutcomeUnknownError,
    PermanentError,
    RetryableError,
    UnexpectedResponseError,
)


def test_only_a_retryable_error_says_retry() -> None:
    assert RetryableError.retryable is True
    for cls in (PermanentError, AuthError, UnexpectedResponseError, OutcomeUnknownError):
        assert cls.retryable is False


@pytest.mark.parametrize("cls", [AuthError, UnexpectedResponseError])
def test_auth_and_unexpected_response_are_permanent(cls: type[IntegrationError]) -> None:
    assert issubclass(cls, PermanentError)


def test_outcome_unknown_is_not_permanent() -> None:
    # it may be repeated for an idempotent operation, so it must not look like a dead end
    assert not issubclass(OutcomeUnknownError, PermanentError)


def test_every_class_is_an_integration_error() -> None:
    for cls in (
        RetryableError,
        PermanentError,
        AuthError,
        UnexpectedResponseError,
        OutcomeUnknownError,
    ):
        assert issubclass(cls, IntegrationError)


def test_fields_are_kept() -> None:
    err = RetryableError(
        "x",
        adapter="npi",
        operation="npi.lookup",
        status_code=503,
        code="http_503",
        request_id="abc",
        retry_after=2.0,
    )
    assert (err.adapter, err.operation, err.status_code) == ("npi", "npi.lookup", 503)
    assert (err.code, err.request_id, err.retry_after) == ("http_503", "abc", 2.0)
    assert str(err) == "x"
