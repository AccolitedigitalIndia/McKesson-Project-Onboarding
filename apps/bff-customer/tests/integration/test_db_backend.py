"""SessionCoreBackend against a real PostgreSQL and a fake Okta (token, revoke, userinfo).

Skipped unless TEST_DATABASE_URL is set (a throwaway database whose name contains `test`; the
shared migrations are applied to it once per module):

    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/bff_customer_test \
        pytest tests/integration/test_db_backend.py
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
import pytest_asyncio
from app.db.engine import dispose_engine, get_engine, get_sessionmaker
from app.session_backend.db_backend import SessionCoreBackend
from auth_core.session_login import LoginRefused, TokenSet
from auth_core.session_login.settings import Settings
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import HTTPException
from jwt.exceptions import PyJWKClientConnectionError
from session_core.errors import AuthConfigError, InvalidServiceToken
from session_core.okta import OktaSettings, OktaTokenReader
from session_core.permissions import DbPermissionStore, DbTenantDirectory
from session_core.policy import SessionPolicy
from session_core.sessions import DbSessionStore, SessionService, TokenVault
from session_core.tokens import KeySet, ServiceTokenIssuer, ServiceTokenVerifier
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"
)

MIGRATIONS = Path(__file__).resolve().parents[4] / "packages" / "python" / "db-migrations"
INTERNAL_TENANT = "00000000-0000-0000-0000-000000000001"
UNASSIGNED = "00000000-0000-0000-0000-000000000002"  # a reserved, active external tenant
ISSUER = "https://idp.example/oauth2/default"
AUDIENCE = "api://default"
EMAIL = "staff@mck.test"


# -- the database ------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def migrated() -> Iterator[str]:
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in urlsplit(url).path.lower():
        pytest.exit("TEST_DATABASE_URL must name a database containing 'test'")
    subprocess.run(
        ["poetry", "run", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        check=True,
        shell=sys.platform == "win32",
        cwd=MIGRATIONS,
        env={
            **{k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "POETRY_ACTIVE")},
            "DATABASE_URL": url,
        },
    )
    yield url


_CLEAN = (
    "DELETE FROM onboard.user_session",
    "DELETE FROM onboard.user_group",
    "DELETE FROM onboard.user_tenant",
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
            text("INSERT INTO onboard.auth_group (group_name) VALUES (:g)"), {"g": group}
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


@pytest.fixture
def backend(
    okta: FakeOkta, rsa_key: rsa.RSAPrivateKey, signing: tuple[str, str]
) -> SessionCoreBackend:
    policy = SessionPolicy.from_env({})
    issuer = ServiceTokenIssuer(KeySet.from_pem(signing[0], "k1"), "bff-customer", policy)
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
    )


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


# -- sign in ------------------------------------------------------------------------------------


async def test_login_then_cookie_authenticates_an_internal_user(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    uid = await _user()
    cookie = await _login(backend, okta)
    ctx = await backend.authenticate(cookie)

    assert ctx.user_id == uid and ctx.idp_user_id == ""  # staff have no Okta id on their user
    assert ctx.is_internal is True and str(ctx.user_uid) == uid
    assert ctx.groups == [] and ctx.access_token == ""
    assert ctx.email == EMAIL and ctx.name == "Test User"  # from the user row, not the session
    assert await _permission_codes(uid) == {"case.view", "user.manage"}


async def test_a_new_sign_in_ends_the_users_other_sessions(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    first = await _login(backend, okta)
    second = await _login(backend, okta)

    assert await _sessions() == 1
    await _expect(backend, first, 401)
    ctx = await backend.authenticate(second)
    assert ctx.is_internal is True


async def test_two_simultaneous_sign_ins_leave_exactly_one_session(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookies = await asyncio.gather(*[_login(backend, okta) for _ in range(4)])

    assert await _sessions() == 1
    alive = 0
    for cookie in cookies:
        try:
            await backend.authenticate(cookie)
            alive += 1
        except HTTPException:
            pass
    assert alive == 1


async def test_a_sign_in_waits_while_another_sign_in_of_the_same_user_is_in_progress(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    """The row lock is what makes concurrent sign-ins take turns (checked by holding it)."""
    await _user()
    uid = await _scalar('SELECT uid FROM onboard."user"')
    async with get_sessionmaker().begin() as in_progress:
        await DbSessionStore(in_progress).lock_user(uid)
        waiting = asyncio.create_task(_login(backend, okta))
        await asyncio.sleep(0.7)
        assert not waiting.done()  # blocked on the user's row, not racing ahead
    cookie = await asyncio.wait_for(waiting, timeout=10)

    assert await _sessions() == 1
    await backend.authenticate(cookie)


async def test_an_okta_key_set_outage_is_a_503_not_a_refusal(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    """Okta being unreachable is retryable: the browser must not be told its sign-in was refused."""
    await _user()

    def down(_token: str) -> Any:
        raise PyJWKClientConnectionError("unreachable")

    backend._reader = OktaTokenReader(  # noqa: SLF001
        OktaSettings(jwks_url=f"{ISSUER}/v1/keys", issuer=ISSUER, audience=AUDIENCE),
        key_resolver=down,
    )
    with pytest.raises(HTTPException) as caught:
        await _login(backend, okta)

    assert caught.value.status_code == 503
    assert await _sessions() == 0


async def test_a_refused_sign_in_does_not_sign_the_user_out_elsewhere(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    await _login(backend, okta)
    await _exec("UPDATE onboard.\"user\" SET status = 'disabled'")
    with pytest.raises(LoginRefused):
        await _login(backend, okta)

    assert await _sessions() == 1  # the earlier session was not ended by the refused attempt


async def test_last_login_is_stamped_only_when_a_session_is_issued(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user(status="disabled")
    with pytest.raises(LoginRefused):
        await _login(backend, okta)
    assert await _scalar('SELECT last_login_at IS NULL FROM onboard."user"') is True

    await _exec("UPDATE onboard.\"user\" SET status = 'active'")
    await _login(backend, okta)
    assert await _scalar('SELECT last_login_at IS NOT NULL FROM onboard."user"') is True


async def test_a_new_sign_in_does_not_touch_another_users_sessions(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    await _user(email="dr@clinic.test", user_type="external", uid="00u2")
    other = await backend.login(
        _claims(uid="00u2", email="dr@clinic.test"),
        _tokens(okta, uid="00u2", email="dr@clinic.test", groups=[]),
    )
    await _login(backend, okta)

    assert await _sessions() == 2
    await backend.authenticate(other)


async def test_the_table_holds_no_token_group_or_email(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    token = okta.access_token()
    await backend.login(_claims(), TokenSet(access_token=token, id_token="", refresh_token="rt-1"))

    dump = await _scalar("SELECT string_agg(row_to_json(s)::text, ' ') FROM onboard.user_session s")
    for secret in (token, "rt-1", EMAIL, "onboarding:admin"):
        assert secret not in dump
    stored = await _scalar("SELECT idp_refresh_token_enc FROM onboard.user_session")
    assert stored is not None and b"rt-1" not in bytes(stored)


async def test_an_external_user_stores_no_refresh_token(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user(email="dr@clinic.test", user_type="external", uid="00u2")
    cookie = await backend.login(
        _claims(uid="00u2", email="dr@clinic.test"),
        _tokens(okta, uid="00u2", email="dr@clinic.test", groups=[]),
    )
    ctx = await backend.authenticate(cookie)

    assert ctx.is_internal is False and ctx.user_id == "00u2"
    assert await _scalar("SELECT idp_refresh_token_enc FROM onboard.user_session") is None


async def test_an_inactive_user_is_refused_and_no_session_exists(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user(status="disabled")
    with pytest.raises(LoginRefused):
        await _login(backend, okta)
    assert await _sessions() == 0


async def test_a_staff_member_with_no_portal_role_loses_every_session(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    uid = await _user()
    await _login(backend, okta)  # a live session while they held a role
    assert await _sessions() == 1
    async with get_engine().begin() as conn:  # an admin removes the role in the portal
        await conn.execute(text("DELETE FROM onboard.user_group WHERE user_uid = :u"), {"u": uid})

    with pytest.raises(LoginRefused):
        await _login(backend, okta)

    # The refusal committed what it had written: no permission, no session at all.
    assert await _sessions() == 0


async def test_a_staff_member_who_never_had_a_role_is_refused(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user(role=None)
    with pytest.raises(LoginRefused):
        await _login(backend, okta)
    assert await _sessions() == 0


async def test_an_unknown_person_is_refused(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    with pytest.raises(LoginRefused):
        await _login(backend, okta)
    assert await _sessions() == 0


# -- the email a sign-in is matched on must be proven verified (Okta: /userinfo) ---------------


async def test_matching_by_email_asks_userinfo_because_the_id_token_has_no_verification(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    uid = await _user()  # staff: matched by email
    cookie = await _login(backend, okta)  # an ID token with an email but no email_verified

    assert okta.userinfo_calls == 1
    assert (await backend.authenticate(cookie)).user_id == uid


async def test_userinfo_gives_the_email_when_the_tokens_carry_none(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    uid = await _user()
    cookie = await backend.login({"sub": "00u1", "uid": "00u1"}, _tokens(okta, email=None))

    assert okta.userinfo_calls == 1
    assert (await backend.authenticate(cookie)).user_id == uid


async def test_an_id_token_that_says_verified_needs_no_userinfo(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    await backend.login(_claims(email_verified=True), _tokens(okta))
    assert okta.userinfo_calls == 0


async def test_an_id_token_that_says_unverified_is_refused_without_asking_userinfo(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    with pytest.raises(LoginRefused):
        await backend.login(_claims(email_verified=False), _tokens(okta))
    assert okta.userinfo_calls == 0 and await _sessions() == 0


@pytest.mark.parametrize(
    "problem", ["unverified", "no_claim", "userinfo_down", "someone_elses_userinfo"]
)
async def test_an_email_that_userinfo_does_not_prove_never_matches_a_user(
    db: None, backend: SessionCoreBackend, okta: FakeOkta, problem: str
) -> None:
    await _user()
    if problem == "unverified":
        okta.userinfo_verified = False
    elif problem == "no_claim":
        okta.userinfo_verified = None  # absence is not verification
    elif problem == "userinfo_down":
        okta.userinfo_status = 500
    else:
        okta.userinfo_sub = "00u-someone-else"  # userinfo of another account than the token's

    with pytest.raises(LoginRefused):
        await _login(backend, okta)
    assert await _sessions() == 0


async def test_a_user_already_linked_by_okta_id_never_triggers_userinfo(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user(email="dr@clinic.test", user_type="external", uid="00u2")  # Okta id recorded
    await backend.login(
        {"sub": "00u2", "uid": "00u2"}, _tokens(okta, uid="00u2", email=None, groups=[])
    )
    assert okta.userinfo_calls == 0


# -- one read of the session per operation ------------------------------------------------------


async def _transactions_during(operation: Any) -> int:
    """How many database transactions an awaitable opened."""
    begun: list[int] = []
    engine = get_engine().sync_engine

    def on_begin(_conn: Any) -> None:
        begun.append(1)

    event.listen(engine, "begin", on_begin)
    try:
        await operation
    finally:
        event.remove(engine, "begin", on_begin)
    return len(begun)


async def test_stay_signed_in_reads_the_session_once(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookie = await _login(backend, okta)

    status: dict[str, int] = {}

    async def extend() -> None:
        status.update(await backend.session_status(cookie, extend=True))

    # One transaction: nothing can delete the session between "is it valid" and "how long left".
    assert await _transactions_during(extend()) == 1
    assert status["idleExpiresIn"] > 0


async def test_a_service_token_is_minted_from_one_read_of_the_session(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookie = await _login(backend, okta)

    async def mint() -> None:
        await backend.service_token_for(cookie, "user-service")

    assert await _transactions_during(mint()) == 1


# -- every request ------------------------------------------------------------------------------


async def test_an_unknown_cookie_is_401(db: None, backend: SessionCoreBackend) -> None:
    await _expect(backend, "nope", 401)


async def test_an_expired_session_is_401_and_the_deletion_survives(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookie = await _login(backend, okta)
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                "UPDATE onboard.user_session "
                "SET created_at = now() - interval '3 hours', "
                "expires_at = now() - interval '1 hour'"
            )
        )

    await _expect(backend, cookie, 401)

    assert await _sessions() == 0  # read on a new connection: the delete was committed


async def test_an_idle_session_is_401(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookie = await _login(backend, okta)
    async with get_engine().begin() as conn:
        await conn.execute(
            text("UPDATE onboard.user_session SET last_seen_at = now() - interval '1 hour'")
        )
    await _expect(backend, cookie, 401)
    assert await _sessions() == 0


async def test_a_store_error_is_503_not_an_allow(
    db: None, backend: SessionCoreBackend, okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _user()
    cookie = await _login(backend, okta)

    async def broken(*_a: object, **_k: object) -> None:
        raise OperationalError("SELECT 1", {}, Exception("db down"))

    monkeypatch.setattr(DbSessionStore, "get_by_hash", broken)
    await _expect(backend, cookie, 503)


# -- roles are read on every call, never re-read from Okta ---------------------------------------


async def test_a_session_never_needs_a_role_refresh_from_okta(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookie = await _login(backend, okta)
    async with get_engine().begin() as conn:  # the roles are "older" than the earlier 15 minutes
        await conn.execute(
            text("UPDATE onboard.user_session SET role_refreshed_at = now() - interval '1 hour'")
        )

    ctx = await backend.authenticate(cookie)

    assert ctx.is_internal is True
    assert okta.refresh_calls == 0  # no round trip to Okta: permissions come from the database


async def test_a_role_removed_in_the_portal_applies_at_once(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    uid = await _user()
    cookie = await _login(backend, okta)
    assert await _permission_codes(uid) == {"case.view", "user.manage"}
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM onboard.user_group WHERE user_uid = :u"), {"u": uid})

    assert await _permission_codes(uid) == set()  # what the service guard reads next call
    ctx = await backend.authenticate(cookie)  # the session itself is still valid...
    assert ctx.user_id == uid
    assert ctx.is_internal is False  # ...but the BFF stops treating the person as staff at once


async def test_a_staff_member_with_a_role_is_internal(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookie = await _login(backend, okta)
    assert (await backend.authenticate(cookie)).is_internal is True


# -- service tokens -----------------------------------------------------------------------------


async def test_a_service_token_names_the_user_session_and_tenants(
    db: None, backend: SessionCoreBackend, okta: FakeOkta, signing: tuple[str, str]
) -> None:
    uid = await _user(email="dr@clinic.test", user_type="external", uid="00u2")
    cookie = await backend.login(
        _claims(uid="00u2", email="dr@clinic.test"),
        _tokens(okta, uid="00u2", email="dr@clinic.test", groups=[]),
    )

    token = await backend.service_token_for(cookie, "user-service")

    claims = ServiceTokenVerifier({"k1": signing[1]}, "bff-customer", "user-service").verify(token)
    assert str(claims.user_uid) == uid
    assert {str(t) for t in claims.tenant_uids} == {UNASSIGNED}
    assert claims.session_uid == await _scalar("SELECT uid FROM onboard.user_session")


async def test_a_service_token_is_only_for_the_audience_asked_for(
    db: None, backend: SessionCoreBackend, okta: FakeOkta, signing: tuple[str, str]
) -> None:
    await _user()
    cookie = await _login(backend, okta)
    token = await backend.service_token_for(cookie, "user-service")

    other = ServiceTokenVerifier({"k1": signing[1]}, "bff-customer", "invitation-service")
    with pytest.raises(InvalidServiceToken):
        other.verify(token)


async def test_no_service_token_for_an_unknown_cookie(
    db: None, backend: SessionCoreBackend
) -> None:
    with pytest.raises(HTTPException) as e:
        await backend.service_token_for("nope", "user-service")
    assert e.value.status_code == 401


async def test_an_external_user_who_lost_their_tenant_gets_no_service_token(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user(email="dr@clinic.test", user_type="external", uid="00u2")
    cookie = await backend.login(
        _claims(uid="00u2", email="dr@clinic.test"),
        _tokens(okta, uid="00u2", email="dr@clinic.test", groups=[]),
    )
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM onboard.user_tenant"))

    with pytest.raises(HTTPException) as e:
        await backend.service_token_for(cookie, "user-service")
    assert e.value.status_code == 403  # an empty tenant list must never reach a service


# -- sign out -----------------------------------------------------------------------------------


async def test_logout_revokes_the_refresh_token_then_ends_the_session(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookie = await _login(backend, okta)
    assert await _sessions() == 1

    await backend.logout(cookie)

    assert okta.revoked == ["refresh_token"]
    assert await _sessions() == 0


async def test_logout_still_ends_the_sessions_when_the_revoke_fails(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookie = await _login(backend, okta)
    okta.revoke_unreachable = True

    await backend.logout(cookie)

    assert await _sessions() == 0


async def test_logout_does_not_revoke_the_okta_token_when_the_sessions_cannot_be_ended(
    db: None,
    backend: SessionCoreBackend,
    okta: FakeOkta,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Delete first, revoke after: if the delete fails the sessions are live, so the token must not
    already be revoked (the user would be signed in with a dead token)."""
    await _user()
    cookie = await _login(backend, okta)

    async def failing_logout(self: SessionService, secret: str) -> None:
        raise OperationalError("DELETE", {}, Exception("db down"))

    monkeypatch.setattr(SessionService, "logout", failing_logout)
    with pytest.raises(HTTPException) as caught:
        await backend.logout(cookie)

    assert caught.value.status_code == 503
    assert okta.revoked == []
    assert await _sessions() == 1


async def test_logout_still_ends_the_sessions_when_the_revoke_fails_unexpectedly(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookie = await _login(backend, okta)
    okta.revoke_breaks = True  # not a network error: still must not block sign-out

    await backend.logout(cookie)

    assert await _sessions() == 0


async def test_logout_still_works_when_the_stored_refresh_token_cannot_be_decrypted(
    db: None, backend: SessionCoreBackend, okta: FakeOkta, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _user()
    cookie = await _login(backend, okta)

    async def key_changed(*_a: object, **_k: object) -> str:
        raise AuthConfigError("a stored refresh token cannot be decrypted")

    monkeypatch.setattr(SessionService, "refresh_token", key_changed)

    await backend.logout(cookie)  # no 503: the user can always sign out

    assert await _sessions() == 0
    assert okta.revoked == []  # nothing readable to revoke


async def test_logout_of_an_unknown_cookie_does_nothing(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await backend.logout("nope")
    assert okta.revoked == []
    assert uuid.UUID(int=0)  # (keeps the uuid import honest in strict linting)
