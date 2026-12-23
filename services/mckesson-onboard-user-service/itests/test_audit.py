"""MPL-1184: an audited route writes what changed, who changed it and when, to audit.audit_log."""

from __future__ import annotations

from collections.abc import AsyncIterator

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
    from itests.test_roles_and_permissions import new_group, new_permission, new_staff

    staff = await new_staff(client, "audited-staff@mckesson.com")
    group = await new_group(client)
    permission = await new_permission(client)

    given = (
        await client.post("/user-groups", json={"user_uid": staff, "group_uid": group["uid"]})
    ).json()
    await client.delete(f"/user-groups/{given['uid']}")
    await client.post(
        f"/auth-groups/{group['uid']}/permissions", json={"permission_uid": permission["uid"]}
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
                        "WHERE entity_type = 'role_permissions' AND entity_uid = :u"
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
    (added,) = mapping
    assert added["old_values"]["permission_uids"] == []
    assert added["new_values"]["permission_uids"] == [permission["uid"]]
