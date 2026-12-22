"""GET /tenants/{tenant}/staff/{user}: may this user be given a case worked in the tenant?"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

import httpx
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID

from itests.test_create_get import external
from itests.test_roles_and_permissions import new_staff, new_usable_group

NewTenant = Callable[..., Awaitable[str]]
INTERNAL = str(PROVIDER_SOLUTIONS_TENANT_UID)


async def ask(client: httpx.AsyncClient, tenant: str, user: str) -> httpx.Response:
    return await client.get(f"/tenants/{tenant}/staff/{user}")


async def test_a_staff_member_with_a_role_is_active_internal_a_member_and_names_the_role(
    client: httpx.AsyncClient,
) -> None:
    user, group = await new_staff(client), await new_usable_group(client)
    assert (
        await client.post("/user-groups", json={"user_uid": user, "group_uid": group["uid"]})
    ).status_code == 201
    response = await ask(client, INTERNAL, user)
    assert response.status_code == 200
    assert response.json() == {
        "user_uid": user,
        "tenant_uid": INTERNAL,
        "active_internal": True,
        "member": True,
        "roles": [group["group_name"]],
    }


async def test_a_staff_member_without_a_role_has_none(client: httpx.AsyncClient) -> None:
    user = await new_staff(client)
    out = (await ask(client, INTERNAL, user)).json()
    assert out["active_internal"] is True and out["member"] is True and out["roles"] == []


async def test_a_disabled_staff_member_is_not_active(client: httpx.AsyncClient) -> None:
    user = await new_staff(client)
    assert (await client.delete(f"/users/{user}")).status_code == 204
    assert (await ask(client, INTERNAL, user)).json()["active_internal"] is False


async def test_a_user_of_another_tenant_is_not_a_member(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    user = await new_staff(client)
    elsewhere = await new_tenant()
    out = (await ask(client, elsewhere, user)).json()
    assert out["member"] is False and out["active_internal"] is True


async def test_an_external_user_is_not_staff(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    made = await client.post("/users", json=external(tenant))
    out = (await ask(client, tenant, made.json()["uid"])).json()
    assert out["active_internal"] is False and out["member"] is True


async def test_an_unknown_user_is_a_404(client: httpx.AsyncClient) -> None:
    response = await ask(client, INTERNAL, str(uuid.uuid4()))
    assert response.status_code == 404
    assert "user_not_found" in response.text


async def test_a_role_held_in_one_tenant_is_not_listed_for_another(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    """A role is held in one tenant (``user_group.tenant_uid``): the one held at Provider Solutions
    does not show for any other tenant."""
    user, group = await new_staff(client), await new_usable_group(client)
    assert (
        await client.post("/user-groups", json={"user_uid": user, "group_uid": group["uid"]})
    ).status_code == 201
    assert (await ask(client, INTERNAL, user)).json()["roles"] == [group["group_name"]]
    assert (await ask(client, await new_tenant(), user)).json()["roles"] == []
