"""okta_js transport, lost passkey (3.11 / 3.12): hold the identity, replace the passkey, sign in.

The Okta token endpoint and key set are the fakes from test_signin_okta_js; the Management API
calls go to a fake replacer. Covers: no session before the new passkey, "Not now", the offer
only after a verified sign-in, and that nothing happens when the replacement is not configured.
"""

# ruff: noqa: F811
from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.signin import install_signin
from app.signin.config import SigninConfig
from app.signin.gateway import GatewayError
from app.signin.okta_idx_gateway import OktaIdxGateway
from auth_core.session_login import InMemorySessionStore, install_session_login
from fastapi.testclient import TestClient

from tests.integration.test_signin_okta_js import (  # noqa: F401  (fixtures used here)
    COOKIE,
    ORIGIN,
    STAFF_URL,
    TXN_COOKIE,
    USER,
    FakeOkta,
    _reset_rate_limits,
    _settings,
    complete,
    okta,
    start,
)

LOST = "/auth/signin/okta/lost-passkey"


class FakeReplacer:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.replaced: list[dict[str, Any]] = []
        self.fail_replace = False

    async def start(self, okta_user_id: str) -> tuple[str, dict[str, Any]]:
        self.started.append(okta_user_id)
        return "factor-1", {"challenge": "abc", "user": {"id": okta_user_id}}

    async def replace(
        self, okta_user_id: str, factor_id: str, credential: dict[str, Any], **kw: Any
    ) -> list[str]:
        if self.fail_replace:
            raise GatewayError("old passkeys could not all be removed")
        self.replaced.append({"user": okta_user_id, "factor": factor_id, "cred": credential, **kw})
        return ["cred-old"]


def build(okta: FakeOkta, replacer: FakeReplacer | None) -> tuple[TestClient, InMemorySessionStore]:
    from app.main import create_app

    app = create_app()
    store = InMemorySessionStore()
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=_settings(),
        store=store,
        http_client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(okta.handler)),
    )
    install_signin(
        app,
        config=SigninConfig(
            transport="okta_js",
            staff_email_domains=frozenset({"mckesson.example"}),
            staff_signin_url=STAFF_URL,
        ),
        gateway=OktaIdxGateway(replacer),  # type: ignore[arg-type]
    )
    return TestClient(app, follow_redirects=False), store


@pytest.fixture
def replacer() -> FakeReplacer:
    return FakeReplacer()


@pytest.fixture
def client(okta: FakeOkta, replacer: FakeReplacer) -> TestClient:
    return build(okta, replacer)[0]


def lost_then_complete(client: TestClient) -> httpx.Response:
    state = start(client)["state"]
    assert client.post(LOST, headers=ORIGIN).status_code == 204
    return complete(client, state)


def test_lost_passkey_holds_the_identity_and_starts_no_session(client: TestClient) -> None:
    resp = lost_then_complete(client)

    assert resp.status_code == 200
    assert resp.json()["step"] == "replace_passkey"
    assert client.get("/auth/me").status_code == 401  # no session before the new passkey
    assert client.cookies.get(TXN_COOKIE)  # the held attempt


def test_new_passkey_replaces_then_signs_in(client: TestClient, replacer: FakeReplacer) -> None:
    lost_then_complete(client)

    opts = client.post("/auth/signin/passkey/replace/options", headers=ORIGIN)
    assert opts.json()["step"] == "replace_passkey"
    assert opts.json()["passkeyOptions"]["challenge"] == "abc"
    assert replacer.started == ["00uPATEL"]  # the Okta user comes from the verified token

    done = client.post(
        "/auth/signin/passkey/replace",
        json={"credential": {"id": "new", "response": {}}},
        headers=ORIGIN,
    )
    assert done.json()["step"] == "done"
    assert replacer.replaced[0]["user"] == "00uPATEL"
    assert replacer.replaced[0]["factor"] == "factor-1"
    assert replacer.replaced[0]["owner_email"] == USER
    assert client.get("/auth/me").json()["email"] == USER


def test_not_now_signs_in_and_changes_nothing(client: TestClient, replacer: FakeReplacer) -> None:
    lost_then_complete(client)

    done = client.post("/auth/signin/passkey/replace/skip", headers=ORIGIN)

    assert done.json()["step"] == "done"
    assert replacer.started == [] and replacer.replaced == []
    assert client.get("/auth/me").json()["email"] == USER


def test_failed_replacement_offers_a_retry_and_keeps_the_attempt(
    client: TestClient, replacer: FakeReplacer
) -> None:
    lost_then_complete(client)
    client.post("/auth/signin/passkey/replace/options", headers=ORIGIN)
    replacer.fail_replace = True

    failed = client.post(
        "/auth/signin/passkey/replace",
        json={"credential": {"id": "n", "response": {}}},
        headers=ORIGIN,
    )

    assert failed.json()["step"] == "replace_passkey"
    assert failed.json()["error"] == "passkey_failed"
    assert client.get("/auth/me").status_code == 401  # not signed in until it works or Not now


def test_without_the_lost_mark_sign_in_is_normal(client: TestClient) -> None:
    state = start(client)["state"]

    resp = complete(client, state)

    assert resp.json()["step"] == "done"
    assert client.get("/auth/me").json()["email"] == USER


def test_the_mark_alone_gives_no_access(client: TestClient) -> None:
    start(client)
    client.post(LOST, headers=ORIGIN)

    # No verified sign-in: the replace routes have nothing held to act on.
    opts = client.post("/auth/signin/passkey/replace/options", headers=ORIGIN)
    assert opts.json().get("passkeyOptions") is None
    assert client.get("/auth/me").status_code == 401


def test_a_wrong_state_does_not_reach_the_offer(client: TestClient) -> None:
    start(client)
    client.post(LOST, headers=ORIGIN)

    resp = complete(client, "not-the-state")

    assert resp.json()["step"] != "replace_passkey"
    assert client.get("/auth/me").status_code == 401


def test_not_configured_the_lost_mark_is_ignored(okta: FakeOkta) -> None:
    client, _ = build(okta, None)
    state = start(client)["state"]
    assert client.post(LOST, headers=ORIGIN).status_code == 204

    resp = complete(client, state)

    assert resp.json()["step"] == "done"  # signs in; no 3.12 offer
    assert client.get("/auth/me").json()["email"] == USER
