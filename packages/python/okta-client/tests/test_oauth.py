"""OktaOAuthTokenProvider and the client's Bearer auth, against httpx.MockTransport.

No network: Okta's token endpoint and Management API are fakes, and the key is generated here.
"""

from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
import structlog
import structlog.testing
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from okta_client import (
    OktaAuthError,
    OktaOAuthTokenProvider,
    OktaTokenError,
    OktaUnavailableError,
    OktaUsersApiClient,
)

ORG = "https://okta.test"
TOKEN_URL = f"{ORG}/oauth2/v1/token"
CLIENT_ID = "0oaSERVICE"


def _pem(key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture(scope="module")
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeOkta:
    """Token endpoint plus a users endpoint; records what it was sent."""

    def __init__(self, *, expires_in: int = 3600) -> None:
        self.expires_in = expires_in
        self.token_forms: list[dict[str, str]] = []
        self.api_auth: list[str | None] = []
        self.issued = 0
        self.token_status = 200
        self.token_body: dict[str, object] | None = None
        self.reject_next_api_calls = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/v1/token":
            self.token_forms.append(
                {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            )
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "invalid_client"})
            if self.token_body is not None:
                return httpx.Response(200, json=self.token_body)
            self.issued += 1
            return httpx.Response(
                200,
                json={
                    "access_token": f"access-{self.issued}",
                    "token_type": "Bearer",
                    "expires_in": self.expires_in,
                    "scope": "okta.users.manage",
                },
            )
        self.api_auth.append(request.headers.get("authorization"))
        if self.reject_next_api_calls > 0:
            self.reject_next_api_calls -= 1
            return httpx.Response(401, json={"errorCode": "E0000011", "errorSummary": "Invalid"})
        return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})


def make_provider(
    okta: FakeOkta,
    key: rsa.RSAPrivateKey,
    clock: Clock | None = None,
    **kwargs: object,
) -> OktaOAuthTokenProvider:
    http = httpx.AsyncClient(transport=httpx.MockTransport(okta.handle))
    return OktaOAuthTokenProvider(
        http,
        org_url=ORG,
        client_id=CLIENT_ID,
        private_key=_pem(key),
        scopes=["okta.users.manage"],
        clock=clock or Clock(),
        **kwargs,  # type: ignore[arg-type]
    )


async def test_the_token_request_carries_a_signed_client_assertion(
    rsa_key: rsa.RSAPrivateKey,
) -> None:
    okta = FakeOkta()
    provider = make_provider(okta, rsa_key, key_id="key-1")

    assert await provider.get_token() == "access-1"

    form = okta.token_forms[0]
    assert form["grant_type"] == "client_credentials"
    assert form["scope"] == "okta.users.manage"
    assert form["client_assertion_type"] == (
        "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
    )
    header = jwt.get_unverified_header(form["client_assertion"])
    assert header["alg"] == "RS256"
    assert header["kid"] == "key-1"
    # Signed by our key, issued by and for the right parties, and short lived.
    claims = jwt.decode(
        form["client_assertion"],
        rsa_key.public_key(),
        algorithms=["RS256"],
        audience=TOKEN_URL,
        options={"verify_exp": False, "verify_iat": False},
    )
    assert claims["iss"] == claims["sub"] == CLIENT_ID
    assert claims["exp"] - claims["iat"] <= 300
    assert claims["jti"]


async def test_the_assertion_is_unique_per_request(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta(expires_in=3600)
    clock = Clock()
    provider = make_provider(okta, rsa_key, clock)
    await provider.get_token()
    clock.now += 3600  # expired, so the second call asks again
    await provider.get_token()
    jtis = {
        jwt.decode(f["client_assertion"], options={"verify_signature": False})["jti"]
        for f in okta.token_forms
    }
    assert len(jtis) == 2


def _jwk(key: rsa.RSAPrivateKey, kid: str | None = "okta-kid") -> str:
    data = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key))
    if kid:
        data["kid"] = kid
    return json.dumps(data)


async def test_a_jwk_private_key_signs_and_its_kid_is_used(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta()
    http = httpx.AsyncClient(transport=httpx.MockTransport(okta.handle))
    provider = OktaOAuthTokenProvider(
        http, org_url=ORG, client_id=CLIENT_ID, private_key=_jwk(rsa_key), scopes=["s"]
    )

    await provider.get_token()

    assertion = okta.token_forms[0]["client_assertion"]
    assert jwt.get_unverified_header(assertion)["kid"] == "okta-kid"
    jwt.decode(
        assertion,
        rsa_key.public_key(),
        algorithms=["RS256"],
        audience=TOKEN_URL,
        options={"verify_exp": False, "verify_iat": False},
    )


async def test_an_explicit_key_id_wins_over_the_jwk_kid(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta()
    http = httpx.AsyncClient(transport=httpx.MockTransport(okta.handle))
    provider = OktaOAuthTokenProvider(
        http,
        org_url=ORG,
        client_id=CLIENT_ID,
        private_key=_jwk(rsa_key),
        scopes=["s"],
        key_id="configured-kid",
    )
    await provider.get_token()
    assert jwt.get_unverified_header(okta.token_forms[0]["client_assertion"])["kid"] == (
        "configured-kid"
    )


@pytest.mark.parametrize("bad", ["{not json", "{}", '{"kty":"RSA","n":"x","e":"AQAB"}'])
async def test_a_broken_or_public_only_jwk_is_refused_at_construction(bad: str) -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(FakeOkta().handle))
    with pytest.raises(OktaTokenError) as err:
        OktaOAuthTokenProvider(
            http, org_url=ORG, client_id=CLIENT_ID, private_key=bad, scopes=["s"]
        )
    assert err.value.retryable is False


async def test_no_kid_header_without_a_key_id(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta()
    await make_provider(okta, rsa_key).get_token()
    assert "kid" not in jwt.get_unverified_header(okta.token_forms[0]["client_assertion"])


async def test_an_ec_key_signs_with_es256() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    okta = FakeOkta()
    http = httpx.AsyncClient(transport=httpx.MockTransport(okta.handle))
    provider = OktaOAuthTokenProvider(
        http,
        org_url=ORG,
        client_id=CLIENT_ID,
        private_key=_pem(key),
        scopes=["okta.users.manage"],
        algorithm="ES256",
    )
    await provider.get_token()
    assert jwt.get_unverified_header(okta.token_forms[0]["client_assertion"])["alg"] == "ES256"


async def test_the_token_is_cached_until_shortly_before_it_expires(
    rsa_key: rsa.RSAPrivateKey,
) -> None:
    okta = FakeOkta(expires_in=3600)
    clock = Clock()
    provider = make_provider(okta, rsa_key, clock)

    assert await provider.get_token() == "access-1"
    clock.now += 3000  # well inside the lifetime
    assert await provider.get_token() == "access-1"
    assert len(okta.token_forms) == 1

    clock.now += 541  # inside the 60 second safety margin of the 3600 second expiry
    assert await provider.get_token() == "access-2"
    assert len(okta.token_forms) == 2


async def test_concurrent_callers_share_one_token_request(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta()
    provider = make_provider(okta, rsa_key)

    tokens = await asyncio.gather(*(provider.get_token() for _ in range(10)))

    assert set(tokens) == {"access-1"}
    assert len(okta.token_forms) == 1


async def test_invalidate_forces_a_new_token(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta()
    provider = make_provider(okta, rsa_key)
    await provider.get_token()
    provider.invalidate()
    assert await provider.get_token() == "access-2"


@pytest.mark.parametrize(
    ("status", "retryable"), [(400, False), (401, False), (429, True), (503, True)]
)
async def test_a_token_endpoint_error_says_whether_to_retry(
    rsa_key: rsa.RSAPrivateKey, status: int, retryable: bool
) -> None:
    okta = FakeOkta()
    okta.token_status = status
    provider = make_provider(okta, rsa_key)

    with pytest.raises(OktaTokenError) as err:
        await provider.get_token()

    assert err.value.retryable is retryable
    assert err.value.status_code == status
    assert err.value.code == "invalid_client"


async def test_an_unreachable_token_endpoint_is_retryable(rsa_key: rsa.RSAPrivateKey) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(boom))
    provider = OktaOAuthTokenProvider(
        http, org_url=ORG, client_id=CLIENT_ID, private_key=_pem(rsa_key), scopes=["s"]
    )
    with pytest.raises(OktaTokenError) as err:
        await provider.get_token()
    assert err.value.retryable is True


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"access_token": "", "expires_in": 60},
        {"access_token": "t"},
        {"access_token": "t", "expires_in": "soon"},
        {"access_token": "t", "expires_in": 0},
        {"access_token": "t", "expires_in": -5},
    ],
)
async def test_a_malformed_token_response_is_refused(
    rsa_key: rsa.RSAPrivateKey, body: dict[str, object]
) -> None:
    okta = FakeOkta()
    okta.token_body = body
    with pytest.raises(OktaTokenError, match="malformed"):
        await make_provider(okta, rsa_key).get_token()


async def test_a_short_lived_token_is_still_cached(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta(expires_in=30)  # shorter than the refresh margin
    provider = make_provider(okta, rsa_key, Clock())
    await provider.get_token()
    await provider.get_token()
    assert len(okta.token_forms) == 1


async def test_invalidate_keeps_a_token_that_replaced_the_rejected_one(
    rsa_key: rsa.RSAPrivateKey,
) -> None:
    okta = FakeOkta()
    provider = make_provider(okta, rsa_key)
    old = await provider.get_token()
    provider.invalidate(old)  # the first caller to see the 401
    fresh = await provider.get_token()
    provider.invalidate(old)  # a slow caller reports the same, now stale, token
    assert await provider.get_token() == fresh
    assert len(okta.token_forms) == 2


def test_an_unreadable_private_key_fails_at_construction_and_is_logged() -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(FakeOkta().handle))
    with structlog.testing.capture_logs() as logs:
        with pytest.raises(OktaTokenError) as err:
            OktaOAuthTokenProvider(
                http, org_url=ORG, client_id=CLIENT_ID, private_key="not a pem", scopes=["s"]
            )
    assert err.value.retryable is False
    assert [(e["event"], e["reason"]) for e in logs] == [("okta_token_request_failed", "bad_key")]
    assert "not a pem" not in str(logs)


def test_bad_arguments_are_refused(rsa_key: rsa.RSAPrivateKey) -> None:
    http = httpx.AsyncClient()
    common = {"org_url": ORG, "client_id": CLIENT_ID, "private_key": _pem(rsa_key)}
    with pytest.raises(ValueError, match="algorithm"):
        OktaOAuthTokenProvider(http, scopes=["s"], algorithm="HS256", **common)
    with pytest.raises(ValueError, match="scope"):
        OktaOAuthTokenProvider(http, scopes=[], **common)


def test_secrets_never_reach_the_logs(
    rsa_key: rsa.RSAPrivateKey, capsys: pytest.CaptureFixture[str]
) -> None:
    okta = FakeOkta()
    asyncio.run(make_provider(okta, rsa_key).get_token())
    out = capsys.readouterr().out + capsys.readouterr().err
    assert "access-1" not in out
    assert "BEGIN" not in out
    assert okta.token_forms[0]["client_assertion"] not in out


# --- the client sends the token ---


def make_client(okta: FakeOkta, provider: OktaOAuthTokenProvider) -> OktaUsersApiClient:
    http = httpx.AsyncClient(base_url=ORG, transport=httpx.MockTransport(okta.handle))
    return OktaUsersApiClient(http, token_provider=provider)


async def test_calls_carry_a_bearer_token_not_ssws(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta()
    client = make_client(okta, make_provider(okta, rsa_key))

    await client.get_user("a@b.com")
    await client.get_user("a@b.com")

    assert okta.api_auth == ["Bearer access-1", "Bearer access-1"]
    assert len(okta.token_forms) == 1  # one token served both calls


async def test_a_401_gets_a_new_token_and_one_repeat(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta()
    okta.reject_next_api_calls = 1
    client = make_client(okta, make_provider(okta, rsa_key))

    assert (await client.get_user("a@b.com"))["id"] == "00u1"

    assert okta.api_auth == ["Bearer access-1", "Bearer access-2"]


async def test_a_second_401_is_an_auth_error(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta()
    okta.reject_next_api_calls = 5
    client = make_client(okta, make_provider(okta, rsa_key))

    with pytest.raises(OktaAuthError):
        await client.get_user("a@b.com")

    assert len(okta.api_auth) == 2  # the first try and exactly one repeat


async def test_refused_credentials_are_an_auth_error_and_nothing_is_sent(
    rsa_key: rsa.RSAPrivateKey,
) -> None:
    okta = FakeOkta()
    okta.token_status = 401
    client = make_client(okta, make_provider(okta, rsa_key))

    with pytest.raises(OktaAuthError) as err:
        await client.get_user("a@b.com")

    assert err.value.code == "invalid_client"
    assert okta.api_auth == []


async def test_a_token_outage_is_unavailable_not_an_auth_error(rsa_key: rsa.RSAPrivateKey) -> None:
    okta = FakeOkta()
    okta.token_status = 503
    client = make_client(okta, make_provider(okta, rsa_key))

    with pytest.raises(OktaUnavailableError):
        await client.get_user("a@b.com")


def test_from_config_needs_exactly_one_credential(rsa_key: rsa.RSAPrivateKey) -> None:
    provider = make_provider(FakeOkta(), rsa_key)
    with pytest.raises(ValueError, match="exactly one"):
        OktaUsersApiClient.from_config(org_url=ORG)
    with pytest.raises(ValueError, match="exactly one"):
        OktaUsersApiClient.from_config(org_url=ORG, api_token="t", token_provider=provider)
    OktaUsersApiClient.from_config(org_url=ORG, api_token="t")
    OktaUsersApiClient.from_config(org_url=ORG, token_provider=provider)
