"""The audit store against a real database (migration AUDIT_0001): it can only be added to."""

from __future__ import annotations

import uuid

import pytest
from mckesson_db.access import TenantScope
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from audit_core import Actor, AuditRecord, add_record, case_history, entity_history, write_record

pytestmark = pytest.mark.integration

ALL = TenantScope(everything=True, tenant_uids=frozenset())

PERSON = uuid.UUID("00000000-0000-0000-0000-0000000000a1")


def record(**over: object) -> AuditRecord:
    base: dict[str, object] = {
        "action": "update",
        "entity_type": "user",
        "entity_uid": "u1",
        "actor": Actor(user_uid=PERSON, service="bff-internal"),
        "old_values": {"status": "active"},
        "new_values": {"status": "disabled"},
        "changed_fields": ["status"],
    }
    return AuditRecord(**{**base, **over})  # type: ignore[arg-type]


async def test_a_record_is_stored_with_old_new_who_and_when(engine: AsyncEngine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    await write_record(factory, record(entity_uid="stored"))
    async with factory() as session:
        (row,) = await entity_history(session, "user", "stored", scope=ALL)
    assert row["old_values"] == {"status": "active"}
    assert row["new_values"] == {"status": "disabled"}
    assert row["changed_fields"] == ["status"]
    assert row["actor_uid"] == PERSON
    assert row["occurred_at"] is not None


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit.audit_log SET reason = 'x'",
        "DELETE FROM audit.audit_log",
        "TRUNCATE audit.audit_log",
    ],
)
async def test_a_stored_record_cannot_be_changed_or_deleted(
    engine: AsyncEngine, statement: str
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    kept = f"kept-{uuid.uuid4()}"
    await write_record(factory, record(entity_uid=kept))
    with pytest.raises(DBAPIError, match="append-only"):
        async with engine.begin() as conn:
            await conn.execute(text(statement))
    async with factory() as session:
        assert len(await entity_history(session, "user", kept, scope=ALL)) == 1


@pytest.mark.parametrize(
    "over",
    [
        {"actor": Actor(user_uid=None, service=None)},  # nobody acted
        {"action": "rename"},  # not an action
        {"entity_type": " "},
        {"action": "override", "reason": None},  # an override needs a reason
        {"action": "override", "reason": "  "},
        {
            "action": "override",
            "reason": "checked",
            "actor": Actor(None, "bff-internal"),
        },  # and a person
    ],
)
async def test_an_incomplete_record_is_refused(
    engine: AsyncEngine, over: dict[str, object]
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    with pytest.raises(DBAPIError):
        async with factory() as session, session.begin():
            await add_record(session, record(**over))


async def test_an_override_with_a_reason_and_a_person_is_stored(engine: AsyncEngine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    await write_record(
        factory, record(action="override", reason="manual check done", entity_uid="ov")
    )
    async with factory() as session:
        (row,) = await entity_history(session, "user", "ov", scope=ALL)
    assert row["reason"] == "manual check done"


async def test_a_case_history_comes_out_in_time_order(engine: AsyncEngine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    case = f"case-{uuid.uuid4()}"
    for action in ("create", "status_change", "override"):
        # one transaction each, so each has its own time
        await write_record(
            factory,
            record(
                action=action,
                case_ref=case,
                entity_uid="t1",
                reason="manual check done" if action == "override" else None,
            ),
        )
    async with factory() as session:
        history = await case_history(session, case, scope=ALL)
    assert [r["action"] for r in history] == ["create", "status_change", "override"]
    times = [r["occurred_at"] for r in history]
    assert times == sorted(times)


async def test_a_history_is_seen_only_by_the_tenants_it_belongs_to(engine: AsyncEngine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    case = f"case-{uuid.uuid4()}"
    tenant_a, tenant_b = uuid.uuid4(), uuid.uuid4()
    await write_record(factory, record(case_ref=case, tenant_uid=tenant_a, entity_uid="a"))
    await write_record(factory, record(case_ref=case, tenant_uid=tenant_b, entity_uid="b"))
    await write_record(factory, record(case_ref=case, entity_uid="none"))  # no tenant on it
    only_a = TenantScope(everything=False, tenant_uids=frozenset({tenant_a}))
    nobody = TenantScope(everything=False, tenant_uids=frozenset())
    async with factory() as session:
        seen = await case_history(session, case, scope=only_a)
        assert [r["entity_uid"] for r in seen] == ["a"]
        assert await case_history(session, case, scope=nobody) == []
        assert len(await case_history(session, case, scope=ALL)) == 3
        assert await entity_history(session, "user", "b", scope=only_a) == []
