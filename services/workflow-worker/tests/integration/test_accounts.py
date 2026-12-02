"""A start event with accounts, and a customer found by its Salesforce Account.

``create_account`` makes the parent account and the child sites of the onboarding, and
``tenant.salesforce_account_id`` makes the tenant the customer, found again by that id for the next
opportunity.

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back savepoint.
"""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.test_evaluation import rows
from tests.integration.test_event_api import (  # noqa: F401  (fixtures)
    client,
    db,
    one,
    post,
    published,
    start_event,
)

PARENT = {"key": "parent", "name": "Patel Ophthalmology", "salesforce_id": "001PARENT"}
NORTH = {"key": "site_1", "name": "North", "parent": "parent", "salesforce_id": "001NORTH"}
SOUTH = {"key": "site_2", "name": "South", "parent": "parent"}


def with_accounts(opportunity: str, accounts: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return start_event(opportunity, accounts=accounts, **extra)


async def accounts_of(db: AsyncConnection, case: str) -> list[tuple[Any, ...]]:  # noqa: F811
    return await rows(
        db,
        "SELECT a.account_key, a.name, p.account_key FROM runtime.onboarding_case_account a "
        "LEFT JOIN runtime.onboarding_case_account p ON p.uid = a.parent_account_uid "
        f"WHERE a.onboarding_case_uid = '{case}' ORDER BY a.account_key",
    )


# --------------------------------------------------------------------------- the accounts
async def test_a_start_event_makes_the_parent_account_and_its_child_sites(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    response = await post(client, with_accounts("006-acc-1", [PARENT, NORTH, SOUTH]))
    assert response.status_code == 202, response.text
    case = response.json()["onboarding_case_uid"]
    assert await accounts_of(db, case) == [
        ("parent", "Patel Ophthalmology", None),
        ("site_1", "North", "parent"),
        ("site_2", "South", "parent"),
    ]


async def test_the_salesforce_id_of_an_account_is_kept_against_that_account(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    started = await post(client, with_accounts("006-acc-2", [PARENT, NORTH, SOUTH]))
    case = started.json()["onboarding_case_uid"]
    found = await rows(
        db,
        "SELECT r.external_id, a.account_key FROM runtime.external_ref r "
        "JOIN runtime.onboarding_case_account a ON a.uid = r.onboarding_case_account_uid "
        f"WHERE r.onboarding_case_uid = '{case}' AND r.system = 'salesforce' "
        "ORDER BY r.external_id",
    )
    assert found == [("001NORTH", "site_1"), ("001PARENT", "parent")]


async def test_the_same_event_again_makes_no_second_account(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    first = (await post(client, with_accounts("006-acc-3", [PARENT, NORTH]))).json()
    again = await post(client, with_accounts("006-acc-3", [PARENT, NORTH]))
    assert again.status_code == 202 and again.json()["started"] is False
    assert len(await accounts_of(db, first["onboarding_case_uid"])) == 2


async def test_an_event_with_no_accounts_makes_none(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = (await post(client, start_event("006-acc-4"))).json()["onboarding_case_uid"]
    assert await accounts_of(db, case) == []


async def test_a_wrong_set_of_accounts_is_refused_and_nothing_is_kept(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    two_parents = [PARENT, {"key": "other", "name": "Other"}]
    assert (await post(client, with_accounts("006-acc-5", two_parents))).status_code == 422
    count = await one(
        db, "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '006-acc-5'"
    )
    assert count == 0


# --------------------------------------------------------------------------- the customer
async def test_a_new_salesforce_account_is_a_new_tenant_that_keeps_its_id(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    tenant = {"name": "Patel", "salesforce_account_id": "001ACCT1"}
    response = await post(client, start_event("006-sf-1", tenant=tenant))
    assert response.status_code == 202, response.text
    case = response.json()["onboarding_case_uid"]
    found = await rows(
        db,
        "SELECT i.id_type, i.id_value, i.source, i.status, i.tenant_uid = c.tenant_uid "
        "FROM runtime.tenant_id i JOIN runtime.onboarding_case c ON c.tenant_uid = i.tenant_uid "
        f"WHERE c.uid = '{case}' AND i.id_type = 'salesforce_account'",
    )
    assert found == [("salesforce_account", "001ACCT1", "salesforce", "verified", True)]


async def test_a_returning_customer_is_the_same_tenant_with_another_onboarding(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    tenant = {"name": "Patel", "salesforce_account_id": "001ACCT2"}
    first = (await post(client, start_event("006-sf-2", tenant=tenant))).json()
    second = (await post(client, start_event("006-sf-3", tenant=tenant))).json()
    assert second["started"] is True
    assert second["onboarding_case_uid"] != first["onboarding_case_uid"]
    assert second["tenant_uid"] == first["tenant_uid"], "one customer"
    count = await one(db, "SELECT count(*) FROM runtime.tenant_id WHERE id_value = '001ACCT2'")
    assert count == 1


async def test_without_a_salesforce_account_each_onboarding_still_has_its_own_tenant(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    first = (await post(client, start_event("006-sf-4"))).json()
    second = (await post(client, start_event("006-sf-5"))).json()
    assert first["tenant_uid"] != second["tenant_uid"]


async def test_two_customers_have_two_salesforce_accounts(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    a = await post(
        client, start_event("006-sf-6", tenant={"name": "A", "salesforce_account_id": "001X"})
    )
    b = await post(
        client, start_event("006-sf-7", tenant={"name": "B", "salesforce_account_id": "001Y"})
    )
    assert a.json()["tenant_uid"] != b.json()["tenant_uid"]
    count = await one(
        db,
        "SELECT count(DISTINCT tenant_uid) FROM runtime.tenant_id "
        "WHERE id_type = 'salesforce_account' AND id_value IN ('001X', '001Y')",
    )
    assert count == 2


async def test_the_runner_screen_lists_the_accounts_parent_first(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    from uuid import UUID

    from app.repository.view import ViewRepository

    started = await post(client, with_accounts("006-acc-ui", [PARENT, NORTH, SOUTH]))
    case = UUID(started.json()["onboarding_case_uid"])
    found = await ViewRepository(db).accounts(case)  # type: ignore[arg-type]
    assert [(a["account_key"], a["parent_key"], a["salesforce_id"]) for a in found] == [
        ("parent", None, "001PARENT"),
        ("site_1", "parent", "001NORTH"),
        ("site_2", "parent", None),
    ]


async def test_the_salesforce_contact_id_is_kept_against_the_onboarding(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    contact = {"email": "dr.patel@example.invalid", "salesforce_contact_id": "003CONTACT"}
    started = await post(client, start_event("006-acc-contact", contact=contact))
    assert started.status_code == 202, started.text
    case = started.json()["onboarding_case_uid"]
    assert await rows(
        db,
        "SELECT system, external_id FROM runtime.external_ref "
        f"WHERE onboarding_case_uid = '{case}' AND system = 'salesforce_contact'",
    ) == [("salesforce_contact", "003CONTACT")]
