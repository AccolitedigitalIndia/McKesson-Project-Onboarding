"""MPL-1184: an audited route writes what changed, who changed it and when, to audit.audit_log."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from itests.test_create_get import internal
from itests.test_update_delete import create


@pytest_asyncio.fixture
async def audit_db(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(normalize_url(database_url))
    yield engine
    await engine.dispose()


async def rows(engine: AsyncEngine, entity_uid: str) -> list[dict[str, object]]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT action, actor_uid::text, actor_service, old_values, new_values, "
                "changed_fields, occurred_at, request_id, route FROM audit.audit_log "
                "WHERE entity_type = 'user' AND entity_uid = :u ORDER BY occurred_at, uid"
            ),
            {"u": entity_uid},
        )
        return [dict(r) for r in result.mappings().all()]


async def test_a_create_and_an_update_are_recorded_with_who_and_when(
    client: httpx.AsyncClient, audit_db: AsyncEngine
) -> None:
    actor = (await create(client, internal("actor@mckesson.com")))["uid"]
    user = (
        await client.post("/users", json=internal(), headers={"X-Actor-Uid": str(actor)})
    ).json()
    await client.patch(
        f"/users/{user['uid']}",
        json={"display_name": "Renamed"},
        headers={"X-Actor-Uid": str(actor)},
    )

    created, updated = await rows(audit_db, user["uid"])
    assert created["action"] == "create"
    assert created["old_values"] is None
    assert created["actor_uid"] == str(actor)
    assert created["actor_service"] is not None
    assert updated["action"] == "update"
    assert updated["changed_fields"] == ["display_name"]
    assert updated["actor_uid"] == str(actor)
    assert updated["occurred_at"] >= created["occurred_at"]  # type: ignore[operator]
    assert updated["request_id"]
    assert updated["route"] == "PATCH /users/{uid}"
    # the name is personal data: the record says it changed, not what it was
    assert updated["old_values"]["display_name"] == "[redacted]"  # type: ignore[index]


async def test_a_disable_and_an_enable_record_the_old_and_new_status(
    client: httpx.AsyncClient, audit_db: AsyncEngine
) -> None:
    user = await create(client, internal())
    await client.delete(f"/users/{user['uid']}")
    await client.delete(f"/users/{user['uid']}")  # already disabled: nothing changed
    await client.post(f"/users/{user['uid']}/enable")

    _, disabled, enabled = await rows(audit_db, str(user["uid"]))
    assert disabled["action"] == "status_change"
    assert (disabled["old_values"]["status"], disabled["new_values"]["status"]) == (  # type: ignore[index]
        "active",
        "disabled",
    )
    assert (enabled["old_values"]["status"], enabled["new_values"]["status"]) == (  # type: ignore[index]
        "disabled",
        "active",
    )


async def test_giving_and_taking_a_role_and_a_permission_are_recorded(
    client: httpx.AsyncClient, audit_db: AsyncEngine
) -> None:
    from itests.test_roles_and_permissions import WHY, new_permission, new_staff, new_usable_group

    staff = await new_staff(client, "audited-staff@mckesson.com")
    group = await new_usable_group(client)  # a role must carry a permission to be given
    permission = await new_permission(client)

    given = (
        await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})
    ).json()
    await client.delete(f"/user-groups/{given['uid']}")
    await client.post(
        f"/auth-groups/{group['uid']}/permissions",
        json={**WHY, "permission_uid": permission["uid"]},
    )

    async with audit_db.connect() as conn:
        assignment = (
            (
                await conn.execute(
                    text(
                        "SELECT action, old_values, new_values FROM audit.audit_log "
                        "WHERE entity_type = 'user_group' AND entity_uid = :u "
                        "ORDER BY occurred_at, uid"
                    ),
                    {"u": given["uid"]},
                )
            )
            .mappings()
            .all()
        )
        mapping = (
            (
                await conn.execute(
                    text(
                        "SELECT old_values, new_values FROM audit.audit_log "
                        "WHERE entity_type = 'role_permissions' AND entity_uid = :u "
                        "ORDER BY occurred_at, uid"
                    ),
                    {"u": str(group["uid"])},
                )
            )
            .mappings()
            .all()
        )
    created, revoked = assignment
    assert created["action"] == "create" and created["old_values"] is None
    assert created["new_values"]["is_active"] is True
    assert (revoked["old_values"]["is_active"], revoked["new_values"]["is_active"]) == (True, False)
    first, added = mapping  # the permission the usable role started with, then the one added here
    assert first["old_values"]["permission_uids"] == []
    assert added["old_values"]["permission_uids"] == first["new_values"]["permission_uids"]
    assert sorted(added["new_values"]["permission_uids"]) == sorted(
        [*first["new_values"]["permission_uids"], permission["uid"]]
    )


async def history(
    engine: AsyncEngine, entity_type: str, entity_uid: object
) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT action, actor_uid::text, reason, old_values, new_values, changed_fields, "
                "route FROM audit.audit_log WHERE entity_type = :t AND entity_uid = :u "
                "ORDER BY occurred_at, uid"
            ),
            {"t": entity_type, "u": str(entity_uid)},
        )
        return [dict(r) for r in result.mappings().all()]


async def test_a_permission_is_recorded_with_who_and_why(
    client: httpx.AsyncClient, audit_db: AsyncEngine
) -> None:
    from itests.test_roles_and_permissions import new_staff, unique

    actor = await new_staff(client, "permission-admin@mckesson.com")
    who = {"X-Actor-Uid": actor}
    made = await client.post(
        "/auth-permissions",
        json={"code": unique("t.perm"), "reason": "needed for the new screen"},
        headers=who,
    )
    uid = made.json()["uid"]
    await client.patch(
        f"/auth-permissions/{uid}",
        json={"description": "Opens the screen", "reason": "describe it"},
        headers=who,
    )
    await client.request(
        "DELETE", f"/auth-permissions/{uid}", json={"reason": "retired"}, headers=who
    )

    created, updated, deactivated = await history(audit_db, "permission", uid)
    assert [r["action"] for r in (created, updated, deactivated)] == [
        "create",
        "update",
        "status_change",
    ]
    assert [r["reason"] for r in (created, updated, deactivated)] == [
        "needed for the new screen",
        "describe it",
        "retired",
    ]
    assert all(r["actor_uid"] == actor for r in (created, updated, deactivated))
    assert created["old_values"] is None and created["new_values"]["is_active"] is True
    assert updated["changed_fields"] == ["description"]
    assert updated["route"] == "PATCH /auth-permissions/{uid}"
    assert (deactivated["old_values"]["is_active"], deactivated["new_values"]["is_active"]) == (
        True,
        False,
    )


async def test_a_role_is_recorded_with_who_and_why(
    client: httpx.AsyncClient, audit_db: AsyncEngine
) -> None:
    from itests.test_roles_and_permissions import new_staff, unique

    actor = await new_staff(client, "role-admin@mckesson.com")
    who = {"X-Actor-Uid": actor}
    made = await client.post(
        "/auth-groups",
        json={"group_name": unique("t.role"), "role_type": "internal", "reason": "new team"},
        headers=who,
    )
    uid = made.json()["uid"]
    renamed = unique("t.renamed")
    await client.patch(
        f"/auth-groups/{uid}", json={"group_name": renamed, "reason": "rename"}, headers=who
    )
    await client.request(
        "DELETE", f"/auth-groups/{uid}", json={"reason": "team closed"}, headers=who
    )

    created, updated, deactivated = await history(audit_db, "role", uid)
    assert [r["reason"] for r in (created, updated, deactivated)] == [
        "new team",
        "rename",
        "team closed",
    ]
    assert created["new_values"]["role_type"] == "internal"
    assert updated["changed_fields"] == ["group_name"]
    assert updated["new_values"]["group_name"] == renamed
    assert deactivated["new_values"]["is_active"] is False
    assert all(r["actor_uid"] == actor for r in (created, updated, deactivated))


async def test_the_permissions_of_a_role_are_recorded_with_the_reason(
    client: httpx.AsyncClient, audit_db: AsyncEngine
) -> None:
    from itests.test_roles_and_permissions import new_group, new_permission, new_staff

    actor = await new_staff(client, "mapping-admin@mckesson.com")
    who = {"X-Actor-Uid": actor}
    group, first, second = (
        await new_group(client),
        await new_permission(client),
        await new_permission(client),
    )
    url = f"/auth-groups/{group['uid']}/permissions"

    await client.put(
        url, json={"permission_uids": [first["uid"]], "reason": "start with one"}, headers=who
    )
    await client.post(
        url, json={"permission_uid": second["uid"], "reason": "needs both"}, headers=who
    )
    await client.request(
        "DELETE", f"{url}/{first['uid']}", json={"reason": "too broad"}, headers=who
    )

    saved, added, removed = await history(audit_db, "role_permissions", group["uid"])
    assert [r["reason"] for r in (saved, added, removed)] == [
        "start with one",
        "needs both",
        "too broad",
    ]
    assert saved["new_values"]["permission_uids"] == [first["uid"]]
    assert sorted(added["new_values"]["permission_uids"]) == sorted([first["uid"], second["uid"]])
    assert removed["new_values"]["permission_uids"] == [second["uid"]]
    assert all(r["actor_uid"] == actor for r in (saved, added, removed))


async def test_a_change_without_a_reason_is_refused_and_nothing_is_changed(
    client: httpx.AsyncClient, audit_db: AsyncEngine
) -> None:
    from itests.test_roles_and_permissions import new_group, new_permission, unique

    perm, group, other = (
        await new_permission(client),
        await new_group(client),
        await new_permission(client),
    )
    refused = [
        ("POST", "/auth-permissions", {"code": unique("t.perm")}),
        ("PATCH", f"/auth-permissions/{perm['uid']}", {"is_active": False}),
        ("DELETE", f"/auth-permissions/{perm['uid']}", None),
        ("POST", "/auth-groups", {"group_name": unique("t.role"), "role_type": "internal"}),
        ("PATCH", f"/auth-groups/{group['uid']}", {"is_active": False}),
        ("DELETE", f"/auth-groups/{group['uid']}", None),
        ("PUT", f"/auth-groups/{group['uid']}/permissions", {"permission_uids": [other["uid"]]}),
        ("POST", f"/auth-groups/{group['uid']}/permissions", {"permission_uid": other["uid"]}),
        ("DELETE", f"/auth-groups/{group['uid']}/permissions/{other['uid']}", None),
        # a reason of blanks is no reason, and a reason alone is no change
        ("PATCH", f"/auth-permissions/{perm['uid']}", {"is_active": False, "reason": "   "}),
        ("PATCH", f"/auth-groups/{group['uid']}", {"reason": "nothing to change"}),
    ]
    for method, url, body in refused:
        response = await client.request(method, url, json=body)
        assert response.status_code == 422, (method, url, response.text)

    assert (await client.get(f"/auth-permissions/{perm['uid']}")).json()["is_active"] is True
    assert (await client.get(f"/auth-groups/{group['uid']}")).json()["is_active"] is True
    assert (await client.get(f"/auth-groups/{group['uid']}/permissions")).json()["items"] == []
    assert [r["action"] for r in await history(audit_db, "permission", perm["uid"])] == ["create"]
    assert [r["action"] for r in await history(audit_db, "role", group["uid"])] == ["create"]
