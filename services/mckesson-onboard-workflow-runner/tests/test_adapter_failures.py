"""How an error from a real system becomes what the executor acts on (ADR-0011 D4)."""

from __future__ import annotations

import pytest
from integration_core import (
    AuthError,
    IntegrationError,
    OutcomeUnknownError,
    PermanentError,
    RetryableError,
    UnexpectedResponseError,
)

from app.adapters.base import AdapterError, VendorUnavailable
from app.adapters.failures import TIMEOUT_LABEL, timeout_error, to_executor_error
from app.executor.base import PermanentFailure, VendorFailure


def test_a_transient_error_is_tried_again_whatever_the_operation() -> None:
    for idempotent in (True, False):
        error = to_executor_error(RetryableError("x", code="http_503"), idempotent=idempotent)
        assert isinstance(error, VendorUnavailable) and isinstance(error, AdapterError)
        assert error.label == "RetryableError: http_503"


def test_a_lost_answer_is_tried_again_only_when_the_operation_is_idempotent() -> None:
    lost = OutcomeUnknownError("x", code="http_503")
    again = to_executor_error(lost, idempotent=True)
    assert isinstance(again, VendorUnavailable)
    given_up = to_executor_error(lost, idempotent=False)
    assert isinstance(given_up, VendorFailure) and given_up.label == "OutcomeUnknownError: http_503"


@pytest.mark.parametrize("cls", [PermanentError, AuthError, UnexpectedResponseError])
def test_a_refusal_is_given_up_at_once(cls: type[IntegrationError]) -> None:
    error = to_executor_error(cls("x", code="refused"), idempotent=True)
    assert isinstance(error, VendorFailure) and isinstance(error, PermanentFailure)
    assert error.label == f"{cls.__name__}: refused"


def test_an_error_without_a_code_is_labelled_by_its_class() -> None:
    error = to_executor_error(PermanentError("x"), idempotent=True)
    assert isinstance(error, VendorFailure) and error.label == "PermanentError"


def test_a_timeout_follows_the_same_rule_as_a_lost_answer() -> None:
    assert isinstance(timeout_error(idempotent=True), VendorUnavailable)
    given_up = timeout_error(idempotent=False)
    assert isinstance(given_up, VendorFailure) and given_up.label == TIMEOUT_LABEL


def test_the_label_is_what_the_executor_keeps_as_the_reason() -> None:
    # outbox.execute_one stores getattr(exc, "label", None) or the exception type
    assert VendorFailure("PermanentError: refused").label == "PermanentError: refused"
    assert VendorUnavailable("RetryableError: http_503").label
    assert not hasattr(AdapterError("simulated outage"), "label")


def test_the_label_never_carries_the_message() -> None:
    secret = RetryableError("dr.patel@example.com", code="http_503")
    assert "patel" not in to_executor_error(secret, idempotent=True).args[0]
