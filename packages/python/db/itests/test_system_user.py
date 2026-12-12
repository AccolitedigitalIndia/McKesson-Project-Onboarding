# ruff: noqa: E501
"""The system user, seeded by migration 0003 right after the internal tenant.

The workflow-engine schema makes ``created_by`` and ``updated_by`` NOT NULL, so work no person did
(a timer, the executor, the controller) is recorded against this user.
"""

from __future__ import annotations

import uuid

from mckesson_db.constants import SYSTEM_USER_EMAIL, SYSTEM_USER_UID, UserStatus, UserType
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import (
    INTERNAL_TENANT,
    OLD_ROOT_TENANT,
    PS_TENANT,
    SYSTEM_USER,
    alembic,
    must_fail,
    scalar,
    wipe_database,
)


def test_the_system_user_uid_is_the_maximum_uuid() -> None:
    """RFC 9562 "Max UUID": gen_random_uuid() can never produce it."""
    assert SYSTEM_USER_UID == uuid.UUID(int=2**128 - 1)
    assert str(SYSTEM_USER_UID) == "ffffffff-ffff-ffff-ffff-ffffffffffff"


async def test_the_system_user_is_seeded(conn: AsyncConnection) -> None:
    row = (
        await conn.execute(
            text(
                'SELECT user_type, email, display_name, status, created_by, updated_by FROM onboard."user" WHERE uid = :u'
            ),
            {"u": SYSTEM_USER},
        )
    ).one()
    assert row == (
        UserType.INTERNAL,
        SYSTEM_USER_EMAIL,
        "Workflow engine",
        UserStatus.DISABLED,
        None,
        None,
    )


async def test_the_system_user_belongs_to_the_internal_tenants_and_no_other(
    conn: AsyncConnection,
) -> None:
    tenants = [
        str(r[0])
        for r in await conn.execute(
            text("SELECT tenant_uid FROM onboard.user_tenant WHERE user_uid = :u"),
            {"u": SYSTEM_USER},
        )
    ]
    # McKesson and, since MTIS_0001 copied the staff across, Provider Solutions.
    assert sorted(tenants) == sorted([INTERNAL_TENANT, PS_TENANT])


async def test_the_system_user_can_be_the_author_of_workflow_rows(conn: AsyncConnection) -> None:
    await conn.execute(
        text(
            "INSERT INTO config.customer_type (created_by, updated_by, customer_type_key, name) "
            "VALUES (:u, :u, 'sys_user_test', 'System user test')"
        ),
        {"u": SYSTEM_USER},
    )
    assert (
        await scalar(
            conn,
            "SELECT created_by::text FROM config.customer_type WHERE customer_type_key = 'sys_user_test'",
        )
        == SYSTEM_USER
    )


async def test_nothing_else_may_take_the_system_email(conn: AsyncConnection) -> None:
    """Staff are matched by email at sign-in, and internal emails are unique."""
    await must_fail(
        conn,
        'INSERT INTO onboard."user" (user_type, email, display_name) '
        "VALUES ('internal', :e, 'Impostor')",
        "user_internal_email_idx",
        e=SYSTEM_USER_EMAIL.upper(),
    )


async def test_the_system_user_exists_as_soon_as_the_tables_do(engine: AsyncEngine) -> None:
    """Seeded by 0003 itself, with the user still carrying tenant_uid; 0005 then gives it its
    user_tenant row, as for every user."""
    await wipe_database()
    alembic("upgrade", "0003")
    async with engine.connect() as c:
        assert (
            await scalar(
                c,
                "SELECT tenant_uid::text FROM onboard.\"user\" WHERE uid = :u AND status = 'disabled'",
                u=SYSTEM_USER,
            )
            == OLD_ROOT_TENANT  # McKesson's uid until MTIS_0001 moved it
        )
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert (
            await scalar(
                c, "SELECT count(*) FROM onboard.user_tenant WHERE user_uid = :u", u=SYSTEM_USER
            )
            == 2  # McKesson and Provider Solutions
        )


async def test_downgrading_below_0003_removes_the_system_user_with_the_schema(
    engine: AsyncEngine,
) -> None:
    await wipe_database()
    alembic("upgrade", "head")
    alembic("downgrade", "0002")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM pg_namespace WHERE nspname = 'onboard'") == 0
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert (
            await scalar(c, 'SELECT count(*) FROM onboard."user" WHERE uid = :u', u=SYSTEM_USER)
            == 1
        )
