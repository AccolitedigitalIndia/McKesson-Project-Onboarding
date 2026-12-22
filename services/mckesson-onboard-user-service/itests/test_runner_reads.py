"""What the workflow runner reads: tenants by id, who holds a role, who is staff of a tenant."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

import httpx
from mckesson_db import INTERNAL_TENANT_UID, PROVIDER_SOLUTIONS_TENANT_UID

from app.callers import WORKFLOW_RUNNER
from itests.test_create_get import external
from itests.test_roles_and_permissions import WHY, new_staff, new_usable_group
from testing.helpers import TEST_SERVICE_TOKENS

NewTenant = Callable[..., Awaitable[str]]
INTERNAL = str(PROVIDER_SOLUTIONS_TENANT_UID)


async def assign(
    client: httpx.AsyncClient, user: str, group: object, tenant: str = INTERNAL
) -> None:
    response = await client.post(
        "/user-groups", json={"user_uid": user, "group_uid": group, "tenant_uid": tenant}
    )
    assert response.status_code == 201, response.text


# --- tenants -----------------------------------------------------------------------------------


async def test_a_tenant_is_read_by_uid_and_in_a_batch(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    one, two = await new_tenant(), await new_tenant()
    got = await client.get(f"/tenants/{one}")
    assert got.status_code == 200
    body = got.json()
    assert (body["uid"], body["tenant_type"], body["status"]) == (one, "external", "active")
    assert body["tenant_code"] and body["name"]

    missing = str(uuid.uuid4())
    batch = await client.get("/tenants", params={"uids": f"{one},{two},{missing}"})
    assert batch.status_code == 200
    assert {t["uid"] for t in batch.json()["items"]} == {one, two}  # the unknown one is left out

    assert (await client.get(f"/tenants/{missing}")).status_code == 404


async def test_the_batch_refuses_a_bad_or_a_too_long_list(client: httpx.AsyncClient) -> None:
    bad = await client.get("/tenants", params={"uids": "not-a-uuid"})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_uids"
    many = ",".join(str(uuid.uuid4()) for _ in range(201))
    assert (await client.get("/tenants", params={"uids": many})).status_code == 422


# --- who holds a role --------------------------------------------------------------------------


async def test_role_members_are_the_active_staff_who_hold_the_role(
    client: httpx.AsyncClient,
) -> None:
    group = await new_usable_group(client)
    name = str(group["group_name"])
    holder = await new_staff(client, f"holder-{uuid.uuid4().hex[:6]}@mckesson.com")
    other = await new_staff(client, f"other-{uuid.uuid4().hex[:6]}@mckesson.com")
    await assign(client, holder, group["uid"])

    found = await client.get("/role-members", params={"role": name})
    assert found.status_code == 200
    assert found.json()["role"] == name
    assert [m["user_uid"] for m in found.json()["items"]] == [holder]
    assert "email" not in found.json()["items"][0]
    assert other not in [m["user_uid"] for m in found.json()["items"]]

    # a disabled user is not offered
    assert (await client.patch(f"/users/{holder}", json={"status": "disabled"})).status_code == 200
    again = await client.get("/role-members", params={"role": name})
    assert again.json()["items"] == []


async def test_role_members_can_be_limited_to_tenants(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    group = await new_usable_group(client)
    name = str(group["group_name"])
    holder = await new_staff(client, f"h-{uuid.uuid4().hex[:6]}@mckesson.com")
    await assign(client, holder, group["uid"])

    inside = await client.get("/role-members", params={"role": name, "tenant_uids": INTERNAL})
    assert [m["user_uid"] for m in inside.json()["items"]] == [holder]
    outside = await client.get(
        "/role-members", params={"role": name, "tenant_uids": str(uuid.uuid4())}
    )
    assert outside.json()["items"] == []
    empty = await client.get("/role-members", params={"role": name, "tenant_uids": ""})
    assert empty.json()["items"] == []  # asked for no tenants: nobody
    bad = await client.get("/role-members", params={"role": name, "tenant_uids": "nope"})
    assert bad.status_code == 422


async def test_a_role_held_in_another_tenant_does_not_count(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    """A contact of two customers who holds the external role only at the first is listed for that
    one and not for the second, although they are a member of both (the holding is per tenant)."""
    tenant_a, tenant_b = await new_tenant(), await new_tenant()
    group = (
        await client.post(
            "/auth-groups",
            json={**WHY, "group_name": f"t.team.{uuid.uuid4().hex[:6]}", "role_type": "external"},
        )
    ).json()
    email = f"c-{uuid.uuid4().hex[:6]}@acme.com"
    contact = (await client.post("/users", json=external(tenant_a, email))).json()["uid"]
    joined = await client.post(f"/users/{contact}/tenants", json={"tenant_uid": tenant_b})
    assert joined.status_code in {200, 201}, joined.text
    await assign(client, contact, group["uid"], tenant_a)

    name = group["group_name"]

    async def members(*tenants: str) -> list[str]:
        response = await client.get(
            "/role-members", params={"role": name, "tenant_uids": ",".join(tenants)}
        )
        assert response.status_code == 200, response.text
        return [m["user_uid"] for m in response.json()["items"]]

    assert await members(tenant_a) == [contact]
    assert await members(tenant_b) == []  # a member of B, but the role is held at A
    assert await members(tenant_a, tenant_b) == [contact]  # once, not twice


async def test_an_unknown_role_has_no_members(client: httpx.AsyncClient) -> None:
    response = await client.get("/role-members", params={"role": "no.such.role"})
    assert response.status_code == 200 and response.json()["items"] == []


# --- staff check -------------------------------------------------------------------------------


async def test_staff_check_needs_an_active_internal_user_with_a_role_in_the_tenant(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    staff = await new_staff(client, f"s-{uuid.uuid4().hex[:6]}@mckesson.com")
    group = await new_usable_group(client)

    # in the tenant but no role: not eligible
    no_role = await client.get(f"/users/{staff}/staff-check", params={"tenant_uid": INTERNAL})
    assert no_role.status_code == 200 and no_role.json()["eligible"] is False

    await assign(client, staff, group["uid"])
    ok = await client.get(f"/users/{staff}/staff-check", params={"tenant_uid": INTERNAL})
    assert ok.json()["eligible"] is True

    # a role does not make a member of ANOTHER tenant
    elsewhere = await client.get(
        f"/users/{staff}/staff-check", params={"tenant_uid": str(uuid.uuid4())}
    )
    assert elsewhere.json()["eligible"] is False

    # a customer contact is never staff
    tenant = await new_tenant()
    customer = (await client.post("/users", json=external(tenant))).json()["uid"]
    contact = await client.get(f"/users/{customer}/staff-check", params={"tenant_uid": tenant})
    assert contact.json()["eligible"] is False

    # a disabled staff member is not eligible
    assert (await client.patch(f"/users/{staff}", json={"status": "disabled"})).status_code == 200
    off = await client.get(f"/users/{staff}/staff-check", params={"tenant_uid": INTERNAL})
    assert off.json()["eligible"] is False


async def test_staff_check_counts_active_roles_only(client: httpx.AsyncClient) -> None:
    """A staff member whose only role was deactivated is not eligible any more."""
    staff = await new_staff(client, f"r-{uuid.uuid4().hex[:6]}@mckesson.com")
    group = await new_usable_group(client)
    await assign(client, staff, group["uid"])
    live = await client.get(f"/users/{staff}/staff-check", params={"tenant_uid": INTERNAL})
    assert live.json()["eligible"] is True
    off = await client.patch(f"/auth-groups/{group['uid']}", json={**WHY, "is_active": False})
    assert off.status_code == 200, off.text
    gone = await client.get(f"/users/{staff}/staff-check", params={"tenant_uid": INTERNAL})
    assert gone.json()["eligible"] is False


# --- what the runner may not do (real database) --------------------------------------------------

RUNNER = {"x-service-token": TEST_SERVICE_TOKENS[WORKFLOW_RUNNER]}


async def test_the_runner_cannot_reach_staff_or_internal_tenants(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    """The service keeps the runner to customers, whatever the runner sends (ADR-0008)."""
    staff = await new_staff(client, f"r-{uuid.uuid4().hex[:6]}@mckesson.com")
    tenant = await new_tenant()
    super_tenant = str(INTERNAL_TENANT_UID)

    internal_user = {"user_type": "internal", "email": "x@mckesson.com", "display_name": "X"}
    made = await client.post("/users", json=internal_user, headers=RUNNER)
    assert made.status_code == 422 and made.json()["code"] == "runner_external_only"

    # an internal tenant, a staff user and a missing one are one answer: a leaked key learns nothing
    in_super = await client.post("/users", json=external(super_tenant), headers=RUNNER)
    assert in_super.status_code == 404 and in_super.json()["code"] == "not_found"

    # a contact the runner makes is pending_approval (never active), whatever it sends
    made_contact = await client.post("/users", json=external(tenant), headers=RUNNER)
    assert made_contact.status_code == 201 and made_contact.json()["status"] == "pending_approval"
    contact = made_contact.json()["uid"]
    active = await client.post(
        "/users",
        json={**external(tenant, "act@acme.com"), "status": "active"},
        headers=RUNNER,
    )
    assert active.status_code == 422 and active.json()["code"] == "runner_status_refused"
    for internal_tenant in (super_tenant, INTERNAL):
        refused = await client.post(
            f"/users/{contact}/tenants", json={"tenant_uid": internal_tenant}, headers=RUNNER
        )
        assert refused.status_code == 404 and refused.json()["code"] == "not_found"
    staff_added = await client.post(
        f"/users/{staff}/tenants", json={"tenant_uid": tenant}, headers=RUNNER
    )
    assert staff_added.status_code == 404 and staff_added.json()["code"] == "not_found"

    # an internal tenant's code is refused as well, even with create_tenant
    by_code = await client.post(
        f"/users/{contact}/tenants",
        json={"tenant_code": "PS", "create_tenant": True},
        headers=RUNNER,
    )
    assert by_code.status_code == 404 and by_code.json()["code"] == "not_found"


async def test_a_customer_contact_has_no_access(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    """/access is read by other services as a permission check: a customer contact gets nothing,
    whatever role names it might hold, and the call is an empty 200 (read as a refusal)."""
    tenant = await new_tenant()
    contact = (await client.post("/users", json=external(tenant), headers=RUNNER)).json()["uid"]
    got = await client.get(f"/users/{contact}/access", headers=RUNNER)
    assert got.status_code == 200
    assert got.json()["groups"] == [] and got.json()["permissions"] == []


async def test_the_runner_lists_one_tenant_or_one_email_only(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    await client.post("/users", json=external(tenant, "one@acme.com"), headers=RUNNER)
    assert (await client.get("/users", headers=RUNNER)).status_code == 422
    assert (
        await client.get("/users", params={"tenant_uid": tenant, "q": "one"}, headers=RUNNER)
    ).status_code == 422
    by_tenant = await client.get("/users", params={"tenant_uid": tenant}, headers=RUNNER)
    assert by_tenant.json()["total"] == 1
    by_email = await client.get("/users", params={"email": "one@acme.com"}, headers=RUNNER)
    assert by_email.json()["total"] == 1


async def test_a_customer_role_is_listed_per_tenant_only(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    name = f"t.ext.{uuid.uuid4().hex[:6]}"
    made = await client.post(
        "/auth-groups", json={**WHY, "group_name": name, "role_type": "external"}
    )
    assert made.status_code == 201, made.text
    refused = await client.get("/role-members", params={"role": name})
    assert refused.status_code == 422 and refused.json()["code"] == "tenant_uids_required"
    ok = await client.get("/role-members", params={"role": name, "tenant_uids": await new_tenant()})
    assert ok.status_code == 200 and ok.json()["items"] == []


# --- display names, a contact's membership, the bounce list (what the runner reads of people) ---


async def test_display_names_are_given_for_known_ids_only(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    contact = (await client.post("/users", json=external(tenant))).json()["uid"]
    staff = await new_staff(client, f"n-{uuid.uuid4().hex[:6]}@mckesson.com")
    unknown = str(uuid.uuid4())
    got = await client.get("/users/display-names", params={"uids": f"{contact},{staff},{unknown}"})
    assert got.status_code == 200, got.text
    names = {i["uid"]: i["display_name"] for i in got.json()["items"]}
    assert set(names) == {contact, staff}  # an id nobody has is left out
    assert all(set(i) == {"uid", "display_name"} for i in got.json()["items"])  # nothing else
    assert (await client.get("/users/display-names", params={"uids": "nope"})).status_code == 422
    many = ",".join(str(uuid.uuid4()) for _ in range(101))
    refused = await client.get("/users/display-names", params={"uids": many})
    assert refused.status_code == 422  # too long a list (the query length check, then the count)


async def test_a_contacts_membership_names_the_status_the_primary_flag_and_the_tenants(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    first, second = await new_tenant(), await new_tenant()
    made = (await client.post("/users", json=external(first))).json()
    contact = made["uid"]
    joined = await client.post(f"/users/{contact}/tenants", json={"tenant_uid": second})
    assert joined.status_code in {200, 201}, joined.text
    got = await client.get(f"/users/{contact}/membership")
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["user_uid"] == contact and body["status"] == made["status"]
    assert isinstance(body["is_primary"], bool)
    assert set(body["tenant_uids"]) == {first, second}
    assert "email" not in body and "display_name" not in body
    # staff and an unknown id are one answer
    staff = await new_staff(client, f"m-{uuid.uuid4().hex[:6]}@mckesson.com")
    for who in (staff, str(uuid.uuid4())):
        refused = await client.get(f"/users/{who}/membership")
        assert refused.status_code == 404 and refused.json()["code"] == "not_found"


async def _bounced(client: httpx.AsyncClient, tenant: str, email: str, event: str) -> str:
    made = await client.post("/users", json={**external(tenant, email), "status": "invited"})
    assert made.status_code == 201, made.text
    contact = made.json()["uid"]
    recorded = await client.post(
        "/users/invitation-bounces",
        json={"email": email, "okta_event_id": event, "occurred_at": "2026-11-30T14:26:04Z"},
    )
    assert recorded.status_code == 200, recorded.text
    return str(contact)


async def test_the_bounce_list_holds_ids_and_times_and_pages_by_a_keyset(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    a = await _bounced(client, tenant, f"a-{uuid.uuid4().hex[:6]}@acme.com", "evt-list-a")
    b = await _bounced(client, tenant, f"b-{uuid.uuid4().hex[:6]}@acme.com", "evt-list-b")
    everyone = await client.get("/users/invitation-bounces", params={"limit": 500})
    assert everyone.status_code == 200, everyone.text
    items = {i["user_uid"]: i for i in everyone.json()["items"]}
    assert {a, b} <= set(items)
    assert items[a]["okta_event_id"] == "evt-list-a" and tenant in items[a]["tenant_uids"]
    assert set(items[a]) == {"user_uid", "okta_event_id", "bounced_at", "is_primary", "tenant_uids"}
    # a page of one, then the next page after its last item: nothing is seen twice
    seen: list[str] = []
    after: dict[str, str] = {}
    for _ in range(len(items) + 1):
        page = (await client.get("/users/invitation-bounces", params={"limit": 1, **after})).json()
        if not page["items"]:
            break
        last = page["items"][-1]
        seen.append(last["user_uid"])
        after = {"after_at": last["bounced_at"], "after_uid": last["user_uid"]}
    assert len(seen) == len(set(seen)) and {a, b} <= set(seen)
    # the two halves of the keyset come together
    half = await client.get(
        "/users/invitation-bounces", params={"after_at": "2026-01-01T00:00:00Z"}
    )
    assert half.status_code == 422 and half.json()["code"] == "after_incomplete"
    # a time without a zone is refused here (the column is timestamptz: the database would answer 500)
    naive = await client.get(
        "/users/invitation-bounces",
        params={"after_at": "2026-01-01T00:00:00", "after_uid": str(uuid.uuid4())},
    )
    assert naive.status_code == 422 and naive.json()["code"] == "after_naive"
