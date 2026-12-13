# ruff: noqa: E501
"""Migration MTIS_0001: McKesson moves to uid ...010000, Provider Solutions and SES are created,
and staff are copied into Provider Solutions.

These tests rebuild the database themselves (they apply the migration to a database that already
holds staff) and leave it at head, like the other tests in test_migration_paths.py.
"""

from __future__ import annotations

import os
import subprocess
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import (
    DELETE_OTHER_USERS,
    INTERNAL_TENANT,
    MODULE_ROOT,
    OLD_ROOT_TENANT,
    PS_TENANT,
    SES_TENANT,
    SYSTEM_USER,
    alembic,
    column,
    link_tenant,
    new_tenant,
    new_user,
    scalar,
    sync_url,
    wipe_database,
)


def _alembic_result(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", *args],
        cwd=MODULE_ROOT,
        env={**os.environ, "DATABASE_URL": sync_url(), "ENVIRONMENT": "dev", "PWLOGIN_SEED": "off"},
        capture_output=True,
        text=True,
    )


async def _seed_staff_at_0011(engine: AsyncEngine) -> dict[str, str]:
    """A database at revision 0011 with two staff members in the McKesson tenant, holding roles
    there, and one customer user. Returns their uids."""
    await wipe_database()
    alembic("upgrade", "0011")
    async with engine.begin() as c:
        ana = await new_user(c, "internal", OLD_ROOT_TENANT, "ana@example.com")
        bob = await new_user(c, "internal", OLD_ROOT_TENANT, "bob@example.com")
        customer = await new_user(c, "external", await new_tenant(c, "ACME"), "cust@example.com")
        for user, role in (
            (ana, "credit.specialist"),
            (ana, "onboarding.specialist"),
            (bob, "portal.admin"),
        ):
            await c.execute(
                text(
                    "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                    "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = :g"
                ),
                {"u": user, "t": OLD_ROOT_TENANT, "g": role},
            )
    return {"ana": ana, "bob": bob, "customer": customer}


async def _roles(engine: AsyncEngine, user: str, tenant: str) -> list[object]:
    async with engine.connect() as c:
        return await column(
            c,
            "SELECT g.group_name FROM onboard.user_group ug JOIN onboard.auth_group g ON g.uid = ug.group_uid "
            "WHERE ug.user_uid = :u AND ug.tenant_uid = :t ORDER BY 1",
            u=user,
            t=tenant,
        )


async def _members(engine: AsyncEngine, tenant: str) -> set[object]:
    async with engine.connect() as c:
        return set(
            await column(
                c, "SELECT user_uid::text FROM onboard.user_tenant WHERE tenant_uid = :t", t=tenant
            )
        )


async def test_staff_in_the_mckesson_tenant_join_provider_solutions_with_their_roles(
    engine: AsyncEngine,
) -> None:
    users = await _seed_staff_at_0011(engine)
    try:
        alembic("upgrade", "head")
        # Everyone who was in the McKesson tenant is now also in Provider Solutions: the staff and
        # the system user. The customer user is not.
        ps = await _members(engine, PS_TENANT)
        assert ps == {users["ana"], users["bob"], SYSTEM_USER}
        assert users["customer"] not in ps
        # The roles came across, and stay where they were.
        assert await _roles(engine, users["ana"], PS_TENANT) == [
            "credit.specialist",
            "onboarding.specialist",
        ]
        assert await _roles(engine, users["ana"], INTERNAL_TENANT) == [
            "credit.specialist",
            "onboarding.specialist",
        ]
        assert await _roles(engine, users["bob"], PS_TENANT) == ["portal.admin"]
        # Nothing was removed from the McKesson tenant, and SES has no members.
        assert {users["ana"], users["bob"], SYSTEM_USER} <= await _members(engine, INTERNAL_TENANT)
        assert await _members(engine, SES_TENANT) == set()
    finally:
        async with engine.begin() as c:
            await c.execute(text(DELETE_OTHER_USERS))
            await c.execute(text("DELETE FROM onboard.tenant WHERE tenant_code = 'ACME'"))


async def test_the_downgrade_and_a_second_upgrade_change_nothing(engine: AsyncEngine) -> None:
    users = await _seed_staff_at_0011(engine)
    try:
        alembic("upgrade", "head")
        before = (await _members(engine, PS_TENANT), await _roles(engine, users["ana"], PS_TENANT))
        alembic("downgrade", "0011")
        async with engine.connect() as c:
            assert (
                await scalar(
                    c, "SELECT count(*) FROM onboard.tenant WHERE tenant_type = 'internal'"
                )
                == 1
            )
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM onboard.user_tenant WHERE tenant_uid <> :t AND tenant_uid <> '00000000-0000-0000-0000-000000000002'",
                    t=OLD_ROOT_TENANT,
                )
                == 1
            )  # the customer's
            # McKesson has its old uid again, and the new one is gone.
            assert (
                await scalar(
                    c, "SELECT count(*) FROM onboard.tenant WHERE uid = :t", t=OLD_ROOT_TENANT
                )
                == 1
            )
            assert (
                await scalar(
                    c, "SELECT count(*) FROM onboard.tenant WHERE uid = :t", t=INTERNAL_TENANT
                )
                == 0
            )
        # Back at 0011 the McKesson tenant keeps its staff and their roles.
        assert await _roles(engine, users["ana"], OLD_ROOT_TENANT) == [
            "credit.specialist",
            "onboarding.specialist",
        ]
        alembic("upgrade", "head")
        assert (
            await _members(engine, PS_TENANT),
            await _roles(engine, users["ana"], PS_TENANT),
        ) == before
    finally:
        alembic("upgrade", "head")
        async with engine.begin() as c:
            await c.execute(text(DELETE_OTHER_USERS))
            await c.execute(text("DELETE FROM onboard.tenant WHERE tenant_code = 'ACME'"))


async def test_the_downgrade_refuses_while_a_user_is_only_in_provider_solutions(
    engine: AsyncEngine,
) -> None:
    await wipe_database()
    alembic("upgrade", "head")
    try:
        async with engine.begin() as c:
            head = await scalar(c, "SELECT version_num FROM alembic_version")
            uid = await new_user(c, "internal", PS_TENANT, "only-ps@example.com")
        result = _alembic_result("downgrade", "0011")
        assert result.returncode != 0
        assert "Cannot downgrade MTIS_0001" in result.stdout + result.stderr
        async with engine.connect() as c:  # nothing was deleted, and the schema is still at head
            # The head, whatever migration follows MTIS_0001: the refused downgrade undoes nothing.
            assert await scalar(c, "SELECT version_num FROM alembic_version") == head
            assert (
                await scalar(
                    c, "SELECT count(*) FROM onboard.user_tenant WHERE user_uid = :u", u=uid
                )
                == 1
            )
    finally:
        async with engine.begin() as c:
            await c.execute(text(DELETE_OTHER_USERS))


async def test_the_downgrade_refuses_while_a_role_is_held_only_in_provider_solutions(
    engine: AsyncEngine,
) -> None:
    await wipe_database()
    alembic("upgrade", "head")
    try:
        async with engine.begin() as c:
            uid = await new_user(c, "internal", INTERNAL_TENANT, "ps-role@example.com")
            await link_tenant(c, uid, PS_TENANT)
            await c.execute(
                text(
                    "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                    "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = 'credit.specialist'"
                ),
                {"u": uid, "t": PS_TENANT},
            )
        result = _alembic_result("downgrade", "0011")
        assert result.returncode != 0
        assert "Cannot downgrade MTIS_0001" in result.stdout + result.stderr
        assert "roles are held in Provider Solutions or SES only" in result.stdout + result.stderr
    finally:
        async with engine.begin() as c:
            await c.execute(text(DELETE_OTHER_USERS))


async def test_the_downgrade_refuses_while_another_internal_tenant_exists(
    engine: AsyncEngine,
) -> None:
    await wipe_database()
    alembic("upgrade", "head")
    try:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                    "VALUES ('EXTRA_INT', 'internal', 'Extra internal')"
                )
            )
        result = _alembic_result("downgrade", "0011")
        assert result.returncode != 0
        assert "an internal tenant other than McKesson, Provider Solutions and SES" in (
            result.stdout + result.stderr
        )
    finally:
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM onboard.tenant WHERE tenant_code = 'EXTRA_INT'"))
