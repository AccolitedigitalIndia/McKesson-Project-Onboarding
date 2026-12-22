"""PUT /cases/{uid}/start-values: the start event's values, as a baseline."""

from __future__ import annotations

import uuid

import httpx

from itests.helpers import ADDRESS, make_case
from itests.test_accounts import rows

VALUES = {
    "legal_name": "Patel Ophthalmology",
    "address": ADDRESS,
    "primary_contact_email": "a@b.co",
}


async def versions(url: str, case: str) -> dict[str, tuple[int, bool, str, str]]:
    found = await rows(
        url,
        "SELECT f.field_key, v.version_no, v.is_current, v.source, v.source_system "
        "FROM runtime.onboarding_case_value v JOIN config.data_field f ON f.uid=v.data_field_uid "
        "WHERE v.onboarding_case_uid=:c AND v.onboarding_case_account_uid IS NULL "
        "ORDER BY f.field_key, v.version_no",
        c=case,
    )
    return {r[0]: (r[1], r[2], r[3], r[4]) for r in found}


async def test_the_values_are_recorded_as_version_one_from_sales(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    response = await client.put(f"/cases/{case}/start-values", json={"values": VALUES})
    assert response.status_code == 200 and response.json() == {"values_recorded": 3}
    stored = await versions(seeded_database, case)
    assert set(stored) == set(VALUES)
    assert set(stored.values()) == {(1, True, "sales", "salesforce")}


async def test_the_same_values_again_change_nothing(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    await client.put(f"/cases/{case}/start-values", json={"values": VALUES})
    again = await client.put(f"/cases/{case}/start-values", json={"values": VALUES})
    assert again.json() == {"values_recorded": 0}
    assert all(v[0] == 1 for v in (await versions(seeded_database, case)).values())


async def test_a_baseline_never_supersedes_a_newer_value(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    await client.put(f"/cases/{case}/start-values", json={"values": {"legal_name": "First"}})
    changed = await client.put(
        f"/cases/{case}/start-values", json={"values": {"legal_name": "Late"}}
    )
    assert changed.json() == {"values_recorded": 0}
    current = await rows(
        seeded_database,
        "SELECT v.value_text FROM runtime.onboarding_case_value v "
        "JOIN config.data_field f ON f.uid = v.data_field_uid "
        "WHERE v.onboarding_case_uid=:c AND f.field_key='legal_name' AND v.is_current",
        c=case,
    )
    assert current == [("First",)]


async def test_an_unknown_or_mistyped_value_writes_nothing_and_names_keys_only(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = (await make_case(client, tenant))["case_uid"]
    response = await client.put(
        f"/cases/{case}/start-values",
        json={"values": {"legal_name": "Secret Name", "nope": 1, "ship_to_confirmed": "yes"}},
    )
    assert response.status_code == 422 and response.json()["code"] == "invalid_values"
    message = response.json()["message"]
    assert "nope" in message and "ship_to_confirmed" in message and "Secret Name" not in message
    assert await versions(seeded_database, case) == {}


async def test_an_unknown_case_is_404(client: httpx.AsyncClient) -> None:
    response = await client.put(f"/cases/{uuid.uuid4()}/start-values", json={"values": VALUES})
    assert response.status_code == 404
