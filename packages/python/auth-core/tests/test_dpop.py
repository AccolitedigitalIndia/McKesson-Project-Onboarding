"""DPoP proofs and the token-request wiring (off by default, per-session key when on)."""

from __future__ import annotations

import asyncio

import httpx
import jwt
import pytest
from auth_core.session_login.dpop import generate_key, make_proof
from auth_core.session_login.oidc_client import TokenError, exchange_code
from auth_core.session_login.settings import Settings, load_settings
from jwt.algorithms import ECAlgorithm

TOKEN_URL = "https://idp.example.test/oauth2/default/v1/token"


def _settings(dpop: bool = False) -> Settings:
    return Settings(
        issuer="https://idp.example.test/oauth2/default",
        client_id="cid",
        client_secret="secret",
        redirect_uri="http://localhost/auth/callback",
        web_origin="http://localhost",
        cookie_secure=False,
        session_idle_seconds=60,
        session_absolute_seconds=600,
        token_url=TOKEN_URL,
        dpop_enabled=dpop,
    )


def test_proof_is_signed_by_the_key_and_bound_to_the_request() -> None:
    key = generate_key()
    proof = make_proof(key, method="post", url=TOKEN_URL + "?x=1", nonce="n1")

    header = jwt.get_unverified_header(proof)
    assert header["typ"] == "dpop+jwt" and header["alg"] == "ES256"
    assert "d" not in header["jwk"]  # the private part never leaves the server

    public = ECAlgorithm.from_jwk(header["jwk"])
    claims = jwt.decode(proof, public, algorithms=["ES256"])  # type: ignore[arg-type]
    assert claims["htm"] == "POST"
    assert claims["htu"] == TOKEN_URL  # query stripped
    assert claims["nonce"] == "n1"
    assert claims["jti"]


def _exchange(handler: httpx.MockTransport, dpop_key: dict[str, object] | None) -> object:
    async def run() -> object:
        async with httpx.AsyncClient(transport=handler) as client:
            return await exchange_code(
                client, _settings(), code="c", verifier="v", dpop_key=dpop_key
            )

    return asyncio.run(run())


def test_failed_exchange_keeps_only_the_oauth_error_fields() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": "invalid_grant",
                "error_description": "The authorization code is invalid or has expired.",
                "client_secret": "must-not-appear",
            },
        )

    with pytest.raises(TokenError) as raised:
        _exchange(httpx.MockTransport(handler), None)
    err = raised.value
    assert err.status_code == 400
    assert err.oauth_error == "invalid_grant"
    assert err.oauth_error_description == "The authorization code is invalid or has expired."
    assert "must-not-appear" not in repr(vars(err)) + str(err)


def test_failed_exchange_with_a_non_json_body_has_no_error_fields() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="<html>nope</html>")

    with pytest.raises(TokenError) as raised:
        _exchange(httpx.MockTransport(handler), None)
    assert raised.value.oauth_error is None
    assert raised.value.oauth_error_description is None


def test_no_dpop_header_without_a_key() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"access_token": "at", "token_type": "Bearer"})

    _exchange(httpx.MockTransport(handler), None)
    assert "dpop" not in seen[0].headers


def test_retries_once_with_the_server_nonce_and_accepts_dpop_tokens() -> None:
    calls: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        if len(calls) == 1:
            return httpx.Response(
                400, json={"error": "use_dpop_nonce"}, headers={"DPoP-Nonce": "srv-nonce"}
            )
        return httpx.Response(200, json={"access_token": "at", "token_type": "DPoP"})

    tokens = _exchange(httpx.MockTransport(handler), generate_key())
    assert len(calls) == 2
    assert (
        jwt.decode(calls[1].headers["dpop"], options={"verify_signature": False})["nonce"]
        == "srv-nonce"
    )
    assert tokens.token_type == "DPoP"  # type: ignore[attr-defined]


def test_bearer_token_is_rejected_when_dpop_was_requested() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"access_token": "at", "token_type": "Bearer"})

    with pytest.raises(TokenError, match="not sender-constrained"):
        _exchange(httpx.MockTransport(handler), generate_key())


def test_flag_defaults_off_and_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OKTA_ISSUER", "https://idp.example.test/oauth2/default")
    monkeypatch.setenv("OKTA_CLIENT_ID", "cid")
    monkeypatch.setenv("OKTA_CLIENT_SECRET", "s")
    monkeypatch.setenv("OKTA_REDIRECT_URI", "http://localhost/auth/callback")
    monkeypatch.delenv("OKTA_DPOP_ENABLED", raising=False)
    assert load_settings().dpop_enabled is False
    monkeypatch.setenv("OKTA_DPOP_ENABLED", "true")
    assert load_settings().dpop_enabled is True
