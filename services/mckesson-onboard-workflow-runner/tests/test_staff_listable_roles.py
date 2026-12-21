"""RUN-10: /staff?role= lists the members of the roles a picker needs, not of every role."""

from __future__ import annotations

import pytest

from app.roles import known_task_role, listable


@pytest.mark.parametrize(
    "role",
    [
        "onboarding.specialist",
        "onboarding.team_lead",
        "credit.specialist",
        "customer_success.team_lead",
        "bd.sales_ae",
        "external.accounts_payable",
        "primary",
    ],
)
def test_the_roles_a_picker_needs_are_listable(role: str) -> None:
    assert listable(role)


@pytest.mark.parametrize("role", ["portal.admin", "system.wf_runner", "credit.admin", "", "x"])
def test_administrative_and_unknown_roles_are_not(role: str) -> None:
    assert not listable(role)


@pytest.mark.parametrize("role", ["portal.admin", "simulated_systems", "credit.team_lead"])
def test_a_task_may_be_addressed_to_these_roles(role: str) -> None:
    assert known_task_role(role)


def test_a_mistyped_role_is_unknown() -> None:
    assert not known_task_role("credit.speicalist")
