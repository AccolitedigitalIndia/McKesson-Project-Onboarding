# ruff: noqa: E501
"""The tenant table: the reserved internal tenant and who may sit in which tenant."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from testing.helpers import (
    INTERNAL_TENANT,
    PS_TENANT,
    SES_TENANT,
    TABLES,
    UNASSIGNED_TENANT,
    column,
    must_fail,
    new_tenant,
    new_user,
    scalar,
    set_primary,
)


async def test_nine_tables_and_the_reserved_tenants_are_created(conn: AsyncConnection) -> None:
    assert await column(
        conn,
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'onboard' ORDER BY 1",
    ) == sorted(TABLES)
    row = (
        await conn.execute(
            text(
                "SELECT uid::text, tenant_code, tenant_type, name, status, created_by FROM onboard.tenant ORDER BY tenant_code"
            )
        )
    ).all()
    assert [tuple(r) for r in row] == [
        (INTERNAL_TENANT, "MCKESSON", "internal", "McKesson", "active", None),
        (PS_TENANT, "PS", "internal", "Provider Solutions", "active", None),
        (SES_TENANT, "SES", "internal", "SES", "active", None),
        (UNASSIGNED_TENANT, "UNASSIGNED", "external", "Unassigned (invited users)", "active", None),
    ]


async def test_customer_tenants_get_generated_uids(conn: AsyncConnection) -> None:
    a, b = await new_tenant(conn, "ACME"), await new_tenant(conn, "BETA")
    assert len({a, b, INTERNAL_TENANT}) == 3
    assert uuid.UUID(a).version == 4


async def test_more_internal_tenants_can_be_added(conn: AsyncConnection) -> None:
    uid = await scalar(
        conn,
        "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
        "VALUES ('OTHER','internal','Other') RETURNING uid",
    )
    assert uid is not None


async def test_customer_tenant_cannot_take_the_reserved_uid(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        "INSERT INTO onboard.tenant (uid, tenant_code, tenant_type, name) "
        f"VALUES ('{INTERNAL_TENANT}', 'FAKE', 'external', 'Fake')",
        "tenant_reserved_uid_ck",
    )


async def test_external_user_in_the_internal_tenant_is_rejected(conn: AsyncConnection) -> None:
    await new_tenant(conn)  # unrelated, only checks nothing else interferes
    uid = await new_user(conn, "external", await new_tenant(conn, "OTHERX"), "a@example.com")
    await set_primary(conn, uid)  # so the primary-only rule does not answer first
    await must_fail(
        conn,
        f"INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, '{INTERNAL_TENANT}')",
        "cannot belong to a",
        u=uid,
    )


async def test_internal_user_in_a_customer_tenant_is_rejected(conn: AsyncConnection) -> None:
    tid = await new_tenant(conn)
    uid = await new_user(conn, "internal", INTERNAL_TENANT, "b@example.com")
    await must_fail(
        conn,
        "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)",
        "cannot belong to a",
        u=uid,
        t=tid,
    )


@pytest.mark.parametrize("uid", [INTERNAL_TENANT, PS_TENANT, SES_TENANT])
async def test_reserved_internal_tenants_are_protected(conn: AsyncConnection, uid: str) -> None:
    await must_fail(
        conn,
        f"UPDATE onboard.tenant SET status = 'disabled' WHERE uid = '{uid}'",
        "tenant_internal_active_ck",
    )
    await must_fail(
        conn, f"DELETE FROM onboard.tenant WHERE uid = '{uid}'", "cannot be deleted or renumbered"
    )
    await must_fail(
        conn,
        f"UPDATE onboard.tenant SET uid = gen_random_uuid() WHERE uid = '{uid}'",
        "cannot be deleted or renumbered",
    )


@pytest.mark.parametrize("uid", [PS_TENANT, SES_TENANT])
async def test_a_customer_tenant_cannot_take_a_reserved_internal_uid(
    conn: AsyncConnection, uid: str
) -> None:
    await must_fail(
        conn,
        "INSERT INTO onboard.tenant (uid, tenant_code, tenant_type, name) "
        f"VALUES ('{uid}', 'FAKE', 'external', 'Fake')",
        "tenant_reserved_uid_ck",
    )


async def test_the_reserved_tenants_are_seeded_once(conn: AsyncConnection) -> None:
    assert (
        await scalar(
            conn,
            "SELECT count(*) FROM onboard.tenant WHERE tenant_type = 'internal' "
            f"AND uid IN ('{INTERNAL_TENANT}', '{PS_TENANT}', '{SES_TENANT}')",
        )
        == 3
    )


@pytest.mark.parametrize("code", ["acme", "1ACME", "A", "HAS-DASH", "X" * 26])
async def test_bad_tenant_code_is_rejected(conn: AsyncConnection, code: str) -> None:
    await must_fail(
        conn,
        "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) VALUES (:c, 'external', 'X')",
        "tenant_code_format_ck" if len(code) <= 25 else "value too long",
        c=code,
    )


async def test_duplicate_tenant_code_is_rejected(conn: AsyncConnection) -> None:
    await new_tenant(conn, "ACME")
    await must_fail(
        conn,
        "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) VALUES ('ACME','external','Dup')",
        "tenant_code_uk",
    )
