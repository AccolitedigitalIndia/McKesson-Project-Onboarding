"""Migration OSET_0001: the versioned onboarding settings table, its seed and its rules."""

from __future__ import annotations

import json

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import SYSTEM_USER, alembic, must_fail, revision_before, scalar

_INSERT = (
    "INSERT INTO config.onboarding_settings "
    "(version_no, settings, status, is_current, created_by, updated_by, decided_by) "
    "VALUES (:v, CAST(:s AS jsonb), :st, :cur, :by, :by, :decided)"
)


async def test_version_1_is_the_current_default_and_the_freeze_date_is_set(
    conn: AsyncConnection,
) -> None:
    assert await scalar(conn, "SELECT count(*) FROM config.onboarding_settings") == 1
    assert (
        await scalar(conn, "SELECT version_no FROM config.onboarding_settings WHERE is_current")
        == 1
    )
    settings = await scalar(
        conn, "SELECT settings FROM config.onboarding_settings WHERE is_current"
    )
    settings = json.loads(settings) if isinstance(settings, str) else settings
    assert settings["required_fields"] == [
        "legal_name",
        "address",
        "primary_contact_email",
        "specialty",
        "location_count",
    ]
    assert settings["lookups"]["dnb"]["enabled"] is False  # Release 1: D&B is off
    assert settings["release_check"] == {
        "sales_release_required": True,
        "contact_email_check": True,
    }
    assert (
        await scalar(
            conn,
            "SELECT value_text FROM config.config_parameter "
            "WHERE param_key = 'onboarding_settings_freeze_from' AND config_scope = 'foundation'",
        )
        == "2027-02-03"
    )


async def test_only_one_version_may_be_current(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        _INSERT,
        "duplicate key",
        v=2,
        s="{}",
        st="current",
        cur=True,
        by=SYSTEM_USER,
        decided=None,
    )


async def test_is_current_must_follow_the_status(conn: AsyncConnection) -> None:
    for status, current in (("held", True), ("current", False)):
        await must_fail(
            conn,
            _INSERT,
            "check constraint",
            v=3,
            s="{}",
            st=status,
            cur=current,
            by=SYSTEM_USER,
            decided=None,
        )


async def test_the_status_and_the_document_are_checked(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        _INSERT,
        "check constraint",
        v=4,
        s="{}",
        st="draft",
        cur=False,
        by=SYSTEM_USER,
        decided=None,
    )
    await must_fail(
        conn,
        _INSERT,
        "check constraint",
        v=5,
        s="[]",
        st="held",
        cur=False,
        by=SYSTEM_USER,
        decided=None,
    )
    await must_fail(
        conn,
        _INSERT,
        "check constraint",
        v=0,
        s="{}",
        st="held",
        cur=False,
        by=SYSTEM_USER,
        decided=None,
    )


async def test_a_version_is_not_made_current_by_the_person_who_wrote_it(
    conn: AsyncConnection,
) -> None:
    await conn.exec_driver_sql(
        "UPDATE config.onboarding_settings SET status = 'superseded', is_current = false"
    )
    await must_fail(
        conn,
        _INSERT,
        "check constraint",
        v=6,
        s="{}",
        st="current",
        cur=True,
        by=SYSTEM_USER,
        decided=SYSTEM_USER,
    )


async def test_the_downgrade_drops_it_and_running_it_twice_changes_nothing(
    engine: AsyncEngine,
) -> None:
    try:
        alembic("downgrade", revision_before("OSET_0001"))
        async with engine.connect() as c:
            assert await scalar(c, "SELECT to_regclass('config.onboarding_settings')") is None
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM config.config_parameter "
                    "WHERE param_key = 'onboarding_settings_freeze_from'",
                )
                == 0
            )
        alembic("upgrade", "head")
        alembic("stamp", revision_before("OSET_0001"))  # as the release retry Job does
        alembic("upgrade", "head")
        async with engine.connect() as c:
            assert await scalar(c, "SELECT count(*) FROM config.onboarding_settings") == 1
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM config.config_parameter "
                    "WHERE param_key = 'onboarding_settings_freeze_from'",
                )
                == 1
            )
    finally:
        alembic("upgrade", "head")
