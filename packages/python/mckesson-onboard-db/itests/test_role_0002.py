"""Migration ROLE_0002: the three roles ROLE_0001 created hold the former credit.team_lead set."""

from __future__ import annotations

import os
import subprocess
import sys

from mckesson_db.permission_matrix import ROLES
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import MODULE_ROOT, alembic, column, scalar, sync_url

THREE = ("sales.account_manager", "customer_success.specialist", "technology.specialist")
_CODES_OF_ROLE = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = :g"
)


async def test_at_this_revision_only_the_three_roles_hold_what_the_matrix_says(
    engine: AsyncEngine,
) -> None:
    """ROLE_0003 takes these mappings back, so look at the database as ROLE_0002 leaves it."""
    try:
        alembic("downgrade", "ROLE_0002")
        async with engine.connect() as c:
            for role in THREE:
                assert set(await column(c, _CODES_OF_ROLE, g=role)) == ROLES[role], role
            others = await scalar(
                c,
                "SELECT count(*) FROM onboard.auth_group_permission gp JOIN onboard.auth_group g "
                "ON g.uid = gp.group_uid WHERE g.group_name <> ALL(:three)",
                three=list(THREE),
            )
            assert others == 0
    finally:
        alembic("upgrade", "head")


async def test_downgrading_removes_exactly_those_mappings_and_upgrading_takes_them_back(
    engine: AsyncEngine,
) -> None:
    try:
        alembic("downgrade", "ROLE_0001")
        async with engine.connect() as c:
            assert await scalar(c, "SELECT count(*) FROM onboard.auth_group_permission") == 0
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:  # ROLE_0003 (head) then takes them back again
        for role in THREE:
            assert await column(c, _CODES_OF_ROLE, g=role) == [], role


def _upgrade_head() -> subprocess.CompletedProcess[str]:
    """`alembic upgrade head` that is allowed to fail (the helper asserts success)."""
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=MODULE_ROOT,
        env={**os.environ, "DATABASE_URL": sync_url(), "ENVIRONMENT": "dev", "PWLOGIN_SEED": "off"},
        capture_output=True,
        text=True,
    )


async def test_the_upgrade_stops_when_one_of_the_roles_is_missing(engine: AsyncEngine) -> None:
    """Not a silent no-op: it names the role, and the database stays at ROLE_0001."""
    alembic("downgrade", "ROLE_0001")
    try:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "UPDATE onboard.auth_group SET group_name = 'tmp.renamed' "
                    "WHERE group_name = 'technology.specialist'"
                )
            )
        result = _upgrade_head()
        assert result.returncode != 0
        assert "missing or inactive role(s): technology.specialist" in result.stdout + result.stderr
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == "ROLE_0001"
            assert await scalar(c, "SELECT count(*) FROM onboard.auth_group_permission") == 0
    finally:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "UPDATE onboard.auth_group SET group_name = 'technology.specialist' "
                    "WHERE group_name = 'tmp.renamed'"
                )
            )
        alembic("upgrade", "head")


async def test_the_upgrade_stops_when_one_of_the_permissions_is_missing(
    engine: AsyncEngine,
) -> None:
    alembic("downgrade", "ROLE_0001")
    try:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "UPDATE onboard.auth_permission SET code = 'tmp.renamed' "
                    "WHERE code = 'validation.override'"
                )
            )
        result = _upgrade_head()
        assert result.returncode != 0
        assert "missing permission(s): validation.override" in result.stdout + result.stderr
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == "ROLE_0001"
    finally:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "UPDATE onboard.auth_permission SET code = 'validation.override' "
                    "WHERE code = 'tmp.renamed'"
                )
            )
        alembic("upgrade", "head")
