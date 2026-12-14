"""The interceptor's decisions, with a fake resolver and a fake permission source (no database)."""

from __future__ import annotations

import uuid

import pytest
from fastapi import APIRouter, Depends, Request
from structlog.testing import capture_logs

from authz_core.declarations import (
    Declaration,
    authenticated,
    declaration_of,
    public,
    requires,
    requires_any,
    trusted_service,
    trusted_service_for,
)
from authz_core.interceptor import Interceptor, get_caller
from authz_core.types import Caller
from testing.helpers import USER, FakeResolver, FakeSource, client, new_app

AS_USER = {"x-user": str(USER)}
AS_SERVICE = {"x-service": "yes"}


def events(logs: list[dict[str, object]], name: str) -> list[dict[str, object]]:
    return [entry for entry in logs if entry["event"] == name]


async def test_forgotten_route_answers_403_and_logs_route_undeclared() -> None:
    resolver, source = FakeResolver(), FakeSource()
    app, _ = new_app(resolver, source)

    @app.get("/forgotten/{item}")
    async def forgotten(item: str) -> dict[str, str]:
        return {"ok": item}

    with capture_logs() as logs:
        response = await client(app).get("/forgotten/1", headers=AS_USER)
    assert response.status_code == 403
    [entry] = events(logs, "access_denied")
    assert entry["reason"] == "route_undeclared"
    assert entry["log_level"] == "error"
    assert entry["route"] == "/forgotten/{item}"
    assert entry["method"] == "GET"
    assert resolver.calls == [] and source.reads == 0  # refused before anything is read


async def test_public_needs_no_credentials() -> None:
    resolver, source = FakeResolver(), FakeSource()
    app, _ = new_app(resolver, source)

    @app.get("/health")
    @public
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    response = await client(app).get("/health")
    assert response.status_code == 200
    assert resolver.calls == [] and source.reads == 0


async def test_authenticated_needs_only_sign_in() -> None:
    source = FakeSource()  # the user has no row and no codes: not needed here
    app, _ = new_app(FakeResolver(), source)

    @app.get("/me")
    @authenticated
    async def me(request: Request) -> dict[str, str]:
        return {"user": str(get_caller(request).user_uid)}

    http = client(app)
    assert (await http.get("/me")).status_code == 401
    response = await http.get("/me", headers=AS_USER)
    assert response.status_code == 200
    assert response.json() == {"user": str(USER)}
    assert source.reads == 0


async def test_requires_all_codes() -> None:
    source = FakeSource(codes={USER: frozenset({"case.view"})})
    app, _ = new_app(FakeResolver(), source)

    @app.get("/cases")
    @requires("case.view")
    async def cases(request: Request) -> dict[str, list[str]]:
        return {"held": sorted(get_caller(request).permissions)}

    @app.post("/cases")
    @requires("case.view", "case.update")
    async def update() -> dict[str, str]:
        return {"ok": "updated"}

    http = client(app)
    response = await http.get("/cases", headers=AS_USER)
    assert response.status_code == 200
    assert response.json() == {"held": ["case.view"]}  # the codes read are on the caller

    with capture_logs() as logs:
        refused = await http.post("/cases", headers=AS_USER)
    assert refused.status_code == 403
    [entry] = events(logs, "access_denied")
    assert entry["reason"] == "missing_permission"
    assert entry["needs"] == "all"
    assert entry["required"] == ["case.update", "case.view"]
    assert entry["user_id"] == str(USER)
    assert entry["route"] == "/cases"
    assert entry["method"] == "POST"


async def test_requires_any_code() -> None:
    other = uuid.uuid4()
    source = FakeSource(codes={USER: frozenset({"case.view_own"}), other: frozenset({"x.y"})})
    app, _ = new_app(FakeResolver(), source)

    @app.get("/cases")
    @requires_any("case.view_all", "case.view_own")
    async def cases() -> dict[str, str]:
        return {"ok": "cases"}

    http = client(app)
    assert (await http.get("/cases", headers=AS_USER)).status_code == 200
    with capture_logs() as logs:
        refused = await http.get("/cases", headers={"x-user": str(other)})
    assert refused.status_code == 403
    [entry] = events(logs, "access_denied")
    assert entry["needs"] == "any"
    assert entry["required"] == ["case.view_all", "case.view_own"]


async def test_missing_credentials_401_before_any_store_read() -> None:
    source = FakeSource(error=RuntimeError("store down"))
    app, _ = new_app(FakeResolver(), source)

    @app.get("/cases")
    @requires("case.view")
    async def cases() -> dict[str, str]:
        return {"ok": "cases"}

    response = await client(app).get("/cases")
    assert response.status_code == 401
    assert source.reads == 0  # an anonymous caller learns nothing about the store


async def test_store_error_is_503_never_allow() -> None:
    source = FakeSource(error=RuntimeError("password=secret in the SQL"))
    app, _ = new_app(FakeResolver(), source)

    @app.get("/cases")
    @requires("case.view")
    async def cases() -> dict[str, str]:
        return {"ok": "cases"}

    with capture_logs() as logs:
        response = await client(app).get("/cases", headers=AS_USER)
    assert response.status_code == 503
    assert response.json() == {"detail": "Service unavailable"}
    [entry] = events(logs, "permission_lookup_failed")  # one line, an error
    assert entry["reason"] == "store_unavailable"
    assert entry["log_level"] == "error"
    assert entry["error"] == "RuntimeError"
    assert "secret" not in repr(logs)  # the type only, never the message
    assert "duration_ms" in entry


async def test_lookup_timeout_is_503() -> None:
    source = FakeSource(codes={USER: frozenset({"case.view"})}, delay=1.0)
    app, _ = new_app(FakeResolver(), source, lookup_timeout=0.05)

    @app.get("/cases")
    @requires("case.view")
    async def cases() -> dict[str, str]:
        return {"ok": "cases"}

    with capture_logs() as logs:
        response = await client(app).get("/cases", headers=AS_USER)
    assert response.status_code == 503
    [entry] = events(logs, "permission_lookup_failed")
    assert entry["reason"] == "store_unavailable"
    assert entry["error"] == "TimeoutError"


async def test_no_user_row_is_403_logged_no_user_row() -> None:
    app, _ = new_app(FakeResolver(), FakeSource())  # nobody has a row

    @app.get("/cases")
    @requires("case.view")
    async def cases() -> dict[str, str]:
        return {"ok": "cases"}

    with capture_logs() as logs:
        response = await client(app).get("/cases", headers=AS_USER)
    assert response.status_code == 403
    [entry] = events(logs, "access_denied")
    assert entry["reason"] == "no_user_row"
    assert entry["route"] == "/cases"


async def test_trusted_service_route_refuses_a_user_caller_and_accepts_trusted() -> None:
    resolver = FakeResolver()
    source = FakeSource(codes={USER: frozenset({"case.view"})})
    app, _ = new_app(resolver, source)

    @app.post("/internal/hook")
    @trusted_service
    async def hook(request: Request) -> dict[str, bool]:
        return {"trusted": get_caller(request).trusted_service}

    @app.get("/cases")
    @requires("case.view")
    async def cases() -> dict[str, str]:
        return {"ok": "cases"}

    http = client(app)
    # A user's credentials do not count on a trusted-service route: the resolver is told so.
    assert (await http.post("/internal/hook", headers=AS_USER)).status_code == 401
    assert resolver.calls[-1] is True
    ok = await http.post("/internal/hook", headers=AS_SERVICE)
    assert ok.status_code == 200 and ok.json() == {"trusted": True}
    assert source.reads == 0  # no permission lookup for a service

    # A resolver that does return a user on a trusted route is still refused.
    class LaxResolver(FakeResolver):
        async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
            return await super().resolve(request, trusted_only=False)

    lax, _ = new_app(LaxResolver(), source)
    lax.post("/internal/hook")(trusted_service(lambda: {"ok": True}))
    with capture_logs() as logs:
        refused = await client(lax).post("/internal/hook", headers=AS_USER)
    assert refused.status_code == 403
    assert events(logs, "access_denied")[0]["reason"] == "not_trusted_service"

    # And a trusted service is no user: refused on a @requires route.
    with capture_logs() as logs:
        refused = await http.get("/cases", headers=AS_SERVICE)
    assert refused.status_code == 403
    assert events(logs, "access_denied")[0]["reason"] == "not_a_user"
    assert source.reads == 0


async def test_route_added_via_included_router_is_intercepted() -> None:
    source = FakeSource(codes={USER: frozenset()})
    app, _ = new_app(FakeResolver(), source)
    router = APIRouter(prefix="/api")

    @router.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {"ok": "never"}

    @router.get("/cases")
    @requires("case.view")
    async def cases() -> dict[str, str]:
        return {"ok": "cases"}

    app.include_router(router)
    http = client(app)
    assert (await http.get("/api/forgotten", headers=AS_USER)).status_code == 403
    assert (await http.get("/api/cases")).status_code == 401
    assert (await http.get("/api/cases", headers=AS_USER)).status_code == 403


async def test_head_and_options_are_intercepted() -> None:
    source = FakeSource(codes={USER: frozenset()})
    app, _ = new_app(FakeResolver(), source)

    @app.api_route("/cases", methods=["HEAD", "OPTIONS"])
    @requires("case.view")
    async def cases() -> None:
        return None

    @app.api_route("/forgotten", methods=["HEAD", "OPTIONS"])
    async def forgotten() -> None:
        return None

    http = client(app)
    for method in ("HEAD", "OPTIONS"):
        assert (await http.request(method, "/cases")).status_code == 401
        assert (await http.request(method, "/cases", headers=AS_USER)).status_code == 403
        assert (await http.request(method, "/forgotten", headers=AS_USER)).status_code == 403


async def test_get_caller_without_one_is_401() -> None:
    app, _ = new_app()

    @app.get("/health")
    @public
    async def health(request: Request) -> dict[str, str]:
        get_caller(request)
        return {"never": "here"}

    assert (await client(app).get("/health")).status_code == 401


def test_lookup_timeout_must_be_positive() -> None:

    with pytest.raises(ValueError):
        Interceptor(FakeResolver(), FakeSource(), lookup_timeout=0)


async def test_get_caller_is_usable_as_a_dependency() -> None:
    app, _ = new_app(FakeResolver(), FakeSource())

    @app.get("/me")
    @authenticated
    async def me(caller: Caller = Depends(get_caller)) -> dict[str, str | None]:  # noqa: B008
        return {"idp": caller.idp_user_id}

    assert (await client(app).get("/me", headers=AS_USER)).json() == {"idp": "00uTEST"}


async def test_authenticated_route_refuses_a_trusted_service_caller() -> None:
    source = FakeSource()
    app, _ = new_app(FakeResolver(), source)

    @app.get("/me")
    @authenticated
    async def me(request: Request) -> dict[str, str]:
        return {"user": str(get_caller(request).user_uid)}

    http = client(app)
    with capture_logs() as logs:
        refused = await http.get("/me", headers=AS_SERVICE)
    assert refused.status_code == 403
    [entry] = events(logs, "access_denied")
    assert entry["reason"] == "not_a_user"
    assert entry["route"] == "/me"
    ok = await http.get("/me", headers=AS_USER)  # a signed-in user still gets through
    assert ok.status_code == 200 and ok.json() == {"user": str(USER)}
    assert source.reads == 0


async def test_a_hand_built_bad_declaration_is_refused_never_allowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A declaration that bypassed ``__post_init__`` (forged kind, or ``all`` with no codes)."""
    for kind, codes in (("bogus", ()), ("all", ()), ("any", ())):
        forged = object.__new__(Declaration)
        object.__setattr__(forged, "kind", kind)
        object.__setattr__(forged, "codes", codes)
        source = FakeSource(codes={USER: frozenset({"case.view"})})
        app, _ = new_app(FakeResolver(), source)

        @app.get("/cases")
        async def cases() -> dict[str, str]:
            return {"ok": "cases"}

        monkeypatch.setattr("authz_core.interceptor.declaration_of", lambda _e, f=forged: f)
        with capture_logs() as logs:
            response = await client(app).get("/cases", headers=AS_USER)
        assert response.status_code == 403, kind
        [entry] = events(logs, "access_denied")
        assert entry["reason"] == "invalid_declaration"


def test_the_order_of_decorators_and_router_does_not_matter() -> None:
    router = APIRouter()

    @router.get("/above")
    @requires("case.view")
    async def above() -> dict[str, str]:
        return {}

    @requires("case.view")
    @router.get("/below")
    async def below() -> dict[str, str]:
        return {}

    by_path = {route.path: route for route in router.routes}  # type: ignore[attr-defined]
    for path in ("/above", "/below"):
        assert declaration_of(by_path[path].endpoint) == Declaration("all", ("case.view",))


async def test_trusted_service_for_admits_only_the_named_callers() -> None:
    resolver, source = FakeResolver(), FakeSource()
    app, _ = new_app(resolver, source)

    @app.post("/admin/roles")
    @trusted_service_for("bff-internal")
    async def roles(request: Request) -> dict[str, str | None]:
        return {"service": get_caller(request).service_name}

    @app.get("/any")
    @trusted_service
    async def anyone() -> dict[str, str]:
        return {"ok": "any"}

    http = client(app)
    ok = await http.post("/admin/roles", headers={"x-service": "bff-internal"})
    assert ok.status_code == 200 and ok.json() == {"service": "bff-internal"}

    # Another trusted service, with a valid credential of its own, is refused: one log line.
    with capture_logs() as logs:
        refused = await http.post("/admin/roles", headers={"x-service": "invitation-service"})
    assert refused.status_code == 403
    [entry] = events(logs, "access_denied")
    assert entry["reason"] == "service_not_allowed"
    assert entry["service"] == "invitation-service"
    assert entry["route"] == "/admin/roles"

    # A trusted caller that has no name is never admitted to a route that names callers.
    with capture_logs() as logs:
        unnamed = await http.post("/admin/roles", headers=AS_SERVICE)
    assert unnamed.status_code == 403
    assert events(logs, "access_denied")[0]["reason"] == "service_not_allowed"

    # The bare decorator still admits any trusted caller, and a user is still refused.
    assert (await http.get("/any", headers={"x-service": "invitation-service"})).status_code == 200
    assert (await http.get("/any", headers=AS_SERVICE)).status_code == 200
    assert (await http.get("/any", headers=AS_USER)).status_code == 401
    assert source.reads == 0
