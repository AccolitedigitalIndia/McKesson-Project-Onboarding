"""POST /cases, GET /cases/...: the onboarding case of an opportunity."""

from __future__ import annotations

import uuid

import httpx
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID, normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from itests.helpers import make_case, opportunity

OWNING = PROVIDER_SOLUTIONS_TENANT_UID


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


async def test_a_resent_event_finds_its_case_even_when_the_workflow_check_would_now_fail(
    client: httpx.AsyncClient, tenant: uuid.UUID
) -> None:
    """The repeat must be answered ``created: false`` and not turned into an error by a setting
    that changed since (a workflow unpublished, a type renamed): the case is looked up first."""
    opp = opportunity()
    first = await make_case(client, tenant, opp)
    again = await client.post(
        "/cases",
        json={"tenant_uid": str(tenant), "opportunity_id": opp, "customer_type": "zzz"},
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


async def test_an_internal_tenant_cannot_be_the_customer_tenant(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/cases",
        json={"tenant_uid": str(OWNING), "opportunity_id": opportunity(), "customer_type": "gpo"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "tenant_not_found"


async def test_an_opportunity_held_in_another_tenant_is_a_409_with_no_ids(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    opp = opportunity()
    case = await make_case(client, tenant, opp)
    engine = create_async_engine(normalize_url(seeded_database))
    async with engine.begin() as conn:
        other = (
            await conn.execute(
                text(
                    "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                    "VALUES (:c, 'external', 'Other') RETURNING uid"
                ),
                {"c": "CS" + uuid.uuid4().hex[:10].upper()},
            )
        ).scalar_one()
    try:
        response = await client.post(
            "/cases",
            json={"tenant_uid": str(other), "opportunity_id": opp, "customer_type": "gpo"},
        )
        assert response.status_code == 409
        assert response.json() == {
            "code": "opportunity_in_other_tenant",
            "message": "The opportunity already has an onboarding in another tenant",
        }
        assert case["case_uid"] not in response.text and str(tenant) not in response.text
        async with engine.connect() as conn:
            held = (
                await conn.execute(
                    text("SELECT tenant_uid::text FROM runtime.onboarding_case WHERE uid = :u"),
                    {"u": case["case_uid"]},
                )
            ).scalar_one()
        assert held == str(tenant)
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM onboard.tenant WHERE uid = :t"), {"t": other})
        await engine.dispose()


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
        # Marked primary, the way user-service keeps it
        await conn.execute(
            text(
                "INSERT INTO onboard.user_addon_info (user_uid, user_type, okta_login, "
                "is_primary, created_by, updated_by) VALUES (:u, 'external', :e, true, :u, :u)"
            ),
            {"u": user, "e": f"amit.{uuid.uuid4().hex[:8]}@example.com"},
        )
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


async def test_only_an_external_primary_member_can_become_the_primary_user(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = await make_case(client, tenant)
    path = f"/cases/{case['case_uid']}/primary-user"
    # (An internal user cannot be a member of an external tenant: a database check refuses it, so
    # ``user_not_external`` is a second guard, tested in tests/test_case_service.py.)
    secondary = await _new_user(seeded_database, "external", "active", tenant, role=False)
    refused = await client.put(path, json={"user_uid": str(secondary)})
    assert refused.status_code == 422 and refused.json()["code"] == "user_not_primary"
    assert (await client.get(f"/cases/{case['case_uid']}")).json()["primary_user_uid"] is None


async def _new_user(
    seeded_database: str,
    user_type: str,
    status: str,
    tenant: uuid.UUID | None = None,
    *,
    role: bool = True,
) -> uuid.UUID:
    """A user; with ``tenant`` they also belong to it, and hold an active role there if ``role``."""
    engine = create_async_engine(normalize_url(seeded_database))
    async with engine.begin() as conn:
        user = (
            await conn.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name, status, '
                    "created_by, updated_by) VALUES (:t, :e, 'Specialist', :s, "
                    "'ffffffff-ffff-ffff-ffff-ffffffffffff', "
                    "'ffffffff-ffff-ffff-ffff-ffffffffffff') RETURNING uid"
                ),
                {"t": user_type, "s": status, "e": f"owner.{uuid.uuid4().hex[:8]}@example.com"},
            )
        ).scalar_one()
        if tenant is not None:
            who = "'ffffffff-ffff-ffff-ffff-ffffffffffff'"
            await conn.execute(
                text(
                    "INSERT INTO onboard.user_tenant "
                    "(created_by, updated_by, user_uid, tenant_uid) "
                    f"VALUES ({who}, {who}, :u, :t)"
                ),
                {"u": user, "t": tenant},
            )
            if role:
                await conn.execute(
                    text(
                        "INSERT INTO onboard.user_group (created_by, updated_by, user_uid, "
                        "group_uid, tenant_uid) VALUES "
                        f"({who}, {who}, :u, "
                        "(SELECT uid FROM onboard.auth_group WHERE is_active LIMIT 1), :t)"
                    ),
                    {"u": user, "t": tenant},
                )
    await engine.dispose()
    return uuid.UUID(str(user))


async def _owner_in_database(seeded_database: str, case_uid: str) -> uuid.UUID | None:
    engine = create_async_engine(normalize_url(seeded_database))
    async with engine.connect() as conn:
        owner = (
            await conn.execute(
                text("SELECT owner_user_uid FROM runtime.onboarding_case WHERE uid = :u"),
                {"u": case_uid},
            )
        ).scalar_one()
    await engine.dispose()
    return None if owner is None else uuid.UUID(str(owner))


async def test_the_case_is_given_to_a_specialist_replaced_and_repeated(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = await make_case(client, tenant)
    path = f"/cases/{case['case_uid']}/owner"
    first = await _new_user(seeded_database, "internal", "active", OWNING)
    second = await _new_user(seeded_database, "internal", "active", OWNING)

    given = await client.put(path, json={"user_uid": str(first)})
    assert given.status_code == 200
    assert given.json() == {
        "case_uid": case["case_uid"],
        "owner_user_uid": str(first),
        "previous_owner_user_uid": None,
    }
    assert await _owner_in_database(seeded_database, case["case_uid"]) == first

    again = await client.put(path, json={"user_uid": str(first)})
    assert again.status_code == 200 and again.json()["previous_owner_user_uid"] == str(first)

    replaced = await client.put(path, json={"user_uid": str(second)})
    assert replaced.json()["previous_owner_user_uid"] == str(first)
    assert await _owner_in_database(seeded_database, case["case_uid"]) == second


async def test_only_an_active_internal_user_can_own_a_case(
    client: httpx.AsyncClient, tenant: uuid.UUID, seeded_database: str
) -> None:
    case = await make_case(client, tenant)
    path = f"/cases/{case['case_uid']}/owner"
    for user in (
        await _new_user(seeded_database, "external", "active", tenant, role=False),
        await _new_user(seeded_database, "internal", "disabled", OWNING),
        await _new_user(seeded_database, "internal", "active"),  # not in the case's tenant
        await _new_user(seeded_database, "internal", "active", OWNING, role=False),  # no role
        uuid.uuid4(),  # no such user
    ):
        refused = await client.put(path, json={"user_uid": str(user)})
        assert refused.status_code == 422 and refused.json()["code"] == "owner_not_allowed"
    assert await _owner_in_database(seeded_database, case["case_uid"]) is None


async def test_an_unknown_case_cannot_be_given_an_owner(
    client: httpx.AsyncClient, seeded_database: str
) -> None:
    user = await _new_user(seeded_database, "internal", "active")
    response = await client.put(f"/cases/{uuid.uuid4()}/owner", json={"user_uid": str(user)})
    assert response.status_code == 404 and response.json()["code"] == "case_not_found"
