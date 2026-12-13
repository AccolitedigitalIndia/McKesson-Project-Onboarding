"""DbPermissionSource against the real database, with the matrix granted inside each test.

The migrations leave every role with no permissions (ROLE_0001), so the test maps the role itself.
Needs ``TEST_DATABASE_URL`` (a throwaway database; the schema is rebuilt).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from mckesson_db.constants import INTERNAL_TENANT_UID
from mckesson_db.permission_matrix import ROLES
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from authz_core.sources import DbPermissionSource
from authz_core.types import Caller

pytestmark = pytest.mark.integration

ROLE = "credit.specialist"


@pytest_asyncio.fixture
async def factory(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions that join one outer transaction, rolled back after the test."""
    async with engine.connect() as conn:
        outer = await conn.begin()
        yield async_sessionmaker(bind=conn, join_transaction_mode="create_savepoint")
        await outer.rollback()


async def staff_with_role(factory: async_sessionmaker[AsyncSession], role: str) -> uuid.UUID:
    async with factory() as db:
        uid = (
            await db.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                    "VALUES ('internal', :e, 'Test', 'active') RETURNING uid"
                ),
                {"e": f"{uuid.uuid4().hex[:10]}@example.test"},
            )
        ).scalar_one()
        await db.execute(
            text("INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)"),
            {"u": uid, "t": INTERNAL_TENANT_UID},
        )
        await db.execute(
            text(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = :g"
            ),
            {"u": uid, "t": INTERNAL_TENANT_UID, "g": role},
        )
        for code in ROLES[role]:
            await db.execute(
                text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = :g AND p.code = :c ON CONFLICT DO NOTHING"
                ),
                {"g": role, "c": code},
            )
        await db.commit()  # releases the savepoint into the outer transaction
    return uuid.UUID(str(uid))


def staff(uid: uuid.UUID | None, user_type: str | None = "internal") -> Caller:
    return Caller(
        user_uid=uid,
        user_type=user_type,
        tenant_uids=frozenset(),
        session_uid=None,
        idp_user_id=None,
        trusted_service=False,
    )


async def test_db_source_reads_the_matrix_codes_of_a_staff_role(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    uid = await staff_with_role(factory, ROLE)
    source = DbPermissionSource(factory)
    assert await source.codes_for(staff(uid)) == ROLES[ROLE]
    assert await source.codes_for(staff(uuid.uuid4())) == frozenset()  # no role: no codes


async def test_db_source_without_a_user_is_none(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    source = DbPermissionSource(factory)
    assert await source.codes_for(staff(None)) is None
    assert await source.codes_for(staff(uuid.uuid4(), user_type=None)) is None
