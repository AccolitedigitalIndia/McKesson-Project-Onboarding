"""Okta interaction-code exchange: the browser signs in, the server redeems the code."""

from __future__ import annotations

import asyncio
from urllib.parse import parse_qs

import httpx
import pytest
from auth_core.session_login.oidc_client import TokenError, exchange_interaction_code
from auth_core.session_login.settings import Settings

TOKEN_URL = "https://idp.example.test/oauth2/default/v1/token"


def _settings() -> Settings:
    return Settings(
        issuer="https://idp.example.test/oauth2/default",
        client_id="cid",
        client_secret="the-client-secret",
        redirect_uri="http://localhost/auth/callback",
        web_origin="http://localhost",
        cookie_secure=False,
        session_idle_seconds=60,
        session_absolute_seconds=600,
        token_url=TOKEN_URL,
    )


def _run(handler: httpx.MockTransport) -> object:
    async def run() -> object:
        async with httpx.AsyncClient(transport=handler) as client:
            return await exchange_interaction_code(
                client, _settings(), interaction_code="the-code", verifier="the-verifier"
            )

    return asyncio.run(run())


def test_exchange_interaction_code_posts_form_with_secret_and_verifier() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["form"] = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        return httpx.Response(
            200,
            json={
                "access_token": "at",
                "id_token": "idt",
                "refresh_token": "rt",
                "expires_in": 1200,
                "token_type": "Bearer",
            },
        )

    tokens = _run(httpx.MockTransport(handler))

    assert seen["url"] == TOKEN_URL
    assert seen["form"] == {
        "client_id": "cid",
        "client_secret": "the-client-secret",
        "grant_type": "interaction_code",
        "interaction_code": "the-code",
        "code_verifier": "the-verifier",
    }
    assert tokens.access_token == "at"  # type: ignore[attr-defined]
    assert tokens.id_token == "idt"  # type: ignore[attr-defined]
    assert tokens.refresh_token == "rt"  # type: ignore[attr-defined]
    assert tokens.expires_in == 1200  # type: ignore[attr-defined]


def test_exchange_interaction_code_rejected_raises_token_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(TokenError) as raised:
        _run(httpx.MockTransport(handler))
    assert raised.value.oauth_error == "invalid_grant"
