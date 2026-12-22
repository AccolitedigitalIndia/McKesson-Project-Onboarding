"""SessionCookieResolver: the BFF's session cookie (and, where allowed, a Bearer token) to a Caller.

A fake backend stands in for ``SessionCoreBackend`` here; ``test_resolvers_db.py`` runs the real one.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from auth_core.oidc import AuthContext
from authz_core.sources import CallerResolver
from authz_core.types import Caller
from fastapi import HTTPException, Request
from structlog.testing import capture_logs

from session_login.resolvers import SessionCookieResolver

COOKIE = "mck_session"
GOOD = "the-good-cookie-secret"
USER_UID = uuid.uuid4()
BEARER = "header.payload.signature"


def context(*, internal: bool | None = True, **overrides: object) -> AuthContext:
    fields: dict[str, object] = {
        "user_id": "00u-okta-id",
        "org_id": "",
        "email": "someone@example.test",
        "groups": [],
        "idp_user_id": "00u-okta-id",
        "is_internal": internal,
        "user_uid": USER_UID,
    }
    fields.update(overrides)
    return AuthContext(**fields)  # type: ignore[arg-type]


class FakeBackend:
    def __init__(self) -> None:
        self.result: AuthContext = context()
        self.error: HTTPException | None = None
        self.seen: list[str] = []
        self.delay = 0.0

    async def authenticate(self, cookie: str) -> AuthContext:
        self.seen.append(cookie)
        if self.delay:
            await asyncio.sleep(self.delay)  # a hung database
        if self.error is not None:
            raise self.error
        if cookie != GOOD:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return self.result


class FakeBearer:
    def __init__(self) -> None:
        self.result = context(internal=None, groups=[], user_uid=None, idp_user_id="00u-bearer")
        self.calls = 0

    def __call__(self, request: Request) -> AuthContext:
        self.calls += 1
        if request.headers.get("authorization") != f"Bearer {BEARER}":
            raise HTTPException(status_code=401, detail="Invalid token")
        return self.result


def request_with(cookie: str | None = None, bearer: str | None = None) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if cookie is not None:
        headers.append((b"cookie", f"{COOKIE}={cookie}".encode()))
    if bearer is not None:
        headers.append((b"authorization", f"Bearer {bearer}".encode()))
    return Request({"type": "http", "method": "GET", "path": "/x", "headers": headers})


def denials(logs: list[dict[str, object]]) -> list[object]:
    """The reasons of the refusal lines, in order (one per refusal): ``access_denied`` (403),
    ``auth_refused`` (401) or ``session_lookup_failed`` (503)."""
    events = ("access_denied", "auth_refused", "session_lookup_failed")
    return [e["reason"] for e in logs if e["event"] in events]


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def bearer() -> FakeBearer:
    return FakeBearer()


async def status_of(resolver: SessionCookieResolver, request: Request, **kw: bool) -> int:
    with pytest.raises(HTTPException) as caught:
        await resolver.resolve(request, trusted_only=kw.get("trusted_only", False))
    return caught.value.status_code


def test_it_is_a_caller_resolver(backend: FakeBackend) -> None:
    resolver: CallerResolver = SessionCookieResolver(COOKIE, backend)
    assert resolver is not None


async def test_a_good_cookie_yields_a_user_caller(backend: FakeBackend) -> None:
    caller = await SessionCookieResolver(COOKIE, backend).resolve(
        request_with(GOOD), trusted_only=False
    )
    assert caller == Caller(
        user_uid=USER_UID,
        user_type="internal",
        tenant_uids=frozenset(),
        session_uid=None,
        idp_user_id="00u-okta-id",
        trusted_service=False,
        permissions=frozenset(),
    )
    assert backend.seen == [GOOD]


async def test_an_external_user_is_external(backend: FakeBackend) -> None:
    backend.result = context(internal=False, idp_user_id="")
    caller = await SessionCookieResolver(COOKIE, backend).resolve(
        request_with(GOOD), trusted_only=False
    )
    assert caller.user_type == "external"
    assert caller.idp_user_id is None  # no Okta id: never fall back to an email-shaped sub


async def test_cookie_resolver_unknown_cookie_is_401(backend: FakeBackend) -> None:
    resolver = SessionCookieResolver(COOKIE, backend)
    with capture_logs() as logs:
        assert await status_of(resolver, request_with("no-such-session")) == 401
        assert await status_of(resolver, request_with()) == 401  # no cookie at all
        assert await status_of(resolver, request_with("")) == 401
    assert backend.seen == ["no-such-session"]  # a missing cookie never reaches the store
    assert denials(logs) == ["session_invalid", "no_credentials", "no_credentials"]
    assert "no-such-session" not in repr(logs)


async def test_a_backend_403_or_503_propagates(backend: FakeBackend) -> None:
    resolver = SessionCookieResolver(COOKIE, backend)
    for code, reason in ((403, "session_refused"), (503, "store_unavailable")):
        backend.error = HTTPException(status_code=code)
        with capture_logs() as logs:
            assert await status_of(resolver, request_with(GOOD)) == code
        assert denials(logs) == [reason]


async def test_cookie_lookup_timeout_is_503(backend: FakeBackend, bearer: FakeBearer) -> None:
    backend.delay = 1.0
    resolver = SessionCookieResolver(
        COOKIE, backend, allow_bearer=True, bearer=bearer, lookup_timeout=0.05
    )
    with capture_logs() as logs:
        # A Bearer token is sent too: a hung store must not turn into a second try either.
        assert await status_of(resolver, request_with(GOOD, BEARER)) == 503
    assert bearer.calls == 0  # nothing was allowed
    assert denials(logs) == ["lookup_timeout"]
    assert [e["error"] for e in logs if e["event"] == "session_lookup_failed"] == ["TimeoutError"]
    assert GOOD not in repr(logs) and BEARER not in repr(logs)


def test_a_lookup_timeout_must_be_positive(backend: FakeBackend) -> None:
    for bad in (0, -1.0):
        with pytest.raises(ValueError):
            SessionCookieResolver(COOKIE, backend, lookup_timeout=bad)


async def test_a_bearer_token_is_ignored_unless_allowed(
    backend: FakeBackend, bearer: FakeBearer
) -> None:
    resolver = SessionCookieResolver(COOKIE, backend)
    assert await status_of(resolver, request_with(bearer=BEARER)) == 401
    assert bearer.calls == 0


async def test_bearer_is_used_without_a_cookie_when_allowed(
    backend: FakeBackend, bearer: FakeBearer
) -> None:
    resolver = SessionCookieResolver(COOKIE, backend, allow_bearer=True, bearer=bearer)
    caller = await resolver.resolve(request_with(bearer=BEARER), trusted_only=False)
    assert caller.user_uid is None and caller.idp_user_id == "00u-bearer"
    assert caller.user_type == "external"  # no staff group in the token
    assert backend.seen == []
    with capture_logs() as logs:
        assert await status_of(resolver, request_with(bearer="forged")) == 401
        # A dead cookie that falls back to a refused Bearer token: still one line, the last refusal.
        assert await status_of(resolver, request_with("dead", "forged")) == 401
    assert denials(logs) == ["bearer_refused", "bearer_refused"]
    assert "forged" not in repr(logs)


async def test_the_cookie_wins_over_a_bearer_token(
    backend: FakeBackend, bearer: FakeBearer
) -> None:
    resolver = SessionCookieResolver(COOKIE, backend, allow_bearer=True, bearer=bearer)
    caller = await resolver.resolve(request_with(GOOD, BEARER), trusted_only=False)
    assert caller.user_uid == USER_UID and bearer.calls == 0


async def test_a_dead_cookie_falls_back_to_bearer_only_on_401(
    backend: FakeBackend, bearer: FakeBearer
) -> None:
    resolver = SessionCookieResolver(COOKIE, backend, allow_bearer=True, bearer=bearer)
    caller = await resolver.resolve(request_with("dead", BEARER), trusted_only=False)
    assert caller.idp_user_id == "00u-bearer"
    assert await status_of(resolver, request_with("dead")) == 401  # no Bearer: the cookie's 401

    backend.error = HTTPException(status_code=503)  # the store is down: never a second try
    bearer.calls = 0
    assert await status_of(resolver, request_with(GOOD, BEARER)) == 503
    assert bearer.calls == 0


@pytest.mark.parametrize("code", [500, 502])
async def test_a_5xx_from_the_bearer_check_is_an_error_not_a_denial(
    backend: FakeBackend, code: int
) -> None:
    def broken(_request: Request) -> AuthContext:
        raise HTTPException(status_code=code)

    resolver = SessionCookieResolver(COOKIE, backend, allow_bearer=True, bearer=broken)
    with capture_logs() as logs:
        assert await status_of(resolver, request_with(bearer=BEARER)) == code
    [line] = [e for e in logs if e["event"] == "auth_refused"]
    assert line["reason"] == "bearer_refused"
    assert line["log_level"] == "error" and line["outcome"] == "failure"


async def test_a_401_from_the_bearer_check_stays_a_denial(
    backend: FakeBackend, bearer: FakeBearer
) -> None:
    resolver = SessionCookieResolver(COOKIE, backend, allow_bearer=True, bearer=bearer)
    with capture_logs() as logs:
        assert await status_of(resolver, request_with(bearer="forged")) == 401
    [line] = [e for e in logs if e["event"] == "auth_refused"]
    assert line["log_level"] == "info" and line["outcome"] == "denied"


async def test_a_bearer_check_that_is_async_is_awaited(backend: FakeBackend) -> None:
    async def check(request: Request) -> AuthContext:
        return context(internal=None, groups=[], user_uid=None)

    resolver = SessionCookieResolver(COOKIE, backend, allow_bearer=True, bearer=check)
    caller = await resolver.resolve(request_with(bearer=BEARER), trusted_only=False)
    assert caller.user_uid is None


def test_allow_bearer_needs_a_bearer_check(backend: FakeBackend, bearer: FakeBearer) -> None:
    with pytest.raises(ValueError):
        SessionCookieResolver(COOKIE, backend, allow_bearer=True)
    with pytest.raises(ValueError):
        SessionCookieResolver(
            COOKIE, backend, bearer=bearer
        )  # given but not allowed: a wiring slip
    with pytest.raises(ValueError):
        SessionCookieResolver("", backend)


async def test_a_trusted_route_is_never_opened_by_a_cookie(backend: FakeBackend) -> None:
    resolver = SessionCookieResolver(COOKIE, backend)
    with capture_logs() as logs:
        assert await status_of(resolver, request_with(GOOD), trusted_only=True) == 403
    assert backend.seen == []
    assert [e["event"] for e in logs] == ["access_denied"]
    assert denials(logs) == ["trusted_service_unconfigured"]


async def test_the_cookie_is_never_logged(backend: FakeBackend, bearer: FakeBearer) -> None:
    resolver = SessionCookieResolver(COOKIE, backend, allow_bearer=True, bearer=bearer)
    with capture_logs() as logs:
        await resolver.resolve(request_with(GOOD), trusted_only=False)
        await status_of(resolver, request_with("secret-dead-cookie"))
        await status_of(resolver, request_with())
        await resolver.resolve(request_with(bearer=BEARER), trusted_only=False)
    text = repr(logs)
    assert GOOD not in text and "secret-dead-cookie" not in text and BEARER not in text
    assert "someone@example.test" not in text
