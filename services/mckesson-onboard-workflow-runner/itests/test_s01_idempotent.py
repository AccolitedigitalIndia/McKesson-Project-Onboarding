"""S01's operations create the records: running one twice changes nothing, and the start values
are a baseline that never supersedes a newer value."""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.repository.intake import CaseRef, IntakeRepository
from itests.helpers import event, post, settle, start_and_settle

COUNTS = {
    "users": "SELECT count(*) FROM onboard.user_tenant ut JOIN runtime.onboarding_case c "
    "ON c.tenant_uid = ut.tenant_uid WHERE c.uid = '{c}'",
    "accounts": "SELECT count(*) FROM runtime.onboarding_case_account "
    "WHERE onboarding_case_uid = '{c}'",
    # the start values (source sales); a restart also resets the lookups' failure markers (system)
    "values": "SELECT count(*) FROM runtime.onboarding_case_value "
    "WHERE onboarding_case_uid = '{c}' AND source = 'sales'",
    "numbers": "SELECT count(*) FROM runtime.tenant_id t JOIN runtime.onboarding_case c "
    "ON c.tenant_uid = t.tenant_uid WHERE c.uid = '{c}'",
    "refs": "SELECT count(*) FROM runtime.external_ref WHERE onboarding_case_uid = '{c}'",
}


async def counts(db: AsyncConnection, case: str) -> dict[str, int]:
    return {
        name: (await db.exec_driver_sql(sql.format(c=case))).scalar_one()
        for name, sql in COUNTS.items()
    }


async def test_a_restart_of_s01_creates_nothing_a_second_time(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = await start_and_settle(client, db, "006-5101")
    case = body["onboarding_case_uid"]
    first = await counts(db, case)
    restart = event("onboard.setup.restarted", {"onboarding_id": case})
    assert (await post(client, restart)).status_code == 202
    await settle(db, case)
    assert await counts(db, case) == first


async def test_start_values_do_not_overwrite_a_newer_value(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = await start_and_settle(client, db, "006-5102")
    case = body["onboarding_case_uid"]
    before = (
        await db.exec_driver_sql(
            "SELECT v.version_no, v.value_text FROM runtime.onboarding_case_value v "
            "JOIN config.data_field f ON f.uid = v.data_field_uid "
            f"WHERE v.onboarding_case_uid = '{case}' AND f.field_key = 'specialty' AND v.is_current"
        )
    ).one()
    assert tuple(before) == (1, "ophthalmology")
    # a newer value for the same field (a correction by Sales)
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        repo = IntakeRepository(session)
        field = (await repo.data_fields(["specialty"]))["specialty"]
        ref = CaseRef(uuid.UUID(case), uuid.UUID(body["tenant_uid"]))
        assert await repo.record_value(ref, field, "value_text", "cardiology", "employee", "test")
        await session.commit()
    # S01 runs its start values again (a restart)
    restart = event("onboard.setup.restarted", {"onboarding_id": case})
    assert (await post(client, restart)).status_code == 202
    await settle(db, case)
    after = (
        await db.exec_driver_sql(
            "SELECT v.version_no, v.value_text FROM runtime.onboarding_case_value v "
            "JOIN config.data_field f ON f.uid = v.data_field_uid "
            f"WHERE v.onboarding_case_uid = '{case}' AND f.field_key = 'specialty' AND v.is_current"
        )
    ).one()
    assert after[1] == "cardiology"
