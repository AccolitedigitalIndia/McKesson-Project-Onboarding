"""ServiceTokenResolver: a service token and its session to a ``Caller``, with a fake lookup.

Every check the legacy ``ServiceGuard`` made before the permission read is here, because the
shared interceptor leaves them to the resolver.
"""

from __future__ import annotations

import asyncio
import gc
import uuid
import warnings
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from authz_core.sources import CallerResolver
from authz_core.types import Caller
from fastapi import HTTPException, Request
from structlog.testing import capture_logs

from session_core.policy import SessionPolicy
from session_core.resolvers import ServiceTokenResolver, SessionLookup
from session_core.sessions import SessionView
from session_core.tokens import KeySet, ServiceTokenIssuer, ServiceTokenVerifier
from tests.test_tokens import pems

ISSUER = "bff-internal"
AUDIENCE = "user-service"
SERVICE_SECRET = "the-shared-service-secret"
USER = uuid.uuid4()
SESSION = uuid.uuid4()
TENANT = uuid.uuid4()
OTHER_TENANT = uuid.uuid4()
DB_SECRET = "password=hunter2 host=db"


def service_secret_check(request: Request) -> None:
    """A stand-in for a service's own credential check: raises to refuse."""
    if request.headers.get("x-service-secret") != SERVICE_SECRET:
        raise HTTPException(status_code=401, detail="service credential required")


class FakeLookup:
    def __init__(self) -> None:
        now = datetime.now(UTC)
        self.sessions: dict[uuid.UUID, SessionView] = {
            SESSION: SessionView(
                uid=SESSION,
                user_uid=USER,
                user_type="external",
                user_status="active",
                idp_issuer="https://idp.example.test",
                expires_at=now + timedelta(hours=1),
                last_seen_at=now,
                role_refreshed_at=now,
            )
        }
        # The tenants the user belongs to now (active ones).
        self.tenants: dict[uuid.UUID, set[uuid.UUID]] = {USER: {TENANT}}
        self.broken = False
        self.broken_tenants = False
        self.delay = 0.0
        self.calls = 0

    async def session(self, session_uid: uuid.UUID) -> SessionView | None:
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.broken:
            raise ConnectionError(DB_SECRET)
        return self.sessions.get(session_uid)

    async def tenant_uids(self, user_uid: uuid.UUID) -> frozenset[uuid.UUID]:
        if self.broken_tenants:
            raise ConnectionError(DB_SECRET)
        return frozenset(self.tenants.get(user_uid, set()))


class Rig:
    def __init__(self, timeout: float = 3.0, *, trusted: bool = True) -> None:
        private_pem, public_pem = pems()
        self.public_pem = public_pem
        self.policy = SessionPolicy.from_env({})
        self.issuer = ServiceTokenIssuer(KeySet.from_pem(private_pem, "k1"), ISSUER, self.policy)
        self.lookup = FakeLookup()
        lookup = self.lookup

        @asynccontextmanager
        async def provide() -> AsyncIterator[SessionLookup]:
            yield lookup

        self.resolver = ServiceTokenResolver(
            ServiceTokenVerifier({"k1": public_pem}, ISSUER, AUDIENCE),
            provide,
            self.policy,
            lookup_timeout=timeout,
            trusted_check=service_secret_check if trusted else None,
        )

    def token(self, **overrides: object) -> str:
        params: dict[str, object] = {
            "user_uid": USER,
            "session_uid": SESSION,
            "audience": AUDIENCE,
            "tenant_uids": (TENANT,),
        }
        params.update(overrides)
        return self.issuer.mint(**params)  # type: ignore[arg-type]

    def set_session(self, **changes: object) -> None:
        self.lookup.sessions[SESSION] = replace(self.lookup.sessions[SESSION], **changes)  # type: ignore[arg-type]

    async def resolve(
        self, token: str | None = None, *, trusted_only: bool = False, **headers: str
    ) -> Caller:
        raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
        if token is not None:
            raw.append((b"authorization", f"Bearer {token}".encode()))
        request = Request({"type": "http", "method": "GET", "path": "/x", "headers": raw})
        return await self.resolver.resolve(request, trusted_only=trusted_only)

    async def status(self, token: str | None = None, **kwargs: object) -> int:
        with pytest.raises(HTTPException) as caught:
            await self.resolve(token, **kwargs)  # type: ignore[arg-type]
        return caught.value.status_code


@pytest.fixture
def rig() -> Rig:
    return Rig()


def test_it_is_a_caller_resolver(rig: Rig) -> None:
    resolver: CallerResolver = rig.resolver
    assert resolver is rig.resolver


async def test_valid_service_token_yields_caller(rig: Rig) -> None:
    caller = await rig.resolve(rig.token())
    assert caller == Caller(
        user_uid=USER,
        user_type="external",
        tenant_uids=frozenset({TENANT}),
        session_uid=SESSION,
        idp_user_id=None,
        trusted_service=False,
        permissions=frozenset(),
    )


async def test_an_internal_user_keeps_the_tokens_tenants_and_needs_none(rig: Rig) -> None:
    rig.set_session(user_type="internal")
    caller = await rig.resolve(rig.token(tenant_uids=()))
    assert caller.user_type == "internal"
    assert caller.tenant_uids == frozenset()
    assert not caller.trusted_service


async def test_missing_or_malformed_authorization_is_401(rig: Rig) -> None:
    assert await rig.status() == 401
    assert await rig.status(None, authorization="Basic abc") == 401
    assert await rig.status(None, authorization="Bearer ") == 401
    assert await rig.status("not.a.jwt") == 401
    assert rig.lookup.calls == 0


async def test_the_scheme_is_case_insensitive_and_extra_spaces_are_tolerated(rig: Rig) -> None:
    token = rig.token()
    assert (await rig.resolve(None, authorization=f"bearer {token}")).user_uid == USER
    assert (await rig.resolve(None, authorization=f"Bearer   {token}")).user_uid == USER
    assert await rig.status(None, authorization=f"Token {token}") == 401


async def test_expired_or_tampered_token_is_401(rig: Rig) -> None:
    old = datetime.now(UTC) - timedelta(hours=1)
    assert await rig.status(rig.token(now=old)) == 401
    head, payload, signature = rig.token().split(".")
    flipped = ("A" if signature[0] != "A" else "B") + signature[1:]
    assert await rig.status(f"{head}.{payload}.{flipped}") == 401
    forged = ServiceTokenIssuer(KeySet.from_pem(pems()[0], "k1"), ISSUER, rig.policy)
    assert await rig.status(forged.mint(USER, SESSION, AUDIENCE, (TENANT,))) == 401
    assert await rig.status(rig.token(audience="billing-service")) == 401
    assert rig.lookup.calls == 0  # nothing is read for a token that does not verify


# One line per refusal: ``access_denied`` (403), ``auth_refused`` (401) or, when the store failed
# (503), ``session_lookup_failed``. Each carries the ``reason``.
REFUSAL_EVENTS = ("access_denied", "auth_refused", "session_lookup_failed")


def denials(logs: list[dict[str, object]]) -> list[object]:
    """The reasons of the refusal lines, in order (one per refusal)."""
    return [e["reason"] for e in logs if e["event"] in REFUSAL_EVENTS]


async def test_unknown_session_is_401(rig: Rig) -> None:
    with capture_logs() as logs:
        assert await rig.status(rig.token(session_uid=uuid.uuid4())) == 401
        del rig.lookup.sessions[SESSION]  # signed out: the row is gone
        assert await rig.status(rig.token()) == 401
    assert denials(logs) == ["unknown_session", "unknown_session"]
    # a refusal is a denial of the log contract: INFO, category security, outcome denied
    for line in (e for e in logs if e["event"] == "auth_refused"):
        assert line["log_level"] == "info"
        assert line["category"] == "security" and line["outcome"] == "denied"


async def test_token_user_mismatch_is_401(rig: Rig) -> None:
    with capture_logs() as logs:
        assert await rig.status(rig.token(user_uid=uuid.uuid4())) == 401
    assert denials(logs) == ["user_mismatch"]


async def test_expired_or_idle_session_is_401(rig: Rig) -> None:
    rig.set_session(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    assert await rig.status(rig.token()) == 401
    rig.set_session(
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        last_seen_at=datetime.now(UTC) - rig.policy.idle_timeout * 2,
    )
    assert await rig.status(rig.token()) == 401


@pytest.mark.parametrize("status", ["disabled", "invited"])
async def test_disabled_user_session_is_refused(rig: Rig, status: str) -> None:
    rig.set_session(user_status=status)
    with capture_logs() as logs:
        assert await rig.status(rig.token()) == 401
    assert denials(logs) == ["user_not_active"]


async def test_removed_tenant_is_dropped_from_caller(rig: Rig) -> None:
    token = rig.token(tenant_uids=(TENANT, OTHER_TENANT))  # minted while the user had both
    rig.lookup.tenants[USER] = {TENANT, OTHER_TENANT}
    assert (await rig.resolve(token)).tenant_uids == {TENANT, OTHER_TENANT}
    rig.lookup.tenants[USER] = {OTHER_TENANT}  # an admin removes the user from TENANT
    assert (await rig.resolve(token)).tenant_uids == {OTHER_TENANT}


async def test_a_staff_member_removed_from_a_tenant_loses_it_before_the_token_expires(
    rig: Rig,
) -> None:
    rig.set_session(user_type="internal")
    token = rig.token(tenant_uids=(TENANT, OTHER_TENANT))
    rig.lookup.tenants[USER] = {TENANT, OTHER_TENANT}
    assert (await rig.resolve(token)).tenant_uids == {TENANT, OTHER_TENANT}
    rig.lookup.tenants[USER] = {OTHER_TENANT}  # an admin removes TENANT
    assert (await rig.resolve(token)).tenant_uids == {OTHER_TENANT}
    rig.lookup.tenants[USER] = set()  # staff with no tenant are not refused, they just see nothing
    assert (await rig.resolve(token)).tenant_uids == frozenset()


async def test_a_tenant_the_token_does_not_name_is_never_added(rig: Rig) -> None:
    rig.lookup.tenants[USER] = {TENANT, OTHER_TENANT}
    caller = await rig.resolve(rig.token(tenant_uids=(TENANT,)))
    assert caller.tenant_uids == {TENANT}


async def test_all_tenants_removed_is_403(rig: Rig) -> None:
    token = rig.token()
    rig.lookup.tenants[USER] = set()
    with capture_logs() as logs:
        assert await rig.status(token) == 403
    assert denials(logs) == ["no_tenant"]
    rig.lookup.tenants[USER] = {OTHER_TENANT}  # one the token does not name: still none left
    assert await rig.status(token) == 403
    assert await rig.status(rig.token(tenant_uids=())) == 403


async def test_store_error_is_503_never_allow(rig: Rig) -> None:
    rig.lookup.broken = True
    with capture_logs() as logs:
        assert await rig.status(rig.token()) == 503
    failed = [e for e in logs if e["event"] == "session_lookup_failed"]
    assert failed and failed[0]["error"] == "ConnectionError"
    assert "hunter2" not in repr(logs)
    assert denials(logs) == ["store_unavailable"]

    rig.lookup.broken = False
    rig.lookup.broken_tenants = True  # the session loaded, the tenant read fails
    with capture_logs() as logs:
        assert await rig.status(rig.token()) == 503
    assert denials(logs) == ["store_unavailable"]


async def test_an_anonymous_caller_learns_nothing_about_the_store(rig: Rig) -> None:
    rig.lookup.broken = True
    assert await rig.status() == 401


async def test_lookup_timeout_is_503() -> None:
    slow = Rig(timeout=0.05)
    slow.lookup.delay = 1.0
    with capture_logs() as logs:
        assert await slow.status(slow.token()) == 503
    assert denials(logs) == ["lookup_timeout"]
    assert [e["error"] for e in logs if e["event"] == "session_lookup_failed"] == ["TimeoutError"]


def test_a_lookup_timeout_must_be_positive() -> None:
    with pytest.raises(ValueError):
        Rig(timeout=0)


async def test_trusted_route_with_right_secret_gives_trusted_caller(rig: Rig) -> None:
    caller = await rig.resolve(trusted_only=True, **{"x-service-secret": SERVICE_SECRET})
    assert caller == Caller(
        user_uid=None,
        user_type=None,
        tenant_uids=frozenset(),
        session_uid=None,
        idp_user_id=None,
        trusted_service=True,
    )
    assert rig.lookup.calls == 0  # no user: nothing is read


async def test_trusted_route_with_wrong_secret_is_401(rig: Rig) -> None:
    with capture_logs() as logs:
        assert await rig.status(trusted_only=True, **{"x-service-secret": "wrong"}) == 401
        assert await rig.status(trusted_only=True) == 401
        # A user's token is not the service credential.
        assert await rig.status(rig.token(), trusted_only=True) == 401
    assert denials(logs) == ["trusted_check_failed"] * 3
    assert rig.lookup.calls == 0


async def test_the_service_secret_never_satisfies_a_user_route(rig: Rig) -> None:
    assert await rig.status(trusted_only=False, **{"x-service-secret": SERVICE_SECRET}) == 401
    caller = await rig.resolve(rig.token(), **{"x-service-secret": SERVICE_SECRET})
    assert not caller.trusted_service and caller.user_uid == USER


async def test_trusted_check_unconfigured_is_403() -> None:
    rig = Rig(trusted=False)
    with capture_logs() as logs:
        assert await rig.status(trusted_only=True, **{"x-service-secret": SERVICE_SECRET}) == 403
    # A misconfiguration needing attention: the one refusal line is an error.
    assert [e["log_level"] for e in logs if e["event"] == "access_denied"] == ["error"]
    assert denials(logs) == ["trusted_service_unconfigured"]


async def test_a_trusted_check_that_crashes_is_logged_and_not_allowed() -> None:
    rig = Rig()

    def broken(request: Request) -> None:
        raise RuntimeError("boom")

    rig.resolver._trusted_check = broken
    with capture_logs() as logs, pytest.raises(RuntimeError):
        await rig.resolve(trusted_only=True, **{"x-service-secret": SERVICE_SECRET})
    assert denials(logs) == ["trusted_check_failed"]
    (line,) = [e for e in logs if e["event"] == "access_denied"]
    assert line["error"] == "RuntimeError"
    # A crash of the check is a failure, not a refusal: ERROR with the exception.
    assert line["log_level"] == "error" and line["outcome"] == "failure"
    assert line["category"] == "security" and line["exc_info"] is True


async def test_a_trusted_check_that_refuses_with_http_exception_is_info_denied() -> None:
    rig = Rig()

    def refuse(request: Request) -> None:
        raise HTTPException(status_code=401, detail="no")

    rig.resolver._trusted_check = refuse
    with capture_logs() as logs, pytest.raises(HTTPException):
        await rig.resolve(trusted_only=True, **{"x-service-secret": SERVICE_SECRET})
    (line,) = [e for e in logs if e["event"] == "access_denied"]
    assert line["log_level"] == "info" and line["outcome"] == "denied"
    assert line["category"] == "security" and line["reason"] == "trusted_check_failed"
    assert "exc_info" not in line


async def test_a_trusted_check_refusal_may_name_its_own_reason() -> None:
    """The check's exception can carry a ``reason``: that is the one ``access_denied`` line."""
    rig = Rig()

    class Refused(Exception):
        reason = "service_token_rejected"

    def refuse(request: Request) -> None:
        raise Refused("no")

    rig.resolver._trusted_check = refuse
    with capture_logs() as logs, pytest.raises(Refused):
        await rig.resolve(trusted_only=True, **{"x-service-secret": SERVICE_SECRET})
    assert denials(logs) == ["service_token_rejected"]  # exactly one line
    (line,) = [e for e in logs if e["event"] == "access_denied"]
    assert line["error"] == "Refused" and line["log_level"] == "info"
    assert line["outcome"] == "denied"


async def test_async_trusted_check_is_refused() -> None:
    """An ``async def`` check returns a coroutine that never raises: it must not read as an allow."""
    rig = Rig()
    awaited: list[bool] = []

    async def lenient(request: Request) -> None:  # would "pass" if its result were ignored
        awaited.append(True)

    rig.resolver._trusted_check = lenient  # type: ignore[assignment]
    with capture_logs() as logs, warnings.catch_warnings():
        warnings.simplefilter("error")  # a coroutine left un-awaited would warn: it is closed
        assert await rig.status(trusted_only=True, **{"x-service-secret": SERVICE_SECRET}) == 403
        gc.collect()
    assert denials(logs) == ["trusted_check_failed"]
    assert [e["error"] for e in logs if e["event"] == "access_denied"] == ["AsyncTrustedCheck"]
    assert awaited == []  # the coroutine was closed, never run


async def test_each_refusal_writes_exactly_one_line(rig: Rig) -> None:
    cases: list[tuple[str, dict[str, object]]] = [
        ("service_token_missing", {}),
        ("invalid_service_token", {"token": "not.a.jwt"}),
        ("unknown_session", {"token": rig.token(session_uid=uuid.uuid4())}),
    ]
    for reason, kwargs in cases:
        with capture_logs() as logs:
            await rig.status(**kwargs)  # type: ignore[arg-type]
        assert denials(logs) == [reason]


async def test_token_never_logged(rig: Rig) -> None:
    good = rig.token()
    unknown = rig.token(session_uid=uuid.uuid4())
    mismatch = rig.token(user_uid=uuid.uuid4())
    with capture_logs() as logs:
        await rig.resolve(good)
        for token in (unknown, mismatch, "not.a.jwt"):
            await rig.status(token)
        rig.lookup.broken = True
        await rig.status(good)
    text = repr(logs)
    for token in (good, unknown, mismatch):
        assert token not in text
        assert token.split(".")[2] not in text  # not even the signature
    denied = [e for e in logs if e["event"] in REFUSAL_EVENTS]
    assert [e["reason"] for e in denied] == [
        "unknown_session",
        "user_mismatch",
        "invalid_service_token",
        "store_unavailable",
    ]
    assert all("token_user_id" in e and "session_id" in e for e in denied[:2])


async def test_a_trusted_check_that_returns_a_name_names_the_caller() -> None:
    """The check may say which service the credential belongs to: the caller carries that name."""
    rig = Rig()

    def named(request: Request) -> str:
        return "invitation-service"

    rig.resolver._trusted_check = named
    caller = await rig.resolve(trusted_only=True)
    assert caller.trusted_service and caller.service_name == "invitation-service"
    assert caller.user_uid is None


async def test_a_trusted_check_that_returns_nothing_leaves_the_caller_unnamed() -> None:
    caller = await Rig().resolve(trusted_only=True, **{"x-service-secret": SERVICE_SECRET})
    assert caller.trusted_service and caller.service_name is None
