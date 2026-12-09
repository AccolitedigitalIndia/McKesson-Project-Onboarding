"""POST /users/okta-status-events against a real database (MPL344-D1).

bff-customer's Okta event hook sends Okta's lifecycle events here; the user with that Okta id
follows the newest event (by Okta's time), a redelivered event changes nothing, and every event
is kept in onboard.user_okta_status_event as the user's history.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from mckesson_db import normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.integration.test_create_get import external

OKTA_ID = "00uD1TEST"


async def user_with_okta_id(
    client: httpx.AsyncClient,
    tenant: str,
    *,
    status: str = "invited",
    okta_status: str = "STAGED",
    okta_user_id: str = OKTA_ID,
) -> str:
    created = await client.post("/users", json={**external(tenant), "status": status})
    assert created.status_code == 201, created.text
    uid = created.json()["uid"]
    patched = await client.patch(
        f"/users/{uid}/okta", json={"okta_user_id": okta_user_id, "okta_status": okta_status}
    )
    assert patched.status_code == 200, patched.text
    return str(uid)


async def invited_with_okta_id(client: httpx.AsyncClient, tenant: str) -> str:
    """Invited: the Okta user exists, no activation email sent yet (STAGED)."""
    return await user_with_okta_id(client, tenant)


async def active_with_okta_id(client: httpx.AsyncClient, tenant: str) -> str:
    """Signed up: what bff-customer's sign-up completion leaves (active, ACTIVE)."""
    return await user_with_okta_id(client, tenant, status="active", okta_status="ACTIVE")


async def send(
    client: httpx.AsyncClient,
    event_type: str,
    event_id: str,
    occurred_at: str = "2026-12-07T14:30:00Z",
    okta_status: str | None = None,
    okta_user_id: str = OKTA_ID,
) -> httpx.Response:
    body: dict[str, Any] = {
        "okta_user_id": okta_user_id,
        "okta_event_id": event_id,
        "event_type": event_type,
        "occurred_at": occurred_at,
    }
    if okta_status is not None:
        body["okta_status"] = okta_status
    return await client.post("/users/okta-status-events", json=body)


async def history(database_url: str, user_uid: str) -> list[dict[str, Any]]:
    engine = create_async_engine(normalize_url(database_url))
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT okta_event_id, event_type, okta_status, status_before, status_after, "
                "outcome FROM onboard.user_okta_status_event WHERE user_uid = :u "
                "ORDER BY created_at, okta_event_id"
            ),
            {"u": user_uid},
        )
        result = [dict(r._mapping) for r in rows]
    await engine.dispose()
    return result


async def test_activate_follows_the_okta_status_read_after_it(
    client: httpx.AsyncClient, new_tenant: Any, database_url: str
) -> None:
    # A new invitation: Okta sent the activation email, the person has not finished (PROVISIONED).
    uid = await invited_with_okta_id(client, await new_tenant())

    response = await send(client, "user.lifecycle.activate", "evt-a", okta_status="PROVISIONED")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "applied"
    assert body["duplicate"] is False
    assert body["status_before"] == "invited"
    assert body["user"]["status"] == "invited"
    assert body["user"]["addon_info"]["okta_status"] == "PROVISIONED"
    assert body["user"]["addon_info"]["okta_activated_at"] is None
    assert await history(database_url, uid) == [
        {
            "okta_event_id": "evt-a",
            "event_type": "user.lifecycle.activate",
            "okta_status": "PROVISIONED",
            "status_before": "invited",
            "status_after": "invited",
            "outcome": "applied",
        }
    ]


@pytest.mark.parametrize(
    ("okta_status", "expected"),
    [
        # Reactivated, still to choose a password (Okta kept the passkey and email factors).
        ("PROVISIONED", "invited"),
        # Reactivated straight to ACTIVE.
        ("ACTIVE", "active"),
    ],
)
async def test_a_reactivation_follows_the_okta_status(
    client: httpx.AsyncClient, new_tenant: Any, okta_status: str, expected: str
) -> None:
    await active_with_okta_id(client, await new_tenant())
    await send(client, "user.lifecycle.deactivate", "e1", "2026-12-07T10:00:00Z")

    again = (
        await send(
            client, "user.lifecycle.activate", "e2", "2026-12-07T11:00:00Z", okta_status=okta_status
        )
    ).json()

    assert again["outcome"] == "applied"
    assert again["status_before"] == "disabled"
    assert again["user"]["status"] == expected
    # The same Okta account: sign-up completion finds the person by this id.
    assert again["user"]["addon_info"]["okta_user_id"] == OKTA_ID
    assert again["user"]["addon_info"]["okta_status"] == okta_status


async def test_a_password_change_that_makes_the_user_active_activates_them(
    client: httpx.AsyncClient, new_tenant: Any
) -> None:
    # Reactivated (PROVISIONED), then the person chose a password: Okta now says ACTIVE.
    await invited_with_okta_id(client, await new_tenant())
    await send(client, "user.lifecycle.activate", "e1", "2026-12-07T10:00:00Z", "PROVISIONED")

    done = (
        await send(client, "user.account.update_password", "e2", "2026-12-07T11:00:00Z", "ACTIVE")
    ).json()

    assert done["outcome"] == "applied"
    assert done["status_before"] == "invited"
    assert done["user"]["status"] == "active"
    assert done["user"]["addon_info"]["okta_status"] == "ACTIVE"
    assert done["user"]["addon_info"]["okta_activated_at"].startswith("2026-12-07T11:00:00")


async def test_a_password_change_by_an_active_user_changes_nothing(
    client: httpx.AsyncClient, new_tenant: Any, database_url: str
) -> None:
    uid = await active_with_okta_id(client, await new_tenant())

    changed = (
        await send(client, "user.account.update_password", "e1", okta_status="ACTIVE")
    ).json()

    assert changed["outcome"] == "unchanged"
    assert changed["user"]["status"] == "active"
    assert [r["outcome"] for r in await history(database_url, uid)] == ["unchanged"]


async def test_an_okta_status_outside_the_mapping_keeps_the_user_status(
    client: httpx.AsyncClient, new_tenant: Any
) -> None:
    # Lock-out and password expiry are not mapped (Open Question Q5): Okta's status is recorded.
    await active_with_okta_id(client, await new_tenant())

    locked = (
        await send(client, "user.account.update_password", "e1", okta_status="LOCKED_OUT")
    ).json()

    assert locked["outcome"] == "applied"
    assert locked["user"]["status"] == "active"
    assert locked["user"]["addon_info"]["okta_status"] == "LOCKED_OUT"


@pytest.mark.parametrize(
    ("event_type", "okta_status"),
    [
        ("user.lifecycle.activate", None),
        ("user.account.update_password", None),
        ("user.lifecycle.suspend", "SUSPENDED"),
        ("user.lifecycle.activate", "NOT_A_STATUS"),
    ],
)
async def test_the_okta_status_is_required_exactly_where_the_event_needs_it(
    client: httpx.AsyncClient, event_type: str, okta_status: str | None
) -> None:
    response = await send(client, event_type, "e1", okta_status=okta_status)

    assert response.status_code == 422


async def test_suspend_and_deactivate_disable_and_unsuspend_reactivates(
    client: httpx.AsyncClient, new_tenant: Any
) -> None:
    await active_with_okta_id(client, await new_tenant())

    suspended = (await send(client, "user.lifecycle.suspend", "e2", "2026-12-07T11:00:00Z")).json()
    assert suspended["user"]["status"] == "disabled"
    assert suspended["user"]["addon_info"]["okta_status"] == "SUSPENDED"

    back = (await send(client, "user.lifecycle.unsuspend", "e3", "2026-12-07T12:00:00Z")).json()
    assert back["user"]["status"] == "active"
    assert back["user"]["addon_info"]["okta_status"] == "ACTIVE"

    gone = (await send(client, "user.lifecycle.deactivate", "e4", "2026-12-07T13:00:00Z")).json()
    assert gone["user"]["status"] == "disabled"
    assert gone["user"]["addon_info"]["okta_status"] == "DEPROVISIONED"


async def test_a_redelivered_event_changes_nothing(
    client: httpx.AsyncClient, new_tenant: Any, database_url: str
) -> None:
    uid = await invited_with_okta_id(client, await new_tenant())
    await send(client, "user.lifecycle.activate", "evt-1", okta_status="PROVISIONED")

    again = (
        await send(client, "user.lifecycle.activate", "evt-1", okta_status="PROVISIONED")
    ).json()

    assert again["duplicate"] is True
    assert again["outcome"] == "applied"  # what the first delivery did
    assert again["user"]["status"] == "invited"
    assert again["user"]["addon_info"]["okta_status"] == "PROVISIONED"
    assert len(await history(database_url, uid)) == 1


async def test_an_older_event_arriving_late_is_kept_but_not_applied(
    client: httpx.AsyncClient, new_tenant: Any, database_url: str
) -> None:
    uid = await active_with_okta_id(client, await new_tenant())
    await send(client, "user.lifecycle.unsuspend", "e-new", "2026-12-07T12:00:00Z")

    late = (await send(client, "user.lifecycle.suspend", "e-old", "2026-12-07T11:00:00Z")).json()

    assert late["outcome"] == "superseded"
    assert late["user"]["status"] == "active"
    assert late["user"]["addon_info"]["okta_status"] == "ACTIVE"
    rows = await history(database_url, uid)
    assert [(r["okta_event_id"], r["outcome"]) for r in rows] == [
        ("e-new", "unchanged"),
        ("e-old", "superseded"),
    ]
    assert rows[1]["status_before"] == rows[1]["status_after"] == "active"


async def test_an_event_for_a_state_the_user_already_has_is_unchanged(
    client: httpx.AsyncClient, new_tenant: Any
) -> None:
    await active_with_okta_id(client, await new_tenant())

    second = (await send(client, "user.lifecycle.unsuspend", "e2", "2026-12-07T11:00:00Z")).json()

    assert second["outcome"] == "unchanged"
    assert second["user"]["status"] == "active"


async def test_delete_puts_the_user_back_to_invited_without_the_okta_id(
    client: httpx.AsyncClient, new_tenant: Any
) -> None:
    uid = await active_with_okta_id(client, await new_tenant())

    deleted = (
        await send(client, "user.lifecycle.delete.initiated", "e2", "2026-12-07T11:00:00Z")
    ).json()

    assert deleted["outcome"] == "applied"
    assert deleted["user"]["status"] == "invited"
    addon = deleted["user"]["addon_info"]
    assert addon["okta_user_id"] is None
    assert addon["okta_status"] is None
    assert addon["okta_activated_at"] is None
    # The invitation-service finds an `invited` user again: a new invite re-creates the Okta user.
    listing = (await client.get("/users", params={"email": "buyer@acme.com"})).json()
    assert listing["items"][0]["uid"] == uid
    assert listing["items"][0]["status"] == "invited"


async def test_a_late_event_for_a_deleted_okta_account_is_recorded_and_ignored(
    client: httpx.AsyncClient, new_tenant: Any, database_url: str
) -> None:
    uid = await invited_with_okta_id(client, await new_tenant())
    await send(client, "user.lifecycle.delete.initiated", "e-del", "2026-12-07T11:00:00Z")
    # Re-invited: a new Okta account.
    await client.patch(
        f"/users/{uid}/okta", json={"okta_user_id": "00uNEW", "okta_status": "STAGED"}
    )

    late = (
        await send(client, "user.lifecycle.deactivate", "e-late", "2026-12-07T12:00:00Z")
    ).json()

    assert late["outcome"] == "superseded"
    assert late["user"]["status"] == "invited"
    assert late["user"]["addon_info"]["okta_user_id"] == "00uNEW"
    assert [r["outcome"] for r in await history(database_url, uid)] == ["applied", "superseded"]


async def test_an_unknown_okta_id_is_404_and_records_nothing(
    client: httpx.AsyncClient, database_url: str
) -> None:
    response = await send(
        client, "user.lifecycle.activate", "e1", okta_status="ACTIVE", okta_user_id="00uNOBODY"
    )

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    engine = create_async_engine(normalize_url(database_url))
    async with engine.connect() as conn:
        count = await conn.scalar(text("SELECT count(*) FROM onboard.user_okta_status_event"))
    await engine.dispose()
    assert count == 0


async def test_an_event_type_outside_the_lifecycle_set_is_422(client: httpx.AsyncClient) -> None:
    response = await send(client, "user.account.lock", "e1")
    assert response.status_code == 422


async def test_deactivate_clears_the_activation_time_and_the_next_set_up_records_a_new_one(
    client: httpx.AsyncClient, new_tenant: Any, database_url: str
) -> None:
    # The person's factors are reset at deactivate: their next activation is a new set-up.
    uid = await active_with_okta_id(client, await new_tenant())
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE onboard.user_addon_info SET okta_activated_at = '2026-12-07T09:00:00Z' "
                "WHERE user_uid = :u"
            ),
            {"u": uid},
        )
    await engine.dispose()

    gone = (await send(client, "user.lifecycle.deactivate", "e1", "2026-12-07T10:00:00Z")).json()
    assert gone["user"]["status"] == "disabled"
    assert gone["user"]["addon_info"]["okta_activated_at"] is None

    await send(client, "user.lifecycle.activate", "e2", "2026-12-07T11:00:00Z", "PROVISIONED")
    back = (
        await send(client, "user.account.update_password", "e3", "2026-12-07T12:00:00Z", "ACTIVE")
    ).json()
    assert back["user"]["status"] == "active"
    assert back["user"]["addon_info"]["okta_activated_at"].startswith("2026-12-07T12:00:00")


async def test_an_event_without_a_published_time_is_422_and_records_nothing(
    client: httpx.AsyncClient, new_tenant: Any, database_url: str
) -> None:
    # Without Okta's time the event cannot be placed in order, and dating it now could supersede
    # newer events.
    uid = await invited_with_okta_id(client, await new_tenant())

    response = await client.post(
        "/users/okta-status-events",
        json={
            "okta_user_id": OKTA_ID,
            "okta_event_id": "e1",
            "event_type": "user.lifecycle.suspend",
        },
    )

    assert response.status_code == 422
    assert await history(database_url, uid) == []


async def test_the_factor_reset_is_recorded_once_and_a_redelivery_reports_it(
    client: httpx.AsyncClient, new_tenant: Any
) -> None:
    await active_with_okta_id(client, await new_tenant())
    await send(client, "user.lifecycle.deactivate", "e1", "2026-12-07T10:00:00Z")
    first = (
        await send(client, "user.lifecycle.activate", "e2", "2026-12-07T11:00:00Z", "PROVISIONED")
    ).json()
    assert first["factors_reset_at"] is None

    marked = await client.post("/users/okta-status-events/e2/factors-reset")
    assert marked.status_code == 204
    again = await client.post("/users/okta-status-events/e2/factors-reset")  # safe to repeat
    assert again.status_code == 204

    redelivered = (
        await send(client, "user.lifecycle.activate", "e2", "2026-12-07T11:00:00Z", "PROVISIONED")
    ).json()
    assert redelivered["duplicate"] is True
    assert redelivered["factors_reset_at"] is not None


async def test_the_reset_can_only_be_recorded_on_an_applied_activate(
    client: httpx.AsyncClient, new_tenant: Any
) -> None:
    await active_with_okta_id(client, await new_tenant())
    await send(client, "user.lifecycle.suspend", "e-suspend", "2026-12-07T10:00:00Z")

    response = await client.post("/users/okta-status-events/e-suspend/factors-reset")

    assert response.status_code == 404


async def test_recording_the_reset_of_an_unknown_event_is_404(client: httpx.AsyncClient) -> None:
    response = await client.post("/users/okta-status-events/never-seen/factors-reset")

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
