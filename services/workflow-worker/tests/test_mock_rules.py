"""The mock of the required_documents rule: documents by customer type, nothing else answered."""

from __future__ import annotations

import pytest
from workflow_engine.rules import NoRules
from workflow_engine.state.models import DocumentState, OnboardingState

from app.rules import default_rules
from app.rules.mock import ALWAYS_YES, DOCUMENTS_BY_CUSTOMER_TYPE, MockRules


def _state(customer_type: str | None) -> OnboardingState:
    return OnboardingState(attributes={"customer_type": customer_type} if customer_type else {})


@pytest.mark.parametrize("customer_type", sorted(DOCUMENTS_BY_CUSTOMER_TYPE))
def test_every_customer_type_is_asked_for_documents(customer_type: str) -> None:
    docs = MockRules.required_documents(customer_type)
    assert docs and "w_9" in docs and "state_license_copy" in docs
    assert MockRules().satisfied("required_documents", _state(customer_type)) is True


def test_an_unknown_customer_type_is_asked_for_nothing() -> None:
    assert MockRules.required_documents("pilot") == ()
    assert MockRules().satisfied("required_documents", _state("pilot")) is False
    assert MockRules().satisfied("required_documents", _state(None)) is False


def _with(customer_type: str, **docs: DocumentState) -> OnboardingState:
    return OnboardingState(attributes={"customer_type": customer_type}, documents=docs)


VERIFIED = DocumentState(scan_status="clean", validation_status="passed", version_no=1)


def test_intake_is_satisfied_when_every_required_document_is_verified() -> None:
    docs = {key: VERIFIED for key in MockRules.required_documents("gpo")}
    assert MockRules().satisfied("intake_requirements", _with("gpo", **docs)) is True


def test_a_document_resolved_by_a_person_counts_as_verified() -> None:
    resolved = DocumentState(scan_status="clean", validation_status="resolved", version_no=1)
    docs = {key: resolved for key in MockRules.required_documents("gpo")}
    assert MockRules().satisfied("intake_requirements", _with("gpo", **docs)) is True


def test_intake_is_not_satisfied_while_a_document_is_missing_or_unverified() -> None:
    needed = MockRules.required_documents("independent_pharmacy")
    assert MockRules().satisfied("intake_requirements", _with("independent_pharmacy")) is False
    for state in (
        DocumentState(scan_status=None),  # uploaded, the scan not back
        DocumentState(scan_status="infected"),
        DocumentState(scan_status="clean", validation_status="pending"),
        DocumentState(scan_status="clean", validation_status="discrepancy"),  # check failed
    ):
        docs = {key: VERIFIED for key in needed}
        docs[needed[0]] = state
        assert MockRules().satisfied("intake_requirements", _with("x", **docs)) is False
        assert (
            MockRules().satisfied("intake_requirements", _with("independent_pharmacy", **docs))
            is False
        )


def test_intake_is_not_satisfied_for_an_unknown_customer_type() -> None:
    assert MockRules().satisfied("intake_requirements", _state("pilot")) is False
    assert MockRules().satisfied("intake_requirements", _state(None)) is False


@pytest.mark.parametrize("rule", sorted(ALWAYS_YES))
def test_the_rules_answered_yes_are_satisfied_for_every_customer(rule: str) -> None:
    for customer_type in (*DOCUMENTS_BY_CUSTOMER_TYPE, None):
        assert MockRules().satisfied(rule, _state(customer_type)) is True


def test_gpo_enrollment_is_always_required() -> None:
    assert MockRules().satisfied("gpo_enrollment_needed", _state("independent_pharmacy")) is True


def test_every_other_rule_is_still_not_satisfied() -> None:
    assert MockRules().satisfied("sla_due_date", _state("gpo")) is False
    assert MockRules().satisfied("intake_account_structure", _state("gpo")) is False


def test_the_mode_picks_the_evaluator() -> None:
    assert isinstance(default_rules("mock"), MockRules)
    assert type(default_rules("off")) is NoRules
