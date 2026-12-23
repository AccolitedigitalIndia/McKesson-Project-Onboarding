"""Shared fixtures and helpers for the database sign-in backend tests (ONE source).

Used by session-login's own tests and, through its pytest `pythonpath`, by bff-customer's db-mode
tests. The database engine is pluggable (`use_engine`): session-login's tests use their own
(`support/login_engine.py`), bff-customer's point it at `app.db.engine`: both share one engine.
Skipped unless TEST_DATABASE_URL is set (a throwaway database whose name contains `test`).
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
import pytest_asyncio
from auth_core.session_login import TokenSet
from auth_core.session_login.settings import Settings
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import HTTPException
from mckesson_db.permission_matrix import role_type_of
from session_core.okta import OktaSettings, OktaTokenReader
from session_core.permissions import DbPermissionStore, DbTenantDirectory
from session_core.policy import SessionPolicy
from session_core.sessions import DbSessionStore, SessionService, TokenVault
from session_core.tokens import KeySet, ServiceTokenIssuer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from session_login.backend import SessionCoreBackend

# -- the engine: pluggable, so each host test suite can bring its own ---------------------------

_engine_api: (
    tuple[
        Callable[[], AsyncEngine],
        Callable[[], async_sessionmaker[AsyncSession]],
        Callable[[], Awaitable[None]],
    ]
    | None
) = None


def use_engine(
    get_engine_: Callable[[], AsyncEngine],
    get_sessionmaker_: Callable[[], async_sessionmaker[AsyncSession]],
    dispose_engine_: Callable[[], Awaitable[None]],
) -> None:
    """Make the fixtures and helpers below use the host suite's engine."""
    global _engine_api
    _engine_api = (get_engine_, get_sessionmaker_, dispose_engine_)


def _api() -> tuple[
    Callable[[], AsyncEngine],
    Callable[[], async_sessionmaker[AsyncSession]],
    Callable[[], Awaitable[None]],
]:
    if _engine_api is None:
        import login_engine as engine

        return engine.get_engine, engine.get_sessionmaker, engine.dispose_engine
    return _engine_api


def get_engine() -> AsyncEngine:
    return _api()[0]()


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return _api()[1]()


async def dispose_engine() -> None:
    await _api()[2]()


pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"
)

MIGRATIONS = Path(__file__).resolve().parents[2] / "mckesson-onboard-db"
INTERNAL_TENANT = "00000000-0000-0000-0000-000000010000"
UNASSIGNED = "00000000-0000-0000-0000-000000000002"  # a reserved, active external tenant
ISSUER = "https://idp.example/oauth2/default"
AUDIENCE = "api://default"
EMAIL = "staff@mck.test"


# -- the database ------------------------------------------------------------------------------


def _alembic(url: str, *args: str) -> None:
    subprocess.run(
        ["poetry", "run", "alembic", "-c", "alembic.ini", *args],
        check=True,
        shell=sys.platform == "win32",
        cwd=MIGRATIONS,
        # Drop the active venv so poetry picks the db package's own environment.
        env={
            **{k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "POETRY_ACTIVE")},
            "DATABASE_URL": url,
            # PWLOGIN_0001 (the password table) is created only in dev and qa.
            "ENVIRONMENT": "dev",
            "PWLOGIN_SEED": "off",
        },
    )


_migrated_urls: set[str] = set()


def migrate_with_password_table(url: str) -> None:
    """Migrate to head with ``onboard.user_credential`` present, whatever ran here before.

    A suite that migrates without ENVIRONMENT=dev (the BFFs' tests run with ``local``) leaves
    PWLOGIN_0001 recorded as applied and its table not created, and ``upgrade head`` then does
    nothing. In that state the pointer is put back before the revision (a stamp: no downgrade
    runs) and the upgrade runs again.
    """

    import asyncio

    import asyncpg

    # Once per process and database: every test's fixture calls this, and a migration is a
    # subprocess that took seconds each time. The tests never change the schema.
    if url in _migrated_urls:
        return

    async def state() -> tuple[bool, bool]:
        conn = await asyncpg.connect(url)
        try:
            versioned = await conn.fetchval(
                "SELECT to_regclass('public.alembic_version') IS NOT NULL"
            )
            table = await conn.fetchval("SELECT to_regclass('onboard.user_credential') IS NOT NULL")
            return bool(versioned), bool(table)
        finally:
            await conn.close()

    # On a worker thread: an async fixture runs inside an event loop, where asyncio.run fails.
    with ThreadPoolExecutor(max_workers=1) as pool:
        versioned, table = pool.submit(asyncio.run, state()).result()
    if versioned and not table:
        _alembic(url, "stamp", "RULE_0001")
    _alembic(url, "upgrade", "head")
    _migrated_urls.add(url)


@pytest.fixture(scope="module")
def migrated() -> Iterator[str]:
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in urlsplit(url).path.lower():
        pytest.exit("TEST_DATABASE_URL must name a database containing 'test'")
    migrate_with_password_table(url)
    yield url


_CLEAN = (
    "DELETE FROM onboard.user_session",
    "DELETE FROM onboard.user_group",
    "DELETE FROM onboard.user_tenant",
    "DELETE FROM config.onboarding_settings",  # seeded by OSET_0001, authored by the system user
    "DELETE FROM config.config_parameter WHERE param_key = 'onboarding_settings_freeze_from'",
    "DELETE FROM config.sla_milestone WHERE milestone_key LIKE 'step1\\_%'",  # CLOCK_0001
    "DELETE FROM config.sla_clock WHERE clock_key = 'step1_time'",  # CLOCK_0001
    "DELETE FROM onboard.user_addon_info",
    'DELETE FROM onboard."user"',
    "DELETE FROM onboard.auth_group_permission",
    "DELETE FROM onboard.auth_group",
    "DELETE FROM onboard.auth_permission",
)


@pytest_asyncio.fixture
async def db(migrated: str, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    monkeypatch.setenv("DATABASE_URL", migrated)
    await dispose_engine()
    async with get_engine().begin() as conn:
        for statement in _CLEAN:
            await conn.execute(text(statement))
        await _seed_matrix(conn)
    yield
    async with get_engine().begin() as conn:
        for statement in _CLEAN:
            await conn.execute(text(statement))
    await dispose_engine()


async def _seed_matrix(conn: Any) -> None:
    for group in ("onboarding:admin", "ReadOnly", "primary", "secondary"):
        await conn.execute(
            text("INSERT INTO onboard.auth_group (group_name, role_type) VALUES (:g, :t)"),
            {"g": group, "t": role_type_of(group)},
        )
    for code in ("case.view", "user.manage"):
        await conn.execute(
            text("INSERT INTO onboard.auth_permission (code) VALUES (:c)"), {"c": code}
        )
    grants = [
        ("onboarding:admin", "case.view"),
        ("onboarding:admin", "user.manage"),
        ("ReadOnly", "case.view"),
        ("primary", "case.view"),
        ("secondary", "case.view"),
    ]
    for group, code in grants:
        await conn.execute(
            text(
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = :g AND p.code = :c"
            ),
            {"g": group, "c": code},
        )


async def _user(
    *,
    email: str = EMAIL,
    user_type: str = "internal",
    status: str = "active",
    uid: str | None = "00u1",
    primary: bool = True,
    role: str | None = "onboarding:admin",
) -> str:
    """A staff member (matched by email; `role` is the portal role an admin gave them) or an
    external user (their Okta id, `uid`, lives on user_addon_info)."""
    async with get_engine().begin() as conn:
        user_uid = (
            await conn.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                    "VALUES (:t, :e, 'Test User', :s) RETURNING uid"
                ),
                {"t": user_type, "e": email, "s": status},
            )
        ).scalar_one()
        tenant = UNASSIGNED if user_type == "external" else INTERNAL_TENANT
        await conn.execute(
            text("INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)"),
            {"u": user_uid, "t": tenant},
        )
        if user_type == "external":
            await conn.execute(
                text(
                    "INSERT INTO onboard.user_addon_info (user_uid, okta_login, is_primary, "
                    "okta_user_id) VALUES (:u, :l, :p, :o)"
                ),
                {"u": user_uid, "l": email, "p": primary, "o": uid},
            )
        elif role:
            await conn.execute(
                text(
                    "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                    "SELECT :u, g.uid, :t FROM onboard.auth_group g WHERE g.group_name = :g"
                ),
                {"u": user_uid, "t": INTERNAL_TENANT, "g": role},
            )
    return str(user_uid)


async def _scalar(sql: str, **params: object) -> Any:
    async with get_engine().connect() as conn:
        return (await conn.execute(text(sql), params)).scalar()


async def _exec(sql: str, **params: object) -> None:
    async with get_engine().begin() as conn:
        await conn.execute(text(sql), params)


async def _sessions() -> int:
    return int(await _scalar("SELECT count(*) FROM onboard.user_session"))


async def _permission_codes(user_uid: str) -> set[str]:
    """What the user's portal roles grant (the guard reads the same tables on every call)."""
    async with get_engine().connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT DISTINCT p.code FROM onboard.user_group ug "
                "JOIN onboard.auth_group_permission gp ON gp.group_uid = ug.group_uid "
                "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid "
                "WHERE ug.user_uid = :u"
            ),
            {"u": user_uid},
        )
        return {r[0] for r in rows}


# -- a fake Okta -------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeOkta:
    def __init__(self, rsa_key: rsa.RSAPrivateKey) -> None:
        self.rsa_key = rsa_key
        self.refresh_status = 200
        self.refresh_groups: list[str] = ["ReadOnly"]
        self.next_refresh_token = "rt-2"
        self.token_unreachable = False
        self.revoke_unreachable = False
        self.revoke_breaks = False  # an error that is not a network error
        # What /userinfo says (Okta puts email_verified there, not in the authorization-code ID
        # token). `userinfo_sub` None means: the uid of the access token presented, like Okta.
        self.userinfo_email: str | None = EMAIL
        self.userinfo_verified: bool | None = True
        self.userinfo_sub: str | None = None
        self.userinfo_status = 200
        self.refresh_calls = 0
        self.userinfo_calls = 0
        self.revoked: list[str] = []
        # The sign-in served by the authorization-code exchange (see test_db_mode_end_to_end.py).
        self.nonce = ""
        self.login_uid = "00u1"
        self.login_groups: list[str] = []  # Okta sends staff no groups

    def id_token(self) -> str:
        now = int(time.time())
        return jwt.encode(
            {
                "iss": ISSUER,
                "aud": "0oa-test",
                "sub": self.login_uid,
                "uid": self.login_uid,
                "email": EMAIL,
                "name": "Test User",
                "nonce": self.nonce,
                "exp": now + 3600,
                "iat": now,
            },
            self.rsa_key,
            algorithm="RS256",
            headers={"kid": "k1"},
        )

    def access_token(
        self, *, uid: str = "00u1", groups: list[str] | None = None, email: str | None = EMAIL
    ) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": email or uid,
            "uid": uid,
            "exp": now + 3600,
            "iat": now,
            "groups": groups if groups is not None else [],
        }
        if email:
            claims["email"] = email
        return jwt.encode(claims, self.rsa_key, algorithm="RS256", headers={"kid": "k1"})

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        form = parse_qs(request.content.decode()) if request.content else {}
        if path.endswith("/token"):
            if self.token_unreachable:
                raise httpx.ConnectError("down")
            if form.get("grant_type", [""])[0] == "authorization_code":
                return httpx.Response(
                    200,
                    json={
                        "access_token": self.access_token(
                            uid=self.login_uid, groups=self.login_groups
                        ),
                        "id_token": self.id_token(),
                        "refresh_token": "rt-1",
                        "expires_in": 3600,
                        "token_type": "Bearer",
                    },
                )
            self.refresh_calls += 1
            if self.refresh_status != 200:
                return httpx.Response(self.refresh_status, json={"error": "invalid_grant"})
            return httpx.Response(
                200,
                json={
                    "access_token": self.access_token(groups=self.refresh_groups),
                    "refresh_token": self.next_refresh_token,
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        if path.endswith("/revoke"):
            if self.revoke_unreachable:
                raise httpx.ConnectError("down")
            if self.revoke_breaks:
                raise RuntimeError("not a network error")
            self.revoked.append(form["token_type_hint"][0])
            return httpx.Response(200)
        if path.endswith("/userinfo"):
            self.userinfo_calls += 1
            if self.userinfo_status != 200:
                return httpx.Response(self.userinfo_status, json={"error": "server_error"})
            bearer = request.headers["authorization"].split(" ", 1)[1]
            presented = jwt.decode(bearer, options={"verify_signature": False})
            body: dict[str, Any] = {
                "sub": self.userinfo_sub if self.userinfo_sub is not None else presented["uid"],
                "email": self.userinfo_email,
            }
            if self.userinfo_verified is not None:
                body["email_verified"] = self.userinfo_verified
            return httpx.Response(200, json=body)
        return httpx.Response(404)


@pytest.fixture
def okta(rsa_key: rsa.RSAPrivateKey) -> FakeOkta:
    return FakeOkta(rsa_key)


def _settings() -> Settings:
    return Settings(
        issuer=ISSUER,
        client_id="0oa-test",
        client_secret="s3cret",
        redirect_uri="http://localhost/auth/callback",
        web_origin="http://localhost",
        authorize_url=f"{ISSUER}/v1/authorize",
        token_url=f"{ISSUER}/v1/token",
        revoke_url=f"{ISSUER}/v1/revoke",
        jwks_url=f"{ISSUER}/v1/keys",
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
    )


@pytest.fixture(scope="module")
def signing() -> tuple[str, str]:
    """(private PEM, public PEM) of the ES256 key that signs service tokens in these tests."""
    private = ec.generate_private_key(ec.SECP256R1())
    private_pem = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    public_pem = (
        private.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return private_pem, public_pem


def make_backend(
    okta: FakeOkta,
    rsa_key: rsa.RSAPrivateKey,
    signing: tuple[str, str],
    *,
    issuer_name: str = "bff-customer",
    only_user_type: str | None = None,
) -> SessionCoreBackend:
    policy = SessionPolicy.from_env({})
    issuer = ServiceTokenIssuer(KeySet.from_pem(signing[0], "k1"), issuer_name, policy)
    vault = TokenVault([Fernet.generate_key().decode()])
    reader = OktaTokenReader(
        OktaSettings(jwks_url=f"{ISSUER}/v1/keys", issuer=ISSUER, audience=AUDIENCE),
        key_resolver=lambda _token: rsa_key.public_key(),
    )

    def service(db: Any) -> SessionService:
        return SessionService(
            DbSessionStore(db),
            DbPermissionStore(db),
            DbTenantDirectory(db),
            issuer,
            None,
            policy,
            vault,
        )

    return SessionCoreBackend(
        get_sessionmaker(),
        reader,
        service,
        _settings,
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(okta.handler)),
        policy,
        only_user_type=only_user_type,
    )


@pytest.fixture
def backend(
    okta: FakeOkta, rsa_key: rsa.RSAPrivateKey, signing: tuple[str, str]
) -> SessionCoreBackend:
    return make_backend(okta, rsa_key, signing)


def _tokens(okta: FakeOkta, **kw: Any) -> TokenSet:
    return TokenSet(access_token=okta.access_token(**kw), id_token="", refresh_token="rt-1")


def _claims(**kw: Any) -> dict[str, object]:
    return {"sub": "00u1", "uid": "00u1", "email": EMAIL, **kw}


async def _login(backend: SessionCoreBackend, okta: FakeOkta, **kw: Any) -> str:
    return await backend.login(_claims(), _tokens(okta, **kw))


async def _expect(backend: SessionCoreBackend, cookie: str, status: int) -> None:
    with pytest.raises(HTTPException) as e:
        await backend.authenticate(cookie)
    assert e.value.status_code == status
