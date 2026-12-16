"""POST /cases/{uid}/workflow/init|start and /records/validate."""

from __future__ import annotations

import uuid

import httpx
from mckesson_db import normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from itests.helpers import ADDRESS, make_case, parent, site
from itests.test_accounts import rows

REQUIRED = {
    "required_values": ["legal_name", "address", "primary_contact_email"],
    "required_identifiers": ["npi"],
}


async def validate(client: httpx.AsyncClient, case: str) -> list[str]:
    response = await client.post(f"/cases/{case}/records/validate", json=REQUIRED)
    assert response.status_code == 200
    return response.json()["problems"]  # type: ignore[no-any-return]


async def test_init_makes_the_parent_account_from_the_tenant_once(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    for _ in range(2):
        assert (await client.post(f"/cases/{case}/workflow/init")).status_code == 204
    found = await rows(
        seeded_database,
        "SELECT account_key, name, parent_account_uid FROM runtime.onboarding_case_account "
        "WHERE onboarding_case_uid = :c",
        c=case,
    )
    assert found == [("parent", "Patel Ophthalmology", None)]


async def test_init_keeps_the_parent_the_accounts_route_made(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    await client.put(f"/cases/{case}/accounts", json={"accounts": [parent(), site()]})
    await client.post(f"/cases/{case}/workflow/init")
    found = await rows(
        seeded_database,
        "SELECT count(*) FROM runtime.onboarding_case_account WHERE onboarding_case_uid=:c",
        c=case,
    )
    assert found == [(2,)]


async def test_start_stamps_the_start_time_and_can_be_repeated(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    assert (await client.post(f"/cases/{case}/workflow/start")).status_code == 204
    assert (await client.post(f"/cases/{case}/workflow/start")).status_code == 204
    found = await rows(
        seeded_database,
        "SELECT started_at >= created_at FROM runtime.onboarding_case WHERE uid=:c",
        c=case,
    )
    assert found == [(True,)]


async def test_a_repeated_start_keeps_the_first_start_time(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    await client.post(f"/cases/{case}/workflow/start")
    first = await rows(
        seeded_database, "SELECT started_at FROM runtime.onboarding_case WHERE uid=:c", c=case
    )
    await client.post(f"/cases/{case}/workflow/start")
    again = await rows(
        seeded_database, "SELECT started_at FROM runtime.onboarding_case WHERE uid=:c", c=case
    )
    assert first == again and first[0][0] is not None


async def test_accounts_after_init_adopt_the_parent_init_made(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    """A start event with no accounts, then one with accounts (S01 restarted): one parent."""
    case = (await make_case(client, tenant))["case_uid"]
    await client.post(f"/cases/{case}/workflow/init")
    body = {"accounts": [{**parent(), "key": "main"}, {**site(), "parent": "main"}]}
    assert (await client.put(f"/cases/{case}/accounts", json=body)).status_code == 200
    found = await rows(
        seeded_database,
        "SELECT account_key, parent_account_uid IS NULL FROM runtime.onboarding_case_account "
        "WHERE onboarding_case_uid = :c ORDER BY 2 DESC, 1",
        c=case,
    )
    assert found == [("main", True), ("site_1", False)]
    await client.post(f"/cases/{case}/workflow/init")  # still finds exactly that parent
    assert (await validate(client, case))[:1] != ["parent_account_missing"]


async def test_a_case_with_nothing_recorded_lists_what_is_missing(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    assert await validate(client, case) == [
        "parent_account_missing",
        "legal_name_missing",
        "address_missing",
        "primary_contact_email_missing",
        "npi_missing",
    ]


async def test_a_complete_case_has_no_problems(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    await client.put(f"/cases/{case}/accounts", json={"accounts": [parent(), site()]})
    values = {"legal_name": "P", "address": ADDRESS, "primary_contact_email": "a@b.co"}
    await client.put(f"/cases/{case}/start-values", json={"values": values})
    await client.put(f"/cases/{case}/identifiers", json={"identifiers": {"npi": "1234567890"}})
    assert await validate(client, case) == []


async def test_a_site_without_a_salesforce_id_is_reported(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    await client.put(f"/cases/{case}/accounts", json={"accounts": [parent(), site()]})
    assert "site_salesforce_id_missing" not in await validate(client, case)
    engine = create_async_engine(normalize_url(seeded_database))
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "DELETE FROM runtime.external_ref WHERE onboarding_case_uid=:c AND "
                "onboarding_case_account_uid IN (SELECT uid FROM runtime.onboarding_case_account "
                "WHERE onboarding_case_uid=:c AND parent_account_uid IS NOT NULL)"
            ),
            {"c": case},
        )
    await engine.dispose()
    assert "site_salesforce_id_missing" in await validate(client, case)


async def test_validate_writes_nothing_and_needs_a_case(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    await validate(client, case)
    assert await rows(
        seeded_database,
        "SELECT count(*) FROM runtime.onboarding_case_account WHERE onboarding_case_uid=:c",
        c=case,
    ) == [(0,)]
    missing = await client.post(f"/cases/{uuid.uuid4()}/records/validate", json=REQUIRED)
    assert missing.status_code == 404
