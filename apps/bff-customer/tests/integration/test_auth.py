"""Tests for OIDC JWKS-based token verification in non-mock mode.

Uses synthetic RSA keypairs and monkeypatches PyJWKClient.fetch_data so
no real IdP or network access is involved. The mock-mode path is
covered incidentally by the rate-limit suite; these tests exclusively
exercise the production verification code path.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import jwt
import pytest
from app import auth
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from jwt import PyJWKClient
from jwt.algorithms import RSAAlgorithm
from starlette.requests import Request

_KID = "test-kid-1"
_ISSUER = "https://issuer.test/"
_AUDIENCE = "https://api.lasso.test"
_JWKS_URL = "https://issuer.test/.well-known/jwks.json"


@pytest.fixture(autouse=True)
def _production_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Force the non-mock path regardless of what the surrounding shell has set.
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.setenv("OIDC_JWKS_URL", _JWKS_URL)
    monkeypatch.setenv("OIDC_ISSUER", _ISSUER)
    monkeypatch.setenv("OIDC_AUDIENCE", _AUDIENCE)
    # tests/evals/conftest.py loads the developer's real .env at collection, so an
    # OIDC_CLIENT_ID set there would leak in and fail tokens that carry no cid.
    # Tests that exercise the cid check set it themselves.
    monkeypatch.delenv("OIDC_CLIENT_ID", raising=False)


@pytest.fixture(autouse=True)
def _reset_jwks_cache() -> Iterator[None]:
    auth._jwks_clients.clear()
    yield
    auth._jwks_clients.clear()


@pytest.fixture(scope="module")
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def _patch_jwks(monkeypatch: pytest.MonkeyPatch, rsa_key: rsa.RSAPrivateKey) -> None:
    jwk = json.loads(RSAAlgorithm.to_jwk(rsa_key.public_key()))
    jwk["kid"] = _KID
    jwk["alg"] = "RS256"
    jwk["use"] = "sig"
    jwk_set: dict[str, Any] = {"keys": [jwk]}
    monkeypatch.setattr(PyJWKClient, "fetch_data", lambda _self: jwk_set)


def _mint(
    rsa_key: rsa.RSAPrivateKey,
    *,
    iss: str = _ISSUER,
    aud: str | None = _AUDIENCE,
    exp_offset: int = 3600,
    kid: str = _KID,
    extra: dict[str, Any] | None = None,
) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": iss,
        "sub": "user-123",
        "exp": now + exp_offset,
        "iat": now,
        "email": "test@example.com",
        "groups": ["onboarding:user"],
        "org_id": "org-test-001",
    }
    if aud is not None:
        claims["aud"] = aud
    if extra:
        claims.update(extra)
    return jwt.encode(claims, rsa_key, algorithm="RS256", headers={"kid": kid})


def _request_with(token: str) -> Request:
    scope = {
        "type": "http",
        "headers": [(b"authorization", f"Bearer {token}".encode())],
    }
    return Request(scope)


def test_valid_token_yields_auth_context(rsa_key: rsa.RSAPrivateKey) -> None:
    ctx = auth.get_auth_context(_request_with(_mint(rsa_key)))
    assert ctx.user_id == "user-123"
    assert ctx.email == "test@example.com"
    assert ctx.org_id == "org-test-001"
    assert ctx.groups == ["onboarding:user"]


def test_wrong_audience_is_rejected(rsa_key: rsa.RSAPrivateKey) -> None:
    token = _mint(rsa_key, aud="https://api.wrong.test")
    with pytest.raises(HTTPException) as exc:
        auth.get_auth_context(_request_with(token))
    assert exc.value.status_code == 401


def test_wrong_issuer_is_rejected(rsa_key: rsa.RSAPrivateKey) -> None:
    token = _mint(rsa_key, iss="https://impostor.test/")
    with pytest.raises(HTTPException) as exc:
        auth.get_auth_context(_request_with(token))
    assert exc.value.status_code == 401


def test_expired_token_is_rejected(rsa_key: rsa.RSAPrivateKey) -> None:
    token = _mint(rsa_key, exp_offset=-60)
    with pytest.raises(HTTPException) as exc:
        auth.get_auth_context(_request_with(token))
    assert exc.value.status_code == 401


def test_tampered_signature_is_rejected(rsa_key: rsa.RSAPrivateKey) -> None:
    token = _mint(rsa_key)
    header, payload, sig = token.split(".")
    # Flip a middle character. The LAST character of a base64url-encoded
    # RS256 signature only carries 2 bits of real data (the other 4 are
    # trailing zeros from 2048-bit padding), so a naive flip there can
    # decode to identical bytes and PyJWT accepts the token as valid.
    mid = len(sig) // 2
    bad_sig = sig[:mid] + ("A" if sig[mid] != "A" else "B") + sig[mid + 1 :]
    tampered = f"{header}.{payload}.{bad_sig}"
    with pytest.raises(HTTPException) as exc:
        auth.get_auth_context(_request_with(tampered))
    assert exc.value.status_code == 401


def test_unknown_kid_is_rejected(rsa_key: rsa.RSAPrivateKey) -> None:
    token = _mint(rsa_key, kid="some-other-kid")
    with pytest.raises(HTTPException) as exc:
        auth.get_auth_context(_request_with(token))
    assert exc.value.status_code == 401


def test_missing_oidc_env_returns_500(
    rsa_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OIDC_JWKS_URL", raising=False)
    with pytest.raises(HTTPException) as exc:
        auth.get_auth_context(_request_with(_mint(rsa_key)))
    assert exc.value.status_code == 500


def test_audience_skipped_when_not_configured(
    rsa_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    # WorkOS AuthKit access tokens omit the aud claim. With OIDC_AUDIENCE
    # unset, verification must succeed for a token that has no aud either.
    monkeypatch.delenv("OIDC_AUDIENCE", raising=False)
    token = _mint(rsa_key, aud=None)
    ctx = auth.get_auth_context(_request_with(token))
    assert ctx.user_id == "user-123"


_CUSTOMER_CID = "0oa-customer-app"
_OTHER_APP_CID = "0oa-command-center-app"


def test_matching_client_id_is_accepted(
    rsa_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OIDC_CLIENT_ID", _CUSTOMER_CID)
    ctx = auth.get_auth_context(_request_with(_mint(rsa_key, extra={"cid": _CUSTOMER_CID})))
    assert ctx.user_id == "user-123"


def test_token_from_another_app_on_same_server_is_rejected(
    rsa_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two apps on one authorization server share iss, aud and signing keys.
    # Only `cid` differs, so it is the only thing that rejects this token.
    monkeypatch.setenv("OIDC_CLIENT_ID", _CUSTOMER_CID)
    token = _mint(rsa_key, extra={"cid": _OTHER_APP_CID})
    with pytest.raises(HTTPException) as exc:
        auth.get_auth_context(_request_with(token))
    assert exc.value.status_code == 401


def test_missing_cid_is_rejected_when_client_id_configured(
    rsa_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OIDC_CLIENT_ID", _CUSTOMER_CID)
    with pytest.raises(HTTPException) as exc:
        auth.get_auth_context(_request_with(_mint(rsa_key)))
    assert exc.value.status_code == 401


def test_cid_not_checked_when_client_id_not_configured(
    rsa_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Supabase and WorkOS tokens have no cid; leaving OIDC_CLIENT_ID unset keeps
    # them working.
    monkeypatch.delenv("OIDC_CLIENT_ID", raising=False)
    ctx = auth.get_auth_context(_request_with(_mint(rsa_key, extra={"cid": _OTHER_APP_CID})))
    assert ctx.user_id == "user-123"


def test_demo_mode_alone_does_not_activate_mock_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    # Regression: DEMO_MODE used to be OR'd with MOCK_AUTH, so a deployed
    # stack that shipped demoMode=true in Pulumi config silently enabled
    # /auth/mock-token even after Supabase was active. Keep the gates split.
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    monkeypatch.setenv("DEMO_MODE", "true")
    assert auth.is_mock_mode() is False


@pytest.mark.parametrize("environment", ["dev", "development", "staging", "production"])
def test_mock_auth_and_demo_mode_stay_off_in_a_deployed_environment(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    # `dev` is a deployed environment: the flags cannot switch the mock path on there.
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("MOCK_AUTH", "true")
    monkeypatch.setenv("DEMO_MODE", "true")
    assert auth.is_mock_mode() is False
    assert auth.is_demo_mode() is False
    assert auth.is_development_env() is False


def test_mock_auth_activates_mock_mode_in_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("MOCK_AUTH", "true")
    monkeypatch.delenv("DEMO_MODE", raising=False)
    assert auth.is_mock_mode() is True


def test_is_demo_mode_controlled_by_demo_mode_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    assert auth.is_demo_mode() is True
    monkeypatch.setenv("DEMO_MODE", "false")
    assert auth.is_demo_mode() is False


def test_missing_authorization_header_returns_401() -> None:
    scope = {"type": "http", "headers": []}
    with pytest.raises(HTTPException) as exc:
        auth.get_auth_context(Request(scope))
    assert exc.value.status_code == 401


def test_reads_groups_and_org_id_from_top_level(rsa_key: rsa.RSAPrivateKey) -> None:
    # Okta puts groups/org_id at the top level of the access token.
    token = _mint(
        rsa_key,
        extra={"groups": ["onboarding:admin"], "org_id": "org-top"},
    )
    ctx = auth.get_auth_context(_request_with(token))
    assert ctx.groups == ["onboarding:admin"]
    assert ctx.org_id == "org-top"


def test_whoami_returns_404_in_prod_without_token(rsa_key: rsa.RSAPrivateKey) -> None:
    # env fixture has already set ENVIRONMENT=production. No Authorization
    # header — in dev this would be 401. In prod it must be 404 so the
    # endpoint's existence isn't disclosed.
    from app.main import app
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        r = client.get("/auth/whoami")
    assert r.status_code == 404


def test_whoami_returns_404_in_prod_with_valid_token(rsa_key: rsa.RSAPrivateKey) -> None:
    # Even with an otherwise-valid token, prod must 404. Previously the
    # dev-gate ran AFTER Depends(get_auth_context), so a valid-token probe
    # got 404 while an empty probe got 401 — disclosing the endpoint.
    from app.main import app
    from fastapi.testclient import TestClient

    token = _mint(rsa_key)
    with TestClient(app) as client:
        r = client.get("/auth/whoami", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 404


def test_whoami_returns_200_in_dev_with_valid_token(
    rsa_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Override the autouse prod fixture so the dev-gate passes; auth then
    # resolves normally against the JWKS mock.
    monkeypatch.setenv("ENVIRONMENT", "local")
    from app.main import app
    from fastapi.testclient import TestClient

    token = _mint(rsa_key)
    with TestClient(app) as client:
        r = client.get("/auth/whoami", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert body["user_id"] == "user-123"
    assert body["email"] == "test@example.com"


def test_app_metadata_claim_is_ignored(rsa_key: rsa.RSAPrivateKey) -> None:
    # Legacy Supabase shape must grant nothing: a stray app_metadata claim
    # cannot inject groups or an org.
    token = _mint(
        rsa_key,
        extra={
            "groups": None,
            "org_id": None,
            "app_metadata": {"groups": ["onboarding:admin"], "org_id": "org-meta"},
        },
    )
    ctx = auth.get_auth_context(_request_with(token))
    assert ctx.groups == []
    assert ctx.org_id == ""
