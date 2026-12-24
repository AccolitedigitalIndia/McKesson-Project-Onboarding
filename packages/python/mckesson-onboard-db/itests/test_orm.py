"""The models used the way services will use them: through async sessions."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from mckesson_db import create_db_engine, create_session_factory
from mckesson_db.constants import INTERNAL_TENANT_UID
from mckesson_db.models import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    Tenant,
    User,
    UserAddonInfo,
    UserGroup,
    UserTenant,
)
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, InvalidRequestError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession
from sqlalchemy.orm import selectinload
from testing.helpers import sync_url


@pytest_asyncio.fixture
async def session(conn: AsyncConnection) -> AsyncIterator[AsyncSession]:
    """A session inside the test's rolled-back transaction (commits become savepoints)."""
    async with AsyncSession(
        bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
    ) as s:
        yield s


def external_tenant(code: str = "ORM") -> Tenant:
    return Tenant(tenant_code=code, tenant_type="external", name=f"Customer {code}")


def member(tenant: Tenant | uuid.UUID) -> UserTenant:
    """A membership of `tenant` (a Tenant, or the uid of one that exists)."""
    return (
        UserTenant(tenant=tenant) if isinstance(tenant, Tenant) else UserTenant(tenant_uid=tenant)
    )


async def count(session: AsyncSession, model: type) -> int:
    return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def test_server_generated_values_come_back_with_the_insert(session: AsyncSession) -> None:
    """eager_defaults: reading them needs no second query (an async session cannot lazy-load)."""
    tenant = external_tenant()
    session.add(tenant)
    await session.flush()
    assert isinstance(tenant.uid, uuid.UUID) and tenant.uid != INTERNAL_TENANT_UID
    assert tenant.created_at is not None and tenant.updated_at is not None
    assert tenant.status == "active"
    assert tenant.retention_days is None and tenant.created_by is None


async def test_users_follow_the_tenant_rules_through_the_orm(session: AsyncSession) -> None:
    customer = external_tenant()
    session.add(customer)
    await session.flush()

    session.add(
        User(
            user_type="internal",
            tenant_links=[member(INTERNAL_TENANT_UID)],
            email="s@example.com",
            display_name="S",
        )
    )
    session.add(
        User(
            user_type="external",
            tenant_links=[member(customer)],
            email="c@example.com",
            display_name="C",
        )
    )
    await session.flush()

    for user_type, tenant in (("internal", customer.uid), ("external", INTERNAL_TENANT_UID)):
        with pytest.raises(IntegrityError, match="cannot belong to a"):
            async with session.begin_nested():
                session.add(
                    User(
                        user_type=user_type,
                        tenant_links=[member(tenant)],
                        email="x@example.com",
                        display_name="X",
                    )
                )
                await session.flush()


async def test_relationships_load_when_asked_and_refuse_to_load_silently(
    session: AsyncSession,
) -> None:
    customer = external_tenant()
    session.add(customer)
    await session.flush()
    user = User(
        user_type="external",
        tenant_links=[member(customer)],
        email="c@example.com",
        display_name="C",
    )
    user.addon_info = UserAddonInfo(okta_login="c@example.com")
    session.add(user)
    await session.flush()
    uid = user.uid
    session.expunge_all()

    loaded = (
        await session.execute(
            select(User)
            .where(User.uid == uid)
            .options(selectinload(User.tenants), selectinload(User.addon_info))
        )
    ).scalar_one()
    assert [t.tenant_code for t in loaded.tenants] == ["ORM"]
    assert loaded.addon_info is not None and loaded.addon_info.sync_state == "pending"
    assert loaded.addon_info.is_primary is False
    with pytest.raises(InvalidRequestError, match="lazy='raise'"):
        _ = loaded.group_grants  # never asked for: an error, not a hidden query


async def test_groups_reach_their_permissions(session: AsyncSession) -> None:
    group = AuthGroup(group_name="onboarding:admin", role_type="internal")
    permission = AuthPermission(code="case.view_all")
    group.group_permissions.append(AuthGroupPermission(permission=permission))
    session.add(group)
    await session.flush()
    gid = group.uid
    session.expunge_all()

    loaded = (
        await session.execute(
            select(AuthGroup)
            .where(AuthGroup.uid == gid)
            .options(
                selectinload(AuthGroup.group_permissions).selectinload(
                    AuthGroupPermission.permission
                )
            )
        )
    ).scalar_one()
    assert [gp.permission.code for gp in loaded.group_permissions] == ["case.view_all"]


async def test_deleting_a_group_removes_its_mappings(session: AsyncSession) -> None:
    mappings_before = await count(session, AuthGroupPermission)  # seeded roles carry some
    permissions_before = await count(session, AuthPermission)
    group = AuthGroup(group_name="g", role_type="internal")
    group.group_permissions.append(AuthGroupPermission(permission=AuthPermission(code="a.b")))
    session.add(group)
    await session.flush()
    await session.delete(group)
    await session.flush()
    assert await count(session, AuthGroupPermission) == mappings_before
    # permissions are never removed with a group
    assert await count(session, AuthPermission) == permissions_before + 1


async def test_deleting_a_user_removes_okta_details_and_direct_grants(
    session: AsyncSession,
) -> None:
    customer = external_tenant()
    session.add(customer)
    await session.flush()
    external = User(
        user_type="external",
        tenant_links=[member(customer)],
        email="c@example.com",
        display_name="C",
    )
    external.addon_info = UserAddonInfo(okta_login="c@example.com")
    internal = User(
        user_type="internal",
        tenant_links=[member(INTERNAL_TENANT_UID)],
        email="s@example.com",
        display_name="S",
    )
    session.add_all([external, internal])
    await session.flush()  # the membership must exist before the role is assigned
    session.add(
        UserGroup(
            user_uid=internal.uid,
            tenant_uid=INTERNAL_TENANT_UID,
            group=AuthGroup(group_name="t.role", role_type="internal"),
        )
    )
    await session.flush()

    await session.delete(external)
    await session.delete(internal)
    await session.flush()
    assert await count(session, UserAddonInfo) == 0
    assert await count(session, UserGroup) == 0


async def test_database_rules_surface_as_named_integrity_errors(session: AsyncSession) -> None:
    session.add(external_tenant("DUP"))
    await session.flush()
    cases = [
        (external_tenant("DUP"), "tenant_code_uk"),
        (
            Tenant(tenant_code="RET", tenant_type="external", name="R", retention_days=0),
            "tenant_retention_days_ck",
        ),
        (Tenant(tenant_code="BAD", tenant_type="weird", name="B"), "tenant_type_ck"),
        (
            Tenant(tenant_code="OWN", tenant_type="external", name="O", created_by=uuid.uuid4()),
            "tenant_created_by_fk",
        ),
    ]
    for row, constraint in cases:
        with pytest.raises(IntegrityError, match=constraint + "|user_group_membership_fk"):
            async with session.begin_nested():
                session.add(row)
                await session.flush()


async def test_updated_at_moves_on_a_committed_update() -> None:
    """The trigger sets it; the session sees the new value without a second query. now() is frozen
    inside a transaction, so this needs two real commits (and cleans up after itself)."""
    engine = create_db_engine(sync_url(), application_name="mckesson-db-tests")
    sessions = create_session_factory(engine)
    try:
        async with sessions() as s, s.begin():
            tenant = external_tenant("CLOCK")
            s.add(tenant)
        created = tenant.updated_at
        async with sessions() as s, s.begin():
            row = (await s.execute(select(Tenant).where(Tenant.uid == tenant.uid))).scalar_one()
            row.name = "Renamed"
            await s.flush()
            assert row.updated_at > created  # fetched by the UPDATE itself (server_onupdate)
    finally:
        async with sessions() as s, s.begin():
            await s.execute(text("DELETE FROM onboard.tenant WHERE tenant_code = 'CLOCK'"))
        await engine.dispose()


async def test_the_engine_helper_sets_the_session_protections() -> None:
    engine = create_db_engine(sync_url(), application_name="mckesson-db-tests")
    try:
        async with engine.connect() as c:
            settings = {
                name: await c.scalar(text(f"SHOW {name}"))
                for name in (
                    "application_name",
                    "statement_timeout",
                    "idle_in_transaction_session_timeout",
                )
            }
    finally:
        await engine.dispose()
    assert settings == {
        "application_name": "mckesson-db-tests",
        "statement_timeout": "30s",
        "idle_in_transaction_session_timeout": "1min",
    }


async def test_a_runaway_statement_is_cut_off_by_the_server() -> None:
    engine = create_db_engine(
        sync_url(), application_name="mckesson-db-tests", statement_timeout_ms=200
    )
    try:
        async with engine.connect() as c:
            with pytest.raises(Exception, match="statement timeout"):
                await c.execute(text("SELECT pg_sleep(5)"))
    finally:
        await engine.dispose()


async def test_a_relationship_cannot_change_user_type_behind_your_back(
    session: AsyncSession,
) -> None:
    """Linking a tenant through the relationship must not rewrite user_type to match it: the
    database has to see the mismatch and reject it (user_tenant_check_type)."""
    customer = external_tenant("REL")
    session.add(customer)
    await session.flush()

    user = User(
        user_type="internal",
        email="i@example.com",
        display_name="I",
        tenant_links=[member(customer)],
    )
    session.add(user)
    with pytest.raises(IntegrityError, match="cannot belong to a"):
        async with session.begin_nested():
            await session.flush()
    assert user.user_type == "internal"  # never rewritten


async def test_okta_details_and_direct_grants_go_through_the_same_rule(
    session: AsyncSession,
) -> None:
    """Attaching them through a relationship to the wrong kind of user is rejected by the DB."""
    customer = external_tenant("REL2")
    session.add(customer)
    await session.flush()

    internal = User(
        user_type="internal",
        tenant_links=[member(INTERNAL_TENANT_UID)],
        email="i@example.com",
        display_name="I",
    )
    internal.addon_info = UserAddonInfo(okta_login="i@example.com")
    external = User(
        user_type="external",
        tenant_links=[member(customer.uid)],
        email="e@example.com",
        display_name="E",
    )
    external.group_grants.append(
        UserGroup(
            tenant_uid=customer.uid, group=AuthGroup(group_name="t.role", role_type="internal")
        )
    )

    for user, constraint in (
        (internal, "user_addon_info_user_fk"),
        (external, "user_group_user_fk"),
    ):
        with pytest.raises(IntegrityError, match=constraint + "|user_group_membership_fk"):
            async with session.begin_nested():
                session.add(user)
                await session.flush()
        session.expunge_all()
