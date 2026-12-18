"""OAuth client credentials: token fetch, cache, renewal on 401, errors, and no secret leaks."""

from __future__ import annotations

import httpx
import pytest

from integration_core import (
    AuthError,
    HttpTransport,
    OAuthClientCredentials,
    OAuthConfig,
    RetryableError,
    RetryPolicy,
    UnexpectedResponseError,
)

TOKEN_URL = "https://login.vendor.example/oauth/token"
API = "https://vendor.example/api/"
CONFIG = OAuthConfig(token_url=TOKEN_URL, client_id="cid", client_secret="s3cret", scope="read")


class Vendor:
    """A fake token endpoint and API. Token n is ``tok-n``; the API takes those in ``valid``."""

    def __init__(self, *, expires_in: int = 3600, token_status: int = 200) -> None:
        self.issued = 0
        self.valid: set[str] = set()
        self.expires_in = expires_in
        self.token_status = token_status
        self.token_requests: list[httpx.Request] = []
        self.api_auth: list[str | None] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == TOKEN_URL:
            self.token_requests.append(request)
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "invalid_client"})
            self.issued += 1
            token = f"tok-{self.issued}"
            self.valid.add(token)
            return httpx.Response(
                200,
                json={"access_token": token, "token_type": "bearer", "expires_in": self.expires_in},
            )
        header = request.headers.get("authorization")
        self.api_auth.append(header)
        if header and header.removeprefix("Bearer ") in self.valid:
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(401)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def build(
    vendor: Vendor, clock: Clock | None = None, config: OAuthConfig = CONFIG
) -> tuple[OAuthClientCredentials, HttpTransport]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(vendor.handle))
    auth = OAuthClientCredentials(config, http, adapter="acme", clock=clock or Clock())
    transport = HttpTransport(
        http, adapter="acme", auth=auth, retry=RetryPolicy(max_retries=0, jitter=False)
    )
    return auth, transport


async def call(transport: HttpTransport) -> httpx.Response:
    return await transport.request("GET", API, operation="acme.read", idempotent=True)


async def test_every_call_carries_the_token_and_one_token_serves_many_calls() -> None:
    vendor = Vendor()
    _, transport = build(vendor)
    await call(transport)
    await call(transport)
    assert vendor.api_auth == ["Bearer tok-1", "Bearer tok-1"]
    assert len(vendor.token_requests) == 1


async def test_the_token_request_uses_basic_auth_and_the_client_credentials_grant() -> None:
    vendor = Vendor()
    _, transport = build(vendor)
    await call(transport)
    request = vendor.token_requests[0]
    assert request.headers["authorization"].startswith("Basic ")
    body = request.content.decode()
    assert "grant_type=client_credentials" in body and "scope=read" in body
    assert "s3cret" not in body


async def test_body_style_sends_the_id_and_secret_in_the_form() -> None:
    vendor = Vendor()
    config = OAuthConfig(TOKEN_URL, "cid", "s3cret", client_auth="body", audience="https://api")
    _, transport = build(vendor, config=config)
    await call(transport)
    request = vendor.token_requests[0]
    assert "authorization" not in request.headers
    body = request.content.decode()
    assert "client_id=cid" in body and "client_secret=s3cret" in body and "audience=" in body


async def test_a_token_is_renewed_before_it_expires() -> None:
    vendor, clock = Vendor(expires_in=120), Clock()  # 120 s lifetime, 60 s margin
    _, transport = build(vendor, clock)
    await call(transport)
    clock.now = 59
    await call(transport)
    clock.now = 61
    await call(transport)
    assert vendor.api_auth == ["Bearer tok-1", "Bearer tok-1", "Bearer tok-2"]


async def test_a_401_renews_the_token_once_and_repeats_the_call() -> None:
    vendor = Vendor()
    _, transport = build(vendor)
    await call(transport)
    vendor.valid.clear()  # the vendor revoked tok-1
    response = await call(transport)
    assert response.status_code == 200
    assert vendor.api_auth == ["Bearer tok-1", "Bearer tok-1", "Bearer tok-2"]


async def test_a_401_with_a_fresh_token_is_an_auth_error_after_one_renewal() -> None:
    vendor = Vendor()
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda r: vendor.handle(r) if str(r.url) == TOKEN_URL else httpx.Response(401)
        )
    )
    auth = OAuthClientCredentials(CONFIG, http, adapter="acme")
    transport = HttpTransport(http, adapter="acme", auth=auth)
    with pytest.raises(AuthError):
        await call(transport)
    assert len(vendor.token_requests) == 2


async def test_refused_client_credentials_are_an_auth_error() -> None:
    vendor = Vendor(token_status=401)
    _, transport = build(vendor)
    with pytest.raises(AuthError) as caught:
        await call(transport)
    assert caught.value.code == "http_401" and vendor.api_auth == []


async def test_a_token_endpoint_outage_is_retryable() -> None:
    vendor = Vendor(token_status=503)
    _, transport = build(vendor)
    with pytest.raises(RetryableError):
        await call(transport)


async def test_a_token_answer_without_a_token_is_unexpected() -> None:
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"nope": 1}))
    )
    auth = OAuthClientCredentials(CONFIG, http, adapter="acme")
    with pytest.raises(UnexpectedResponseError):
        await auth.headers()


def test_from_env_reads_the_vendor_settings() -> None:
    env = {
        "ACME_OAUTH_TOKEN_URL": TOKEN_URL,
        "ACME_OAUTH_CLIENT_ID": "cid",
        "ACME_OAUTH_CLIENT_SECRET": "s3cret",
        "ACME_OAUTH_SCOPE": "read write",
    }
    config = OAuthConfig.from_env("acme", env)
    assert config is not None and config.scope == "read write" and config.client_auth == "basic"
    assert OAuthConfig.from_env("other", env) is None


def test_a_partial_or_insecure_config_stops_the_start_without_printing_the_secret() -> None:
    partial = {"ACME_OAUTH_TOKEN_URL": TOKEN_URL, "ACME_OAUTH_CLIENT_ID": "x"}
    with pytest.raises(ValueError, match="ACME_OAUTH_CLIENT_SECRET"):
        OAuthConfig.from_env("acme", partial)
    with pytest.raises(ValueError, match="https"):
        OAuthConfig("http://insecure.example/token", "cid", "s3cret")
    assert "s3cret" not in repr(CONFIG)
