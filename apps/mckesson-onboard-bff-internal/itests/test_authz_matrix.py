"""Every role of the permission matrix against every route of the staff BFF (MPL-351).

On PostgreSQL.

The real app, the real interceptor and the real reads: the matrix (`mckesson_db.permission_matrix`)
is loaded into the database, one staff member per role signs in through the database session
backend (a fake Okta), and each route must allow them exactly when their role holds the codes the
route declares, and refuse them (403) otherwise. Also: the declarations of the real routes, a role
removed between two calls with one session, a staff member who lost every role, one
`backend.authenticate` per request, one `access_denied` line and the 403 envelope per refusal,
and a disabled, unknown or non-staff caller.

Skipped unless TEST_DATABASE_URL is set (see conftest.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from app.main import create_app
from auth_core.session_login import InMemorySessionStore, TokenSet
from auth_core.session_login.backend import REFUSED_NO_ROLE, LoginRefused
from authz_core import declaration_of
from authz_core.audit import _entries
from fastapi import FastAPI
from mckesson_db.permission_matrix import ROLES
from session_login.backend import SessionCoreBackend
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from structlog.testing import capture_logs
from testing.db_fixtures import (
    EMAIL,
    FakeOkta,
    _exec,
    _user,
    add_role,
    client_for,
    load_matrix,
    remove_role,
    sign_in_staff,
)
from testing.support import memory_session, settings

ADMIN_ROUTE = ("GET", "/api/admin/settings")  # @requires("roles.manage")
ADMIN_PERMISSION = "roles.manage"
DISABLE = "UPDATE onboard.\"user\" SET status = 'disabled' WHERE uid = :u"


# ── the routes ───────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Call:
    method: str
    path: str  # parameters filled in, to call
    template: str
    kind: str
    codes: tuple[str, ...]


def _calls(app: FastAPI, *, with_public: bool = False) -> list[Call]:
    """Every (method, route) of the real app, its parameters filled in."""
    found: list[Call] = []
    for entry in _entries(app.routes):
        if entry.api is None:
            continue
        declaration = declaration_of(entry.api.endpoint)
        assert declaration is not None, entry.path  # every route declares something
        if declaration.kind == "public" and not with_public:
            continue
        path = re.sub(r"\{[^}]+\}", "x", entry.path)
        for method in sorted(entry.api.methods):
            found.append(Call(method, path, entry.path, declaration.kind, declaration.codes))
    return found


def _allowed(call: Call, held: frozenset[str]) -> bool:
    if call.kind == "authenticated":
        return True
    if call.kind == "all":
        return set(call.codes) <= held
    return bool(held & set(call.codes))


def test_every_staff_route_is_declared() -> None:
    """The decorators of the real routes, written out: a route someone adds must be added here on
    purpose (and `assert_routes_declared` already stopped the start if it declared nothing)."""
    app = create_app()
    declared = {(c.template, c.method): (c.kind, c.codes) for c in _calls(app, with_public=True)}
    public = ("public", ())
    admin = ("all", (ADMIN_PERMISSION,))
    view = ("any", ("queue.view_own", "queue.view_team", "case.view_cross_team"))
    act = (
        "any",
        ("document.review", "signoff.business_unit", "task.reassign", "validation.override"),
    )
    retry = ("any", ("task.reassign", "validation.override"))
    expected: dict[tuple[str, str], tuple[str, tuple[str, ...]]] = {
        ("/health", "GET"): public,
        ("/me/access", "GET"): ("authenticated", ()),
        ("/api/access", "GET"): ("authenticated", ()),
        ("/api/admin/settings", "GET"): admin,
    }
    expected[("/workflow/tasks", "GET")] = view
    expected[("/workflow/onboardings/{onboarding_id}/milestones", "GET")] = view
    expected[("/workflow/tasks/{task_id}/approve", "POST")] = act
    expected[("/workflow/outbox/{action_id}/retry", "POST")] = retry
    expected[("/workflow/tasks/{task_id}/assign", "POST")] = ("all", ("task.reassign",))
    expected[("/workflow/cases/{case_id}/view", "GET")] = view
    expected[("/workflow/cases/{case_id}/actions", "POST")] = (
        "any",
        (*act[1], "case.hold", "case.cancel"),
    )
    manage = admin
    expected[("/workflow/case-views", "GET")] = manage
    expected[("/workflow/case-views/{code}", "GET")] = manage
    expected[("/workflow/case-views/{code}/draft", "PUT")] = manage
    expected[("/workflow/case-views/{code}/publish", "POST")] = manage
    for method in ("DELETE", "GET", "PATCH", "POST", "PUT"):
        expected[("/workflow/configurator/{path:path}", method)] = ("all", ("configurator.access",))
    for method in ("DELETE", "GET", "PATCH", "POST", "PUT"):
        expected[("/api/admin/access/{path:path}", method)] = admin
    # The onboarding settings (case-service): every route is for a configurator, and nothing else.
    configurator = ("all", ("configurator.access",))
    for template, methods in (
        ("/api/onboarding-settings", ("GET", "PATCH", "PUT")),
        ("/api/onboarding-settings/current", ("GET",)),
        ("/api/onboarding-settings/history", ("GET",)),
        ("/api/onboarding-settings/versions/{version_no}", ("GET",)),
        ("/api/onboarding-settings/held/{version_no}/release", ("POST",)),
        ("/api/onboarding-settings/held/{version_no}/reject", ("POST",)),
        ("/api/onboarding-settings/rejection-reasons", ("GET", "POST")),
        ("/api/onboarding-settings/rejection-reasons/{scope}/{code_key}", ("PATCH",)),
        ("/api/onboarding-settings/core-data-fields", ("GET",)),
        ("/api/onboarding-settings/core-data-fields/{field_key}", ("PATCH",)),
        ("/api/onboarding-settings/workflow-versions", ("GET",)),
    ):
        for method in methods:
            expected[(template, method)] = configurator
    # The Command Center queue: its own cases for every role with a dashboard; assigning an owner
    # is a reassignment (the role rules in app.routes.queue then decide which role may act).
    view_queue = ("all", ("queue.view_own",))
    expected[("/api/queue", "GET")] = view_queue
    expected[("/api/notifications", "GET")] = view_queue
    expected[("/api/notifications/read", "POST")] = view_queue
    expected[("/api/me/view", "PUT")] = view_queue
    expected[("/api/cases/{case_id}", "GET")] = view_queue
    # "Start onboarding" needs its own code as well.
    expected[("/api/cases/{case_id}/release", "POST")] = (
        "all",
        ("queue.view_own", "case.release"),
    )
    expected[("/api/cases/{case_id}/assign", "POST")] = ("all", ("task.reassign",))
    # Case Details tasks: reading them is viewing the queue; answering one needs what the
    # runner's approve needs (the role rules in app.cases.tasks then decide which task).
    expected[("/api/cases/{case_id}/tasks", "GET")] = view_queue
    expected[("/api/cases/{case_id}/tasks/{task_id}/answer", "POST")] = act
    # Sales' review before the release: the same codes as the release itself.
    release = ("all", ("queue.view_own", "case.release"))
    expected[("/api/cases/{case_id}/release-review/issues/{issue_id}", "POST")] = release
    expected[("/api/cases/{case_id}/release-review/config/{key}", "POST")] = release
    for path in ("/auth/login", "/auth/callback", "/auth/session", "/auth/me"):
        expected[(path, "GET")] = public
    expected[("/auth/logout", "POST")] = public
    expected[("/auth/session/extend", "POST")] = public
    assert declared == expected


# ── every role, every route ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Outcome:
    status: int
    reasons: tuple[str, ...]

    @property
    def refused_by_the_interceptor(self) -> bool:
        return self.status == 403 and bool(
            {"missing_permission", "no_user_row", "not_staff", "user_disabled"} & set(self.reasons)
        )


async def _call(client: httpx.AsyncClient, method: str, path: str) -> Outcome:
    with capture_logs() as logs:
        kwargs: dict[str, Any] = {"json": {}} if method in ("POST", "PUT", "PATCH") else {}
        response = await client.request(method, path, **kwargs)
    reasons = tuple(str(e.get("reason")) for e in logs if e["event"] == "access_denied")
    return Outcome(response.status_code, reasons)


async def _mismatches(app: FastAPI, cookie: str, held: frozenset[str]) -> list[str]:
    """Every route where the outcome is not "allowed iff the codes held satisfy the declaration"."""
    wrong: list[str] = []
    async with client_for(app, cookie) as client:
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


STAFF_ROLES = sorted(r for r in ROLES if r not in ("primary", "secondary"))
# A role that holds no permission gets no session at all (deny by default). No real role is like
# that now, so the test uses one of its own.
NO_PERMISSION_ROLE = "test.no_permission"


@pytest.mark.parametrize("role", STAFF_ROLES)
async def test_role_matrix_every_role_every_staff_route(
    db_app: FastAPI,
    staff_backend: SessionCoreBackend,
    okta: FakeOkta,
    engine: AsyncEngine,
    role: str,
) -> None:
    await load_matrix(engine)
    email = f"{role}@mck.test"
    await _user(email=email, role=role)
    cookie = await sign_in_staff(staff_backend, okta, email)
    assert await _mismatches(db_app, cookie, ROLES[role]) == []


async def test_a_role_with_no_permission_gets_no_session(
    db_app: FastAPI,
    staff_backend: SessionCoreBackend,
    okta: FakeOkta,
    engine: AsyncEngine,
) -> None:
    await load_matrix(engine, {NO_PERMISSION_ROLE: frozenset()})
    email = f"{NO_PERMISSION_ROLE}@mck.test"
    await _user(email=email, role=NO_PERMISSION_ROLE)
    with pytest.raises(LoginRefused, match=REFUSED_NO_ROLE):
        await sign_in_staff(staff_backend, okta, email)


async def test_the_matrix_decides_both_ways_for_the_admin_routes(
    db_app: FastAPI,
    staff_backend: SessionCoreBackend,
    okta: FakeOkta,
    engine: AsyncEngine,
) -> None:
    """The role loop above would pass trivially if no role held `roles.manage` or all did."""
    await load_matrix(engine)
    holders = [r for r in STAFF_ROLES if ADMIN_PERMISSION in ROLES[r]]
    assert holders and len(holders) < len(STAFF_ROLES)
    for role in (holders[0], next(r for r in STAFF_ROLES if r not in holders)):
        await _user(email=f"{role}@mck.test", role=role)
        cookie = await sign_in_staff(staff_backend, okta, f"{role}@mck.test")
        async with client_for(db_app, cookie) as client:
            outcome = await _call(client, *ADMIN_ROUTE)
        assert (outcome.status == 200) == (role in holders), (role, outcome)


# ── a role removed, a role lost ──────────────────────────────────────────────────────────────


async def test_role_removed_between_calls_is_refused_at_once(
    db_app: FastAPI,
    staff_backend: SessionCoreBackend,
    okta: FakeOkta,
    engine: AsyncEngine,
) -> None:
    """The permission check reads the database on every call: no token or session carries it."""
    await load_matrix(engine)
    uid = await _user(email=EMAIL, role="portal.admin")
    await add_role(engine, uid, "credit.specialist")
    cookie = await sign_in_staff(staff_backend, okta, EMAIL)
    async with client_for(db_app, cookie) as client:
        assert (await _call(client, *ADMIN_ROUTE)).status == 200
        await remove_role(engine, uid, "portal.admin")  # roles.manage goes with it
        refused = await _call(client, *ADMIN_ROUTE)
        assert refused.status == 403 and refused.reasons == ("missing_permission",)
        # The role that is left still works: same session, no new sign-in.
        assert (await client.get("/api/access")).json()["status"] == "granted"
        # And a role given back works on the very next call.
        await add_role(engine, uid, "portal.admin")
        assert (await _call(client, *ADMIN_ROUTE)).status == 200


async def test_a_failing_staff_access_read_is_a_503_not_a_500_and_not_an_allow(
    db_app: FastAPI,
    staff_backend: SessionCoreBackend,
    okta: FakeOkta,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`/api/access` reads the roles after the interceptor: that read fails closed like the rest."""
    from app import deps

    await load_matrix(engine)
    await _user(email=EMAIL, role="portal.admin")
    cookie = await sign_in_staff(staff_backend, okta, EMAIL)

    async def broken(*_args: object, **_kwargs: object) -> object:
        raise ConnectionError("the database went away")

    monkeypatch.setattr(deps, "load_staff_access", broken)
    async with client_for(db_app, cookie) as client:
        with capture_logs() as logs:
            response = await client.get("/api/access")
    assert response.status_code == 503, response.text
    assert [e for e in logs if e["event"] == "staff_access_lookup_failed"], logs
    assert "permissions" not in response.text


async def test_a_staff_member_who_lost_every_role_is_not_treated_as_having_permissions(
    db_app: FastAPI,
    staff_backend: SessionCoreBackend,
    okta: FakeOkta,
    engine: AsyncEngine,
) -> None:
    await load_matrix(engine)
    uid = await _user(email=EMAIL, role="portal.admin")
    cookie = await sign_in_staff(staff_backend, okta, EMAIL)
    await remove_role(engine, uid, "portal.admin")
    async with client_for(db_app, cookie) as client:
        for call in _calls(db_app):
            if call.kind == "authenticated":
                continue
            outcome = await _call(client, call.method, call.path)
            assert outcome.status == 403 and outcome.reasons == ("missing_permission",), call
        # They are still signed in: the screen for a role that no longer gives access works.
        access = (await client.get("/api/access")).json()
        assert access["status"] == "role_pending" and access["roles"] == []
        assert access["groups"] == [] and access["permissions"] == []
        mine = (await client.get("/me/access")).json()
        assert mine["groups"] == [] and mine["permissions"] == []


# ── one authenticate per request ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("path", ["/api/access", "/me/access", "/api/admin/settings"])
async def test_no_second_authenticate_per_request(
    db_app: FastAPI,
    staff_backend: SessionCoreBackend,
    okta: FakeOkta,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    await load_matrix(engine)
    await _user(email=EMAIL, role="portal.admin")
    cookie = await sign_in_staff(staff_backend, okta, EMAIL)
    real = staff_backend.authenticate
    seen: list[str] = []

    async def counting(value: str) -> Any:
        seen.append(value)
        return await real(value)

    monkeypatch.setattr(staff_backend, "authenticate", counting)
    async with client_for(db_app, cookie) as client:
        assert (await client.get(path)).status_code == 200
    assert len(seen) == 1  # the interceptor's, and the handler reuses its answer


# ── every refusal: the envelope and exactly one log line ─────────────────────────────────────


@pytest.mark.parametrize("scenario", ["lost_role", "customer_session", "unknown_memory_staff"])
async def test_access_denied_envelope_and_single_log_line(
    db_app: FastAPI,
    staff_backend: SessionCoreBackend,
    customer_backend: SessionCoreBackend,
    okta: FakeOkta,
    engine: AsyncEngine,
    scenario: str,
) -> None:
    await load_matrix(engine)
    if scenario == "lost_role":
        uid = await _user(email=EMAIL, role="portal.admin")
        cookie = await sign_in_staff(staff_backend, okta, EMAIL)
        await remove_role(engine, uid, "portal.admin")
        client, reason = client_for(db_app, cookie), "missing_permission"
    elif scenario == "customer_session":
        # A customer with a live session (their own BFF issued it) presents it at the staff BFF.
        await _user(email="c@clinic.test", user_type="external", uid="00u-c")
        cookie = await customer_backend.login(
            {"sub": "00u-c", "uid": "00u-c", "email": "c@clinic.test"},
            TokenSet(
                access_token=okta.access_token(uid="00u-c", email="c@clinic.test", groups=[]),
                id_token="",
                refresh_token="rt-1",
            ),
        )
        client, reason = client_for(db_app, cookie), "not_staff"
    else:
        # An in-memory session whose email matches no row.
        store = InMemorySessionStore()
        memory_app = create_app(settings=settings(), store=store)
        client = client_for(memory_app, memory_session(store, "nobody@mckesson.example"))
        reason = "no_user_row"
    async with client:
        with capture_logs() as logs:
            response = await client.get(ADMIN_ROUTE[1])
    assert response.status_code == 403
    denied = [e for e in logs if e["event"] == "access_denied"]
    assert len(denied) == 1 and denied[0]["reason"] == reason  # exactly one line, with a reason
    body = response.json()
    assert body["error"]["code"] == "access_denied"
    assert body["error"]["reference"] == response.headers["x-request-id"]  # the one to quote
    assert "detail" in body  # the staff screens branch on it
    assert "mckesson.example" not in str(logs) and "clinic.test" not in str(logs)  # no email


# ── disabled staff ───────────────────────────────────────────────────────────────────────────


async def test_disabled_staff_member_with_a_live_session_is_refused(
    db_app: FastAPI,
    staff_backend: SessionCoreBackend,
    okta: FakeOkta,
    engine: AsyncEngine,
) -> None:
    await load_matrix(engine)
    uid = await _user(email=EMAIL, role="portal.admin")
    cookie = await sign_in_staff(staff_backend, okta, EMAIL)
    async with client_for(db_app, cookie) as client:
        assert (await client.get("/api/access")).status_code == 200
        await _exec(DISABLE, u=uid)
        # session-core refuses a session whose user is no longer active, at once.
        assert (await client.get("/api/access")).status_code == 401
        assert (await client.get(ADMIN_ROUTE[1])).status_code == 401


async def test_disabled_in_memory_staff_member_is_refused(engine: AsyncEngine) -> None:
    await load_matrix(engine)
    uid = await _user(email=EMAIL, role="portal.admin")
    store = InMemorySessionStore()
    app = create_app(settings=settings(), store=store)
    async with client_for(app, memory_session(store, EMAIL)) as client:
        assert (await client.get(ADMIN_ROUTE[1])).status_code == 200
        await _exec(DISABLE, u=uid)
        with capture_logs() as logs:
            response = await client.get(ADMIN_ROUTE[1])
        assert response.status_code == 403
    assert [e["reason"] for e in logs if e["event"] == "access_denied"] == ["no_user_row"]


# ── the in-memory login (local only): an existing row, never a created one ───────────


async def _user_count(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        return int((await conn.execute(text('SELECT count(*) FROM onboard."user"'))).scalar_one())


async def test_in_memory_staff_resolve_to_their_existing_row_and_nothing_is_created(
    engine: AsyncEngine,
) -> None:
    await load_matrix(engine)
    await _user(email="admin@mckesson.example", role="portal.admin")
    await _user(email="pending.role@mckesson.example", role=None)
    store = InMemorySessionStore()
    app = create_app(settings=settings(), store=store)

    before = await _user_count(engine)
    async with client_for(app, memory_session(store, "admin@mckesson.example")) as client:
        access = (await client.get("/api/access")).json()
        assert access["status"] == "granted" and "admin" in access["roles"]
        assert (await client.get(ADMIN_ROUTE[1])).status_code == 200
    async with client_for(app, memory_session(store, "pending.role@mckesson.example")) as client:
        access = (await client.get("/api/access")).json()
        assert access["status"] == "role_pending" and access["roles"] == []
        assert (await client.get(ADMIN_ROUTE[1])).status_code == 403
    async with client_for(app, memory_session(store, "no.row@mckesson.example")) as client:
        assert (await client.get("/api/access")).status_code == 403
        assert (await client.get("/me/access")).status_code == 403
    assert await _user_count(engine) == before  # no row was created by any of the three


async def test_a_customer_row_with_the_same_email_is_not_a_staff_row(engine: AsyncEngine) -> None:
    await load_matrix(engine)
    await _user(email="shared@mckesson.example", user_type="external", uid="00u-s")
    store = InMemorySessionStore()
    app = create_app(settings=settings(), store=store)
    async with client_for(app, memory_session(store, "shared@mckesson.example")) as client:
        assert (await client.get("/api/access")).status_code == 403
