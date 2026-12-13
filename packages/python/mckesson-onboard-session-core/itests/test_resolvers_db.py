"""ServiceTokenResolver against the real database: sign in through ``SessionService``, resolve.

Needs ``TEST_DATABASE_URL`` like ``test_db.py`` (whose fixtures and helpers it reuses).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from itests.test_db import (
    INTERNAL_TENANT,
    make_matrix,
    make_tenant,
    make_user,
    new_session,
    okta,
    service_for,
    sql,
)
from session_core.policy import SessionPolicy
from session_core.resolvers import (
    DbSessionLookup,
    ServiceTokenResolver,
    SessionLookup,
    db_session_lookup,
)
from session_core.sessions import DbSessionStore
from session_core.tokens import ServiceTokenVerifier

pytestmark = pytest.mark.integration


def resolver_for(db: AsyncSession, public_pem: str) -> ServiceTokenResolver:
    @asynccontextmanager
    async def provide() -> AsyncIterator[SessionLookup]:
        yield DbSessionLookup(db)

    return ServiceTokenResolver(
        ServiceTokenVerifier({"k1": public_pem}, "bff-internal", "svc"),
        provide,
        SessionPolicy.from_env({}),
    )


def request_with(token: str) -> Request:
    headers = [(b"authorization", f"Bearer {token}".encode())]
    return Request({"type": "http", "method": "GET", "path": "/x", "headers": headers})


async def test_an_external_user_resolves_and_a_disabled_tenant_is_dropped(
    db: AsyncSession,
) -> None:
    await make_matrix(db)
    tenant = await make_tenant(db, "PATEL")
    user = await make_user(db, "external", (tenant,))
    await sql(
        db,
        "INSERT INTO onboard.user_addon_info (user_uid, okta_login, is_primary) "
        "VALUES (:u, 'login', true) RETURNING uid",
        u=user.uid,
    )
    service, public_pem = service_for(db)
    issued = await service.login(okta(set()), user)
    token = await service.service_token(await service.authenticate(issued.secret), "svc")
    resolver = resolver_for(db, public_pem)

    caller = await resolver.resolve(request_with(token), trusted_only=False)
    assert caller.user_uid == user.uid and caller.session_uid == issued.session_uid
    assert caller.user_type == "external" and caller.tenant_uids == {tenant}

    await sql(
        db, "UPDATE onboard.tenant SET status = 'disabled' WHERE uid = :t RETURNING uid", t=tenant
    )
    with pytest.raises(HTTPException) as caught:
        await resolver.resolve(request_with(token), trusted_only=False)
    assert caught.value.status_code == 403


async def test_a_user_disabled_after_sign_in_is_401(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db)
    service, public_pem = service_for(db)
    issued = await service.login(okta({"Specialist"}), user)
    token = await service.service_token(await service.authenticate(issued.secret), "svc")
    resolver = resolver_for(db, public_pem)
    assert (await resolver.resolve(request_with(token), trusted_only=False)).user_type == "internal"

    await sql(
        db,
        "UPDATE onboard.\"user\" SET status = 'disabled' WHERE uid = :u RETURNING uid",
        u=user.uid,
    )
    with pytest.raises(HTTPException) as caught:
        await resolver.resolve(request_with(token), trusted_only=False)
    assert caught.value.status_code == 401


async def test_signing_out_stops_a_token_that_has_not_expired_yet(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db)
    service, public_pem = service_for(db)
    issued = await service.login(okta({"Specialist"}), user)
    token = await service.service_token(await service.authenticate(issued.secret), "svc")
    resolver = resolver_for(db, public_pem)
    assert (await resolver.resolve(request_with(token), trusted_only=False)).user_uid == user.uid

    await service.logout(issued.secret)
    with pytest.raises(HTTPException) as caught:
        await resolver.resolve(request_with(token), trusted_only=False)
    assert caught.value.status_code == 401


async def test_an_idle_session_is_401(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db)
    service, public_pem = service_for(db)
    issued = await service.login(okta({"Specialist"}), user)
    token = await service.service_token(await service.authenticate(issued.secret), "svc")
    stale = datetime.now(UTC) - timedelta(hours=1)
    await db.execute(
        text("UPDATE onboard.user_session SET last_seen_at = :t WHERE uid = :u"),
        {"t": stale, "u": issued.session_uid},
    )
    with pytest.raises(HTTPException) as caught:
        await resolver_for(db, public_pem).resolve(request_with(token), trusted_only=False)
    assert caught.value.status_code == 401


async def test_the_production_provider_reads_committed_data_in_its_own_session(
    engine: AsyncEngine,
) -> None:
    """The BFF commits in one session; the resolver reads in another, as it does in production."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        user = await make_user(db, role=None)
        session = await DbSessionStore(db).create(new_session(user))
        await db.commit()
    try:
        async with db_session_lookup(factory)() as lookup:
            view = await lookup.session(session.uid)
            assert view is not None and view.user_uid == user.uid
            assert await lookup.tenant_uids(user.uid) == {INTERNAL_TENANT}
    finally:
        async with factory() as db:
            await db.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": user.uid})
            await db.commit()
