"""TEMPORARY demo routes behind the shared interceptor (removed with them).

A real database, a real ES256 key pair and real service tokens: the token a BFF would send, the
session row and the permission rows the interceptor reads on every call.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

import httpx
import pytest_asyncio
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from mckesson_db import normalize_url
from session_core.policy import SessionPolicy
from session_core.tokens import KeySet, ServiceTokenIssuer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.main import create_app
from app.routes._guard_demo import SERVICE_TOKEN_AUDIENCE, SERVICE_TOKEN_ISSUER
from tests.helpers import make_settings

INTERNAL_TENANT = "00000000-0000-0000-0000-000000000001"  # the reserved internal tenant


@dataclass
class Demo:
    client: httpx.AsyncClient
    sign_in: Callable[..., Awaitable[str]]  # (permissions=..., expired=...) -> a service token
    remove_roles: Callable[[], Awaitable[None]]  # an admin takes every role from every user


@pytest_asyncio.fixture
async def demo(database_url: str) -> AsyncIterator[Demo]:
    private = ec.generate_private_key(ec.SECP256R1())
    private_pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public_pem = (
        private.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    policy = SessionPolicy.from_env({})
    issuer = ServiceTokenIssuer(KeySet.from_pem(private_pem, "k1"), SERVICE_TOKEN_ISSUER, policy)

    engine = create_async_engine(normalize_url(database_url))

    async def clean() -> None:
        async with engine.begin() as conn:
            for sql in (
                "DELETE FROM onboard.user_session",
                "DELETE FROM onboard.user_group",
                "DELETE FROM onboard.user_tenant",
                'DELETE FROM onboard."user"',
                "DELETE FROM onboard.auth_group_permission WHERE permission_uid IN "
                "(SELECT uid FROM onboard.auth_permission "
                "WHERE code IN ('case.view', 'user.manage'))",
                "DELETE FROM onboard.auth_group WHERE group_name LIKE 'demo.role.%'",
                "DELETE FROM onboard.auth_permission WHERE code IN ('case.view', 'user.manage')",
            ):
                await conn.execute(text(sql))

    await clean()

    async def sign_in(*, permissions: tuple[str, ...] = (), expired: bool = False) -> str:
        """An active internal user with these permissions and a session; returns a service token."""
        async with engine.begin() as conn:
            user_uid = (
                await conn.execute(
                    text(
                        'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                        "VALUES ('internal', :e, 'Demo User', 'active') RETURNING uid"
                    ),
                    {"e": f"{uuid.uuid4().hex}@mck.test"},
                )
            ).scalar_one()
            # What an admin does in the portal: a role carrying the permission, held by the staff
            # member in the internal tenant (user_group needs the tenant membership first).
            await conn.execute(
                text("INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)"),
                {"u": user_uid, "t": INTERNAL_TENANT},
            )
            for code in permissions:
                await conn.execute(
                    text(
                        "INSERT INTO onboard.auth_permission (code) VALUES (:c) "
                        "ON CONFLICT DO NOTHING"
                    ),
                    {"c": code},
                )
                role = f"demo.role.{uuid.uuid4().hex[:8]}"
                await conn.execute(
                    text("INSERT INTO onboard.auth_group (group_name) VALUES (:g)"), {"g": role}
                )
                await conn.execute(
                    text(
                        "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                        "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                        "WHERE g.group_name = :g AND p.code = :c"
                    ),
                    {"g": role, "c": code},
                )
                await conn.execute(
                    text(
                        "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                        "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = :g"
                    ),
                    {"u": user_uid, "t": INTERNAL_TENANT, "g": role},
                )
            created = "now() - interval '3 hours'" if expired else "now()"
            ends = "now() - interval '1 hour'" if expired else "now() + interval '1 hour'"
            session_uid = (
                await conn.execute(
                    text(
                        "INSERT INTO onboard.user_session "
                        "(user_uid, token_hash, idp_issuer, created_at, expires_at, last_seen_at, "
                        "role_refreshed_at) "
                        f"VALUES (:u, :h, 'https://idp.test', {created}, {ends}, now(), now()) "
                        "RETURNING uid"
                    ),
                    {"u": user_uid, "h": uuid.uuid4().bytes},
                )
            ).scalar_one()
        return issuer.mint(user_uid, session_uid, SERVICE_TOKEN_AUDIENCE, [])

    async def remove_roles() -> None:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM onboard.user_group"))

    app = create_app(
        make_settings(
            database_url,
            enable_guard_demo=True,
            service_token_public_keys={"k1": public_pem},
        )
    )
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield Demo(client=client, sign_in=sign_in, remove_roles=remove_roles)
    await clean()
    await engine.dispose()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_whoami_with_the_permission_is_200_and_lists_ids_only(demo: Demo) -> None:
    token = await demo.sign_in(permissions=("case.view",))
    resp = await demo.client.get("/demo/whoami", headers=_auth(token))

    assert resp.status_code == 200
    body = resp.json()
    assert body["user_type"] == "internal" and body["permissions"] == ["case.view"]
    assert set(body) == {"user_uid", "session_uid", "user_type", "tenant_uids", "permissions"}


async def test_admin_only_without_the_permission_is_403(demo: Demo) -> None:
    token = await demo.sign_in(permissions=("case.view",))
    assert (await demo.client.get("/demo/admin-only", headers=_auth(token))).status_code == 403


async def test_admin_only_with_the_permission_is_200(demo: Demo) -> None:
    token = await demo.sign_in(permissions=("case.view", "user.manage"))
    resp = await demo.client.get("/demo/admin-only", headers=_auth(token))
    assert resp.status_code == 200 and "user.manage" in resp.json()["permissions"]


async def test_an_expired_session_is_401(demo: Demo) -> None:
    token = await demo.sign_in(permissions=("case.view",), expired=True)
    assert (await demo.client.get("/demo/whoami", headers=_auth(token))).status_code == 401


async def test_a_missing_or_garbage_token_is_401(demo: Demo) -> None:
    assert (await demo.client.get("/demo/whoami")).status_code == 401
    assert (await demo.client.get("/demo/whoami", headers=_auth("not-a-token"))).status_code == 401


async def test_demo_route_role_removed_between_calls_is_refused_at_once(demo: Demo) -> None:
    token = await demo.sign_in(permissions=("case.view",))
    assert (await demo.client.get("/demo/whoami", headers=_auth(token))).status_code == 200

    await demo.remove_roles()  # an admin removes the role in the portal; the token is still valid

    # The very next call, same session and same token: the permission is read again, not cached.
    assert (await demo.client.get("/demo/whoami", headers=_auth(token))).status_code == 403


async def test_health_stays_open_and_a_user_route_needs_a_token_while_the_demo_is_on(
    demo: Demo,
) -> None:
    # The interceptor is app-wide: health is open, a user route needs a user's token.
    assert (await demo.client.get("/health")).status_code == 200
    assert (await demo.client.get("/demo/whoami")).status_code == 401


async def test_the_demo_routes_do_not_exist_when_the_flag_is_off(
    client: httpx.AsyncClient,
) -> None:
    assert (await client.get("/demo/whoami")).status_code == 404
