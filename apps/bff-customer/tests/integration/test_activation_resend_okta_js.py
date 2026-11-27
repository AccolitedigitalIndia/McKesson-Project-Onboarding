"""'Request a new invitation' under SIGNIN_TRANSPORT=okta_js goes to the invitation service.

The invitation service is an httpx MockTransport. Whatever it answers (sent, nothing pending,
already active) the customer sees the same "invitation sent" step; only a failure shows the
support-reference screen.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from app.limiter import limiter
from app.main import create_app
from app.signin import install_signin, invitation_client
from app.signin.config import SigninConfig
from app.signin.okta_idx_gateway import OktaIdxGateway
from auth_core.session_login import InMemorySessionStore, Settings, install_session_login
from fastapi.testclient import TestClient

WEB_ORIGIN = "http://localhost:5173"
ORIGIN = {"origin": WEB_ORIGIN}
ISSUER = "https://customer.okta.example.test/oauth2/default"
SERVICE_URL = "http://invitation-service.test"
API_KEY = "shared-secret-key"
EMAIL = "amit.patel@patelophthalmology.example"

Handler = Callable[[httpx.Request], httpx.Response]
_RealAsyncClient = httpx.AsyncClient


@pytest.fixture(autouse=True)
def _reset_rate_limits() -> None:
    limiter.reset()


def _settings() -> Settings:
    return Settings(
        issuer=ISSUER,
        client_id="0oaCUSTOMER",
        client_secret="client-secret",
        redirect_uri=f"{WEB_ORIGIN}/auth/callback",
        web_origin=WEB_ORIGIN,
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
        token_url=f"{ISSUER}/v1/token",
        jwks_url=f"{ISSUER}/v1/keys",
        cookie_name="bff_customer_session",
    )


def _client(*, configured: bool = True) -> TestClient:
    app = create_app()
    install_session_login(
        app,
        default_cookie_name="bff_customer_session",
        required=False,
        settings=_settings(),
        store=InMemorySessionStore(),
    )
    install_signin(
        app,
        config=SigninConfig(
            transport="okta_js",
            invitation_service_url=SERVICE_URL if configured else "",
            invitation_service_api_key=API_KEY if configured else "",
        ),
        gateway=OktaIdxGateway(),
    )
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Script the invitation service: set ["handler"]; requests are recorded in ["calls"]."""
    state: dict[str, Any] = {"calls": [], "handler": lambda _: httpx.Response(200, json={})}

    def handle(request: httpx.Request) -> httpx.Response:
        state["calls"].append(request)
        response: httpx.Response = state["handler"](request)
        return response

    monkeypatch.setattr(
        invitation_client.httpx,
        "AsyncClient",
        lambda **kw: _RealAsyncClient(transport=httpx.MockTransport(handle), **kw),
    )
    return state


def request_invitation(client: TestClient, email: str = EMAIL) -> httpx.Response:
    return client.post("/auth/activation/request-invitation", json={"email": email}, headers=ORIGIN)


def test_a_pending_address_gets_a_new_invitation_through_the_invitation_service(
    service: dict[str, Any],
) -> None:
    body = request_invitation(_client()).json()

    assert body["step"] == "invitation_sent"
    (call,) = service["calls"]
    assert call.url == f"{SERVICE_URL}/invitationService/resend"
    assert call.headers["x-api-key"] == API_KEY
    assert call.content == b'{"email":"' + EMAIL.encode() + b'"}'


@pytest.mark.parametrize("status", [404, 409])
def test_nothing_pending_or_already_active_answers_the_same_as_sent(
    service: dict[str, Any], status: int
) -> None:
    service["handler"] = lambda _: httpx.Response(status, json={"detail": "x"})

    body = request_invitation(_client()).json()

    assert body["step"] == "invitation_sent"
    assert EMAIL not in str(body)


def test_an_invitation_service_failure_shows_the_failed_screen_with_a_reference(
    service: dict[str, Any],
) -> None:
    service["handler"] = lambda _: httpx.Response(502, json={"detail": "Okta request failed"})

    body = request_invitation(_client()).json()

    assert body["step"] == "failed"
    assert body["reference"]


def test_an_unreachable_invitation_service_shows_the_failed_screen(
    service: dict[str, Any],
) -> None:
    def boom(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    service["handler"] = boom

    assert request_invitation(_client()).json()["step"] == "failed"


def test_without_invitation_service_config_the_request_fails_visibly() -> None:
    body = request_invitation(_client(configured=False)).json()

    assert body["step"] == "failed"
    assert body["reference"]


def test_a_second_request_for_the_same_address_within_the_cooldown_sends_nothing(
    service: dict[str, Any],
) -> None:
    client = _client()
    request_invitation(client)
    assert request_invitation(client).json()["step"] == "invitation_sent"
    assert len(service["calls"]) == 1
