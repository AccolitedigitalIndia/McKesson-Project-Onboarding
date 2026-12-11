"""Migration ROLE_0003: the role sales.account_manager is renamed bd.sales_ae, in place.

Author: Mehzabeen Malik
"""

# These tests downgrade and upgrade the shared test database (and restore head afterwards), so they
# need a throwaway database and a serial run; do not run them in parallel.

from __future__ import annotations

import os
import subprocess
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests.helpers import MODULE_ROOT, alembic, column, scalar, sync_url

OLD, NEW = "sales.account_manager", "bd.sales_ae"
_UID = "SELECT uid FROM onboard.auth_group WHERE group_name = :g"
_CODES = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "WHERE gp.group_uid = :u ORDER BY p.code"
)


def _upgrade_head() -> subprocess.CompletedProcess[str]:
    """`alembic upgrade head` that is allowed to fail (the helper asserts success)."""
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=MODULE_ROOT,
        env={**os.environ, "DATABASE_URL": sync_url()},
        capture_output=True,
        text=True,
    )


async def test_the_role_has_its_new_key_and_the_old_one_is_gone(conn: AsyncConnection) -> None:
    assert await column(conn, _UID, g=NEW)
    assert await column(conn, _UID, g=OLD) == []
    assert (
        await scalar(conn, "SELECT role_type FROM onboard.auth_group WHERE group_name = :g", g=NEW)
        == "internal"
    )


async def test_the_rename_keeps_the_row_its_permissions_and_its_holders(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as c:
        uid = await scalar(c, _UID, g=NEW)
        codes = await column(c, _CODES, u=uid)
    assert codes, "the role holds the permissions ROLE_0002 mapped"
    try:
        alembic("downgrade", "CCD_0002")
        async with engine.connect() as c:
            assert await scalar(c, _UID, g=OLD) == uid
            assert await column(c, _UID, g=NEW) == []
            assert await column(c, _CODES, u=uid) == codes
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, _UID, g=NEW) == uid
        assert await column(c, _CODES, u=uid) == codes


async def test_the_upgrade_stops_when_both_roles_exist(engine: AsyncEngine) -> None:
    """Two roles would have to be merged: the migration names the clash and changes nothing."""
    alembic("downgrade", "CCD_0002")
    try:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "INSERT INTO onboard.auth_group (group_name, description, role_type) "
                    "VALUES (:g, 'clash', 'internal')"
                ),
                {"g": NEW},
            )
        result = _upgrade_head()
        assert result.returncode != 0
        assert "both roles exist" in result.stdout + result.stderr
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == "CCD_0002"
            assert await column(c, _UID, g=OLD)
    finally:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "DELETE FROM onboard.auth_group WHERE group_name = :g AND description = 'clash'"
                ),
                {"g": NEW},
            )
        alembic("upgrade", "head")


async def test_the_upgrade_stops_when_there_is_nothing_to_rename(engine: AsyncEngine) -> None:
    alembic("downgrade", "CCD_0002")
    try:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "UPDATE onboard.auth_group SET group_name = 'tmp.renamed' WHERE group_name = :g"
                ),
                {"g": OLD},
            )
        result = _upgrade_head()
        assert result.returncode != 0
        assert f"there is no role {OLD}" in result.stdout + result.stderr
    finally:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "UPDATE onboard.auth_group SET group_name = :g WHERE group_name = 'tmp.renamed'"
                ),
                {"g": OLD},
            )
        alembic("upgrade", "head")
