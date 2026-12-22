"""PUT /cases/{uid}/accounts: the parent account, the child sites, their ids and their values."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from mckesson_db import normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from itests.helpers import ADDRESS, make_case, parent, sf_id, site


async def rows(url: str, sql: str, **args: Any) -> list[tuple[Any, ...]]:
    engine = create_async_engine(normalize_url(url))
    async with engine.connect() as conn:
        out = [tuple(r) for r in await conn.execute(text(sql), args)]
    await engine.dispose()
    return out


async def accounts_of(url: str, case: str) -> list[tuple[Any, ...]]:
    return await rows(
        url,
        "SELECT a.account_key, a.name, p.account_key FROM runtime.onboarding_case_account a "
        "LEFT JOIN runtime.onboarding_case_account p ON p.uid = a.parent_account_uid "
        "WHERE a.onboarding_case_uid = :c ORDER BY a.account_key",
        c=case,
    )


async def test_the_parent_and_its_sites_are_made_with_their_salesforce_ids(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    north, south = sf_id(), sf_id()
    response = await client.put(
        f"/cases/{case}/accounts",
        json={"accounts": [parent(), site("site_1", north), site("site_2", south)]},
    )
    assert response.status_code == 200
    assert response.json() == {"accounts_created": 3, "accounts": 3}
    assert await accounts_of(seeded_database, case) == [
        ("parent", "Patel Ophthalmology", None),
        ("site_1", "Site_1", "parent"),
        ("site_2", "Site_2", "parent"),
    ]
    refs = await rows(
        seeded_database,
        "SELECT r.external_id, a.account_key FROM runtime.external_ref r "
        "JOIN runtime.onboarding_case_account a ON a.uid = r.onboarding_case_account_uid "
        "WHERE r.onboarding_case_uid = :c AND r.system = 'salesforce' ORDER BY a.account_key",
        c=case,
    )
    assert [r[1] for r in refs] == ["parent", "site_1", "site_2"]
    assert {r[0] for r in refs} >= {north, south}


async def test_the_same_request_again_changes_nothing(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    body = {"accounts": [parent("001REPEAT" + uuid.uuid4().hex[:6]), site()]}
    body["accounts"][1]["address"] = ADDRESS
    first = await client.put(f"/cases/{case}/accounts", json=body)
    again = await client.put(f"/cases/{case}/accounts", json=body)
    assert first.json()["accounts_created"] == 2
    assert again.status_code == 200 and again.json() == {"accounts_created": 0, "accounts": 2}
    count = await rows(
        seeded_database,
        "SELECT (SELECT count(*) FROM runtime.onboarding_case_account "
        "WHERE onboarding_case_uid=:c),"
        "(SELECT count(*) FROM runtime.external_ref WHERE onboarding_case_uid=:c),"
        "(SELECT count(*) FROM runtime.onboarding_case_value WHERE onboarding_case_uid=:c)",
        c=case,
    )
    assert count == [(2, 2, 1)]


async def test_a_site_brings_its_own_values_kept_against_its_account(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    entry = site(address=ADDRESS, dea_number="AB1234567", license_state="OH", license_type="retail")
    await client.put(f"/cases/{case}/accounts", json={"accounts": [parent(), entry]})
    found = await rows(
        seeded_database,
        "SELECT f.field_key, v.source, v.source_system, v.version_no, a.account_key "
        "FROM runtime.onboarding_case_value v JOIN config.data_field f ON f.uid=v.data_field_uid "
        "JOIN runtime.onboarding_case_account a ON a.uid = v.onboarding_case_account_uid "
        "WHERE v.onboarding_case_uid = :c ORDER BY f.field_key",
        c=case,
    )
    assert [r[0] for r in found] == ["address", "dea_number", "license_state", "license_type"]
    assert {(r[1], r[2], r[3], r[4]) for r in found} == {("sales", "salesforce", 1, "site_1")}


async def test_an_unknown_case_is_404(client: httpx.AsyncClient) -> None:
    response = await client.put(f"/cases/{uuid.uuid4()}/accounts", json={"accounts": [parent()]})
    assert response.status_code == 404 and response.json()["code"] == "case_not_found"


async def test_a_salesforce_id_of_another_case_is_409_and_nothing_is_made(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    first = (await make_case(client, tenant))["case_uid"]
    second = (await make_case(client, tenant))["case_uid"]
    taken = sf_id()
    await client.put(f"/cases/{first}/accounts", json={"accounts": [parent(taken)]})
    response = await client.put(
        f"/cases/{second}/accounts", json={"accounts": [parent(), site("site_1", taken)]}
    )
    assert response.status_code == 409
    assert response.json()["code"] == "salesforce_id_in_use"
    assert await accounts_of(seeded_database, second) == []


async def test_a_bad_account_list_is_422(client: httpx.AsyncClient, tenant: uuid.UUID) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    assert (await client.put(f"/cases/{case}/accounts", json={"accounts": []})).status_code == 422
    two_parents = {"accounts": [parent(), {**parent(), "key": "other"}]}
    assert (await client.put(f"/cases/{case}/accounts", json=two_parents)).status_code == 422


async def test_the_parent_with_another_salesforce_id_is_409_not_a_second_ref(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    first = sf_id()
    assert (
        await client.put(f"/cases/{case}/accounts", json={"accounts": [parent(first)]})
    ).status_code == 200
    response = await client.put(f"/cases/{case}/accounts", json={"accounts": [parent(sf_id())]})
    assert response.status_code == 409
    assert response.json()["code"] == "parent_account_conflict"
    refs = await rows(
        seeded_database,
        "SELECT external_id FROM runtime.external_ref WHERE onboarding_case_uid = :c "
        "AND system = 'salesforce'",
        c=case,
    )
    assert refs == [(first,)]


async def test_a_site_id_held_by_another_account_of_the_case_is_409_not_skipped(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    taken, own = sf_id(), sf_id()
    first = {"accounts": [parent(own), site("site_1", taken)]}
    assert (await client.put(f"/cases/{case}/accounts", json=first)).status_code == 200
    second = {"accounts": [parent(own), site("site_2", taken)]}
    response = await client.put(f"/cases/{case}/accounts", json=second)
    assert response.status_code == 409
    assert response.json()["code"] == "salesforce_id_in_use"


async def test_two_accounts_in_one_request_cannot_share_a_salesforce_id(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    same = sf_id()
    body = {"accounts": [parent(), site("site_1", same), site("site_2", same)]}
    assert (await client.put(f"/cases/{case}/accounts", json=body)).status_code == 422
