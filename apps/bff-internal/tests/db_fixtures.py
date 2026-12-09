"""The database sign-in fixtures of the staff BFF tests (real PostgreSQL, a fake Okta).

The fixtures and helpers themselves (FakeOkta, the backend wiring, users, ...) have ONE source:
packages/python/session-login/tests/login_support.py, on this suite's pytest `pythonpath`; the
conftest points them at the app's own engine. This module adds what only the staff BFF needs: the
real permission matrix, an app on database sessions, and a signed-in staff client.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace

import httpx
import pytest
import pytest_asyncio
from app.main import create_app
from auth_core.session_login import InMemorySessionStore, TokenSet
from fastapi import FastAPI
from login_support import (  # noqa: F401  (re-exported to the test modules)
    EMAIL,
    FakeOkta,
    _exec,
    _scalar,
    _sessions,
    _settings,
    _user,
    make_backend,
)
from mckesson_db.permission_matrix import ACTIONS, ROLES
from session_login.backend import SessionCoreBackend
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support import COOKIE, WEB_ORIGIN, settings

INTERNAL_TENANT = "00000000-0000-0000-0000-000000010000"


async def load_matrix(engine: AsyncEngine, extra: dict[str, frozenset[str]] | None = None) -> None:
    """The matrix migration 0011 seeds, loaded from its readable source (the `engine` fixture
    seeds a small demo matrix instead), plus any extra test roles."""
    async with engine.begin() as conn:
        for statement in (
            "DELETE FROM onboard.user_group",
            "DELETE FROM onboard.auth_group_permission",
            "DELETE FROM onboard.auth_group",
            "DELETE FROM onboard.auth_permission",
        ):
            await conn.execute(text(statement))
        for code, description in ACTIONS.items():
            await conn.execute(
                text("INSERT INTO onboard.auth_permission (code, description) VALUES (:c, :d)"),
                {"c": code, "d": description},
            )
        for role, codes in {**ROLES, **(extra or {})}.items():
            await conn.execute(
                text(
                    "INSERT INTO onboard.auth_group (group_name, role_type) VALUES "
                    "(:g, CASE WHEN :g IN ('primary', 'secondary') "
                    "THEN 'external' ELSE 'internal' END)"
                ),
                {"g": role},
            )
            for code in codes:
                await conn.execute(
                    text(
                        "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                        "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                        "WHERE g.group_name = :g AND p.code = :c"
                    ),
                    {"g": role, "c": code},
                )


async def add_role(engine: AsyncEngine, user_uid: str, role: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                "SELECT :u, g.uid, :t FROM onboard.auth_group g WHERE g.group_name = :g"
            ),
            {"u": user_uid, "g": role, "t": INTERNAL_TENANT},
        )


async def remove_role(engine: AsyncEngine, user_uid: str, role: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "DELETE FROM onboard.user_group WHERE user_uid = :u AND group_uid = "
                "(SELECT uid FROM onboard.auth_group WHERE group_name = :g)"
            ),
            {"u": user_uid, "g": role},
        )


@pytest.fixture
def staff_backend(
    okta: FakeOkta,
    rsa_key,
    signing: tuple[str, str],
    engine: AsyncEngine,
) -> SessionCoreBackend:
    """The database session backend as the staff BFF builds it: only internal users sign in."""
    return make_backend(
        okta, rsa_key, signing, issuer_name="bff-internal", only_user_type="internal"
    )


@pytest.fixture
def customer_backend(
    okta: FakeOkta,
    rsa_key,
    signing: tuple[str, str],
    engine: AsyncEngine,
) -> SessionCoreBackend:
    """The customer BFF's database session backend (any user type may sign in), for a customer's
    cookie presented at the staff BFF."""
    return make_backend(okta, rsa_key, signing, issuer_name="bff-customer")


@pytest_asyncio.fixture
async def db_app(staff_backend: SessionCoreBackend) -> AsyncIterator[FastAPI]:
    """The real app, its cookie login on the database session backend (and a fake Okta for the
    sign-in callback)."""
    app = create_app(settings=settings(), store=InMemorySessionStore())
    app.state.session_login.backend = staff_backend
    app.state.session_login.settings = replace(settings(), web_origin=WEB_ORIGIN)
    yield app


def client_for(app: FastAPI, cookie: str | None = None) -> httpx.AsyncClient:
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=WEB_ORIGIN,
        headers={"Origin": WEB_ORIGIN},
    )
    if cookie is not None:
        client.cookies.set(COOKIE, cookie)
    return client


async def sign_in_staff(backend: SessionCoreBackend, okta_: FakeOkta, email: str = EMAIL) -> str:
    """A staff member signs in through Okta (matched by their verified email): the cookie."""
    uid = f"00u-{email.split('@')[0]}"
    return await backend.login(
        {"sub": uid, "uid": uid, "email": email, "email_verified": True},
        TokenSet(
            access_token=okta_.access_token(uid=uid, email=email, groups=[]),
            id_token="",
            refresh_token="rt-1",
        ),
    )
