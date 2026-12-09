"""The database-backed stores and the whole flow, on a migrated PostgreSQL database.

Needs ``TEST_DATABASE_URL``: a THROWAWAY database (its name must contain "test"), because it is
wiped and rebuilt with the real migrations of ``packages/python/db-migrations``.

    docker run -d --name session-test-db -e POSTGRES_PASSWORD=postgres \\
        -e POSTGRES_DB=session_core_test -p 5441:5432 postgres:16
    TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5441/session_core_test pytest
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from session_core.errors import NoRole, NotActive, NoTenant, SessionInvalid
from session_core.okta import OktaClaims
from session_core.permissions import DbPermissionStore, DbTenantDirectory
from session_core.policy import SessionPolicy
from session_core.sessions import (
    DbSessionStore,
    NewSession,
    SessionService,
    TokenVault,
    UserRef,
    hash_secret,
)
from session_core.tokens import KeySet, ServiceTokenIssuer, ServiceTokenVerifier

pytestmark = pytest.mark.integration

INTERNAL_TENANT = uuid.UUID("00000000-0000-0000-0000-000000010000")
NOW = datetime.now(UTC)


async def sql(db: AsyncSession, statement: str, **params: object) -> object:
    return (await db.execute(text(statement), params)).scalar_one_or_none()


async def make_tenant(db: AsyncSession, code: str, tenant_type: str = "external") -> uuid.UUID:
    return uuid.UUID(
        str(
            await sql(
                db,
                "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                "VALUES (:c, :t, :n) RETURNING uid",
                c=code,
                n=code,
                t=tenant_type,
            )
        )
    )


async def make_user(
    db: AsyncSession,
    user_type: str = "internal",
    tenants: tuple[uuid.UUID, ...] = (),
    status: str = "active",
    email: str | None = None,
    role: str | None = "Specialist",
) -> UserRef:
    """`role` is the portal role (user_group) a staff member holds in the internal tenant."""
    uid = uuid.UUID(
        str(
            await sql(
                db,
                'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                "VALUES (:t, :e, 'Test', :s) RETURNING uid",
                t=user_type,
                e=email or f"{uuid.uuid4().hex[:10]}@example.test",
                s=status,
            )
        )
    )
    members = tenants or ((INTERNAL_TENANT,) if user_type == "internal" else ())
    if user_type == "external" and len(members) > 1:
        # Only a primary external user can belong to several tenants (migration MTIS_0001), so
        # the Okta details row that holds the flag goes in before the memberships.
        await sql(
            db,
            "INSERT INTO onboard.user_addon_info (user_uid, okta_login, is_primary) "
            "VALUES (:u, :l, true) RETURNING uid",
            u=uid,
            l=f"{uid}@example.test",
        )
    for tenant in members:
        await sql(
            db,
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t) RETURNING uid",
            u=uid,
            t=tenant,
        )
    if user_type == "internal" and role:
        await assign_role(db, uid, role)
    return UserRef(uid=uid, user_type=user_type, status=status)


async def assign_role(
    db: AsyncSession, user_uid: uuid.UUID, group_name: str, tenant: uuid.UUID = INTERNAL_TENANT
) -> None:
    """What an admin does in the portal: give a staff member a role in a tenant (user_group).

    Does nothing if the role does not exist (the matrix may not be loaded yet)."""
    await sql(
        db,
        "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
        "SELECT :u, g.uid, :t FROM onboard.auth_group g WHERE g.group_name = :g RETURNING uid",
        u=user_uid,
        t=tenant,
        g=group_name,
    )


async def make_matrix(db: AsyncSession) -> None:
    """Specialist: view+update (+an inactive legacy permission); primary: view+invite; secondary: view;
    Retired is an inactive group.

    Migration 0011 seeds real ``primary`` / ``secondary`` groups; these tests define their own, so
    the seeded ones are cleared first (the transaction is rolled back after the test)."""
    for statement in (
        "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
        "(SELECT uid FROM onboard.auth_group WHERE group_name IN ('primary', 'secondary'))",
        "DELETE FROM onboard.auth_group WHERE group_name IN ('primary', 'secondary')",
    ):
        await db.execute(text(statement))
    for name, active in (
        ("Specialist", True),
        ("Retired", False),
        ("primary", True),
        ("secondary", True),
    ):
        await sql(
            db,
            "INSERT INTO onboard.auth_group (group_name, role_type, is_active) "
            "VALUES (:n, 'internal', :a) RETURNING uid",
            n=name,
            a=active,
        )
    for code, active in (
        ("case.view", True),
        ("case.update", True),
        ("case.legacy", False),
        ("invite.send", True),
    ):
        await sql(
            db,
            "INSERT INTO onboard.auth_permission (code, is_active) VALUES (:c, :a) RETURNING uid",
            c=code,
            a=active,
        )
    grants = {
        "Specialist": ["case.view", "case.update", "case.legacy"],
        "Retired": ["case.view"],
        "primary": ["case.view", "invite.send"],
        "secondary": ["case.view"],
    }
    for group, codes in grants.items():
        for code in codes:
            await sql(
                db,
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = :g AND p.code = :c RETURNING group_uid",
                g=group,
                c=code,
            )


def new_session(user: UserRef, secret: str = "s1", **overrides: object) -> NewSession:
    values: dict[str, object] = {
        "user_uid": user.uid,
        "token_hash": hash_secret(secret),
        "idp_issuer": "https://idp.example.test",
        "idp_session_id": "sid-1",
        "expires_at": NOW + timedelta(hours=8),
        "now": NOW,
        "refresh_token_enc": None,
    }
    values.update(overrides)
    return NewSession(**values)  # type: ignore[arg-type]


# --- the session store -----------------------------------------------------------------------


async def test_a_session_is_found_by_the_hash_of_its_secret(db: AsyncSession) -> None:
    user = await make_user(db)
    store = DbSessionStore(db)
    created = await store.create(new_session(user))
    found = await store.get_by_hash(hash_secret("s1"))
    assert found is not None and found.uid == created.uid
    assert (found.user_uid, found.user_type, found.user_status) == (user.uid, "internal", "active")
    assert await store.get_by_hash(hash_secret("other")) is None


async def test_the_view_follows_the_users_current_status(db: AsyncSession) -> None:
    user = await make_user(db)
    store = DbSessionStore(db)
    created = await store.create(new_session(user))
    await sql(
        db,
        'UPDATE onboard."user" SET status = :s WHERE uid = :u RETURNING uid',
        s="disabled",
        u=user.uid,
    )
    view = await store.get(created.uid)
    assert view is not None and view.user_status == "disabled"


async def test_touch_and_role_refresh_write_their_columns(db: AsyncSession) -> None:
    user = await make_user(db)
    store = DbSessionStore(db)
    created = await store.create(new_session(user))
    later = NOW + timedelta(minutes=5)
    await store.touch(created.uid, later)
    await store.mark_roles_refreshed(created.uid, later)
    view = await store.get(created.uid)
    assert view is not None and view.last_seen_at == later and view.role_refreshed_at == later


async def test_deleting_removes_one_session_or_all_of_a_users(db: AsyncSession) -> None:
    user = await make_user(db)
    other = await make_user(db)
    store = DbSessionStore(db)
    first = await store.create(new_session(user, "a"))
    await store.create(new_session(user, "b"))
    keep = await store.create(new_session(other, "c"))
    await store.delete(first.uid)
    assert await store.get(first.uid) is None
    assert await store.delete_for_user(user.uid) == 1
    assert await store.delete_for_user(user.uid) == 0
    assert await store.get(keep.uid) is not None


async def test_the_encrypted_refresh_token_round_trips(db: AsyncSession) -> None:
    user = await make_user(db)
    store = DbSessionStore(db)
    created = await store.create(new_session(user, refresh_token_enc=b"ciphertext"))
    assert await store.refresh_token_enc(created.uid) == b"ciphertext"
    plain = await store.create(new_session(user, "other"))
    assert await store.refresh_token_enc(plain.uid) is None


# --- permissions -----------------------------------------------------------------------------


async def test_a_staff_members_permissions_come_from_their_portal_roles(
    db: AsyncSession,
) -> None:
    await make_matrix(db)
    user = await make_user(db)  # holds the Specialist role in the internal tenant
    permissions = DbPermissionStore(db)
    assert await permissions.codes_for_user(user.uid, "internal") == {"case.view", "case.update"}
    # case.legacy is an inactive permission and grants nothing


async def test_replace_for_user_is_a_no_op_that_ignores_the_okta_groups(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db, role=None)
    permissions = DbPermissionStore(db)
    # Okta groups no longer decide anything: no portal role, no permission, nothing written
    assert await permissions.replace_for_user(user.uid, frozenset({"Specialist"})) == set()
    assert (
        await sql(db, "SELECT count(*) FROM onboard.user_group WHERE user_uid = :u", u=user.uid)
        == 0
    )
    await assign_role(db, user.uid, "Specialist")
    assert await permissions.replace_for_user(user.uid, frozenset()) == {"case.view", "case.update"}


async def test_a_role_removed_in_the_portal_removes_the_permissions_at_once(
    db: AsyncSession,
) -> None:
    await make_matrix(db)
    user = await make_user(db)
    permissions = DbPermissionStore(db)
    assert await permissions.codes_for_user(user.uid, "internal")
    await db.execute(text("DELETE FROM onboard.user_group WHERE user_uid = :u"), {"u": user.uid})
    assert await permissions.codes_for_user(user.uid, "internal") == set()


async def test_an_inactive_role_grants_nothing(db: AsyncSession) -> None:
    await make_matrix(db)
    retired = await make_user(db, role="Retired")  # an inactive role
    assert await DbPermissionStore(db).codes_for_user(retired.uid, "internal") == set()


async def test_an_external_users_permissions_follow_their_role(db: AsyncSession) -> None:
    await make_matrix(db)
    tenant = await make_tenant(db, "ACME")
    primary = await make_user(db, "external", (tenant,))
    secondary = await make_user(db, "external", (tenant,))
    for user, is_primary in ((primary, True), (secondary, False)):
        await sql(
            db,
            "INSERT INTO onboard.user_addon_info (user_uid, okta_login, is_primary) "
            "VALUES (:u, 'login', :p) RETURNING uid",
            u=user.uid,
            p=is_primary,
        )
    permissions = DbPermissionStore(db)
    assert await permissions.codes_for_user(primary.uid, "external") == {"case.view", "invite.send"}
    assert await permissions.codes_for_user(secondary.uid, "external") == {"case.view"}


async def test_an_external_user_with_no_role_row_has_no_permissions(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db, "external", (await make_tenant(db, "ACME"),))
    assert await DbPermissionStore(db).codes_for_user(user.uid, "external") == set()


# --- tenants ---------------------------------------------------------------------------------


async def test_the_tenant_directory_lists_every_tenant_of_the_user(db: AsyncSession) -> None:
    first, second = await make_tenant(db, "FIRST"), await make_tenant(db, "SECOND")
    user = await make_user(db, "external", (first, second))
    loner = await make_user(db, "external")
    directory = DbTenantDirectory(db)
    assert await directory.tenant_uids(user.uid) == {first, second}
    assert await directory.tenant_uids(loner.uid) == frozenset()


# --- the whole flow --------------------------------------------------------------------------


def service_for(db: AsyncSession) -> tuple[SessionService, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    policy = SessionPolicy.from_env({})
    service = SessionService(
        DbSessionStore(db),
        DbPermissionStore(db),
        DbTenantDirectory(db),
        ServiceTokenIssuer(KeySet.from_pem(private, "k1"), "bff-internal", policy),
        None,
        policy,
        vault=TokenVault([Fernet.generate_key().decode()]),
    )
    return service, public


def okta(groups: set[str]) -> OktaClaims:
    return OktaClaims(
        "00u1", "00u1", "https://idp.example.test", "x@example.test", frozenset(groups), "sid"
    )


async def test_an_internal_user_signs_in_works_and_signs_out(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db)
    service, public = service_for(db)
    phone = await service.login(okta({"Specialist"}), user)
    laptop = await service.login(okta({"Specialist"}), user, refresh_token="okta-refresh")
    with pytest.raises(SessionInvalid):  # one session per user: the newer sign-in ended this one
        await service.authenticate(phone.secret)
    view = await service.authenticate(laptop.secret)
    claims = ServiceTokenVerifier({"k1": public}, "bff-internal", "svc").verify(
        await service.service_token(view, "svc")
    )
    assert (claims.user_uid, claims.session_uid) == (user.uid, laptop.session_uid)
    assert claims.tenant_uids == {INTERNAL_TENANT}
    assert await service.refresh_token(laptop.session_uid) == "okta-refresh"
    await service.logout(laptop.secret)
    with pytest.raises(SessionInvalid):
        await service.authenticate(laptop.secret)


async def test_a_disabled_user_loses_the_session_on_the_next_request(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db)
    service, _ = service_for(db)
    issued = await service.login(okta({"Specialist"}), user)
    await sql(
        db,
        'UPDATE onboard."user" SET status = :s WHERE uid = :u RETURNING uid',
        s="disabled",
        u=user.uid,
    )
    with pytest.raises(SessionInvalid) as caught:
        await service.authenticate(issued.secret)
    assert caught.value.reason == "user_not_active"


async def test_an_invited_user_cannot_sign_in_and_stays_invited(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db, status="invited")
    service, _ = service_for(db)
    with pytest.raises(NotActive):
        await service.login(okta({"Specialist"}), user)
    assert (
        await sql(db, 'SELECT status FROM onboard."user" WHERE uid = :u', u=user.uid) == "invited"
    )


async def test_an_external_user_signs_in_with_their_tenants_and_their_role(
    db: AsyncSession,
) -> None:
    await make_matrix(db)
    first, second = await make_tenant(db, "FIRST"), await make_tenant(db, "SECOND")
    user = await make_user(db, "external", (first, second))  # primary: it has two tenants
    service, public = service_for(db)
    issued = await service.login(okta(set()), user)
    view = await service.authenticate(issued.secret)
    claims = ServiceTokenVerifier({"k1": public}, "bff-internal", "svc").verify(
        await service.service_token(view, "svc")
    )
    assert claims.tenant_uids == {first, second}


async def test_an_external_user_without_a_tenant_or_a_role_cannot_sign_in(db: AsyncSession) -> None:
    await make_matrix(db)
    service, _ = service_for(db)
    no_tenant = await make_user(db, "external")
    with pytest.raises(NoTenant):
        await service.login(okta(set()), no_tenant)
    no_role = await make_user(db, "external", (await make_tenant(db, "ACME"),))
    with pytest.raises(NoRole):
        await service.login(okta(set()), no_role)


async def test_a_session_is_deleted_with_its_user(db: AsyncSession, engine: AsyncEngine) -> None:
    await make_matrix(db)
    user = await make_user(db)
    service, _ = service_for(db)
    issued = await service.login(okta({"Specialist"}), user)
    await sql(db, 'DELETE FROM onboard."user" WHERE uid = :u RETURNING uid', u=user.uid)
    assert await DbSessionStore(db).get(issued.session_uid) is None


# --- review fixes ----------------------------------------------------------------------------


async def test_the_refresh_token_can_be_replaced_when_okta_rotates_it(db: AsyncSession) -> None:
    user = await make_user(db)
    store = DbSessionStore(db)
    created = await store.create(new_session(user, refresh_token_enc=b"first"))
    await store.set_refresh_token_enc(created.uid, b"second")
    assert await store.refresh_token_enc(created.uid) == b"second"


async def test_expired_sessions_are_deleted_in_batches(db: AsyncSession) -> None:
    user = await make_user(db)
    store = DbSessionStore(db)
    for index, hours in enumerate((-2, -1, 8)):
        # created_at defaults to now(), so an "already expired" row needs a created_at in the past
        created = await store.create(
            new_session(user, f"s{index}", expires_at=NOW + timedelta(hours=8))
        )
        await sql(
            db,
            "UPDATE onboard.user_session SET created_at = now() - interval '10 hours', "
            "expires_at = now() + make_interval(hours => :h) WHERE uid = :u RETURNING uid",
            h=hours,
            u=created.uid,
        )
    assert await store.delete_expired(NOW, 1, NOW - timedelta(hours=1)) == 1
    assert await store.delete_expired(NOW, 10, NOW - timedelta(hours=1)) == 1
    assert await store.delete_expired(NOW, 10, NOW - timedelta(hours=1)) == 0
    assert await sql(db, "SELECT count(*) FROM onboard.user_session") == 1


async def test_a_suspended_tenant_is_not_listed(db: AsyncSession) -> None:
    live, suspended = await make_tenant(db, "LIVE"), await make_tenant(db, "SUSPENDED")
    await sql(
        db,
        "UPDATE onboard.tenant SET status = 'disabled' WHERE uid = :t RETURNING uid",
        t=suspended,
    )
    user = await make_user(db, "external", (live, suspended))
    assert await DbTenantDirectory(db).tenant_uids(user.uid) == {live}


async def test_overlapping_sign_ins_of_one_user_take_turns_and_leave_one_session(
    engine: AsyncEngine,
) -> None:
    """The user's row lock serialises them: each succeeds, and exactly one session is left (without
    the lock all four would insert and four would survive)."""
    import asyncio

    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO onboard.auth_group (group_name, role_type) "
                "VALUES ('Racers', 'internal')"
            )
        )
        await c.execute(text("INSERT INTO onboard.auth_permission (code) VALUES ('race.view')"))
        await c.execute(
            text(
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = 'Racers' AND p.code = 'race.view'"
            )
        )
        uid = (
            await c.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name) '
                    "VALUES ('internal', 'racer@example.test', 'R') RETURNING uid"
                )
            )
        ).scalar_one()
        await c.execute(
            text("INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)"),
            {"u": uid, "t": INTERNAL_TENANT},
        )
        await c.execute(
            text(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = 'Racers'"
            ),
            {"u": uid, "t": INTERNAL_TENANT},
        )
    try:

        async def sign_in() -> uuid.UUID:
            async with AsyncSession(engine) as session:
                service, _ = service_for(session)
                issued = await service.login(
                    okta(set()), UserRef(uid=uid, user_type="internal", status="active")
                )
                await asyncio.sleep(0.2)  # hold the transaction open so the sign-ins overlap
                await session.commit()
                return issued.session_uid

        sessions = await asyncio.gather(*(sign_in() for _ in range(4)))
        assert len(set(sessions)) == 4  # every sign-in succeeded
        async with engine.connect() as c:
            count = await c.scalar(
                text("SELECT count(*) FROM onboard.user_session WHERE user_uid = :u"), {"u": uid}
            )
            assert count == 1
    finally:
        async with engine.begin() as c:
            await c.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": uid})
            await c.execute(text("DELETE FROM onboard.auth_group_permission"))
            await c.execute(text("DELETE FROM onboard.auth_group WHERE group_name = 'Racers'"))
            await c.execute(text("DELETE FROM onboard.auth_permission WHERE code = 'race.view'"))


async def test_idle_sessions_are_deleted_by_the_purge(db: AsyncSession) -> None:
    user = await make_user(db)
    store = DbSessionStore(db)
    stale = await store.create(new_session(user, "stale", now=NOW - timedelta(hours=2)))
    fresh = await store.create(new_session(user, "fresh"))
    assert await store.delete_expired(NOW, 10, NOW - timedelta(minutes=5)) == 1
    assert await store.get(stale.uid) is None
    assert await store.get(fresh.uid) is not None


async def test_the_purge_runs_in_batches_until_nothing_dead_is_left(engine: AsyncEngine) -> None:
    """Committed rows (the purge commits), so this cleans up after itself."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from session_core.purge import purge_all

    async with engine.begin() as c:
        uid = (
            await c.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name) '
                    "VALUES ('internal', 'purge@example.test', 'P') RETURNING uid"
                )
            )
        ).scalar_one()
        for index in range(5):  # dead: expired an hour ago
            await c.execute(
                text(
                    "INSERT INTO onboard.user_session (user_uid, token_hash, idp_issuer, "
                    "expires_at, created_at) VALUES (:u, decode(:h, 'hex'), 'idp', "
                    "now() - interval '1 hour', now() - interval '10 hours')"
                ),
                {"u": uid, "h": f"0{index}"},
            )
        await c.execute(  # live
            text(
                "INSERT INTO onboard.user_session (user_uid, token_hash, idp_issuer, expires_at) "
                "VALUES (:u, decode('ff', 'hex'), 'idp', now() + interval '8 hours')"
            ),
            {"u": uid},
        )
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        assert await purge_all(factory, SessionPolicy.from_env({}), batch=2) == 5
        async with engine.connect() as c:
            left = await c.scalar(
                text("SELECT count(*) FROM onboard.user_session WHERE user_uid = :u"), {"u": uid}
            )
        assert left == 1
    finally:
        async with engine.begin() as c:
            await c.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": uid})
