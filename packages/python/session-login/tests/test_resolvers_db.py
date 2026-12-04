"""SessionCookieResolver over the real SessionCoreBackend (PostgreSQL and a fake Okta).

Skipped unless TEST_DATABASE_URL is set; the fixtures are in `login_support.py`.
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi import HTTPException, Request

from session_login.backend import SessionCoreBackend
from session_login.resolvers import SessionCookieResolver
from tests.login_support import FakeOkta, _exec, _login, _user

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"
)

COOKIE = "mck_session"


def request_with(cookie: str) -> Request:
    headers = [(b"cookie", f"{COOKIE}={cookie}".encode())]
    return Request({"type": "http", "method": "GET", "path": "/x", "headers": headers})


async def test_a_signed_in_staff_member_resolves_to_an_internal_caller(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    uid = await _user()
    cookie = await _login(backend, okta)
    caller = await SessionCookieResolver(COOKIE, backend).resolve(
        request_with(cookie), trusted_only=False
    )
    assert caller.user_uid == uuid.UUID(uid) and caller.user_type == "internal"
    assert not caller.trusted_service and caller.permissions == frozenset()


async def test_cookie_resolver_unknown_cookie_is_401_against_the_database(
    db: None, backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _user()
    cookie = await _login(backend, okta)
    resolver = SessionCookieResolver(COOKIE, backend)
    with pytest.raises(HTTPException) as caught:
        await resolver.resolve(request_with("not-a-session"), trusted_only=False)
    assert caught.value.status_code == 401

    await _exec("UPDATE onboard.\"user\" SET status = 'disabled'")  # disabled after sign-in
    with pytest.raises(HTTPException) as caught:
        await resolver.resolve(request_with(cookie), trusted_only=False)
    assert caught.value.status_code == 401
