"""TASK_0002: the case view tables exist (TASK_0004 seeds them) and the downgrade removes them."""

from __future__ import annotations

import os

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import alembic, revision_before, scalar

_PUBLISHED = "SELECT count(*) FROM config.case_view_template WHERE status = 'published'"
_ROLES = "SELECT count(*) FROM config.case_view_role"
_SHOWN = (
    "SELECT count(*) FROM config.case_view_field f "
    "JOIN config.data_field d ON d.uid = f.data_field_uid "
    "WHERE d.is_pii OR d.sensitivity NOT IN ('public', 'internal')"
)


async def _reset(environment: str) -> None:
    alembic("downgrade", revision_before("TASK_0002"), environment=environment)
    alembic("upgrade", "head", environment=environment)


async def test_the_tables_start_empty(engine: AsyncEngine) -> None:
    try:
        await _reset("dev")
        async with engine.connect() as c:
            assert await scalar(c, _PUBLISHED) == 0
    finally:
        await _reset("dev")


async def test_the_default_views_seed_once_and_show_only_allowed_fields(
    engine: AsyncEngine,
) -> None:
    await _reset("dev")
    os.environ["APPLY_WORKFLOW_RELEASES"] = "true"
    try:
        for _ in range(2):  # TASK_0004 again (idempotent)
            alembic("downgrade", "TASK_0003", environment="dev")
            alembic("upgrade", "head", environment="dev")
    finally:
        os.environ.pop("APPLY_WORKFLOW_RELEASES", None)
    async with engine.begin() as c:
        assert await scalar(c, _PUBLISHED) == 6
        assert await scalar(c, _ROLES) == 12
        assert await scalar(c, _SHOWN) == 0
        await c.execute(text("DELETE FROM config.case_view_role"))
        await c.execute(text("DELETE FROM config.case_view_template"))
        await c.execute(text("DELETE FROM config.task_type"))


async def test_the_downgrade_drops_the_tables(engine: AsyncEngine) -> None:
    alembic("downgrade", revision_before("TASK_0002"), environment="dev")
    try:
        async with engine.connect() as c:
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'config' "
                    "AND table_name LIKE 'case_view%'",
                )
                == 0
            )
    finally:
        alembic("upgrade", "head", environment="dev")
