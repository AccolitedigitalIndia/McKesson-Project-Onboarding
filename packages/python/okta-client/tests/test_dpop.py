"""DPoP (RFC 9449): the proof on the token request and on each Management API call."""

from __future__ import annotations

import base64
import hashlib
from urllib.parse import parse_qs, unquote, urlsplit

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
    def __init__(
        self,
        *,
        token_type: str = "DPoP",
        token_nonce: str | None = None,
        always_challenge: bool = False,
    ) -> None:
        self.token_type = token_type
        self.token_nonce = token_nonce  # when set, the first token request is asked for a nonce
        self.always_challenge = always_challenge  # ... and with this, every one is
        self.token_proofs: list[str | None] = []
        self.token_jtis: list[str] = []  # the jti of each client assertion Okta was sent
        self.api_requests: list[httpx.Request] = []
        self.api_nonce: str | None = None  # when set, the first API call is asked for a nonce

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/v1/token":
            self.token_proofs.append(request.headers.get("dpop"))
            assertion = parse_qs(request.content.decode())["client_assertion"][0]
            jti = str(jwt.decode(assertion, options={"verify_signature": False})["jti"])
            if jti in self.token_jtis:
                # Okta spends an assertion on first sight, even on a nonce challenge (MPL339-D17).
                return httpx.Response(
                    400,
                    json={
                        "error": "invalid_client",
                        "error_description": "client_assertion_already_used",
                    },
                )
            self.token_jtis.append(jti)
            if self.token_nonce and (self.always_challenge or len(self.token_proofs) == 1):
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
        proof = request.headers.get("dpop")
        if proof and urlsplit(str(claims(proof)["htu"])).path != unquote(
            request.url.raw_path.decode()
        ):
            # What Okta does: htu must equal the decoded path (seen against a real org, MPL-1057).
            return httpx.Response(
                400,
                headers={
                    "www-authenticate": 'DPoP error="invalid_dpop_proof", '
                    "error_description=\"'htu' claim in the DPoP proof JWT is invalid.\""
                },
            )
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
    # The fake refuses a repeated jti, so a reused assertion would already have failed above; this
    # pins that two different assertions were accepted (MPL339-D17).
    assert len(okta.token_jtis) == 2


async def test_a_second_nonce_challenge_on_the_token_request_is_not_answered_again(
    pem: str,
) -> None:
    okta = FakeOkta(token_nonce="n-1", always_challenge=True)

    with pytest.raises(OktaTokenError) as caught:
        await provider(okta, pem).get_token()

    assert caught.value.code == "use_dpop_nonce"
    assert len(okta.token_proofs) == 2  # one retry, no more
    assert len(okta.token_jtis) == 2  # each attempt signed its own assertion


async def test_calls_carry_a_dpop_token_and_a_proof_bound_to_it(pem: str) -> None:
    okta = FakeOkta()

    await client(okta, provider(okta, pem)).get_user("a@b.com")

    request = okta.api_requests[0]
    assert request.headers["authorization"] == "DPoP tok"
    body = claims(request.headers["dpop"])
    assert body["htm"] == "GET" and body["htu"] == f"{ORG}/api/v1/users/a@b.com"
    digest = hashlib.sha256(b"tok").digest()
    assert body["ath"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


@pytest.mark.parametrize(
    "login", ["a.b@clinic.example", "a+b@clinic.example", "o'b@clinic.example"]
)
@pytest.mark.parametrize("call", ["get_user", "get_user_state"])
async def test_a_read_by_login_signs_the_decoded_path(pem: str, call: str, login: str) -> None:
    okta = FakeOkta()

    await getattr(client(okta, provider(okta, pem)), call)(login)

    request = okta.api_requests[0]
    assert "@" not in request.url.raw_path.decode()  # the URL on the wire is still encoded
    htu = str(claims(request.headers["dpop"])["htu"])
    assert htu == f"{ORG}/api/v1/users/{login}"  # the proof names the decoded path


@pytest.mark.parametrize("answer", [400, 401])
async def test_a_refused_proof_is_named_not_reported_as_a_plain_failure(
    pem: str, answer: int
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/v1/token":
            return FakeOkta().handle(request)
        return httpx.Response(
            answer, headers={"www-authenticate": 'DPoP error="invalid_dpop_proof"'}
        )

    tokens = OktaOAuthTokenProvider(
        httpx.AsyncClient(transport=httpx.MockTransport(refuse)),
        org_url=ORG,
        client_id="0oa1",
        private_key=pem,
        scopes=["okta.users.manage"],
        dpop=True,
    )
    users = OktaUsersApiClient(
        httpx.AsyncClient(base_url=ORG, transport=httpx.MockTransport(refuse)),
        token_provider=tokens,
    )

    with pytest.raises(OktaAuthError) as caught:
        await users.get_user("a@b.com")

    assert caught.value.code == "invalid_dpop_proof"
    assert caught.value.status_code == answer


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
    assert len(okta.token_jtis) == 1  # one assertion for the one token request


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


async def test_a_nonce_sent_on_a_success_is_used_by_the_next_proof(pem: str) -> None:
    # A server may rotate its nonce on any answer; keeping it saves the challenge round trip.
    okta = FakeOkta()
    users = client(okta, provider(okta, pem))
    original = okta.handle

    def rotating(request: httpx.Request) -> httpx.Response:
        response = original(request)
        if request.url.path != "/oauth2/v1/token":
            return httpx.Response(200, json={"id": "00u1"}, headers={"dpop-nonce": "n-rot"})
        return response

    users = OktaUsersApiClient(
        httpx.AsyncClient(base_url=ORG, transport=httpx.MockTransport(rotating)),
        token_provider=provider(okta, pem),
    )
    await users.get_user("a@b.com")
    await users.get_user("a@b.com")

    assert "nonce" not in claims(okta.api_requests[0].headers["dpop"])
    assert claims(okta.api_requests[1].headers["dpop"])["nonce"] == "n-rot"
    assert len(okta.api_requests) == 2  # no challenge round trip


async def test_a_second_nonce_challenge_is_not_retried_again(pem: str) -> None:
    okta = FakeOkta()
    tokens = provider(okta, pem)

    def always_challenged(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/v1/token":
            return okta.handle(request)
        okta.api_requests.append(request)
        return httpx.Response(
            401,
            headers={"dpop-nonce": "n-x", "www-authenticate": 'DPoP error="use_dpop_nonce"'},
        )

    users = OktaUsersApiClient(
        httpx.AsyncClient(base_url=ORG, transport=httpx.MockTransport(always_challenged)),
        token_provider=tokens,
    )
    with pytest.raises(OktaAuthError):
        await users.get_user("a@b.com")

    # One challenge answered, then the ordinary 401 path (one new token), then it gives up.
    assert len(okta.api_requests) <= 3


async def test_a_rejected_proof_does_not_throw_away_the_token(pem: str) -> None:
    # `invalid_dpop_proof` (for example a clock that is off) is not a bad token: asking Okta for a
    # new one would not help.
    okta = FakeOkta()

    def bad_proof(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/v1/token":
            return okta.handle(request)
        okta.api_requests.append(request)
        return httpx.Response(401, headers={"www-authenticate": 'DPoP error="invalid_dpop_proof"'})

    users = OktaUsersApiClient(
        httpx.AsyncClient(base_url=ORG, transport=httpx.MockTransport(bad_proof)),
        token_provider=provider(okta, pem),
    )
    with pytest.raises(OktaAuthError) as raised:
        await users.get_user("a@b.com")

    assert raised.value.code == "invalid_dpop_proof"
    assert len(okta.api_requests) == 1  # not repeated
    assert len(okta.token_proofs) == 1  # no second token request


def test_a_proof_has_the_claims_and_header_rfc_9449_asks_for() -> None:
    from okta_client.dpop import DPoPKey

    key = DPoPKey()
    token = "access-token"
    proof = key.proof(
        method="get", url="https://Okta.test/api/v1/users/x?q=1#frag", access_token=token
    )

    header = jwt.get_unverified_header(proof)
    assert header["typ"] == "dpop+jwt" and header["alg"] == "ES256"
    assert set(header["jwk"]) == {"kty", "crv", "x", "y"}  # the public half only, no "d"
    body = jwt.decode(
        proof,
        jwt.PyJWK(header["jwk"]).key,  # the signature verifies against the embedded key
        algorithms=["ES256"],
        options={"verify_iat": False},
    )
    assert body["htm"] == "GET"  # upper-cased
    assert body["htu"] == "https://Okta.test/api/v1/users/x"  # no query, no fragment
    digest = hashlib.sha256(token.encode()).digest()
    assert body["ath"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert "nonce" not in body
    assert key.proof(method="GET", url="https://okta.test/x") != key.proof(
        method="GET", url="https://okta.test/x"
    )  # a new jti each time
