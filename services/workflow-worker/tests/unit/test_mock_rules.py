"""The mock of the required_documents rule: documents by customer type, nothing else answered."""

from __future__ import annotations

import pytest
from wf_engine.rules import NoRules
from wf_engine.state.models import OnboardingState

from app.rules import default_rules
from app.rules.mock import DOCUMENTS_BY_CUSTOMER_TYPE, MockRules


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


def test_every_other_rule_is_still_not_satisfied() -> None:
    assert MockRules().satisfied("credit_requirements", _state("gpo")) is False


def test_the_mode_picks_the_evaluator() -> None:
    assert isinstance(default_rules("mock"), MockRules)
    assert type(default_rules("off")) is NoRules
