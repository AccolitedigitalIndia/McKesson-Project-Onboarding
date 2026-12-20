"""A sign-in refused for want of a role lands on the "role being set up" page (staff BFF, MPL-351).

`build_auth_router(role_pending_redirect=True)`: a backend that raises `LoginRefused("no_role")`
creates no session and the browser is redirected to `Settings.pending_url`. Every other refusal,
and every router built without the flag, keeps the generic failure screen with a reference.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from auth_core.session_login import (
    LoginRefused,
    TokenSet,
    build_auth_router,
    install_session_login,
)
from auth_core.session_login import auth_router as auth_router_module
from auth_core.session_login.cookies import login_binding_cookie_name
from auth_core.session_login.reference import NO_ROLE_TAG, new_reference
from auth_core.session_login.sessions import PendingLogin, now
from auth_core.session_login.settings import Settings
from fastapi import FastAPI
from fastapi.testclient import TestClient

WEB = "http://localhost:5174"
ISSUER = "https://idp.test/oauth2/default"


class RefusingBackend:
    def __init__(self, reason: str) -> None:
        self.reason = reason
        self.logins = 0

    def cookie_max_age(self) -> int:
        return 60

    async def login(self, claims: dict[str, object], tokens: TokenSet, **_: Any) -> str:
        self.logins += 1
        raise LoginRefused(self.reason)

    async def authenticate(self, cookie: str) -> Any:  # pragma: no cover - not used here
        raise AssertionError

    async def logout(self, cookie: str) -> None:  # pragma: no cover - not used here
        raise AssertionError

    async def session_status(self, cookie: str, *, extend: bool) -> dict[str, int]:
        raise AssertionError  # pragma: no cover - not used here


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "issuer": ISSUER,
        "client_id": "0oa-test",
        "client_secret": "s3cret",
        "redirect_uri": f"{WEB}/auth/callback",
        "web_origin": WEB,
        "authorize_url": f"{ISSUER}/v1/authorize",
        "token_url": f"{ISSUER}/v1/token",
        "revoke_url": f"{ISSUER}/v1/revoke",
        "jwks_url": f"{ISSUER}/v1/keys",
        "cookie_secure": False,
        "session_idle_seconds": 1800,
        "session_absolute_seconds": 28800,
        "cookie_name": "staff_session",
        "login_failure_url": "http://localhost:5173/login/error?who=staff",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _callback(
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
    *,
    flag: bool,
    settings: Settings | None = None,
) -> tuple[Any, RefusingBackend, TestClient]:
    async def exchange(*_a: object, **_k: object) -> TokenSet:
        return TokenSet(access_token="at", id_token="it", refresh_token="rt", expires_in=3600)

    monkeypatch.setattr(auth_router_module, "exchange_code", exchange)
    monkeypatch.setattr(auth_router_module, "verify_oidc_token", lambda *_a, **_k: {"sub": "u"})
    cfg = settings or _settings()
    backend = RefusingBackend(reason)
    app = FastAPI()
    install_session_login(app, default_cookie_name="staff_session", required=False, settings=cfg)
    app.state.session_login.backend = backend
    app.include_router(build_auth_router(login_event="staff_login", role_pending_redirect=flag))
    client = TestClient(app, follow_redirects=False)
    app.state.session_login.store.put_pending(
        "st", PendingLogin(nonce="n", verifier="v", created_at=now())
    )
    client.cookies.set(login_binding_cookie_name(cfg), "st")
    return client.get("/auth/callback", params={"code": "c", "state": "st"}), backend, client


def test_no_role_goes_to_the_role_pending_page_and_makes_no_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response, backend, client = _callback(monkeypatch, "no_role", flag=True)
    assert response.status_code == 302
    assert response.headers["location"] == f"{WEB}/role-pending"  # the default page
    assert backend.logins == 1
    set_cookies = response.headers.get_list("set-cookie")
    assert not any(c.startswith("staff_session=") and "Max-Age=0" not in c for c in set_cookies)
    assert "staff_session" not in client.cookies


def test_the_pending_page_is_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _settings(staff_pending_url="http://localhost:5174/pending-elsewhere")
    response, _, _ = _callback(monkeypatch, "no_role", flag=True, settings=cfg)
    assert response.headers["location"] == "http://localhost:5174/pending-elsewhere"


@pytest.mark.parametrize("reason", ["no_user", "not_active", "no_tenant", "invalid_access_token"])
def test_any_other_refusal_keeps_the_failure_screen(
    monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    response, _, _ = _callback(monkeypatch, reason, flag=True)
    assert response.headers["location"].startswith(
        "http://localhost:5173/login/error?who=staff&ref="
    )


def test_without_the_flag_no_role_keeps_the_failure_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    response, _, _ = _callback(monkeypatch, "no_role", flag=False)
    assert response.headers["location"].startswith(
        "http://localhost:5173/login/error?who=staff&ref="
    )


# --- The reference says why, in a code only support can read (no role is R01) -------------------


def _ref(response: Any) -> str:
    return str(response.headers["location"]).split("ref=", 1)[1]


def test_a_no_role_refusal_carries_the_opaque_reason_code_in_its_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response, _, _ = _callback(monkeypatch, "no_role", flag=False)
    assert re.fullmatch(r"MCK-AUTH-R01-\d{5}", _ref(response))


@pytest.mark.parametrize("reason", ["no_user", "not_active", "no_tenant", "invalid_access_token"])
def test_any_other_refusal_keeps_the_plain_reference(
    monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    response, _, _ = _callback(monkeypatch, reason, flag=False)
    assert re.fullmatch(r"MCK-AUTH-\d{5}", _ref(response))


def test_new_reference_adds_a_tag_only_when_given_one() -> None:
    assert re.fullmatch(r"MCK-AUTH-\d{5}", new_reference())
    assert re.fullmatch(r"MCK-AUTH-R01-\d{5}", new_reference(tag=NO_ROLE_TAG))
    assert NO_ROLE_TAG == "R01"
