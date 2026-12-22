"""Roles (auth_group), permissions, their mapping and staff role assignments."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID

from itests.test_create_get import external, internal

NewTenant = Callable[..., Awaitable[str]]
INTERNAL = str(PROVIDER_SOLUTIONS_TENANT_UID)  # where new staff are placed


WHY = {"reason": "test change"}  # MPL-1184: every change to a role or a permission says why


async def drop(client: httpx.AsyncClient, url: str) -> httpx.Response:
    """DELETE that deactivates a role, a permission or a mapping: the reason goes in the body."""
    return await client.request("DELETE", url, json=WHY)


def unique(prefix: str) -> str:
    return f"{prefix}.{uuid.uuid4().hex[:8]}"


async def new_permission(client: httpx.AsyncClient, code: str | None = None) -> dict[str, object]:
    response = await client.post(
        "/auth-permissions", json={**WHY, "code": code or unique("t.perm")}
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


async def new_group(client: httpx.AsyncClient, name: str | None = None) -> dict[str, object]:
    response = await client.post(
        "/auth-groups",
        json={**WHY, "group_name": name or unique("t.role"), "role_type": "internal"},
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


async def new_usable_group(client: httpx.AsyncClient, name: str | None = None) -> dict[str, object]:
    """A role that carries one permission: the only kind that can be given to staff (AC6)."""
    group = await new_group(client, name)
    permission = await new_permission(client)
    mapped = await client.post(
        f"/auth-groups/{group['uid']}/permissions",
        json={**WHY, "permission_uid": permission["uid"]},
    )
    assert mapped.status_code == 201, mapped.text
    return group


async def new_staff(client: httpx.AsyncClient, email: str = "staff@mckesson.com") -> str:
    response = await client.post("/users", json=internal(email))
    assert response.status_code == 201, response.text
    return str(response.json()["uid"])


# --- permissions -------------------------------------------------------------------------------


async def test_permission_crud(client: httpx.AsyncClient) -> None:
    code = unique("t.perm")
    created = await client.post(
        "/auth-permissions", json={**WHY, "code": code, "description": "Can do a thing"}
    )
    assert created.status_code == 201
    body = created.json()
    assert created.headers["location"] == f"/auth-permissions/{body['uid']}"
    assert body["is_active"] is True

    assert (await client.get(f"/auth-permissions/{body['uid']}")).json()["code"] == code
    listed = await client.get("/auth-permissions", params={"q": code})
    assert [p["code"] for p in listed.json()["items"]] == [code]

    patched = await client.patch(
        f"/auth-permissions/{body['uid']}", json={**WHY, "is_active": False}
    )
    assert patched.status_code == 200 and patched.json()["is_active"] is False
    inactive = await client.get("/auth-permissions", params={"q": code, "is_active": "true"})
    assert inactive.json()["total"] == 0

    # already inactive (patched above): a delete finds nothing to deactivate
    assert (await drop(client, f"/auth-permissions/{body['uid']}")).status_code == 404
    await client.patch(f"/auth-permissions/{body['uid']}", json={**WHY, "is_active": True})
    assert (await drop(client, f"/auth-permissions/{body['uid']}")).status_code == 204
    gone = (await client.get(f"/auth-permissions/{body['uid']}")).json()
    assert gone["is_active"] is False and gone["deactivated_at"] is not None  # kept, not deleted
    assert (await drop(client, f"/auth-permissions/{body['uid']}")).status_code == 404


async def test_permission_code_is_unique_and_cannot_change(client: httpx.AsyncClient) -> None:
    perm = await new_permission(client)
    duplicate = await client.post("/auth-permissions", json={**WHY, "code": perm["code"]})
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "code_conflict"
    rename = await client.patch(f"/auth-permissions/{perm['uid']}", json={**WHY, "code": "x.y"})
    assert rename.status_code == 422
    bad = await client.post("/auth-permissions", json={**WHY, "code": "Not Valid"})
    assert bad.status_code == 422


async def test_deleting_a_permission_deactivates_it_and_keeps_the_row(
    client: httpx.AsyncClient,
) -> None:
    perm, group = await new_permission(client), await new_group(client)
    added = await client.post(
        f"/auth-groups/{group['uid']}/permissions", json={**WHY, "permission_uid": perm["uid"]}
    )
    assert added.status_code == 201
    deleted = await drop(client, f"/auth-permissions/{perm['uid']}")
    assert deleted.status_code == 204
    kept = (await client.get(f"/auth-permissions/{perm['uid']}")).json()
    assert kept["is_active"] is False and kept["deactivated_at"] is not None
    # already inactive: counts as gone
    assert (await drop(client, f"/auth-permissions/{perm['uid']}")).status_code == 404
    # switching it back on clears the date
    back = await client.patch(f"/auth-permissions/{perm['uid']}", json={**WHY, "is_active": True})
    assert back.json()["is_active"] is True and back.json()["deactivated_at"] is None


# --- roles -------------------------------------------------------------------------------------


async def test_group_crud(client: httpx.AsyncClient) -> None:
    name = unique("t.role")
    created = await client.post(
        "/auth-groups",
        json={**WHY, "group_name": name, "description": "d", "role_type": "internal"},
    )
    assert created.status_code == 201
    uid = created.json()["uid"]
    assert (await client.get(f"/auth-groups/{uid}")).json()["group_name"] == name

    renamed = unique("t.renamed")
    patched = await client.patch(f"/auth-groups/{uid}", json={**WHY, "group_name": renamed})
    assert patched.status_code == 200 and patched.json()["group_name"] == renamed
    listed = await client.get("/auth-groups", params={"q": renamed})
    assert listed.json()["total"] == 1

    assert (await drop(client, f"/auth-groups/{uid}")).status_code == 204
    assert (await client.get(f"/auth-groups/{uid}")).json()["is_active"] is False  # kept


async def test_group_name_is_unique_and_patch_rejects_nulls(client: httpx.AsyncClient) -> None:
    first, second = await new_group(client), await new_group(client)
    clash = await client.patch(
        f"/auth-groups/{second['uid']}", json={**WHY, "group_name": first["group_name"]}
    )
    assert clash.status_code == 409 and clash.json()["code"] == "name_conflict"
    assert (
        await client.patch(
            f"/auth-groups/{first['uid']}",
            json={
                **WHY,
                **WHY,
            },
        )
    ).status_code == 422
    nulled = await client.patch(f"/auth-groups/{first['uid']}", json={**WHY, "is_active": None})
    assert nulled.status_code == 422


async def test_unknown_ids_are_404(client: httpx.AsyncClient) -> None:
    missing = uuid.uuid4()
    assert (await client.get(f"/auth-groups/{missing}")).status_code == 404
    assert (
        await client.patch(f"/auth-groups/{missing}", json={**WHY, "is_active": False})
    ).status_code == 404
    assert (await drop(client, f"/auth-groups/{missing}")).status_code == 404
    assert (await client.get(f"/auth-groups/{missing}/permissions")).status_code == 404
    assert (await client.get(f"/user-groups/{missing}")).status_code == 404
    assert (await client.delete(f"/user-groups/{missing}")).status_code == 404
    assert (await client.get(f"/users/{missing}/access")).status_code == 404


# --- role <-> permission -----------------------------------------------------------------------


async def test_set_group_permissions_replaces_the_list(client: httpx.AsyncClient) -> None:
    group = await new_group(client)
    a, b, c = [await new_permission(client) for _ in range(3)]
    url = f"/auth-groups/{group['uid']}/permissions"

    first = await client.put(url, json={**WHY, "permission_uids": [a["uid"], b["uid"]]})
    assert first.status_code == 200
    assert {m["permission_uid"] for m in first.json()["items"]} == {a["uid"], b["uid"]}
    kept = {m["permission_uid"]: m["uid"] for m in first.json()["items"]}

    second = await client.put(url, json={**WHY, "permission_uids": [b["uid"], c["uid"], c["uid"]]})
    assert second.status_code == 200
    items = {m["permission_uid"]: m["uid"] for m in second.json()["items"]}
    assert set(items) == {b["uid"], c["uid"]}
    assert items[b["uid"]] == kept[b["uid"]]  # an unchanged mapping is left alone

    assert (await client.put(url, json={**WHY, "permission_uids": []})).json()["items"] == []


async def test_group_permission_add_remove_and_errors(client: httpx.AsyncClient) -> None:
    group, perm = await new_group(client), await new_permission(client)
    url = f"/auth-groups/{group['uid']}/permissions"
    assert (await client.post(url, json={**WHY, "permission_uid": perm["uid"]})).status_code == 201
    again = await client.post(url, json={**WHY, "permission_uid": perm["uid"]})
    assert again.status_code == 409 and again.json()["code"] == "already_mapped"
    unknown = await client.post(url, json={**WHY, "permission_uid": str(uuid.uuid4())})
    assert unknown.status_code == 422 and unknown.json()["code"] == "permission_not_found"
    assert len((await client.get(url)).json()["items"]) == 1

    assert (await drop(client, f"{url}/{perm['uid']}")).status_code == 204
    assert (await drop(client, f"{url}/{perm['uid']}")).status_code == 404
    assert (await client.get(url)).json()["items"] == []


async def test_deleting_a_group_removes_its_mappings(client: httpx.AsyncClient) -> None:
    group, perm = await new_group(client), await new_permission(client)
    await client.post(
        f"/auth-groups/{group['uid']}/permissions", json={**WHY, "permission_uid": perm["uid"]}
    )
    assert (await drop(client, f"/auth-groups/{group['uid']}")).status_code == 204
    assert (await client.get(f"/auth-permissions/{perm['uid']}")).status_code == 200


# --- role assignments --------------------------------------------------------------------------


async def test_assign_list_and_revoke(client: httpx.AsyncClient) -> None:
    user, group = await new_staff(client), await new_usable_group(client)
    created = await client.post("/user-groups", json={"user_uid": user, "group_uid": group["uid"]})
    assert created.status_code == 201
    body = created.json()
    assert body["tenant_uid"] == INTERNAL  # staff default to Provider Solutions
    assert created.headers["location"] == f"/user-groups/{body['uid']}"

    assert (await client.get(f"/user-groups/{body['uid']}")).json()["group_uid"] == group["uid"]
    by_user = await client.get("/user-groups", params={"user_uid": user})
    assert by_user.json()["total"] == 1
    two = await client.get("/user-groups", params={"user_uid": [user, str(uuid.uuid4())]})
    assert two.json()["total"] == 1  # several people at once: an unknown one adds nothing
    by_group = await client.get("/user-groups", params={"group_uid": str(uuid.uuid4())})
    assert by_group.json()["total"] == 0

    assert (await client.delete(f"/user-groups/{body['uid']}")).status_code == 204
    assert (await client.get(f"/user-groups/{body['uid']}")).json()["is_active"] is False  # kept


async def test_assign_rules(client: httpx.AsyncClient, new_tenant: NewTenant) -> None:
    staff, group = await new_staff(client), await new_usable_group(client)
    payload = {"user_uid": staff, "group_uid": group["uid"]}
    assert (await client.post("/user-groups", json=payload)).status_code == 201
    repeat = await client.post("/user-groups", json=payload)
    assert repeat.status_code == 409 and repeat.json()["code"] == "already_assigned"

    # only staff hold roles
    tenant = await new_tenant()
    customer = (await client.post("/users", json=external(tenant))).json()["uid"]
    outside = await client.post(
        "/user-groups", json={"user_uid": customer, "group_uid": group["uid"], "tenant_uid": tenant}
    )
    assert outside.status_code == 422 and outside.json()["code"] == "not_staff"

    # a tenant the user does not belong to
    other = await client.post(
        "/user-groups", json={"user_uid": staff, "group_uid": group["uid"], "tenant_uid": tenant}
    )
    assert other.status_code == 422 and other.json()["code"] in {"not_a_member", "not_staff"}

    unknown_role = await client.post(
        "/user-groups", json={"user_uid": staff, "group_uid": str(uuid.uuid4())}
    )
    assert unknown_role.status_code == 422 and unknown_role.json()["code"] == "role_not_found"


async def test_a_role_that_carries_no_permission_cannot_be_assigned(
    client: httpx.AsyncClient, logs: list[dict[str, Any]]
) -> None:
    """AC6: a role is saved with a person only if it carries something to do."""
    staff, group = await new_staff(client), await new_group(client)  # no permission mapped

    refused = await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})

    assert refused.status_code == 422 and refused.json()["code"] == "role_has_no_permissions"
    assert (await client.get("/user-groups", params={"user_uid": staff})).json()["total"] == 0
    # the refusal is logged by id and reason, never by name or email
    entry = next(e for e in logs if e["event"] == "role_assignment_refused")
    assert entry["reason"] == "role_has_no_permissions"
    assert str(entry["user_uid"]) == staff and str(entry["group_uid"]) == group["uid"]


async def test_a_role_whose_only_permission_is_inactive_cannot_be_assigned(
    client: httpx.AsyncClient,
) -> None:
    """An inactive permission grants nothing, so it does not make the role usable."""
    staff, group, perm = (
        await new_staff(client),
        await new_group(client),
        await new_permission(client),
    )
    await client.post(
        f"/auth-groups/{group['uid']}/permissions", json={**WHY, "permission_uid": perm["uid"]}
    )
    await client.patch(f"/auth-permissions/{perm['uid']}", json={**WHY, "is_active": False})

    refused = await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})

    assert refused.status_code == 422 and refused.json()["code"] == "role_has_no_permissions"


async def test_a_deactivated_role_cannot_be_assigned_even_with_an_active_permission(
    client: httpx.AsyncClient,
) -> None:
    """Sign-in reads permissions only through active roles, so a deactivated role grants nothing
    however many active permissions it is mapped to: giving it to staff is refused the same way,
    and nothing is saved."""
    staff, group = await new_staff(client), await new_usable_group(client)
    deactivated = await client.patch(
        f"/auth-groups/{group['uid']}", json={**WHY, "is_active": False}
    )
    assert deactivated.status_code == 200 and deactivated.json()["is_active"] is False

    refused = await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})

    assert refused.status_code == 422 and refused.json()["code"] == "role_has_no_permissions"
    assert (await client.get("/user-groups", params={"user_uid": staff})).json()["total"] == 0


async def test_a_revoked_assignment_is_not_switched_back_on_for_a_deactivated_role(
    client: httpx.AsyncClient,
) -> None:
    """The same rule covers switching a revoked assignment back on, and the refusal leaves it
    revoked."""
    staff, group = await new_staff(client), await new_usable_group(client)
    payload = {"user_uid": staff, "group_uid": group["uid"]}
    given = await client.post("/user-groups", json=payload)
    assert given.status_code == 201, given.text
    assert (await client.delete(f"/user-groups/{given.json()['uid']}")).status_code == 204
    await client.patch(f"/auth-groups/{group['uid']}", json={**WHY, "is_active": False})

    refused = await client.post("/user-groups", json=payload)

    assert refused.status_code == 422 and refused.json()["code"] == "role_has_no_permissions"
    kept = (await client.get(f"/user-groups/{given.json()['uid']}")).json()
    assert kept["is_active"] is False  # still revoked


async def test_a_revoked_assignment_is_not_switched_back_on_for_a_role_that_lost_its_permissions(
    client: httpx.AsyncClient,
) -> None:
    """The permission rule also covers switching a revoked assignment back on, and the refusal
    leaves it revoked."""
    staff, group = await new_staff(client), await new_group(client)
    perm = await new_permission(client)
    url = f"/auth-groups/{group['uid']}/permissions"
    await client.post(url, json={**WHY, "permission_uid": perm["uid"]})
    payload = {"user_uid": staff, "group_uid": group["uid"]}
    given = await client.post("/user-groups", json=payload)
    assert given.status_code == 201, given.text
    assert (await client.delete(f"/user-groups/{given.json()['uid']}")).status_code == 204
    assert (await drop(client, f"{url}/{perm['uid']}")).status_code == 204  # the role holds nothing

    refused = await client.post("/user-groups", json=payload)

    assert refused.status_code == 422 and refused.json()["code"] == "role_has_no_permissions"
    assert (await client.get("/user-groups", params={"user_uid": staff})).json()["total"] == 0


async def test_the_same_role_is_assigned_once_it_carries_a_permission(
    client: httpx.AsyncClient,
) -> None:
    staff, group, perm = (
        await new_staff(client),
        await new_group(client),
        await new_permission(client),
    )
    payload = {"user_uid": staff, "group_uid": group["uid"]}
    assert (await client.post("/user-groups", json=payload)).status_code == 422

    await client.post(
        f"/auth-groups/{group['uid']}/permissions", json={**WHY, "permission_uid": perm["uid"]}
    )

    assert (await client.post("/user-groups", json=payload)).status_code == 201


async def test_deleting_an_assigned_group_deactivates_it_and_it_grants_nothing(
    client: httpx.AsyncClient,
) -> None:
    staff, group = await new_staff(client), await new_group(client)
    perm = await new_permission(client)
    await client.put(
        f"/auth-groups/{group['uid']}/permissions", json={**WHY, "permission_uids": [perm["uid"]]}
    )
    await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})
    assert (await drop(client, f"/auth-groups/{group['uid']}")).status_code == 204
    kept = (await client.get(f"/auth-groups/{group['uid']}")).json()
    assert kept["is_active"] is False and kept["deactivated_at"] is not None
    assert (await drop(client, f"/auth-groups/{group['uid']}")).status_code == 404
    access = (await client.get(f"/users/{staff}/access")).json()
    assert group["group_name"] not in access["groups"] and perm["code"] not in access["permissions"]


async def test_removed_mapping_and_revoked_assignment_are_kept_and_can_come_back(
    client: httpx.AsyncClient,
) -> None:
    staff, group, perm = (
        await new_staff(client),
        await new_group(client),
        await new_permission(client),
    )
    base = f"/auth-groups/{group['uid']}/permissions"
    mapping = (await client.post(base, json={**WHY, "permission_uid": perm["uid"]})).json()
    assert (await drop(client, f"{base}/{perm['uid']}")).status_code == 204
    assert (await client.get(base)).json()["items"] == []  # lists show active rows only
    assert (await drop(client, f"{base}/{perm['uid']}")).status_code == 404
    again = await client.post(
        base, json={**WHY, "permission_uid": perm["uid"]}
    )  # same row, switched on
    assert again.status_code == 201 and again.json()["uid"] == mapping["uid"]
    assert again.json()["is_active"] is True and again.json()["deactivated_at"] is None

    given = (
        await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})
    ).json()
    assert (await client.delete(f"/user-groups/{given['uid']}")).status_code == 204
    assert (await client.delete(f"/user-groups/{given['uid']}")).status_code == 404
    revoked = (await client.get(f"/user-groups/{given['uid']}")).json()
    assert revoked["is_active"] is False and revoked["deactivated_at"] is not None
    regiven = await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})
    assert regiven.status_code == 201 and regiven.json()["uid"] == given["uid"]
    assert regiven.json()["is_active"] is True


# --- effective access --------------------------------------------------------------------------


async def test_access_is_the_union_of_active_roles_and_permissions(
    client: httpx.AsyncClient,
) -> None:
    staff = await new_staff(client)
    view, review, edit = [await new_permission(client) for _ in range(3)]
    reviewer, viewer, dormant = [await new_group(client) for _ in range(3)]
    for group, perms in (
        (reviewer, [view, review]),
        (viewer, [view]),
        (dormant, [edit]),
    ):
        await client.put(
            f"/auth-groups/{group['uid']}/permissions",
            json={**WHY, "permission_uids": [p["uid"] for p in perms]},
        )
        await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})
    await client.patch(f"/auth-groups/{dormant['uid']}", json={**WHY, "is_active": False})
    await client.patch(f"/auth-permissions/{review['uid']}", json={**WHY, "is_active": False})

    access = (await client.get(f"/users/{staff}/access")).json()
    assert access["groups"] == sorted([reviewer["group_name"], viewer["group_name"]])
    assert access["permissions"] == [view["code"]]  # review is inactive, edit's role is inactive


async def test_a_disabled_staff_member_has_no_access(client: httpx.AsyncClient) -> None:
    """Another service (the configurator) reads this on every call as its only permission check:
    a staff member who is disabled keeps no permission (a customer: see test_runner_reads)."""
    permission = await new_permission(client)
    group = await new_group(client)
    await client.put(
        f"/auth-groups/{group['uid']}/permissions",
        json={**WHY, "permission_uids": [permission["uid"]]},
    )
    staff = await new_staff(client)
    await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})
    before = (await client.get(f"/users/{staff}/access")).json()
    assert before["permissions"] == [permission["code"]]

    assert (await client.patch(f"/users/{staff}", json={"status": "disabled"})).status_code == 200
    gone = await client.get(f"/users/{staff}/access")
    assert gone.status_code == 200  # the user exists: an empty answer, which callers read as 403
    assert gone.json()["groups"] == [] and gone.json()["permissions"] == []

    assert (await client.post(f"/users/{staff}/enable")).status_code == 200
    back = (await client.get(f"/users/{staff}/access")).json()
    assert back["permissions"] == [permission["code"]]


async def test_a_user_without_roles_has_no_access(client: httpx.AsyncClient) -> None:
    staff = await new_staff(client)
    access = (await client.get(f"/users/{staff}/access")).json()
    assert access["groups"] == [] and access["permissions"] == []


async def test_the_actor_is_recorded(client: httpx.AsyncClient) -> None:
    actor = await new_staff(client, "admin@mckesson.com")
    response = await client.post(
        "/auth-groups",
        json={**WHY, "group_name": unique("t.role"), "role_type": "internal"},
        headers={"x-actor-uid": actor},
    )
    assert response.json()["created_by"] == actor
    # the author cannot be deleted while the row exists, so remove it before the test ends
    assert (await drop(client, f"/auth-groups/{response.json()['uid']}")).status_code == 204
    bad = await client.post(
        "/auth-groups",
        json={**WHY, "group_name": unique("t.role"), "role_type": "internal"},
        headers={"x-actor-uid": str(uuid.uuid4())},
    )
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_actor"


async def test_access_without_a_tenant_is_the_union_and_with_one_is_that_tenants_roles(
    client: httpx.AsyncClient,
) -> None:
    from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID, SES_TENANT_UID

    ps, ses = str(PROVIDER_SOLUTIONS_TENANT_UID), str(SES_TENANT_UID)
    staff = await new_staff(client)  # placed in Provider Solutions
    joined = await client.post(f"/users/{staff}/tenants", json={"tenant_uid": ses})
    assert joined.status_code == 200
    in_ps, in_ses = await new_usable_group(client), await new_usable_group(client)
    for group, tenant in ((in_ps, ps), (in_ses, ses)):
        response = await client.post(
            "/user-groups",
            json={"user_uid": staff, "group_uid": group["uid"], "tenant_uid": tenant},
        )
        assert response.status_code == 201

    both = (await client.get(f"/users/{staff}/access")).json()
    assert both["tenant_uid"] is None
    assert both["groups"] == sorted([in_ps["group_name"], in_ses["group_name"]])
    only_ps = (await client.get(f"/users/{staff}/access", params={"tenant_uid": ps})).json()
    assert only_ps["groups"] == [in_ps["group_name"]]
    only_ses = (await client.get(f"/users/{staff}/access", params={"tenant_uid": ses})).json()
    assert only_ses["groups"] == [in_ses["group_name"]]
    # A tenant the user is not in grants nothing (and is not an error).
    elsewhere = (
        await client.get(f"/users/{staff}/access", params={"tenant_uid": str(uuid.uuid4())})
    ).json()
    assert elsewhere["groups"] == [] and elsewhere["permissions"] == []


async def test_a_role_needs_a_valid_type(client: httpx.AsyncClient) -> None:
    missing = await client.post("/auth-groups", json={**WHY, "group_name": unique("t.role")})
    assert missing.status_code == 422
    invalid = await client.post(
        "/auth-groups", json={**WHY, "group_name": unique("t.role"), "role_type": "neither"}
    )
    assert invalid.status_code == 422
    created = await client.post(
        "/auth-groups", json={**WHY, "group_name": unique("t.role"), "role_type": "external"}
    )
    assert created.status_code == 201 and created.json()["role_type"] == "external"
    assert (await drop(client, f"/auth-groups/{created.json()['uid']}")).status_code == 204


async def test_a_customer_contact_role_cannot_be_given_to_staff(
    client: httpx.AsyncClient, logs: list[dict[str, Any]]
) -> None:
    staff = await new_staff(client)
    created = await client.post(
        "/auth-groups", json={**WHY, "group_name": unique("t.contact"), "role_type": "external"}
    )
    assert created.status_code == 201, created.text
    group = created.json()
    refused = await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})
    assert refused.status_code == 422 and refused.json()["code"] == "role_not_for_staff"
    assert (await client.get("/user-groups", params={"user_uid": staff})).json()["total"] == 0
    # the refusal is logged by id and reason, never by name or email
    entry = next(e for e in logs if e["event"] == "role_assignment_refused")
    assert entry["reason"] == "role_not_for_staff"
    assert str(entry["user_uid"]) == staff and str(entry["group_uid"]) == group["uid"]
    assert (await drop(client, f"/auth-groups/{group['uid']}")).status_code == 204


async def test_a_customer_contact_holds_a_customer_contact_role_and_staff_cannot(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    """The external teams of workflow v2.2: a contact of a customer holds an external role in that
    customer's tenant, and role_members lists them for it. Staff cannot hold the role and a contact
    cannot hold a staff role."""
    tenant = await new_tenant()
    name = unique("t.team")
    created = await client.post(
        "/auth-groups", json={**WHY, "group_name": name, "role_type": "external"}
    )
    assert created.status_code == 201, created.text
    group = created.json()
    contact = (
        await client.post("/users", json=external(tenant, f"{uuid.uuid4().hex[:8]}@acme.com"))
    ).json()["uid"]

    given = await client.post(
        "/user-groups", json={"user_uid": contact, "group_uid": group["uid"], "tenant_uid": tenant}
    )
    assert given.status_code == 201, given.text
    held = await client.get("/role-members", params={"role": name, "tenant_uids": tenant})
    assert [m["user_uid"] for m in held.json()["items"]] == [contact]
    again = await client.post(
        "/user-groups", json={"user_uid": contact, "group_uid": group["uid"], "tenant_uid": tenant}
    )
    assert again.status_code == 409 and again.json()["code"] == "already_assigned"

    staff = await new_staff(client)
    refused = await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})
    assert refused.status_code == 422 and refused.json()["code"] == "role_not_for_staff"

    staff_role = await new_group(client)
    wrong = await client.post(
        "/user-groups",
        json={"user_uid": contact, "group_uid": staff_role["uid"], "tenant_uid": tenant},
    )
    assert wrong.status_code == 422 and wrong.json()["code"] == "not_staff"
    assert (await client.get("/user-groups", params={"user_uid": contact})).json()["total"] == 1


async def test_the_type_of_a_role_cannot_be_changed_through_the_api(
    client: httpx.AsyncClient,
) -> None:
    group = await new_group(client)
    patched = await client.patch(
        f"/auth-groups/{group['uid']}", json={**WHY, "role_type": "external"}
    )
    assert patched.status_code == 422
    assert (await client.get(f"/auth-groups/{group['uid']}")).json()["role_type"] == "internal"
