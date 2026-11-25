"""The guard against the real database: sign in through ``SessionService``, call dummy routes.

Needs ``TEST_DATABASE_URL`` like ``test_db.py`` (whose fixtures and helpers it reuses).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from session_core.guard import DbLookup, Lookup, ServiceGuard, db_lookup_provider, public, requires
from session_core.policy import SessionPolicy
from session_core.sessions import DbSessionStore
from session_core.tokens import ServiceTokenVerifier
from tests.test_db import (
    assign_role,
    make_matrix,
    make_tenant,
    make_user,
    new_session,
    okta,
    service_for,
    sql,
)

pytestmark = pytest.mark.integration


async def app_for(db: AsyncSession, public_pem: str) -> httpx.AsyncClient:
    @asynccontextmanager
    async def provide() -> AsyncIterator[Lookup]:
        yield DbLookup(db)

    guard = ServiceGuard(
        ServiceTokenVerifier({"k1": public_pem}, "bff-internal", "svc"),
        provide,
        SessionPolicy.from_env({}),
    )
    app = FastAPI(dependencies=[Depends(guard)])

    @app.get("/health")
    @public
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/cases")
    @requires("case.view")
    async def cases() -> dict[str, str]:
        return {"ok": "cases"}

    @app.post("/cases")
    @requires("case.update")
    async def update_case() -> dict[str, str]:
        return {"ok": "updated"}

    @app.post("/invites")
    @requires("invite.send")
    async def invite() -> dict[str, str]:
        return {"ok": "invited"}

    @app.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {"ok": "never"}

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://svc")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_an_internal_user_reaches_exactly_what_their_groups_allow(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db)
    service, public_pem = service_for(db)
    issued = await service.login(okta({"Specialist"}), user)
    token = await service.service_token(await service.authenticate(issued.secret), "svc")
    async with await app_for(db, public_pem) as client:
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/cases", headers=bearer(token))).status_code == 200
        assert (await client.post("/cases", headers=bearer(token))).status_code == 200
        assert (await client.post("/invites", headers=bearer(token))).status_code == 403
        assert (await client.get("/forgotten", headers=bearer(token))).status_code == 403
        assert (await client.get("/cases")).status_code == 401


async def test_an_external_user_gets_the_permissions_of_their_role(db: AsyncSession) -> None:
    await make_matrix(db)
    tenant = await make_tenant(db, "PATEL")
    user = await make_user(db, "external", (tenant,))
    await sql(
        db,
        "INSERT INTO onboard.user_addon_info (user_uid, okta_login, is_primary) VALUES (:u, 'login', true) RETURNING uid",
        u=user.uid,
    )
    service, public_pem = service_for(db)
    issued = await service.login(okta(set()), user)
    token = await service.service_token(await service.authenticate(issued.secret), "svc")
    async with await app_for(db, public_pem) as client:
        assert (await client.get("/cases", headers=bearer(token))).status_code == 200
        assert (await client.post("/invites", headers=bearer(token))).status_code == 200
        assert (await client.post("/cases", headers=bearer(token))).status_code == 403


async def test_a_disabled_tenant_stops_an_external_users_token_at_once(db: AsyncSession) -> None:
    await make_matrix(db)
    tenant = await make_tenant(db, "PATEL")
    user = await make_user(db, "external", (tenant,))
    await sql(
        db,
        "INSERT INTO onboard.user_addon_info (user_uid, okta_login, is_primary) VALUES (:u, 'login', true) RETURNING uid",
        u=user.uid,
    )
    service, public_pem = service_for(db)
    issued = await service.login(okta(set()), user)
    token = await service.service_token(await service.authenticate(issued.secret), "svc")
    async with await app_for(db, public_pem) as client:
        assert (await client.get("/cases", headers=bearer(token))).status_code == 200
        await sql(
            db,
            "UPDATE onboard.tenant SET status = 'disabled' WHERE uid = :t RETURNING uid",
            t=tenant,
        )  # an admin disables the tenant: the token (60 s) still names it
        assert (await client.get("/cases", headers=bearer(token))).status_code == 403


async def test_signing_out_stops_a_token_that_has_not_expired_yet(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db)
    service, public_pem = service_for(db)
    issued = await service.login(okta({"Specialist"}), user)
    token = await service.service_token(await service.authenticate(issued.secret), "svc")
    async with await app_for(db, public_pem) as client:
        assert (await client.get("/cases", headers=bearer(token))).status_code == 200
        await service.logout(issued.secret)
        assert (await client.get("/cases", headers=bearer(token))).status_code == 401


async def test_a_disabled_user_and_a_removed_permission_apply_at_once(db: AsyncSession) -> None:
    await make_matrix(db)
    user = await make_user(db)
    service, public_pem = service_for(db)
    issued = await service.login(okta({"Specialist"}), user)
    token = await service.service_token(await service.authenticate(issued.secret), "svc")
    async with await app_for(db, public_pem) as client:
        await db.execute(
            text("DELETE FROM onboard.user_group WHERE user_uid = :u"), {"u": user.uid}
        )  # an admin removes the role in the portal
        assert (await client.get("/cases", headers=bearer(token))).status_code == 403
        await sql(
            db,
            'UPDATE onboard."user" SET status = :s WHERE uid = :u RETURNING uid',
            s="disabled",
            u=user.uid,
        )
        assert (await client.get("/cases", headers=bearer(token))).status_code == 401


async def test_an_idle_session_is_refused_by_the_service(db: AsyncSession) -> None:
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
    async with await app_for(db, public_pem) as client:
        assert (await client.get("/cases", headers=bearer(token))).status_code == 401


async def test_the_production_provider_reads_committed_data_in_its_own_session(
    engine: AsyncEngine,
) -> None:
    """The BFF commits in one session; the guard reads in another, as it does in production."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    code = f"guard.{uuid.uuid4().hex[:8]}"
    async with factory() as db:
        user = await make_user(db, role=None)
        permission = await sql(
            db,
            "INSERT INTO onboard.auth_permission (code, is_active) VALUES (:c, true) RETURNING uid",
            c=code,
        )
        role = await sql(
            db,
            "INSERT INTO onboard.auth_group (group_name, is_active) VALUES (:g, true) RETURNING uid",
            g=code,
        )
        await sql(
            db,
            "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
            "VALUES (:g, :p) RETURNING uid",
            g=role,
            p=permission,
        )
        await assign_role(db, user.uid, code)
        session = await DbSessionStore(db).create(new_session(user))
        await db.commit()
    try:
        async with db_lookup_provider(factory)() as lookup:
            view = await lookup.session(session.uid)
            assert view is not None and view.user_uid == user.uid
            assert code in await lookup.permission_codes(user.uid, "internal")
    finally:
        async with factory() as db:
            await db.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": user.uid})
            await db.execute(
                text(
                    "DELETE FROM onboard.auth_group_permission WHERE permission_uid IN "
                    "(SELECT uid FROM onboard.auth_permission WHERE code = :c)"
                ),
                {"c": code},
            )
            await db.execute(
                text("DELETE FROM onboard.auth_group WHERE group_name = :c"), {"c": code}
            )
            await db.execute(
                text("DELETE FROM onboard.auth_permission WHERE code = :c"), {"c": code}
            )
            await db.commit()
