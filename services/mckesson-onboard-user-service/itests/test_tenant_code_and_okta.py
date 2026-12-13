"""Tenant by code, is_primary, and the Okta details update, against a real PostgreSQL database."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

import httpx

NewTenant = Callable[..., Awaitable[str]]


def external(email: str = "buyer@acme.com", **extra: object) -> dict[str, object]:
    return {"user_type": "external", "email": email, "display_name": "Buyer", **extra}


async def test_create_external_by_tenant_code_resolves_the_tenant(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant("ACME_CODE")
    response = await client.post("/users", json=external(tenant_code="ACME_CODE"))
    assert response.status_code == 201
    assert response.json()["tenant_uids"] == [tenant]


async def test_unknown_tenant_code_is_422(client: httpx.AsyncClient) -> None:
    response = await client.post("/users", json=external(tenant_code="NO_SUCH_TENANT"))
    assert response.status_code == 422
    assert response.json()["code"] == "tenant_not_found"


async def test_internal_tenant_code_is_422_for_an_external_user(client: httpx.AsyncClient) -> None:
    # The code exists, but an external user can never belong to the internal tenant.
    response = await client.post("/users", json=external(tenant_code="MCKESSON"))
    assert response.status_code == 422


async def test_is_primary_defaults_to_false_and_can_be_set(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    plain = await client.post("/users", json=external(tenant_uid=tenant))
    primary = await client.post(
        "/users", json=external("owner@acme.com", tenant_uid=tenant, is_primary=True)
    )
    assert plain.json()["addon_info"]["is_primary"] is False
    assert primary.json()["addon_info"]["is_primary"] is True


async def test_update_okta_details_stores_id_and_status(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    created = await client.post("/users", json=external(tenant_uid=await new_tenant()))
    uid = created.json()["uid"]
    assert created.json()["addon_info"]["okta_user_id"] is None

    response = await client.patch(
        f"/users/{uid}/okta",
        json={
            "okta_user_id": "00uABC",
            "okta_status": "STAGED",
            "okta_created_at": "2026-11-23T10:00:00Z",
        },
    )

    assert response.status_code == 200
    addon = response.json()["addon_info"]
    assert addon["okta_user_id"] == "00uABC"
    assert addon["okta_status"] == "STAGED"
    assert addon["okta_created_at"] is not None
    assert addon["last_synced_at"] is not None
    assert addon["sync_state"] == "pending"  # only the first sign-in makes it `synced`


async def test_update_okta_details_changes_only_the_fields_sent(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    created = await client.post("/users", json=external(tenant_uid=await new_tenant()))
    uid = created.json()["uid"]
    await client.patch(
        f"/users/{uid}/okta", json={"okta_user_id": "00uABC", "okta_status": "STAGED"}
    )

    response = await client.patch(f"/users/{uid}/okta", json={"okta_status": "PROVISIONED"})

    addon = response.json()["addon_info"]
    assert addon["okta_user_id"] == "00uABC"
    assert addon["okta_status"] == "PROVISIONED"


async def test_the_same_okta_id_cannot_belong_to_two_users(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    first = await client.post("/users", json=external("a@acme.com", tenant_uid=tenant))
    second = await client.post("/users", json=external("b@acme.com", tenant_uid=tenant))
    await client.patch(f"/users/{first.json()['uid']}/okta", json={"okta_user_id": "00uSAME"})

    response = await client.patch(
        f"/users/{second.json()['uid']}/okta", json={"okta_user_id": "00uSAME"}
    )

    assert response.status_code == 409
    assert response.json()["code"] == "okta_id_conflict"


async def test_update_okta_details_for_unknown_or_internal_user_is_404(
    client: httpx.AsyncClient,
) -> None:
    body = {"okta_status": "STAGED"}
    assert (await client.patch(f"/users/{uuid.uuid4()}/okta", json=body)).status_code == 404
    staff = await client.post(
        "/users", json={"user_type": "internal", "email": "s@mckesson.com", "display_name": "S"}
    )
    assert (await client.patch(f"/users/{staff.json()['uid']}/okta", json=body)).status_code == 404


async def test_update_okta_details_empty_body_is_422(client: httpx.AsyncClient) -> None:
    assert (await client.patch(f"/users/{uuid.uuid4()}/okta", json={})).status_code == 422


async def _invited_user(client: httpx.AsyncClient, tenant: str, email: str) -> str:
    created = await client.post("/users", json=external(email, tenant_uid=tenant, status="invited"))
    assert created.status_code == 201
    uid: str = created.json()["uid"]
    return uid


async def test_invitation_bounce_is_stored_on_the_invited_user(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    uid = await _invited_user(client, await new_tenant(), "invitee@acme.com")

    response = await client.post(
        "/users/invitation-bounces",
        json={
            "email": "INVITEE@acme.com",  # matched case-insensitively
            "okta_event_id": "evt-1",
            "occurred_at": "2026-11-30T14:26:04Z",
        },
    )

    assert response.status_code == 200
    assert response.json()["uid"] == uid
    addon = (await client.get(f"/users/{uid}")).json()["addon_info"]
    assert addon["invitation_bounce_event_id"] == "evt-1"
    assert addon["invitation_bounced_at"].startswith("2026-11-30T14:26:04")


async def test_a_later_bounce_replaces_the_earlier_one(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    uid = await _invited_user(client, await new_tenant(), "invitee@acme.com")
    for event_id in ("evt-1", "evt-2"):
        await client.post(
            "/users/invitation-bounces",
            json={"email": "invitee@acme.com", "okta_event_id": event_id},
        )
    addon = (await client.get(f"/users/{uid}")).json()["addon_info"]
    assert addon["invitation_bounce_event_id"] == "evt-2"
    assert addon["invitation_bounced_at"] is not None  # the call time when Okta sent none


async def test_a_bounce_for_an_active_user_is_404_and_changes_nothing(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    created = await client.post("/users", json=external(tenant_uid=await new_tenant()))
    uid = created.json()["uid"]  # active by default

    response = await client.post(
        "/users/invitation-bounces",
        json={"email": "buyer@acme.com", "okta_event_id": "evt-1"},
    )

    assert response.status_code == 404
    assert response.json()["code"] == "no_invitation"
    assert (await client.get(f"/users/{uid}")).json()["addon_info"]["invitation_bounced_at"] is None


async def test_a_bounce_for_an_unknown_email_is_404(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/users/invitation-bounces",
        json={"email": f"{uuid.uuid4().hex}@acme.com", "okta_event_id": "evt-1"},
    )
    assert response.status_code == 404


async def test_an_older_bounce_arriving_late_does_not_replace_a_newer_one(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    uid = await _invited_user(client, await new_tenant(), "invitee@acme.com")
    for event_id, when in (
        ("evt-new", "2026-11-30T15:00:00Z"),
        ("evt-old", "2026-11-30T14:00:00Z"),
    ):
        response = await client.post(
            "/users/invitation-bounces",
            json={"email": "invitee@acme.com", "okta_event_id": event_id, "occurred_at": when},
        )
        assert response.status_code == 200
    addon = (await client.get(f"/users/{uid}")).json()["addon_info"]
    assert addon["invitation_bounce_event_id"] == "evt-new"
    assert addon["invitation_bounced_at"].startswith("2026-11-30T15:00:00")


async def test_a_cleared_bounce_is_gone_and_clearing_again_is_harmless(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    uid = await _invited_user(client, await new_tenant(), "invitee@acme.com")
    await client.post(
        "/users/invitation-bounces", json={"email": "invitee@acme.com", "okta_event_id": "evt-1"}
    )

    assert (await client.delete(f"/users/{uid}/invitation-bounce")).status_code == 204
    assert (await client.delete(f"/users/{uid}/invitation-bounce")).status_code == 204

    addon = (await client.get(f"/users/{uid}")).json()["addon_info"]
    assert addon["invitation_bounced_at"] is None
    assert addon["invitation_bounce_event_id"] is None


async def test_a_bounce_from_before_the_clear_arriving_late_is_ignored(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    uid = await _invited_user(client, await new_tenant(), "invitee@acme.com")
    old_bounce = {
        "email": "invitee@acme.com",
        "okta_event_id": "evt-old",
        "occurred_at": "2026-01-01T00:00:00Z",  # before the clear below
    }
    await client.post("/users/invitation-bounces", json=old_bounce)
    assert (await client.delete(f"/users/{uid}/invitation-bounce")).status_code == 204

    # Okta redelivers the bounce of the earlier email after the new one went out.
    assert (await client.post("/users/invitation-bounces", json=old_bounce)).status_code == 200

    addon = (await client.get(f"/users/{uid}")).json()["addon_info"]
    assert addon["invitation_bounced_at"] is None
    assert addon["invitation_bounce_event_id"] is None


async def test_a_clear_with_no_bounce_still_ignores_an_earlier_bounce_arriving_after_it(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    uid = await _invited_user(client, await new_tenant(), "invitee@acme.com")
    assert (await client.delete(f"/users/{uid}/invitation-bounce")).status_code == 204

    response = await client.post(
        "/users/invitation-bounces",
        json={
            "email": "invitee@acme.com",
            "okta_event_id": "evt-old",
            "occurred_at": "2026-01-01T00:00:00Z",
        },
    )

    assert response.status_code == 200
    assert (await client.get(f"/users/{uid}")).json()["addon_info"]["invitation_bounced_at"] is None


async def test_a_bounce_after_the_clear_is_recorded(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    uid = await _invited_user(client, await new_tenant(), "invitee@acme.com")
    assert (await client.delete(f"/users/{uid}/invitation-bounce")).status_code == 204

    await client.post(  # no occurred_at: the time of the call, after the clear
        "/users/invitation-bounces", json={"email": "invitee@acme.com", "okta_event_id": "evt-new"}
    )

    addon = (await client.get(f"/users/{uid}")).json()["addon_info"]
    assert addon["invitation_bounce_event_id"] == "evt-new"


async def test_clearing_the_bounce_of_an_internal_user_is_404(client: httpx.AsyncClient) -> None:
    created = await client.post(
        "/users", json={"user_type": "internal", "email": "staff@mckesson.com", "display_name": "S"}
    )
    assert (
        await client.delete(f"/users/{created.json()['uid']}/invitation-bounce")
    ).status_code == 404
