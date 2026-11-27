"""The route guard, on a small FastAPI app with a few dummy routes and a fake lookup."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Annotated

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from session_core.guard import (
    Caller,
    GuardConfigError,
    Lookup,
    ServiceGuard,
    assert_guarded,
    get_caller,
    public,
    requires,
    trusted_service,
)
from session_core.policy import SessionPolicy
from session_core.sessions import SessionView
from session_core.tokens import KeySet, ServiceTokenIssuer, ServiceTokenVerifier

AUDIENCE = "user-service"
SERVICE_SECRET = "the-shared-service-secret"


def service_secret_check(request: Request) -> None:
    """A stand-in for a service's own credential check: raises to refuse."""
    if request.headers.get("x-service-secret") != SERVICE_SECRET:
        raise HTTPException(status_code=401, detail="service credential required")


USER = uuid.uuid4()
SESSION = uuid.uuid4()
TENANT = uuid.uuid4()


def make_keys() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return private, public


class FakeLookup:
    def __init__(self) -> None:
        now = datetime.now(UTC)
        self.sessions: dict[uuid.UUID, SessionView] = {
            SESSION: SessionView(
                uid=SESSION,
                user_uid=USER,
                user_type="internal",
                user_status="active",
                idp_issuer="https://idp.example.test",
                expires_at=now + timedelta(hours=1),
                last_seen_at=now,
                role_refreshed_at=now,
            )
        }
        self.codes: dict[uuid.UUID, set[str]] = {USER: {"case.view"}}
        # The tenants the user belongs to now (active ones), read on every call for an external user.
        self.tenants: dict[uuid.UUID, set[uuid.UUID]] = {USER: {TENANT}}
        self.broken = False
        self.broken_codes = False
        self.delay = 0.0
        self.calls = 0

    async def session(self, session_uid: uuid.UUID) -> SessionView | None:
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.broken:
            raise ConnectionError("password=hunter2 host=db")
        return self.sessions.get(session_uid)

    async def permission_codes(self, user_uid: uuid.UUID, user_type: str) -> set[str]:
        if self.broken_codes:
            raise ConnectionError("password=hunter2 host=db")
        return set(self.codes.get(user_uid, set()))

    async def tenant_uids(self, user_uid: uuid.UUID) -> frozenset[uuid.UUID]:
        return frozenset(self.tenants.get(user_uid, set()))


class Rig:
    def __init__(self, timeout: float = 3.0) -> None:
        private_pem, public_pem = make_keys()
        self.policy = SessionPolicy.from_env({})
        self.issuer = ServiceTokenIssuer(
            KeySet.from_pem(private_pem, "k1"), "bff-internal", self.policy
        )
        self.lookup = FakeLookup()
        lookup = self.lookup

        @asynccontextmanager
        async def provide() -> AsyncIterator[Lookup]:
            yield lookup

        guard = ServiceGuard(
            ServiceTokenVerifier({"k1": public_pem}, "bff-internal", AUDIENCE),
            provide,
            self.policy,
            lookup_timeout=timeout,
            trusted_service_check=service_secret_check,
        )
        self.guard = guard
        app = FastAPI(dependencies=[Depends(guard)])
        router = APIRouter()

        @router.get("/open")
        @public
        async def open_route() -> dict[str, str]:
            return {"ok": "open"}

        @router.get("/cases")
        @requires("case.view")
        async def list_cases() -> dict[str, str]:
            return {"ok": "cases"}

        @requires("case.view")  # above the route decorator: the order must not matter
        @router.get("/ordered")
        async def ordered() -> dict[str, str]:
            return {"ok": "ordered"}

        @router.post("/cases")
        @requires("case.edit")
        async def edit_case() -> dict[str, str]:
            return {"ok": "edited"}

        @router.get("/admin")
        @requires("case.view", "case.admin")
        async def admin() -> dict[str, str]:
            return {"ok": "admin"}

        @router.get("/internal")
        @trusted_service
        async def internal() -> dict[str, str]:
            return {"ok": "internal"}

        @router.get("/forgotten")
        async def forgotten() -> dict[str, str]:
            return {"ok": "should never be reached"}

        @router.get("/me")
        @requires("case.view")
        async def me(caller: Annotated[Caller, Depends(get_caller)]) -> dict[str, object]:
            return {
                "user": str(caller.user_uid),
                "tenants": sorted(str(t) for t in caller.tenant_uids),
                "permissions": sorted(caller.permissions),
            }

        app.include_router(router)
        self.app = app
        self.client = TestClient(app, raise_server_exceptions=False)

    def token(self, **overrides: object) -> str:
        params: dict[str, object] = {
            "user_uid": USER,
            "session_uid": SESSION,
            "audience": AUDIENCE,
            "tenant_uids": (TENANT,),
        }
        params.update(overrides)
        return self.issuer.mint(**params)  # type: ignore[arg-type]

    def get(self, path: str, token: str | None = None, method: str = "GET") -> int:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.request(method, path, headers=headers).status_code


@pytest.fixture
def rig() -> Rig:
    return Rig()


def test_a_public_route_needs_nothing(rig: Rig) -> None:
    assert rig.get("/open") == 200
    assert rig.lookup.calls == 0


def test_a_route_without_a_declaration_is_refused_even_with_a_good_token(rig: Rig) -> None:
    assert rig.get("/forgotten", rig.token()) == 403
    assert rig.get("/forgotten") == 403


def test_a_missing_or_malformed_token_is_unauthorized(rig: Rig) -> None:
    assert rig.get("/cases") == 401
    assert rig.client.get("/cases", headers={"Authorization": "Basic abc"}).status_code == 401
    assert rig.client.get("/cases", headers={"Authorization": "Bearer "}).status_code == 401
    assert rig.get("/cases", "not.a.jwt") == 401


def test_a_valid_token_with_the_permission_gets_in(rig: Rig) -> None:
    assert rig.get("/cases", rig.token()) == 200


def test_a_missing_permission_is_forbidden(rig: Rig) -> None:
    assert rig.get("/cases", rig.token(), method="POST") == 403


def test_every_required_code_is_needed(rig: Rig) -> None:
    assert rig.get("/admin", rig.token()) == 403
    rig.lookup.codes[USER].add("case.admin")
    assert rig.get("/admin", rig.token()) == 200


def test_a_token_for_another_service_is_refused(rig: Rig) -> None:
    assert rig.get("/cases", rig.token(audience="billing-service")) == 401


def test_an_expired_token_is_refused(rig: Rig) -> None:
    old = datetime.now(UTC) - timedelta(hours=1)
    assert rig.get("/cases", rig.token(now=old)) == 401


def test_a_token_signed_by_another_key_is_refused(rig: Rig) -> None:
    other = ServiceTokenIssuer(KeySet.from_pem(make_keys()[0], "k1"), "bff-internal", rig.policy)
    forged = other.mint(USER, SESSION, AUDIENCE, (TENANT,))
    assert rig.get("/cases", forged) == 401


def test_an_unknown_session_is_unauthorized(rig: Rig) -> None:
    assert rig.get("/cases", rig.token(session_uid=uuid.uuid4())) == 401


def test_a_token_whose_user_is_not_the_sessions_user_is_refused(rig: Rig) -> None:
    other = uuid.uuid4()
    rig.lookup.codes[other] = {"case.view"}
    assert rig.get("/cases", rig.token(user_uid=other)) == 401


def test_an_ended_session_is_unauthorized(rig: Rig) -> None:
    del rig.lookup.sessions[SESSION]
    assert rig.get("/cases", rig.token()) == 401


def test_an_expired_session_is_unauthorized(rig: Rig) -> None:
    rig.lookup.sessions[SESSION] = replace(
        rig.lookup.sessions[SESSION], expires_at=datetime.now(UTC) - timedelta(seconds=1)
    )
    assert rig.get("/cases", rig.token()) == 401


def test_an_idle_session_is_unauthorized(rig: Rig) -> None:
    rig.lookup.sessions[SESSION] = replace(
        rig.lookup.sessions[SESSION], last_seen_at=datetime.now(UTC) - rig.policy.idle_timeout * 2
    )
    assert rig.get("/cases", rig.token()) == 401


def test_a_user_who_is_no_longer_active_is_unauthorized(rig: Rig) -> None:
    rig.lookup.sessions[SESSION] = replace(rig.lookup.sessions[SESSION], user_status="disabled")
    assert rig.get("/cases", rig.token()) == 401


def test_a_removed_permission_stops_working_on_the_next_call(rig: Rig) -> None:
    token = rig.token()
    assert rig.get("/cases", token) == 200
    rig.lookup.codes[USER] = set()
    assert rig.get("/cases", token) == 403


def test_the_store_failing_is_a_503_and_leaks_nothing(rig: Rig) -> None:
    rig.lookup.broken = True
    response = rig.client.get("/cases", headers={"Authorization": f"Bearer {rig.token()}"})
    assert response.status_code == 503
    assert "hunter2" not in response.text


def test_an_anonymous_caller_learns_nothing_about_the_store(rig: Rig) -> None:
    rig.lookup.broken = True
    assert rig.get("/cases") == 401


def test_the_handler_sees_the_verified_caller(rig: Rig) -> None:
    body = rig.client.get("/me", headers={"Authorization": f"Bearer {rig.token()}"}).json()
    assert body == {"user": str(USER), "tenants": [str(TENANT)], "permissions": ["case.view"]}


def test_unknown_paths_are_404_and_do_not_reach_the_store(rig: Rig) -> None:
    assert rig.get("/nope", rig.token()) == 404
    assert rig.lookup.calls == 0


def test_declaring_nothing_or_both_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        requires()
    with pytest.raises(ValueError):
        requires("")

    @public
    def open_one() -> None: ...

    with pytest.raises(ValueError):
        requires("a")(open_one)

    @requires("a")
    def closed_one() -> None: ...

    with pytest.raises(ValueError):
        public(closed_one)


# --- review findings: what the guard must not let through ----------------------------------------


def test_the_order_of_the_decorators_does_not_matter(rig: Rig) -> None:
    assert rig.get("/ordered", rig.token()) == 200
    assert rig.get("/ordered") == 401


def test_head_and_options_do_not_get_past_the_guard(rig: Rig) -> None:
    assert rig.client.head("/cases").status_code in (401, 405)
    assert rig.client.options("/cases").status_code in (401, 405)
    assert (
        rig.client.head("/cases", headers={"Authorization": f"Bearer {rig.token()}"}).status_code
        != 200
    )


def test_the_scheme_is_case_insensitive_and_extra_spaces_are_tolerated(rig: Rig) -> None:
    token = rig.token()
    assert rig.client.get("/cases", headers={"Authorization": f"bearer {token}"}).status_code == 200
    assert (
        rig.client.get("/cases", headers={"Authorization": f"Bearer   {token}"}).status_code == 200
    )
    assert rig.client.get("/cases", headers={"Authorization": f"Token {token}"}).status_code == 401


def test_a_hanging_lookup_is_a_503_not_a_hang() -> None:
    slow = Rig(timeout=0.05)
    slow.lookup.delay = 1.0
    assert slow.get("/cases", slow.token()) == 503


def test_permissions_failing_after_the_session_loaded_is_a_503(rig: Rig) -> None:
    rig.lookup.broken_codes = True
    response = rig.client.get("/cases", headers={"Authorization": f"Bearer {rig.token()}"})
    assert response.status_code == 503
    assert "hunter2" not in response.text


def test_an_external_user_with_no_tenant_in_the_token_is_refused(rig: Rig) -> None:
    rig.lookup.sessions[SESSION] = replace(rig.lookup.sessions[SESSION], user_type="external")
    assert rig.get("/cases", rig.token(tenant_uids=())) == 403
    assert rig.get("/cases", rig.token()) == 200


OTHER_TENANT = uuid.UUID("00000000-0000-4000-8000-0000000000c3")


def _external(rig: Rig) -> None:
    rig.lookup.sessions[SESSION] = replace(rig.lookup.sessions[SESSION], user_type="external")


def test_a_tenant_removed_after_the_token_was_minted_stops_working_at_once(rig: Rig) -> None:
    _external(rig)
    token = rig.token(tenant_uids=(TENANT, OTHER_TENANT))  # minted while the user had both
    rig.lookup.tenants[USER] = {TENANT, OTHER_TENANT}
    body = rig.client.get("/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert body["tenants"] == sorted([str(TENANT), str(OTHER_TENANT)])

    rig.lookup.tenants[USER] = {
        OTHER_TENANT
    }  # an admin removes the user from TENANT (or disables it)
    body = rig.client.get("/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert body["tenants"] == [str(OTHER_TENANT)]  # the token's list is narrowed, not trusted

    rig.lookup.tenants[USER] = set()  # nothing left
    assert rig.get("/cases", token) == 403


def test_a_tenant_the_token_does_not_name_is_never_added(rig: Rig) -> None:
    _external(rig)
    rig.lookup.tenants[USER] = {TENANT, OTHER_TENANT}  # the user has two now, the token names one
    body = rig.client.get(
        "/me", headers={"Authorization": f"Bearer {rig.token(tenant_uids=(TENANT,))}"}
    ).json()
    assert body["tenants"] == [str(TENANT)]


def test_a_call_without_a_matched_route_is_a_404_and_not_an_error_log(rig: Rig) -> None:
    """Defensive branch (an app-level dependency only runs for matched routes, so it is reached
    only if the guard is called without one): no ERROR alert, and a 404 rather than a 403."""
    from structlog.testing import capture_logs

    request = Request({"type": "http", "method": "GET", "path": "/nope", "headers": []})
    with capture_logs() as logs, pytest.raises(HTTPException) as caught:
        asyncio.run(rig.guard(request))

    assert caught.value.status_code == 404
    assert not [e for e in logs if e["log_level"] == "error"]
    assert [e["event"] for e in logs] == ["route_unmatched"]


def test_a_matched_route_with_no_declaration_is_still_an_error(rig: Rig) -> None:
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        assert rig.get("/forgotten", rig.token()) == 403
    assert [e["log_level"] for e in logs if e["event"] == "route_undeclared"] == ["error"]


def test_an_internal_user_does_not_need_a_tenant_list(rig: Rig) -> None:
    assert rig.get("/cases", rig.token(tenant_uids=())) == 200


def test_the_user_type_of_the_session_drives_the_permission_lookup(rig: Rig) -> None:
    seen: list[str] = []
    original = rig.lookup.permission_codes

    async def spy(user_uid: uuid.UUID, user_type: str) -> set[str]:
        seen.append(user_type)
        return await original(user_uid, user_type)

    rig.lookup.permission_codes = spy  # type: ignore[method-assign]
    rig.get("/cases", rig.token())
    assert seen == ["internal"]


def test_a_denial_logs_ids_and_a_reason_but_never_the_token(rig: Rig) -> None:
    token = rig.token(session_uid=uuid.uuid4())
    with capture_logs() as logs:
        rig.get("/cases", token)
    denied = [entry for entry in logs if entry["event"] == "access_denied"]
    assert len(denied) == 1
    assert denied[0]["reason"] == "unknown_session"
    assert "token_user_id" in denied[0] and "user_id" not in denied[0]
    assert token not in repr(logs)


def test_a_lookup_failure_logs_the_error_type_only(rig: Rig) -> None:
    rig.lookup.broken = True
    with capture_logs() as logs:
        rig.get("/cases", rig.token())
    failed = [entry for entry in logs if entry["event"] == "permission_lookup_failed"]
    assert failed and failed[0]["error"] == "ConnectionError"
    assert "hunter2" not in repr(logs)


# --- the guard must be installed on everything --------------------------------------------------


def test_a_clean_guarded_app_passes_the_startup_check(rig: Rig) -> None:
    assert_guarded(rig.app, docs_ok=True, allow_undeclared=True)


def test_an_app_without_the_guard_is_refused_at_startup() -> None:
    app = FastAPI()

    @app.get("/cases")
    @requires("case.view")
    async def cases() -> dict[str, str]:
        return {}

    with pytest.raises(GuardConfigError):
        assert_guarded(app, docs_ok=True, allow_undeclared=True)


def test_a_mounted_sub_app_is_refused_at_startup(rig: Rig, tmp_path: object) -> None:
    rig.app.mount("/static", StaticFiles(directory=str(tmp_path)))
    with pytest.raises(GuardConfigError):
        assert_guarded(rig.app, docs_ok=True, allow_undeclared=True)


def test_a_websocket_route_is_refused_at_startup(rig: Rig) -> None:
    @rig.app.websocket("/ws")
    async def socket(websocket: WebSocket) -> None:
        await websocket.close()

    with pytest.raises(GuardConfigError):
        assert_guarded(rig.app, docs_ok=True, allow_undeclared=True)


def test_an_undeclared_route_is_refused_at_startup(rig: Rig) -> None:
    # the "/forgotten" route of the rig has no declaration
    with pytest.raises(GuardConfigError):
        assert_guarded(rig.app, docs_ok=True)


def test_the_built_in_docs_routes_are_refused_unless_allowed() -> None:
    private_pem, public_pem = make_keys()
    del private_pem

    @asynccontextmanager
    async def provide() -> AsyncIterator[Lookup]:
        yield FakeLookup()

    guard = ServiceGuard(
        ServiceTokenVerifier({"k1": public_pem}, "bff-internal", AUDIENCE),
        provide,
        SessionPolicy.from_env({}),
    )
    app = FastAPI(dependencies=[Depends(guard)])

    @app.get("/cases")
    @requires("case.view")
    async def cases() -> dict[str, str]:
        return {}

    with pytest.raises(GuardConfigError):
        assert_guarded(app)  # /docs and /openapi.json are not behind the guard
    assert_guarded(app, docs_ok=True)


# --- trusted internal services ---------------------------------------------------------------------


def _internal(rig: Rig, path: str = "/internal", **headers: str) -> int:
    return rig.client.get(path, headers=headers).status_code


def test_a_trusted_service_route_needs_the_service_credential_and_no_user(rig: Rig) -> None:
    assert _internal(rig, **{"x-service-secret": SERVICE_SECRET}) == 200
    assert rig.lookup.calls == 0  # no session, no permission lookup: there is no user


def test_a_trusted_service_route_refuses_a_missing_or_wrong_credential(rig: Rig) -> None:
    assert _internal(rig) == 401
    assert _internal(rig, **{"x-service-secret": "wrong"}) == 401
    assert _internal(rig, **{"x-service-secret": ""}) == 401


def test_a_users_token_alone_does_not_open_a_trusted_service_route(rig: Rig) -> None:
    assert rig.get("/internal", rig.token()) == 401


def test_the_service_credential_alone_does_not_open_a_permission_route(rig: Rig) -> None:
    """Holding the service secret is not a user's permission."""
    assert _internal(rig, "/cases", **{"x-service-secret": SERVICE_SECRET}) == 401


def test_a_guard_without_a_check_refuses_a_trusted_service_route(rig: Rig) -> None:
    rig.guard.trusted_service_check = None
    assert _internal(rig, **{"x-service-secret": SERVICE_SECRET}) == 403


def test_a_guard_without_a_check_is_refused_at_startup_when_a_route_is_trusted(rig: Rig) -> None:
    rig.guard.trusted_service_check = None
    with pytest.raises(GuardConfigError):
        assert_guarded(rig.app, docs_ok=True, allow_undeclared=True)


def test_a_trusted_service_route_passes_the_startup_check_with_a_check(rig: Rig) -> None:
    assert_guarded(rig.app, docs_ok=True, allow_undeclared=True)


def test_a_check_that_crashes_does_not_let_the_call_through(rig: Rig) -> None:
    def broken(request: Request) -> None:
        raise RuntimeError("boom")

    rig.guard.trusted_service_check = broken
    assert _internal(rig, **{"x-service-secret": SERVICE_SECRET}) == 500


def test_trusted_service_cannot_be_combined_with_the_other_declarations() -> None:
    @trusted_service
    def one() -> None: ...

    with pytest.raises(ValueError):
        requires("a")(one)
    with pytest.raises(ValueError):
        public(one)

    @requires("a")
    def two() -> None: ...

    with pytest.raises(ValueError):
        trusted_service(two)

    @public
    def three() -> None: ...

    with pytest.raises(ValueError):
        trusted_service(three)
