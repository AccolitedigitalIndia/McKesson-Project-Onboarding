"""Migration MPL971_0001: the "only a primary external user has several tenants" triggers are gone.

Rebuilds the database itself (down to MTIS_0001 and back up) and leaves it at head, like the other
tests in test_migration_paths.py.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.helpers import (
    DELETE_OTHER_USERS,
    alembic,
    link_tenant,
    must_fail,
    new_tenant,
    new_user,
    scalar,
    set_primary,
    wipe_database,
)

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
        alembic("downgrade", "MTIS_0001")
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
