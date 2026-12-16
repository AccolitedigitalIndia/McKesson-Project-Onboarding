"""PUT /tenants/{uid}/primary-contact and GET /tenants/{uid}/primary-users."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable

import httpx
import pytest
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID

from app.main import create_app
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


async def test_a_primary_with_no_primary_here_is_added_as_a_member(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    one, two = await new_tenant(), await new_tenant()
    first = (await put(client, one, contact("boss@example.com"))).json()
    again = (await put(client, two, contact("boss@example.com"))).json()
    assert again["user_uid"] == first["user_uid"]
    assert again["outcome"] == "member_added" and again["is_primary"] is True


async def test_a_plain_user_of_another_customer_is_added_not_made_primary(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    one, two = await new_tenant(), await new_tenant()
    await put(client, one, contact("boss@example.com"))
    member = (await put(client, one, contact("member@example.com"))).json()
    added = (await put(client, two, contact("member@example.com"))).json()
    assert added["user_uid"] == member["user_uid"]
    assert added["outcome"] == "member_added" and added["is_primary"] is False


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
