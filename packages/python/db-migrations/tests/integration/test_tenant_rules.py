# ruff: noqa: E501
"""The tenant table: the reserved internal tenant and who may sit in which tenant."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.helpers import (
    INTERNAL_TENANT,
    UNASSIGNED_TENANT,
    TABLES,
    column,
    must_fail,
    new_tenant,
)


async def test_seven_tables_and_the_internal_tenant_are_created(conn: AsyncConnection) -> None:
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
        (UNASSIGNED_TENANT, "UNASSIGNED", "external", "Unassigned (invited users)", "active", None),
    ]


async def test_customer_tenants_get_generated_uids(conn: AsyncConnection) -> None:
    a, b = await new_tenant(conn, "ACME"), await new_tenant(conn, "BETA")
    assert len({a, b, INTERNAL_TENANT}) == 3
    assert uuid.UUID(a).version == 4


async def test_second_internal_tenant_is_rejected(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) VALUES ('OTHER','internal','Other')",
        "tenant_reserved_uid_ck",
    )


async def test_customer_tenant_cannot_take_the_reserved_uid(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        "INSERT INTO onboard.tenant (uid, tenant_code, tenant_type, name) "
        f"VALUES ('{INTERNAL_TENANT}', 'FAKE', 'external', 'Fake')",
        "tenant_reserved_uid_ck",
    )


async def test_external_user_in_the_internal_tenant_is_rejected(conn: AsyncConnection) -> None:
    await new_tenant(conn)  # unrelated, only checks nothing else interferes
    await must_fail(
        conn,
        'INSERT INTO onboard."user" (user_type, tenant_uid, email, display_name) '
        f"VALUES ('external', '{INTERNAL_TENANT}', 'a@example.com', 'A')",
        "user_tenant_fk",
    )


async def test_internal_user_in_a_customer_tenant_is_rejected(conn: AsyncConnection) -> None:
    tid = await new_tenant(conn)
    await must_fail(
        conn,
        'INSERT INTO onboard."user" (user_type, tenant_uid, email, display_name) '
        "VALUES ('internal', :t, 'b@example.com', 'B')",
        "user_tenant_fk",
        t=tid,
    )


async def test_disabling_the_internal_tenant_is_rejected(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        f"UPDATE onboard.tenant SET status = 'disabled' WHERE uid = '{INTERNAL_TENANT}'",
        "tenant_internal_active_ck",
    )


async def test_deleting_the_internal_tenant_is_rejected(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        f"DELETE FROM onboard.tenant WHERE uid = '{INTERNAL_TENANT}'",
        "cannot be deleted or renumbered",
    )


async def test_renumbering_the_internal_tenant_is_rejected(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        f"UPDATE onboard.tenant SET uid = gen_random_uuid() WHERE uid = '{INTERNAL_TENANT}'",
        "cannot be deleted or renumbered",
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
