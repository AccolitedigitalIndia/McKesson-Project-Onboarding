"""The accounts of a start event: one parent, its child sites, unique keys."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas import EventIn


def event(accounts: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {
        "event_type": "salesforce.opportunity.secure_voc",
        "dedupe_key": "k1",
        "subject": {"opportunity_id": "006-1"},
        "accounts": accounts,
        **extra,
    }


PARENT = {"key": "parent", "name": "Patel Ophthalmology"}
SITE_1 = {"key": "site_1", "name": "North", "parent": "parent", "salesforce_id": "001SITE1"}
SITE_2 = {"key": "site_2", "name": "South", "parent": "parent"}


def test_no_accounts_is_fine() -> None:
    assert EventIn.model_validate(event([])).accounts == []


def test_one_parent_and_its_child_sites() -> None:
    parsed = EventIn.model_validate(event([PARENT, SITE_1, SITE_2]))
    assert [a.key for a in parsed.accounts] == ["parent", "site_1", "site_2"]
    assert parsed.accounts[1].salesforce_id == "001SITE1"


def test_a_parent_alone_is_fine() -> None:
    assert len(EventIn.model_validate(event([PARENT])).accounts) == 1


@pytest.mark.parametrize(
    ("accounts", "message"),
    [
        ([PARENT, {**PARENT, "name": "Again"}], "account keys must be different"),
        ([{"key": "a", "name": "A"}, {"key": "b", "name": "B"}], "exactly one parent"),
        ([SITE_1], "exactly one parent"),
        ([PARENT, {**SITE_1, "parent": "nobody"}], "parent account"),
        (
            [PARENT, SITE_1, {"key": "grandchild", "name": "G", "parent": "site_1"}],
            "parent account",
        ),
        ([PARENT, {"key": "Bad Key", "name": "x", "parent": "parent"}], "should match"),
    ],
)
def test_a_wrong_set_of_accounts_is_refused(accounts: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(ValidationError) as caught:
        EventIn.model_validate(event(accounts))
    assert message in str(caught.value)


def test_the_tenant_may_name_its_salesforce_account() -> None:
    parsed = EventIn.model_validate(
        event([], tenant={"name": "Patel", "salesforce_account_id": "001ACCT"})
    )
    assert parsed.tenant is not None and parsed.tenant.salesforce_account_id == "001ACCT"
