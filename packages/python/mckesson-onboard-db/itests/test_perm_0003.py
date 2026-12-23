"""Migration PERM_0003: the Team Lead holds queue.view_own, queue.view_team and task.reassign."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from types import ModuleType

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import MODULE_ROOT, alembic, column, revision_before, scalar, sync_url

LEAD = "onboarding.team_lead"
CODES = {"queue.view_own", "queue.view_team", "task.reassign"}
_CODES_OF_LEAD = (
    "SELECT p.code FROM onboard.auth_group_permission gp "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
    "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid WHERE g.group_name = :g"
)
# The Team Lead's mappings of these codes (the department roles of TASK_0001 hold them too).
_LEAD_MAPPINGS = (
    "SELECT count(*) FROM onboard.auth_group_permission gp "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
    "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid "
    "WHERE g.group_name = :g AND p.code = ANY(:codes)"
)
_TOTAL = "SELECT count(*) FROM onboard.auth_group_permission"
_BEFORE = revision_before("PERM_0003")
_FILE = MODULE_ROOT / "migrations" / "versions" / "PERM_0003_team_lead_queue_reassign.py"


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("perm_0003_it", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_team_lead_holds_the_three_codes_and_its_hold_and_cancel(
    engine: AsyncEngine,
) -> None:
    alembic("upgrade", "head")
    async with engine.connect() as c:
        held = set(map(str, await column(c, _CODES_OF_LEAD, g=LEAD)))
    # PERM_0004, after it, adds the view of every case of its tenants
    assert held == CODES | {"case.hold", "case.cancel", "case.view_all_in_tenant"}


async def test_running_the_upgrade_twice_changes_nothing(engine: AsyncEngine) -> None:
    """The migration's own insert, run again on a database that already has its mappings."""
    alembic("upgrade", "head")
    module = _module()
    async with engine.connect() as c:
        before = await scalar(c, _TOTAL)
    async with engine.begin() as c:
        for code in module._CODES:
            await c.execute(text(module._INSERT), {"n": module._GROUP, "c": code})
    async with engine.connect() as c:
        assert await scalar(c, _TOTAL) == before
        assert await scalar(c, _LEAD_MAPPINGS, g=LEAD, codes=sorted(CODES)) == 3


async def test_downgrading_removes_only_these_three_mappings(engine: AsyncEngine) -> None:
    # Measured at PERM_0003 itself, so a migration after it does not change the count.
    alembic("upgrade", "head")
    try:
        alembic("downgrade", "PERM_0003")
        async with engine.connect() as c:
            before = await scalar(c, _TOTAL)
            others = await scalar(
                c,
                "SELECT count(*) FROM onboard.auth_group_permission gp "
                "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name <> :g",
                g=LEAD,
            )
        alembic("downgrade", _BEFORE)
        async with engine.connect() as c:
            assert await scalar(c, _LEAD_MAPPINGS, g=LEAD, codes=sorted(CODES)) == 0
            assert await scalar(c, _TOTAL) == before - 3
            # PERM_0002's mappings and the other roles' (the department leads hold these codes
            # too) stay
            assert sorted(map(str, await column(c, _CODES_OF_LEAD, g=LEAD))) == [
                "case.cancel",
                "case.hold",
            ]
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM onboard.auth_group_permission gp "
                    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name <> :g",
                    g=LEAD,
                )
                == others
            )
    finally:
        alembic("upgrade", "head")


async def test_the_upgrade_stops_when_the_group_is_missing(engine: AsyncEngine) -> None:
    alembic("downgrade", _BEFORE)
    try:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "UPDATE onboard.auth_group SET group_name = 'tmp.renamed' "
                    f"WHERE group_name = '{LEAD}'"
                )
            )
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
            cwd=MODULE_ROOT,
            env={**os.environ, "DATABASE_URL": sync_url()},
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0
        assert f"missing or inactive role(s): {LEAD}" in result.stdout + result.stderr
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == _BEFORE
    finally:
        async with engine.begin() as c:
            await c.execute(
                text(
                    f"UPDATE onboard.auth_group SET group_name = '{LEAD}' "
                    "WHERE group_name = 'tmp.renamed'"
                )
            )
        alembic("upgrade", "head")
