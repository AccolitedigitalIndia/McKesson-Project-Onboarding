"""POST /cases, GET /cases/...: the onboarding case of an opportunity."""

from __future__ import annotations

import uuid

import httpx
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID, normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from itests.helpers import make_case, opportunity


async def test_a_new_opportunity_gets_a_case_on_the_published_workflow(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = await make_case(client, tenant)
    assert case["created"] is True and case["tenant_uid"] == str(tenant)
    engine = create_async_engine(normalize_url(seeded_database))
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT c.status, c.owning_tenant_uid::text, v.status, "
                    "(SELECT count(*) FROM runtime.onboarding_status_history h "
                    " WHERE h.onboarding_case_uid = c.uid AND h.to_status = 'active') "
                    "FROM runtime.onboarding_case c JOIN config.workflow_version v "
                    "ON v.uid = c.workflow_version_uid WHERE c.uid = :u"
                ),
                {"u": case["case_uid"]},
            )
        ).one()
    await engine.dispose()
    assert row[0] == "active"
    assert row[1] == str(PROVIDER_SOLUTIONS_TENANT_UID)
    assert row[2] == "published" and row[3] == 1


async def test_the_same_opportunity_again_gives_the_same_case(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    opp = opportunity()
    first = await make_case(client, tenant, opp)
    again = await client.post(
        "/cases",
        json={"tenant_uid": str(tenant), "opportunity_id": opp, "customer_type": "gpo"},
    )
    assert again.status_code == 200
    assert again.json() == {**first, "created": False}


async def test_an_unknown_customer_type_is_422(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    response = await client.post(
        "/cases",
        json={"tenant_uid": str(tenant), "opportunity_id": opportunity(), "customer_type": "zzz"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "unknown_customer_type"


async def test_an_unknown_tenant_is_422(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/cases",
        json={
            "tenant_uid": str(uuid.uuid4()),
            "opportunity_id": opportunity(),
            "customer_type": "gpo",
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "tenant_not_found"


async def test_the_case_is_found_by_opportunity_and_by_uid(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    opp = opportunity()
    case = await make_case(client, tenant, opp)
    by_opp = await client.get(f"/cases/by-opportunity/{opp}")
    assert by_opp.json() == {"case_uid": case["case_uid"], "tenant_uid": str(tenant)}
    summary = (await client.get(f"/cases/{case['case_uid']}")).json()
    assert summary == {
        "case_uid": case["case_uid"],
        "tenant_uid": str(tenant),
        "opportunity_id": opp,
        "primary_user_uid": None,
        "status": "active",
    }


async def test_an_unknown_case_is_404(client: httpx.AsyncClient) -> None:
    for path in (f"/cases/{uuid.uuid4()}", "/cases/by-opportunity/006NOPE"):
        response = await client.get(path)
        assert response.status_code == 404
        assert response.json()["code"] == "case_not_found"


async def test_the_primary_user_is_linked_and_the_link_can_be_repeated(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = await make_case(client, tenant)
    engine = create_async_engine(normalize_url(seeded_database))
    async with engine.connect() as conn:
        user = (
            await conn.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name, status, '
                    "created_by, updated_by) VALUES ('external', :e, 'Amit', 'pending_approval', "
                    "'ffffffff-ffff-ffff-ffff-ffffffffffff', "
                    "'ffffffff-ffff-ffff-ffff-ffffffffffff') "
                    "RETURNING uid"
                ),
                {"e": f"amit.{uuid.uuid4().hex[:8]}@example.com"},
            )
        ).scalar_one()
        await conn.commit()
    await engine.dispose()
    stranger = await client.put(
        f"/cases/{case['case_uid']}/primary-user", json={"user_uid": str(user)}
    )
    assert stranger.status_code == 422 and stranger.json()["code"] == "user_not_in_tenant"
    engine = create_async_engine(normalize_url(seeded_database))
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO onboard.user_tenant (user_uid, tenant_uid, created_by, updated_by) "
                "VALUES (:u, :t, :u, :u)"
            ),
            {"u": user, "t": tenant},
        )
    await engine.dispose()
    for _ in range(2):
        response = await client.put(
            f"/cases/{case['case_uid']}/primary-user", json={"user_uid": str(user)}
        )
        assert response.status_code == 200
        assert response.json()["primary_user_uid"] == str(user)
    missing = await client.put(
        f"/cases/{case['case_uid']}/primary-user", json={"user_uid": str(uuid.uuid4())}
    )
    assert missing.status_code == 422  # not a member of the tenant (and no such user)
    absent = await client.put(f"/cases/{uuid.uuid4()}/primary-user", json={"user_uid": str(user)})
    assert absent.status_code == 404
