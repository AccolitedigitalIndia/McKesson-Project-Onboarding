"""PUT /tenants/{uid}/primary-contact and GET /tenants/{uid}/primary-users."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable

import httpx
import pytest
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID, normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from structlog.testing import capture_logs

from app.main import create_app
from itests.test_create_get import internal
from testing.helpers import TEST_SERVICE_TOKEN, AsTheRouteCaller, make_settings

NewTenant = Callable[..., Awaitable[str]]


def contact(email: str = "amit.patel@example.com", **extra: str) -> dict[str, str]:
    return {"email": email, "first_name": "Amit", "last_name": "Patel", **extra}


@pytest.fixture(autouse=True)
def _system(system_user: None) -> None:
    """The service writes as the system user."""


async def put(client: httpx.AsyncClient, tenant: str, body: dict[str, str]) -> httpx.Response:
    return await client.put(f"/tenants/{tenant}/primary-contact", json=body)


async def test_a_new_contact_becomes_the_pending_primary_user(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    response = await put(client, tenant, contact())
    assert response.status_code == 200
    out = response.json()
    assert out["outcome"] == "created" and out["is_primary"] is True
    user = (await client.get(f"/users/{out['user_uid']}")).json()
    assert user["status"] == "pending_approval"
    assert user["display_name"] == "Amit Patel"
    assert user["tenant_uids"] == [tenant]
    listed = (await client.get(f"/tenants/{tenant}/primary-users")).json()
    assert listed == {"user_uids": [out["user_uid"]], "member_count": 1}


async def test_the_same_contact_again_changes_nothing(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    first = (await put(client, tenant, contact())).json()
    again = (await put(client, tenant, contact("AMIT.Patel@Example.com"))).json()
    assert again == {"user_uid": first["user_uid"], "outcome": "unchanged", "is_primary": True}


async def test_a_wrong_email_is_corrected_while_the_user_is_untouched(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    first = (await put(client, tenant, contact("typo@example.com"))).json()
    fixed = await put(
        client, tenant, contact("right@example.com", current_user_uid=first["user_uid"])
    )
    assert fixed.json() == {
        "user_uid": first["user_uid"],
        "outcome": "corrected",
        "is_primary": True,
    }
    assert (await client.get(f"/users/{first['user_uid']}")).json()["email"] == "right@example.com"


async def test_an_invited_user_is_not_corrected(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    first = (await put(client, tenant, contact("typo@example.com"))).json()
    await client.patch(f"/users/{first['user_uid']}", json={"status": "invited"})
    response = await put(
        client, tenant, contact("right@example.com", current_user_uid=first["user_uid"])
    )
    assert response.status_code == 409
    assert response.json()["code"] == "primary_user_already_invited"


async def test_a_correction_to_an_email_another_user_has_is_refused(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    one, two = await new_tenant(), await new_tenant()
    await put(client, two, contact("taken@example.com"))
    first = (await put(client, one, contact("typo@example.com"))).json()
    response = await put(
        client, one, contact("taken@example.com", current_user_uid=first["user_uid"])
    )
    assert response.status_code == 409
    assert response.json()["code"] == "email_in_use"


async def test_a_second_contact_joins_without_being_primary(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    first = (await put(client, tenant, contact())).json()
    second = (await put(client, tenant, contact("other@example.com"))).json()
    assert second["outcome"] == "created" and second["is_primary"] is False
    listed = (await client.get(f"/tenants/{tenant}/primary-users")).json()
    assert listed == {"user_uids": [first["user_uid"]], "member_count": 2}


async def test_the_primary_of_another_customer_cannot_be_a_second_primary_here(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    one, two = await new_tenant(), await new_tenant()
    await put(client, one, contact("boss@example.com"))
    await put(client, two, contact("other@example.com"))
    response = await put(client, two, contact("boss@example.com"))
    assert response.status_code == 409
    assert response.json()["code"] == "primary_user_conflict"


async def test_the_same_pending_person_leads_two_customers_when_neither_has_another_primary(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    """One person, two onboardings: one user in two tenants (never a second account)."""
    one, two = await new_tenant(), await new_tenant()
    first = (await put(client, one, contact("boss@example.com"))).json()
    response = await put(client, two, contact("boss@example.com"))
    assert response.status_code == 200
    body = response.json()
    assert body["user_uid"] == first["user_uid"] and body["outcome"] == "member_added"
    assert body["is_primary"] is True
    assert (await client.get(f"/tenants/{two}/primary-users")).json()["member_count"] == 1


async def test_a_pending_user_made_by_this_flow_is_added_and_gets_a_profile(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    one, two = await new_tenant(), await new_tenant()
    await put(client, one, contact("boss@example.com"))
    member = (await put(client, one, contact("member@example.com"))).json()
    added = (await put(client, two, contact("member@example.com"))).json()
    assert added["user_uid"] == member["user_uid"]
    # tenant two had no primary: the linked user is its primary, and its profile says so
    assert added["outcome"] == "member_added" and added["is_primary"] is True
    assert (await client.get(f"/tenants/{two}/primary-users")).json() == {
        "user_uids": [member["user_uid"]],
        "member_count": 1,
    }


async def test_a_linked_user_is_not_primary_where_the_tenant_has_one(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    one, two = await new_tenant(), await new_tenant()
    await put(client, one, contact("boss@example.com"))
    member = (await put(client, one, contact("member@example.com"))).json()
    boss_two = (await put(client, two, contact("boss.two@example.com"))).json()
    added = (await put(client, two, contact("member@example.com"))).json()
    assert added["user_uid"] == member["user_uid"]
    assert added["outcome"] == "member_added" and added["is_primary"] is False
    assert (await client.get(f"/tenants/{two}/primary-users")).json() == {
        "user_uids": [boss_two["user_uid"]],
        "member_count": 2,
    }


async def test_an_active_user_of_another_customer_is_not_pulled_into_this_tenant(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    one, two = await new_tenant(), await new_tenant()
    await put(client, one, contact("boss@example.com"))
    member = (await put(client, one, contact("member@example.com"))).json()
    await client.patch(f"/users/{member['user_uid']}", json={"status": "active"})
    with capture_logs() as logs:
        response = await put(client, two, contact("member@example.com"))
    assert response.status_code == 409
    assert response.json()["code"] == "existing_user_not_linkable"
    assert (await client.get(f"/tenants/{two}/primary-users")).json()["member_count"] == 0
    [warning] = [e for e in logs if e["event"] == "existing_user_not_linkable"]
    assert warning["log_level"] == "warning" and warning["user_uid"] == uuid.UUID(
        member["user_uid"]
    )
    assert "member@example.com" not in repr(logs)


async def test_a_pending_user_made_by_another_caller_is_not_linked(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    one, two = await new_tenant(), await new_tenant()
    await put(client, one, contact("boss@example.com"))
    other = await client.post("/users", json=internal("someone@mckesson.com"))
    assert other.status_code == 201
    await put(client, one, contact("member@example.com"))
    response = await client.put(
        f"/tenants/{two}/primary-contact",
        json=contact("member@example.com"),
        headers={"x-actor-uid": other.json()["uid"]},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "existing_user_not_linkable"


async def test_a_member_with_no_profile_gets_one_and_is_primary_when_there_is_none(
    client: httpx.AsyncClient, new_tenant: NewTenant, database_url: str
) -> None:
    tenant = await new_tenant()
    made = (await put(client, tenant, contact())).json()
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM onboard.user_addon_info WHERE user_uid = :u"),
            {"u": made["user_uid"]},
        )
    again = (await put(client, tenant, contact())).json()
    async with engine.connect() as conn:
        flag = await conn.scalar(
            text("SELECT is_primary FROM onboard.user_addon_info WHERE user_uid = :u"),
            {"u": made["user_uid"]},
        )
    await engine.dispose()
    assert again == {"user_uid": made["user_uid"], "outcome": "unchanged", "is_primary": True}
    assert flag is True


async def test_an_actor_that_is_no_user_is_422_actor_not_found(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    response = await client.put(
        f"/tenants/{tenant}/primary-contact",
        json=contact(),
        headers={"x-actor-uid": str(uuid.uuid4())},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "actor_not_found"
    assert (await client.get(f"/tenants/{tenant}/primary-users")).json()["member_count"] == 0


async def test_an_unknown_or_internal_tenant_is_404(client: httpx.AsyncClient) -> None:
    assert (await put(client, str(uuid.uuid4()), contact())).status_code == 404
    assert (await put(client, str(PROVIDER_SOLUTIONS_TENANT_UID), contact())).status_code == 404


async def test_a_bad_body_is_422(client: httpx.AsyncClient, new_tenant: NewTenant) -> None:
    tenant = await new_tenant()
    assert (await put(client, tenant, {"first_name": "A"})).status_code == 422
    assert (await put(client, tenant, {"email": "not-an-email"})).status_code == 422


async def test_only_the_workflow_runner_may_call(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    headers = {"x-service-token": TEST_SERVICE_TOKEN}
    assert (
        await client.put(f"/tenants/{tenant}/primary-contact", json=contact(), headers=headers)
    ).status_code == 403
    assert (
        await client.get(f"/tenants/{tenant}/primary-users", headers=headers)
    ).status_code == 403


async def test_two_simultaneous_contacts_make_one_primary(
    database_url: str, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    app = create_app(make_settings(database_url))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", auth=AsTheRouteCaller(app)
        ) as c:
            a, b = await asyncio.gather(
                put(c, tenant, contact("a@example.com")), put(c, tenant, contact("b@example.com"))
            )
            listed = (await c.get(f"/tenants/{tenant}/primary-users")).json()
    assert a.status_code == b.status_code == 200
    assert sorted([a.json()["is_primary"], b.json()["is_primary"]]) == [False, True]
    assert len(listed["user_uids"]) == 1 and listed["member_count"] == 2


async def test_current_user_uid_must_be_a_user_of_the_tenant(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    here, elsewhere = await new_tenant(), await new_tenant()
    other = (await put(client, elsewhere, contact("someone.else@example.com"))).json()
    response = await put(
        client, here, contact("new.address@example.com", current_user_uid=other["user_uid"])
    )
    assert response.status_code == 422
    assert response.json()["code"] == "current_user_not_in_tenant"


async def test_a_disabled_user_is_not_linked_in_as_the_contact(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    first, second = await new_tenant(), await new_tenant()
    made = (await put(client, first, contact("gone.away@example.com"))).json()
    disabled = await client.delete(f"/users/{made['user_uid']}")
    assert disabled.status_code in (200, 204)
    response = await put(client, second, contact("gone.away@example.com"))
    assert response.status_code == 409 and response.json()["code"] == "user_disabled"
