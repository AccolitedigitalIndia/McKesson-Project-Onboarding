"""A child site uses its own HIN, else the customer's."""

from __future__ import annotations

from workflow_engine.state.models import OnboardingState


def state(**kwargs: object) -> OnboardingState:
    return OnboardingState(**kwargs)  # type: ignore[arg-type]


def test_a_site_with_its_own_hin_uses_it() -> None:
    s = state(
        identifiers={"hin": ("CUSTOMER",)},
        account_identifiers={"site_1": {"hin": ("OWN",)}},
    )
    assert s.identifier_for("site_1", "hin") == ("OWN", "account")


def test_a_site_without_one_uses_the_customers() -> None:
    s = state(identifiers={"hin": ("CUSTOMER",)}, account_identifiers={"site_1": {"hin": ("OWN",)}})
    assert s.identifier_for("site_2", "hin") == ("CUSTOMER", "customer")


def test_when_neither_has_one_there_is_none() -> None:
    assert state().identifier_for("site_1", "hin") is None
    assert (
        state(account_identifiers={"site_1": {"npi": ("1",)}}).identifier_for("site_1", "hin")
        is None
    )


def test_another_sites_hin_is_not_borrowed() -> None:
    s = state(account_identifiers={"site_1": {"hin": ("OWN",)}})
    assert s.identifier_for("site_2", "hin") is None
