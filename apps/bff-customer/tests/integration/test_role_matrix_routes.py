"""Every role of the permission matrix against every route of the real app, on PostgreSQL (MPL-351).

The real app, the real interceptor and the real reads: the matrix (`mckesson_db.permission_matrix`)
is loaded into the database, one user per role is signed in through the database session backend
(``SessionCoreBackend`` with a fake Okta), and each route that declares permission codes must
allow the user exactly when their role holds the codes (all of them for ``@requires``, one for
``@requires_any``) and refuse them (403) otherwise. Also: a removed role stops working on the next
call, a customer never reaches a staff route in any session mode, and a mock / Bearer caller needs
an existing ``onboard.user`` row.

Skipped unless TEST_DATABASE_URL is set (see db_fixtures.py, whose database fixtures it reuses).
"""

from __future__ import annotations

import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from typing import Any

import httpx
import jwt
import pytest
import pytest_asyncio
from app.db.engine import get_engine
from app.main import create_app
from auth_core.session_login import TokenSet
from auth_core.session_login.backend import REFUSED_NO_ROLE, LoginRefused
from auth_core.session_login.sessions import Session
from authz_core import declaration_of
from fastapi import FastAPI
from fastapi.routing import APIRoute
from mckesson_db.permission_matrix import ACTIONS, ROLES, role_type_of
from session_login.backend import SessionCoreBackend
from sqlalchemy import text
from structlog.testing import capture_logs

from tests.integration.db_fixtures import (  # noqa: F401  (fixtures used by this module)
    FakeOkta,
    _settings,
    _user,
    backend,
    db,
    migrated,
    okta,
    pytestmark,
    rsa_key,
    signing,
)

ORIGIN = "http://localhost"
COOKIE = "bff_customer_session"
CUSTOMER_ROLES = ("primary", "secondary")
STAFF_ROUTE = ("GET", "/customers")  # @requires("case.view_cross_team")
REVIEWER_ROUTE = ("POST", "/onboarding/x/action")  # staff codes only


# ── the matrix, the routes, the callers ──────────────────────────────────────────────────────


async def _load_matrix(extra: dict[str, frozenset[str]] | None = None) -> None:
    """The matrix migration 0011 seeds, loaded from its readable source (the shared fixtures seed
    a small demo matrix instead), plus any extra test roles."""
    async with get_engine().begin() as conn:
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
                text("INSERT INTO onboard.auth_group (group_name, role_type) VALUES (:g, :t)"),
                {"g": role, "t": role_type_of(role)},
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


@dataclass(frozen=True)
class Call:
    method: str
    path: str
    kind: str
    codes: tuple[str, ...]


def _calls(app: FastAPI) -> list[Call]:
    """Every (method, route) of the real app that needs a sign-in, its parameters filled in."""
    found: list[Call] = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        declaration = declaration_of(route.endpoint)
        assert declaration is not None, route.path  # every route declares something
        if declaration.kind == "public":
            continue
        path = re.sub(r"\{[^}]+\}", "x", route.path)
        for method in sorted(route.methods):
            found.append(Call(method, path, declaration.kind, declaration.codes))
    return found


def _allowed(call: Call, held: frozenset[str]) -> bool:
    if call.kind == "authenticated":
        return True
    if call.kind == "all":
        return set(call.codes) <= held
    return bool(held & set(call.codes))


@pytest_asyncio.fixture
async def app_with_db_sessions(
    db: None,  # noqa: F811
    backend: SessionCoreBackend,  # noqa: F811
) -> AsyncIterator[FastAPI]:
    """The real app, its cookie login on the database session backend of the shared fixtures."""
    app = create_app()
    state = app.state.session_login
    state.settings = replace(_settings(), cookie_name=COOKIE, web_origin=ORIGIN)
    state.backend = backend
    yield app


def _client(app: FastAPI, cookie: str | None = None) -> httpx.AsyncClient:
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    )
    if cookie is not None:
        client.cookies.set(COOKIE, cookie)
    return client


async def _sign_in_staff(
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
    email: str,
) -> str:
    """A staff member signs in through Okta (matched by their verified email): the cookie."""
    uid = f"00u-{email.split('@')[0]}"
    return await backend.login(
        {"sub": uid, "uid": uid, "email": email, "email_verified": True},
        _tokens(okta, uid=uid, email=email),
    )


async def _sign_in_customer(
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
    uid: str,
    email: str,
) -> str:
    """A customer signs in through Okta (matched by the Okta id on user_addon_info)."""
    return await backend.login(
        {"sub": uid, "uid": uid, "email": email}, _tokens(okta, uid=uid, email=email)
    )


def _tokens(okta: FakeOkta, *, uid: str, email: str) -> TokenSet:  # noqa: F811
    return TokenSet(
        access_token=okta.access_token(uid=uid, email=email, groups=[]),
        id_token="",
        refresh_token="rt-1",
    )


def _mock_bearer(
    secret: str, email: str, groups: list[str], *, uid: str | None = None, **extra: object
) -> dict[str, str]:
    """A test token: the suite reads its claims without checking a signature (conftest). `uid` is
    the Okta account the token is from (a customer row linked to an Okta id matches only that)."""
    now = int(time.time())
    claims = {
        "iss": "https://mock.okta.example/oauth2/default",
        "sub": f"user-{email.split('@')[0]}",
        "aud": "api://default",
        "exp": now + 3600,
        "iat": now,
        "groups": groups,
        "email": email,
        "org_id": "org-mock-001",
        **({"uid": uid} if uid else {}),
        **extra,
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, secret, algorithm='HS256')}"}


@dataclass(frozen=True)
class Outcome:
    status: int
    reasons: tuple[str, ...]

    @property
    def refused_by_the_interceptor(self) -> bool:
        return self.status == 403 and bool(
            {"missing_permission", "no_user_row", "user_ambiguous"} & set(self.reasons)
        )


async def _call(client: httpx.AsyncClient, method: str, path: str) -> Outcome:
    with capture_logs() as logs:
        kwargs: dict[str, Any] = {"json": {}} if method in ("POST", "PUT") else {}
        response = await client.request(method, path, **kwargs)
    reasons = tuple(str(e.get("reason")) for e in logs if e["event"] == "access_denied")
    return Outcome(response.status_code, reasons)


async def _mismatches(app: FastAPI, cookie: str, held: frozenset[str]) -> list[str]:
    """Every route where the outcome is not "allowed iff the codes held satisfy the declaration"."""
    wrong: list[str] = []
    async with _client(app, cookie) as client:
        for call in _calls(app):
            outcome = await _call(client, call.method, call.path)
            if outcome.status == 401:
                wrong.append(f"{call.method} {call.path}: 401 (the session was not accepted)")
            elif _allowed(call, held) == outcome.refused_by_the_interceptor:
                expected = "allowed" if _allowed(call, held) else "refused"
                wrong.append(
                    f"{call.method} {call.path} ({call.kind} {call.codes}): expected {expected}, "
                    f"got {outcome.status} {outcome.reasons}"
                )
    return wrong


# ── every role, every route ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
# A role that holds no permission gets no session (deny by default): nothing to test on its routes.
@pytest.mark.parametrize("role", sorted(r for r in ROLES if ROLES[r]))
async def test_role_matrix_every_role_every_route(
    app_with_db_sessions: FastAPI,
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
    role: str,
) -> None:
    await _load_matrix()
    if role in CUSTOMER_ROLES:
        uid = f"00u-{role}"
        email = f"{role}@clinic.test"
        await _user(email=email, user_type="external", uid=uid, primary=role == "primary")
        cookie = await _sign_in_customer(backend, okta, uid, email)
    else:
        email = f"{role}@mck.test"
        await _user(email=email, role=role)
        cookie = await _sign_in_staff(backend, okta, email)
    assert await _mismatches(app_with_db_sessions, cookie, ROLES[role]) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("code", sorted(ACTIONS))
async def test_role_matrix_every_permission_code_every_route(
    app_with_db_sessions: FastAPI,
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
    code: str,
) -> None:
    """A staff member whose one role holds exactly one code: the all / any rules, code by code."""
    await _load_matrix({f"only.{code}": frozenset({code})})
    email = f"only-{code}@mck.test"
    await _user(email=email, role=f"only.{code}")
    cookie = await _sign_in_staff(backend, okta, email)
    assert await _mismatches(app_with_db_sessions, cookie, frozenset({code})) == []


def test_the_matrix_covers_every_code_the_routes_name() -> None:
    app = create_app()
    named = {code for call in _calls(app) for code in call.codes}
    assert named and named <= set(ACTIONS)
    assert len(ACTIONS) == 13


# ── a removed role stops working on the next call ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_role_removed_between_calls_is_refused_at_once(
    app_with_db_sessions: FastAPI,
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
) -> None:
    await _load_matrix()
    email = "lead@mck.test"
    uid = await _user(email=email, role="onboarding.team_lead")
    await _add_role(uid, "credit.specialist")
    cookie = await _sign_in_staff(backend, okta, email)
    async with _client(app_with_db_sessions, cookie) as client:
        assert not (await _call(client, *STAFF_ROUTE)).refused_by_the_interceptor
        await _remove_role(uid, "onboarding.team_lead")  # case.view_cross_team goes with it
        refused = await _call(client, *STAFF_ROUTE)
        assert refused.status == 403 and refused.reasons == ("missing_permission",)
        # The role that is left still works: same session, no new sign-in.
        kept = await _call(client, "GET", "/requirements/config?archetype=gpo")
        assert kept.status == 200


@pytest.mark.asyncio
async def test_a_staff_member_who_lost_every_role_has_no_permission_left(
    app_with_db_sessions: FastAPI,
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
) -> None:
    await _load_matrix()
    email = "gone@mck.test"
    uid = await _user(email=email, role="onboarding.team_lead")
    cookie = await _sign_in_staff(backend, okta, email)
    await _remove_role(uid, "onboarding.team_lead")
    async with _client(app_with_db_sessions, cookie) as client:
        for method, path in (STAFF_ROUTE, REVIEWER_ROUTE, ("GET", "/requirements/config")):
            outcome = await _call(client, method, path)
            # The session is still live and the person still has a row, so they resolve as an
            # external caller with no permission: the interceptor refuses (403 missing_permission).
            assert outcome.status == 403, (method, path, outcome)
            assert outcome.reasons == ("missing_permission",), (method, path, outcome)


async def _add_role(user_uid: str, role: str) -> None:
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                "SELECT :u, g.uid, '00000000-0000-0000-0000-000000010000' "
                "FROM onboard.auth_group g WHERE g.group_name = :g"
            ),
            {"u": user_uid, "g": role},
        )


async def _remove_role(user_uid: str, role: str) -> None:
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                "DELETE FROM onboard.user_group WHERE user_uid = :u AND group_uid = "
                "(SELECT uid FROM onboard.auth_group WHERE group_name = :g)"
            ),
            {"u": user_uid, "g": role},
        )


# ── a customer never reaches a staff route, whatever the session mode ────────────────────────


@pytest.mark.asyncio
async def test_customer_cannot_call_staff_route_in_any_session_mode(
    app_with_db_sessions: FastAPI,
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
    mock_jwt_secret: str,
) -> None:
    await _load_matrix()
    email = "dr.patel@clinic.test"
    await _user(email=email, user_type="external", uid="00u-patel", primary=True)

    # 1. A database session (SESSION_BACKEND=db).
    db_cookie = await _sign_in_customer(backend, okta, "00u-patel", email)
    # 2. The in-process login (SESSION_BACKEND=memory, local development).
    memory_app = create_app()
    memory_state = memory_app.state.session_login
    memory_state.settings = replace(_settings(), cookie_name=COOKIE, web_origin=ORIGIN)
    now = time.time()
    memory_cookie = memory_state.store.create(
        Session(
            sub="00u-patel",
            email=email,
            groups=["onboarding:user"],
            access_token="at",
            refresh_token=None,
            access_expires_at=now + 3600,
            created_at=now,
            last_seen_at=now,
            idp_user_id="00u-patel",
        )
    )
    # 3. A mock-mode Bearer token, and 4. one that claims the staff group.
    bearer = _mock_bearer(mock_jwt_secret, email, ["onboarding:user"], uid="00u-patel")
    claims_staff = _mock_bearer(mock_jwt_secret, email, ["onboarding:admin"], uid="00u-patel")

    modes: list[tuple[str, httpx.AsyncClient]] = [
        ("db session", _client(app_with_db_sessions, db_cookie)),
        ("memory session", _client(memory_app, memory_cookie)),
        ("mock bearer", _client(create_app())),
        ("mock bearer claiming staff", _client(create_app())),
    ]
    headers = {"mock bearer": bearer, "mock bearer claiming staff": claims_staff}
    for mode, client in modes:
        async with client:
            client.headers.update(headers.get(mode, {}))
            # The customer is signed in and reaches their own wizard routes...
            own = await _call(client, "GET", "/requirements/config?archetype=gpo")
            if mode != "mock bearer claiming staff":
                assert own.status == 200, (mode, own)
            # ...but no staff route.
            for method, path in (STAFF_ROUTE, REVIEWER_ROUTE):
                outcome = await _call(client, method, path)
                assert outcome.refused_by_the_interceptor, (mode, method, path, outcome)


# ── mock mode / Bearer: an existing onboard.user row, or a 403 ───────────────────────────────


@pytest.mark.asyncio
async def test_mock_user_without_db_row_is_403(db: None, mock_jwt_secret: str) -> None:  # noqa: F811
    await _load_matrix()
    await _user(email="someone.else@clinic.test", user_type="external", uid="00u-else")
    headers = _mock_bearer(mock_jwt_secret, "nobody@clinic.test", ["onboarding:user"])
    async with _client(create_app()) as client:
        client.headers.update(headers)
        for method, path in (
            ("GET", "/requirements/config?archetype=gpo"),  # @requires_any
            ("POST", "/onboarding/save"),  # @requires
            ("GET", "/me"),  # @authenticated: still needs the row
        ):
            outcome = await _call(client, method, path)
            assert outcome.status == 403, (method, path, outcome)
            assert outcome.reasons == ("no_user_row",), (method, path, outcome)


@pytest.mark.asyncio
async def test_mock_user_with_linked_row_is_allowed(db: None, mock_jwt_secret: str) -> None:  # noqa: F811
    await _load_matrix()
    await _user(email="dr.patel@clinic.test", user_type="external", uid="00u-patel")
    await _user(email="lead@mck.test", role="onboarding.team_lead")
    customer = _mock_bearer(
        mock_jwt_secret, "Dr.Patel@clinic.test", ["onboarding:user"], uid="00u-patel"
    )
    staff = _mock_bearer(mock_jwt_secret, "lead@mck.test", ["onboarding:admin"])
    async with _client(create_app()) as client:
        wizard = await client.get("/requirements/config?archetype=gpo", headers=customer)
        assert wizard.status_code == 200  # the email matches whatever its case
        cases = await _call_with(client, STAFF_ROUTE, staff)
        assert not cases.refused_by_the_interceptor and cases.status != 401
        # The customer row grants the wizard only.
        refused = await _call_with(client, STAFF_ROUTE, customer)
        assert refused.reasons == ("missing_permission",)


@pytest.mark.asyncio
async def test_a_token_from_another_okta_account_with_the_same_email_is_403(
    db: None,  # noqa: F811
    mock_jwt_secret: str,
) -> None:
    """A customer row linked to one Okta account is not matched by a token from another account
    that carries the same address (the cookie sign-in refuses it the same way)."""
    await _load_matrix()
    await _user(email="dr.patel@clinic.test", user_type="external", uid="00u-patel")
    elsewhere = ("Dr.Patel@clinic.test", ["onboarding:user"])
    async with _client(create_app()) as client:
        for headers in (
            _mock_bearer(mock_jwt_secret, *elsewhere, uid="00u-someone-else"),
            _mock_bearer(mock_jwt_secret, *elsewhere),  # a token with no Okta id at all
        ):
            outcome = await _call_with(
                client, ("GET", "/requirements/config?archetype=gpo"), headers
            )
            assert outcome.status == 403 and outcome.reasons == ("no_user_row",), outcome
        own = _mock_bearer(mock_jwt_secret, *elsewhere, uid="00u-patel")
        assert (
            await client.get("/requirements/config?archetype=gpo", headers=own)
        ).status_code == 200


@pytest.mark.asyncio
async def test_a_row_not_yet_linked_to_okta_matches_by_email(
    db: None,  # noqa: F811
    mock_jwt_secret: str,
) -> None:
    """An invited customer with no Okta id yet is found by email, as at a first sign-in."""
    await _load_matrix()
    await _user(email="new.hire@clinic.test", user_type="external", uid=None)
    headers = _mock_bearer(
        mock_jwt_secret, "new.hire@clinic.test", ["onboarding:user"], uid="00u-n"
    )
    async with _client(create_app()) as client:
        assert (
            await client.get("/requirements/config?archetype=gpo", headers=headers)
        ).status_code == 200


@pytest.mark.asyncio
async def test_a_mock_user_whose_row_is_not_active_is_403(db: None, mock_jwt_secret: str) -> None:  # noqa: F811
    await _load_matrix()
    for status, email in (("invited", "invited@clinic.test"), ("disabled", "off@clinic.test")):
        await _user(email=email, user_type="external", uid=f"00u-{status}", status=status)
        headers = _mock_bearer(mock_jwt_secret, email, ["onboarding:user"])
        async with _client(create_app()) as client:
            client.headers.update(headers)
            outcome = await _call(client, "GET", "/requirements/config?archetype=gpo")
        assert outcome.status == 403 and outcome.reasons == ("no_user_row",), status


@pytest.mark.asyncio
async def test_a_mock_lookup_never_creates_a_row(db: None, mock_jwt_secret: str) -> None:  # noqa: F811
    async def users() -> int:
        async with get_engine().connect() as conn:
            return int((await conn.execute(text('SELECT count(*) FROM onboard."user"'))).scalar())

    before = await users()
    headers = _mock_bearer(mock_jwt_secret, "new.person@clinic.test", ["onboarding:user"])
    async with _client(create_app()) as client:
        assert (await client.get("/me", headers=headers)).status_code == 403
    assert await users() == before


async def _call_with(
    client: httpx.AsyncClient, call: tuple[str, str], headers: dict[str, str]
) -> Outcome:
    with capture_logs() as logs:
        kwargs: dict[str, Any] = {"json": {}} if call[0] == "POST" else {}
        response = await client.request(call[0], call[1], headers=headers, **kwargs)
    reasons = tuple(str(e.get("reason")) for e in logs if e["event"] == "access_denied")
    return Outcome(response.status_code, reasons)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", sorted(r for r in ROLES if not ROLES[r]))
async def test_a_role_with_no_permission_gets_no_session(
    app_with_db_sessions: FastAPI,
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
    role: str,
) -> None:
    await _load_matrix()
    email = f"{role}@mck.test"
    await _user(email=email, role=role)
    with pytest.raises(LoginRefused, match=REFUSED_NO_ROLE):
        await _sign_in_staff(backend, okta, email)
