"""PUT /cases/{uid}/identifiers and /external-refs."""

from __future__ import annotations

import asyncio
import uuid

import httpx

from itests.helpers import make_case, parent, sf_id, site
from itests.test_accounts import rows


async def test_the_npi_is_recorded_unverified_for_the_tenant_once(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    body = {"identifiers": {"npi": "1234567890"}}
    first = await client.put(f"/cases/{case}/identifiers", json=body)
    again = await client.put(f"/cases/{case}/identifiers", json=body)
    assert first.status_code == 200 and first.json() == {"identifiers_recorded": 1}
    assert again.json() == {"identifiers_recorded": 0}
    found = await rows(
        seeded_database,
        "SELECT id_type, id_value, status, source, onboarding_case_uid::text "
        "FROM runtime.tenant_id WHERE tenant_uid = :t",
        t=tenant,
    )
    assert found == [("npi", "1234567890", "unverified", "salesforce", case)]


async def test_another_type_is_refused_on_this_route(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    response = await client.put(
        f"/cases/{case}/identifiers", json={"identifiers": {"npi": "1", "hin": "2"}}
    )
    assert response.status_code == 422 and response.json()["code"] == "identifier_not_allowed"
    assert (
        await rows(seeded_database, "SELECT 1 FROM runtime.tenant_id WHERE tenant_uid=:t", t=tenant)
        == []
    )


async def test_an_unknown_identifier_type_is_422(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    response = await client.put(f"/cases/{case}/identifiers", json={"identifiers": {"x": "1"}})
    assert response.status_code == 422


async def test_the_opportunity_id_is_kept_against_the_case(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    ext = sf_id()
    body = {"system": "salesforce", "id": ext}
    assert (await client.put(f"/cases/{case}/external-refs", json=body)).status_code == 204
    assert (await client.put(f"/cases/{case}/external-refs", json=body)).status_code == 204
    found = await rows(
        seeded_database,
        "SELECT onboarding_case_uid::text, onboarding_case_account_uid FROM runtime.external_ref "
        "WHERE system='salesforce' AND external_id=:e",
        e=ext,
    )
    assert found == [(case, None)]


async def test_an_id_put_before_the_accounts_is_given_its_account_and_the_site_validates(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    """PUT /external-refs then PUT /accounts: the id was stored with no account, and the accounts
    call must attach it, or the record check reports ``site_salesforce_id_missing``."""
    case = (await make_case(client, tenant))["case_uid"]
    site_id = sf_id()
    ref = await client.put(
        f"/cases/{case}/external-refs", json={"system": "salesforce", "id": site_id}
    )
    assert ref.status_code == 204
    accounts = await client.put(
        f"/cases/{case}/accounts",
        json={"accounts": [parent(), site("site_1", site_id)]},
    )
    assert accounts.status_code == 200
    found = await rows(
        seeded_database,
        "SELECT r.onboarding_case_uid::text, a.account_key FROM runtime.external_ref r "
        "JOIN runtime.onboarding_case_account a ON a.uid = r.onboarding_case_account_uid "
        "WHERE r.system = 'salesforce' AND r.external_id = :e",
        e=site_id,
    )
    assert found == [(case, "site_1")]
    problems = (await client.post(f"/cases/{case}/records/validate", json={})).json()["problems"]
    assert "site_salesforce_id_missing" not in problems


async def test_an_id_that_belongs_to_another_onboarding_is_a_409_not_a_silent_204(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    first = (await make_case(client, tenant))["case_uid"]
    second = (await make_case(client, tenant))["case_uid"]
    body = {"system": "docusign", "id": sf_id()}
    assert (await client.put(f"/cases/{first}/external-refs", json=body)).status_code == 204
    clash = await client.put(f"/cases/{second}/external-refs", json=body)
    assert clash.status_code == 409 and clash.json()["code"] == "external_ref_in_use"


async def test_an_external_ref_needs_a_case_and_a_system(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    missing = await client.put(
        f"/cases/{uuid.uuid4()}/external-refs", json={"system": "s", "id": "1"}
    )
    assert missing.status_code == 404
    bad = await client.put(f"/cases/{case}/external-refs", json={"system": "Bad System", "id": "1"})
    assert bad.status_code == 422


async def test_two_onboardings_putting_one_id_at_once_give_one_409_and_one_owner(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    """The lock is per case, so the owner check alone cannot stop two cases racing for one id."""
    first = (await make_case(client, tenant))["case_uid"]
    second = (await make_case(client, tenant))["case_uid"]
    body = {"system": "docusign", "id": sf_id()}
    a, b = await asyncio.gather(
        client.put(f"/cases/{first}/external-refs", json=body),
        client.put(f"/cases/{second}/external-refs", json=body),
    )
    assert sorted([a.status_code, b.status_code]) == [204, 409]
    loser = a if a.status_code == 409 else b
    assert loser.json()["code"] == "external_ref_in_use"
    held = await rows(
        seeded_database,
        "SELECT count(*) FROM runtime.external_ref WHERE system='docusign' AND external_id=:e",
        e=body["id"],
    )
    assert held == [(1,)]
