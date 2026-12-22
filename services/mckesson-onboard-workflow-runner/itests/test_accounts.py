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

from itests.helpers import post_and_settle, settle
from itests.test_evaluation import rows
from itests.test_event_api import (  # noqa: F401  (fixtures)
    one,
    post,
    start_event,
)

PARENT = {"key": "parent", "name": "Patel Ophthalmology", "salesforce_id": "001PARENT"}
NORTH = {"key": "site_1", "name": "North", "parent": "parent", "salesforce_id": "001NORTH"}
SOUTH = {"key": "site_2", "name": "South", "parent": "parent", "salesforce_id": "001SOUTH"}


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
    result = await post_and_settle(client, db, with_accounts("006-acc-1", [PARENT, NORTH, SOUTH]))
    case = result["onboarding_case_uid"]
    assert await accounts_of(db, case) == [
        ("parent", "Patel Ophthalmology", None),
        ("site_1", "North", "parent"),
        ("site_2", "South", "parent"),
    ]


async def test_the_salesforce_id_of_an_account_is_kept_against_that_account(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    started = await post_and_settle(client, db, with_accounts("006-acc-2", [PARENT, NORTH, SOUTH]))
    case = started["onboarding_case_uid"]
    found = await rows(
        db,
        "SELECT r.external_id, a.account_key FROM runtime.external_ref r "
        "JOIN runtime.onboarding_case_account a ON a.uid = r.onboarding_case_account_uid "
        f"WHERE r.onboarding_case_uid = '{case}' AND r.system = 'salesforce' "
        "ORDER BY r.external_id",
    )
    assert found == [("001NORTH", "site_1"), ("001PARENT", "parent"), ("001SOUTH", "site_2")]


async def test_the_same_event_again_makes_no_second_account(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    first = await post_and_settle(client, db, with_accounts("006-acc-3", [PARENT, NORTH]))
    again = await post(client, with_accounts("006-acc-3", [PARENT, NORTH]))
    assert again.status_code == 202 and again.json()["started"] is False
    await settle(db, first["onboarding_case_uid"])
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

    started = await post_and_settle(client, db, with_accounts("006-acc-ui", [PARENT, NORTH, SOUTH]))
    case = UUID(started["onboarding_case_uid"])
    found = await ViewRepository(db).accounts(case)  # type: ignore[arg-type]
    assert [(a["account_key"], a["parent_key"], a["salesforce_id"]) for a in found] == [
        ("parent", None, "001PARENT"),
        ("site_1", "parent", "001NORTH"),
        ("site_2", "parent", "001SOUTH"),
    ]


async def test_what_a_site_brings_is_kept_as_its_own_values_not_the_customers(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    from uuid import UUID

    from app.repository.view import ViewRepository

    north = {
        **NORTH,
        "address": {"line1": "1 Main St", "city": "Austin", "state": "TX", "zip": "78701"},
        "dea_number": "AB1234563",
        "license_state": "TX",
        "license_type": "MD",
    }
    started = await post_and_settle(
        client, db, with_accounts("006-acc-site", [PARENT, north, SOUTH])
    )
    case = started["onboarding_case_uid"]
    kept = await rows(
        db,
        "SELECT a.account_key, f.field_key, v.source FROM runtime.onboarding_case_value v "
        "JOIN runtime.onboarding_case_account a ON a.uid = v.onboarding_case_account_uid "
        "JOIN config.data_field f ON f.uid = v.data_field_uid "
        f"WHERE v.onboarding_case_uid = '{case}' ORDER BY f.field_key",
    )
    assert kept == [
        ("site_1", "address", "sales"),
        ("site_1", "dea_number", "sales"),
        ("site_1", "license_state", "sales"),
        ("site_1", "license_type", "sales"),
    ]
    customer_level = await rows(
        db,
        "SELECT f.field_key FROM runtime.onboarding_case_value v "
        "JOIN config.data_field f ON f.uid = v.data_field_uid "
        f"WHERE v.onboarding_case_uid = '{case}' AND v.onboarding_case_account_uid IS NULL "
        "AND f.field_key IN ('dea_number', 'license_state', 'license_type')",
    )
    assert customer_level == [], "a site's details are not the customer's"
    shown = await ViewRepository(db).account_values(UUID(case))  # type: ignore[arg-type]
    assert shown == {
        "site_1": {
            "address": "(hidden)",
            "dea_number": "(hidden)",
            "license_state": "TX",
            "license_type": "MD",
        }
    }


async def test_the_same_start_event_again_records_a_site_value_once(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    north = {**NORTH, "license_state": "TX"}
    event = with_accounts("006-acc-site-2", [PARENT, north])
    first = await post_and_settle(client, db, event)
    second = await post(client, {**event, "dedupe_key": "another-delivery"})
    assert second.status_code == 202, second.text
    await settle(db, first["onboarding_case_uid"])
    count = await one(
        db,
        "SELECT count(*) FROM runtime.onboarding_case_value v JOIN config.data_field f "
        "ON f.uid = v.data_field_uid WHERE f.field_key = 'license_state' "
        "AND v.onboarding_case_account_uid IS NOT NULL",
    )
    assert count == 1


async def test_a_child_site_without_a_salesforce_id_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    no_id = {"key": "site_9", "name": "East", "parent": "parent"}
    refused = await post(client, with_accounts("006-acc-site-3", [PARENT, no_id]))
    assert refused.status_code == 422
    assert "site_salesforce_id_required" in refused.text
    assert await one(db, "SELECT count(*) FROM runtime.onboarding_case") == 0


async def test_a_start_event_without_the_customers_salesforce_id_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    event = start_event("006-acc-req", tenant={"name": "Patel Ophthalmology"})
    refused = await post(client, event)
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "salesforce_account_id_required"
    assert await one(db, "SELECT count(*) FROM runtime.onboarding_case") == 0
    assert (
        await one(
            db, "SELECT count(*) FROM onboard.tenant WHERE tenant_code LIKE 'OPP_006_ACC_REQ%'"
        )
        == 0
    ), "a refused start leaves no customer behind"


async def test_a_site_id_that_another_onboarding_holds_is_refused_not_dropped(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """After the cut-over the id is checked by S01's ``onboard.create_account``, not at intake: the
    start is accepted, S01's action fails for good (a staff task), and the id is not given to
    two accounts nor dropped."""
    first = await post_and_settle(client, db, with_accounts("006-acc-dupe-1", [PARENT, NORTH]))
    other_customer = {"name": "Another Clinic", "salesforce_account_id": "001-ANOTHER"}
    second = await post_and_settle(
        client,
        db,
        with_accounts(
            "006-acc-dupe-2",
            [{"key": "parent", "name": "Another Clinic"}, NORTH],
            tenant=other_customer,
        ),
    )
    assert second["onboarding_case_uid"] != first["onboarding_case_uid"]
    case = second["onboarding_case_uid"]
    dead = await one(
        db,
        "SELECT count(*) FROM runtime.outbox_action o JOIN config.adapter_operation op "
        "ON op.uid = o.adapter_operation_uid WHERE o.onboarding_case_uid = '" + case + "' "
        "AND op.operation_key = 'create_account' AND o.status = 'dead_letter'",
    )
    assert dead == 1, "S01's create_account failed for good"
    holders = await one(
        db,
        "SELECT count(*) FROM runtime.external_ref WHERE system = 'salesforce' "
        "AND external_id = '001NORTH'",
    )
    assert holders == 1, "the id stays with the first account"


async def test_the_same_start_event_delivered_again_is_not_a_duplicate_site_id(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    event = with_accounts("006-acc-dupe-3", [PARENT, NORTH])
    assert (await post(client, event)).status_code == 202
    again = await post(client, {**event, "dedupe_key": "delivered-again"})
    assert again.status_code == 202, again.text
