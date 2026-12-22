"""The helper that starts an onboarding and runs S01, so a test can assert the records it makes."""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import start_and_settle


async def test_start_and_settle_creates_the_records(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = await start_and_settle(client, db, "006-5001")
    case = body["onboarding_case_uid"]
    users = (
        await db.exec_driver_sql(
            "SELECT count(*) FROM onboard.user_tenant ut "
            "JOIN runtime.onboarding_case c ON c.tenant_uid = ut.tenant_uid "
            f"WHERE c.uid = '{case}'"
        )
    ).scalar_one()
    values = (
        await db.exec_driver_sql(
            "SELECT count(*) FROM runtime.onboarding_case_value "
            f"WHERE onboarding_case_uid = '{case}' AND version_no = 1"
        )
    ).scalar_one()
    refs = (
        await db.exec_driver_sql(
            "SELECT count(*) FROM runtime.external_ref "
            f"WHERE onboarding_case_uid = '{case}' AND external_id = '006-5001'"
        )
    ).scalar_one()
    assert (users, refs) == (1, 1)
    assert values > 0
