"""DPoP (RFC 9449): the proof on the token request and on each Management API call."""

from __future__ import annotations

import base64
import hashlib

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from okta_client import OktaAuthError, OktaOAuthTokenProvider, OktaUsersApiClient
from okta_client.oauth import OktaTokenError

ORG = "https://okta.test"


@pytest.fixture(scope="module")
def pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


class FakeOkta:
    def __init__(self, *, token_type: str = "DPoP", token_nonce: str | None = None) -> None:
        self.token_type = token_type
        self.token_nonce = token_nonce  # when set, the first token request is asked for a nonce
        self.token_proofs: list[str | None] = []
        self.api_requests: list[httpx.Request] = []
        self.api_nonce: str | None = None  # when set, the first API call is asked for a nonce

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/v1/token":
            self.token_proofs.append(request.headers.get("dpop"))
            if self.token_nonce and len(self.token_proofs) == 1:
                return httpx.Response(
                    400,
                    json={"error": "use_dpop_nonce"},
                    headers={"dpop-nonce": self.token_nonce},
                )
            return httpx.Response(
                200,
                json={"access_token": "tok", "token_type": self.token_type, "expires_in": 3600},
            )
        self.api_requests.append(request)
        if self.api_nonce and len(self.api_requests) == 1:
            return httpx.Response(
                401,
                headers={
                    "dpop-nonce": self.api_nonce,
                    "www-authenticate": 'DPoP error="use_dpop_nonce"',
                },
            )
        return httpx.Response(200, json={"id": "00u1"})


def provider(okta: FakeOkta, pem: str, *, dpop: bool = True) -> OktaOAuthTokenProvider:
    return OktaOAuthTokenProvider(
        httpx.AsyncClient(transport=httpx.MockTransport(okta.handle)),
        org_url=ORG,
        client_id="0oa1",
        private_key=pem,
        scopes=["okta.users.manage"],
        dpop=dpop,
    )


def client(okta: FakeOkta, tokens: OktaOAuthTokenProvider) -> OktaUsersApiClient:
    http = httpx.AsyncClient(base_url=ORG, transport=httpx.MockTransport(okta.handle))
    return OktaUsersApiClient(http, token_provider=tokens)


def claims(proof: str | None) -> dict[str, object]:
    assert proof is not None
    return jwt.decode(proof, options={"verify_signature": False})


async def test_the_token_request_carries_a_dpop_proof(pem: str) -> None:
    okta = FakeOkta()

    await provider(okta, pem).get_token()

    header = jwt.get_unverified_header(okta.token_proofs[0] or "")
    assert header["typ"] == "dpop+jwt" and header["alg"] == "ES256"
    assert "d" not in header["jwk"]  # the public key only
    body = claims(okta.token_proofs[0])
    assert body["htm"] == "POST" and body["htu"] == f"{ORG}/oauth2/v1/token"
    assert "ath" not in body


async def test_a_nonce_challenge_on_the_token_request_is_answered_once(pem: str) -> None:
    okta = FakeOkta(token_nonce="n-1")

    assert await provider(okta, pem).get_token() == "tok"

    assert len(okta.token_proofs) == 2
    assert claims(okta.token_proofs[1])["nonce"] == "n-1"


async def test_calls_carry_a_dpop_token_and_a_proof_bound_to_it(pem: str) -> None:
    okta = FakeOkta()

    await client(okta, provider(okta, pem)).get_user("a@b.com")

    request = okta.api_requests[0]
    assert request.headers["authorization"] == "DPoP tok"
    body = claims(request.headers["dpop"])
    assert body["htm"] == "GET" and body["htu"] == f"{ORG}/api/v1/users/a%40b.com"
    digest = hashlib.sha256(b"tok").digest()
    assert body["ath"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


async def test_each_call_has_its_own_proof(pem: str) -> None:
    okta = FakeOkta()
    users = client(okta, provider(okta, pem))

    await users.get_user("a@b.com")
    await users.get_user("a@b.com")

    first, second = (claims(r.headers["dpop"]) for r in okta.api_requests)
    assert first["jti"] != second["jti"]


async def test_a_resource_nonce_challenge_is_answered_once(pem: str) -> None:
    okta = FakeOkta()
    okta.api_nonce = "n-2"

    await client(okta, provider(okta, pem)).get_user("a@b.com")

    assert len(okta.api_requests) == 2
    assert claims(okta.api_requests[1].headers["dpop"])["nonce"] == "n-2"


async def test_dpop_off_sends_bearer_and_no_proof(pem: str) -> None:
    okta = FakeOkta(token_type="Bearer")

    await client(okta, provider(okta, pem, dpop=False)).get_user("a@b.com")

    assert okta.api_requests[0].headers["authorization"] == "Bearer tok"
    assert "dpop" not in okta.api_requests[0].headers
    assert okta.token_proofs == [None]


async def test_dpop_on_but_a_bearer_token_issued_is_refused(pem: str) -> None:
    okta = FakeOkta(token_type="Bearer")  # the Okta app's DPoP setting is off

    with pytest.raises(OktaTokenError, match="must match"):
        await provider(okta, pem).get_token()
    with pytest.raises(OktaAuthError):
        await client(okta, provider(okta, pem)).get_user("a@b.com")
    assert okta.api_requests == []


async def test_dpop_off_but_a_dpop_token_issued_is_refused(pem: str) -> None:
    okta = FakeOkta(token_type="DPoP")  # the Okta app requires DPoP

    with pytest.raises(OktaTokenError, match="must match"):
        await provider(okta, pem, dpop=False).get_token()
