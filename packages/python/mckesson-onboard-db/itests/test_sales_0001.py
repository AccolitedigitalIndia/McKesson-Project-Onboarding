"""SALES_0001: a Sales AE (`bd.sales_ae`) can sign in to the queue and answer the Sales review
task of a case (`queue.view_own`, `signoff.business_unit`)."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import alembic, revision_before

_CODES = (
    "SELECT p.code FROM onboard.auth_group_permission gp "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
    "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid "
    "WHERE g.group_name = 'bd.sales_ae' ORDER BY 1"
)


async def _codes(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as c:
        return {r[0] for r in (await c.execute(text(_CODES))).all()}


async def test_the_sales_ae_gets_the_queue_and_the_sign_off(engine: AsyncEngine) -> None:
    try:
        for environment in ("dev", "prod"):
            alembic("downgrade", revision_before("SALES_0001"), environment=environment)
            alembic("upgrade", "head", environment=environment)
            assert {"queue.view_own", "signoff.business_unit"} <= await _codes(engine)
    finally:
        alembic("downgrade", revision_before("SALES_0001"), environment="dev")
        alembic("upgrade", "head", environment="dev")


async def test_the_downgrade_takes_them_back_and_the_upgrade_is_repeatable(
    engine: AsyncEngine,
) -> None:
    try:
        alembic("downgrade", revision_before("SALES_0001"), environment="dev")
        assert not {"queue.view_own", "signoff.business_unit"} & await _codes(engine)
        alembic("upgrade", "head", environment="dev")
        alembic("upgrade", "head", environment="dev")  # already there: nothing doubles
        assert {"queue.view_own", "signoff.business_unit"} <= await _codes(engine)
    finally:
        alembic("upgrade", "head", environment="dev")
