"""Migration PERM_0002: the Team Lead holds case.hold and case.cancel, and no other role does."""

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
CODES = {"case.hold", "case.cancel"}
_HOLDERS = (
    "SELECT g.group_name FROM onboard.auth_group_permission gp "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
    "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid WHERE p.code = :c"
)
_MAPPINGS = (
    "SELECT count(*) FROM onboard.auth_group_permission gp "
    "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid WHERE p.code = ANY(:codes)"
)
_TOTAL = "SELECT count(*) FROM onboard.auth_group_permission"
_BEFORE = revision_before("PERM_0002")
_FILE = MODULE_ROOT / "migrations" / "versions" / "PERM_0002_team_lead_hold_cancel.py"


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("perm_0002_it", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_only_the_team_lead_holds_the_two_codes(engine: AsyncEngine) -> None:
    alembic("upgrade", "head")
    async with engine.connect() as c:
        for code in CODES:
            assert await column(c, _HOLDERS, c=code) == [LEAD], code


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
        assert await scalar(c, _MAPPINGS, codes=sorted(CODES)) == 2


async def test_downgrading_removes_only_these_two_mappings(engine: AsyncEngine) -> None:
    # Measured at PERM_0002 itself, so the migrations after it do not change the count.
    alembic("upgrade", "head")
    try:
        alembic("downgrade", "PERM_0002")
        async with engine.connect() as c:
            before = await scalar(c, _TOTAL)
        alembic("downgrade", _BEFORE)
        async with engine.connect() as c:
            assert await scalar(c, _MAPPINGS, codes=sorted(CODES)) == 0
            assert await scalar(c, _TOTAL) == before - 2
            # the permissions themselves stay (PERM_0001 owns them)
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM onboard.auth_permission WHERE code = ANY(:codes)",
                    codes=sorted(CODES),
                )
                == 2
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
