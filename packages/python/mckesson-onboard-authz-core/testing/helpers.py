"""Fakes for the two interfaces and a tiny app builder."""

from __future__ import annotations

import asyncio
import dataclasses
import uuid
from dataclasses import dataclass, field

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request

from authz_core.interceptor import Interceptor
from authz_core.types import Caller

USER = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
SESSION = uuid.UUID("00000000-0000-0000-0000-0000000000b1")


def user_caller(uid: uuid.UUID = USER) -> Caller:
    return Caller(
        user_uid=uid,
        user_type="internal",
        tenant_uids=frozenset(),
        session_uid=SESSION,
        idp_user_id="00uTEST",
        trusted_service=False,
    )


TRUSTED = Caller(
    user_uid=None,
    user_type=None,
    tenant_uids=frozenset(),
    session_uid=None,
    idp_user_id=None,
    trusted_service=True,
)


@dataclass
class FakeResolver:
    """``x-user: <uuid>`` is a signed-in user, ``x-service: yes`` a trusted service with no name,
    ``x-service: <name>`` a trusted service called <name>; else 401."""

    calls: list[bool] = field(default_factory=list)  # the trusted_only flag of each call

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        self.calls.append(trusted_only)
        service = request.headers.get("x-service")
        if service == "yes":
            return TRUSTED
        if service:
            return dataclasses.replace(TRUSTED, service_name=service)
        user = request.headers.get("x-user")
        if user and not trusted_only:
            return user_caller(uuid.UUID(user))
        raise HTTPException(status_code=401, detail="Unauthorized")


@dataclass
class FakeSource:
    """Codes per user; a user missing from ``codes`` has no row (None)."""

    codes: dict[uuid.UUID, frozenset[str]] = field(default_factory=dict)
    error: Exception | None = None
    delay: float = 0.0
    reads: int = 0

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        self.reads += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        assert caller.user_uid is not None
        return self.codes.get(caller.user_uid)


def new_app(
    resolver: FakeResolver | None = None,
    source: FakeSource | None = None,
    *,
    lookup_timeout: float = 3.0,
) -> tuple[FastAPI, Interceptor]:
    interceptor = Interceptor(
        resolver or FakeResolver(), source or FakeSource(), lookup_timeout=lookup_timeout
    )
    return FastAPI(dependencies=[Depends(interceptor)]), interceptor


def client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://svc")
