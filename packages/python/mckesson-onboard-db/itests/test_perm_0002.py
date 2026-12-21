"""Migration PERM_0002: the Team Lead holds case.hold and case.cancel, and no other role does."""

from __future__ import annotations

import os
import subprocess
import sys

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


async def test_only_the_team_lead_holds_the_two_codes(engine: AsyncEngine) -> None:
    alembic("upgrade", "head")
    async with engine.connect() as c:
        for code in CODES:
            assert await column(c, _HOLDERS, c=code) == [LEAD], code


async def test_running_the_upgrade_twice_changes_nothing(engine: AsyncEngine) -> None:
    alembic("upgrade", "head")
    async with engine.connect() as c:
        before = await scalar(c, _TOTAL)
    alembic("downgrade", _BEFORE)
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, _TOTAL) == before
        assert await scalar(c, _MAPPINGS, codes=sorted(CODES)) == 2


async def test_downgrading_removes_only_these_two_mappings(engine: AsyncEngine) -> None:
    alembic("upgrade", "head")
    async with engine.connect() as c:
        before = await scalar(c, _TOTAL)
    try:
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
