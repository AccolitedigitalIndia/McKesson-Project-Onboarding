"""TASK_0003 (task types, alert marks) and TASK_0004 (the default case views, only with
APPLY_WORKFLOW_RELEASES)."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import alembic, revision_before, scalar

_SYS = "ffffffff-ffff-ffff-ffff-ffffffffffff"
_TYPES = "SELECT count(*) FROM config.task_type"
_COLUMNS = (
    "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'runtime' "
    "AND table_name = 'task' AND column_name IN ('unassigned_alert_at', 'unassigned_alert_count')"
)
_VIEWS = "SELECT count(*) FROM config.case_view_template WHERE status = 'published'"
_CREDIT_FIELDS = (
    "SELECT count(*) FROM config.case_view_field f JOIN config.case_view_template t "
    "ON t.uid = f.template_uid WHERE t.code = 'credit'"
)


async def test_the_task_type_table_exists_and_the_downgrade_removes_it(
    engine: AsyncEngine,
) -> None:
    alembic("upgrade", "head")
    try:
        async with engine.connect() as c:
            assert await scalar(c, _TYPES) == 0, "the defaults are seeded by TASK_0004"
            assert await scalar(c, _COLUMNS) == 2
        alembic("downgrade", revision_before("TASK_0003"))
        async with engine.connect() as c:
            assert await scalar(c, _COLUMNS) == 0
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'config' AND table_name = 'task_type'",
                )
                == 0
            )
    finally:
        alembic("upgrade", "head")


async def test_the_default_views_are_seeded_only_with_the_release_flag(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO config.data_field (created_by, updated_by, field_key, label, "
                "data_type, "
                "writer_role, sensitivity, is_pii) VALUES (:s, :s, 'location_count', 'Locations', "
                "'numeric', 'sales', 'internal', false), (:s, :s, 'dea_number', 'DEA', 'text', "
                "'customer', 'confidential', true) ON CONFLICT (field_key) DO NOTHING"
            ),
            {"s": _SYS},
        )
    try:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        alembic("downgrade", revision_before("TASK_0004"))
        alembic("upgrade", "head")
        async with engine.connect() as c:
            assert await scalar(c, _VIEWS) == 0
            assert await scalar(c, _TYPES) == 0

        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("downgrade", revision_before("TASK_0004"))
        alembic("upgrade", "head")
        async with engine.connect() as c:
            assert await scalar(c, _VIEWS) == 6
            assert await scalar(c, _TYPES) == 14
            assert await scalar(c, _CREDIT_FIELDS) == 1  # location_count; services does not exist
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM config.case_view_field f JOIN config.data_field d "
                    "ON d.uid = f.data_field_uid WHERE d.field_key = 'dea_number'",
                )
                == 0
            )
        alembic("downgrade", revision_before("TASK_0004"))
        alembic("upgrade", "head")  # a second run changes nothing
        async with engine.connect() as c:
            assert await scalar(c, _VIEWS) == 6
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM config.task_type"))
            for table in ("case_view_field", "case_view_role", "case_view_template"):
                await c.execute(text(f"DELETE FROM config.{table}"))
            await c.execute(
                text(
                    "DELETE FROM config.data_field "
                    "WHERE field_key IN ('location_count', 'dea_number')"
                )
            )
