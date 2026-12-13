"""Migration MPL971_0001: the "only a primary external user has several tenants" triggers are gone.

Rebuilds the database itself (down one migration and back up) and leaves it at head, like the other
tests in test_migration_paths.py.
"""

from __future__ import annotations

import os
import subprocess
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import (
    DELETE_OTHER_USERS,
    HEAD,
    MODULE_ROOT,
    alembic,
    link_tenant,
    must_fail,
    new_tenant,
    new_user,
    revision_before,
    scalar,
    set_primary,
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


BEFORE = revision_before("MPL971_0001")  # the migration this one is based on

_TRIGGERS = (
    "SELECT count(*) FROM pg_trigger WHERE tgname IN "
    "('user_tenant_check_primary', 'user_addon_info_protect_primary')"
)


async def test_the_upgrade_removes_both_triggers_and_a_second_tenant_is_allowed(
    engine: AsyncEngine,
) -> None:
    await wipe_database()
    alembic("upgrade", "head")
    try:
        async with engine.begin() as c:
            assert await scalar(c, _TRIGGERS) == 0
            first, second = await new_tenant(c, "SITE_A"), await new_tenant(c, "SITE_B")
            uid = await new_user(c, "external", first, "contact@example.com")
            await set_primary(c, uid, primary=False)
            await link_tenant(c, uid, second)  # refused while the rule existed
            count = await scalar(
                c, "SELECT count(*) FROM onboard.user_tenant WHERE user_uid = :u", u=uid
            )
            assert count == 2
    finally:
        async with engine.begin() as c:
            await c.execute(text(DELETE_OTHER_USERS))
            await c.execute(text("DELETE FROM onboard.tenant WHERE tenant_code LIKE 'SITE_%'"))


async def test_the_downgrade_puts_the_rule_back_for_new_rows(engine: AsyncEngine) -> None:
    await wipe_database()
    alembic("upgrade", "head")
    try:
        alembic("downgrade", BEFORE)
        async with engine.begin() as c:
            assert await scalar(c, _TRIGGERS) == 2
        async with engine.begin() as c:
            first, second = await new_tenant(c, "SITE_A"), await new_tenant(c, "SITE_B")
            uid = await new_user(c, "external", first, "contact@example.com")
            await set_primary(c, uid, primary=False)
            await must_fail(
                c,
                "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)",
                "Only a primary external user can belong to more than one tenant",
                u=uid,
                t=second,
            )
    finally:
        alembic("upgrade", "head")
        async with engine.begin() as c:
            await c.execute(text(DELETE_OTHER_USERS))
            await c.execute(text("DELETE FROM onboard.tenant WHERE tenant_code LIKE 'SITE_%'"))


async def test_the_downgrade_refuses_while_a_non_primary_customer_has_several_tenants(
    engine: AsyncEngine,
) -> None:
    await wipe_database()
    alembic("upgrade", "head")
    try:
        async with engine.begin() as c:
            first, second = await new_tenant(c, "SITE_A"), await new_tenant(c, "SITE_B")
            lead = await new_user(c, "external", first, "lead@example.com")
            await set_primary(c, lead, primary=True)
            await link_tenant(c, lead, second)  # a primary with two tenants: fine either way
            plain = await new_user(c, "external", first, "plain@example.com")
            await set_primary(c, plain, primary=False)
            await link_tenant(c, plain, second)  # a non-primary one: the restored rule breaks
            bare = await new_user(c, "external", first, "bare@example.com")
            await link_tenant(c, bare, second)  # and one with no row at all, which counts as not
        result = _alembic_result("downgrade", BEFORE)
        assert result.returncode != 0
        assert "Cannot downgrade MPL971_0001" in result.stdout + result.stderr
        async with engine.connect() as c:  # nothing changed: still at head, still no triggers
            assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
            assert await scalar(c, _TRIGGERS) == 0
        # Once the data fits the old rule, the downgrade goes through.
        async with engine.begin() as c:
            await c.execute(
                text(
                    "DELETE FROM onboard.user_tenant WHERE user_uid IN (:p, :b) AND tenant_uid = :t"
                ),
                {"p": plain, "b": bare, "t": second},
            )
        assert _alembic_result("downgrade", BEFORE).returncode == 0
        async with engine.connect() as c:
            assert await scalar(c, _TRIGGERS) == 2
    finally:
        alembic("upgrade", "head")
        async with engine.begin() as c:
            await c.execute(text(DELETE_OTHER_USERS))
            await c.execute(text("DELETE FROM onboard.tenant WHERE tenant_code LIKE 'SITE_%'"))


async def test_a_primary_user_with_several_tenants_does_not_block_the_downgrade(
    engine: AsyncEngine,
) -> None:
    await wipe_database()
    alembic("upgrade", "head")
    try:
        async with engine.begin() as c:
            first, second = await new_tenant(c, "SITE_A"), await new_tenant(c, "SITE_B")
            lead = await new_user(c, "external", first, "lead@example.com")
            await set_primary(c, lead, primary=True)
            await link_tenant(c, lead, second)
        assert _alembic_result("downgrade", BEFORE).returncode == 0
    finally:
        alembic("upgrade", "head")
        async with engine.begin() as c:
            await c.execute(text(DELETE_OTHER_USERS))
            await c.execute(text("DELETE FROM onboard.tenant WHERE tenant_code LIKE 'SITE_%'"))
