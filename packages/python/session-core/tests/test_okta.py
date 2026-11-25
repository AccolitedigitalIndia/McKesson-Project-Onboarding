from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError

from session_core.errors import AuthConfigError, InvalidOktaToken, OktaUnavailable
from session_core.okta import JwksKeys, OktaSettings, OktaTokenReader

ISSUER = "https://staff.example.test/oauth2/default"
AUDIENCE = "api://bff-internal"
JWKS_URL = "https://staff.example.test/keys"
EMAIL = "staff@mckesson.example"

MakeToken = Callable[..., str]


@pytest.fixture(scope="module")
def rsa_key() -> Any:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def settings() -> OktaSettings:
    return OktaSettings(jwks_url=JWKS_URL, issuer=ISSUER, audience=AUDIENCE)


@pytest.fixture
def reader(settings: OktaSettings, rsa_key: Any) -> OktaTokenReader:
    public = rsa_key.public_key()
    return OktaTokenReader(settings, key_resolver=lambda token: public)


@pytest.fixture
def make_token(rsa_key: Any) -> MakeToken:
    def make(
        claims: dict[str, Any] | None = None,
        *,
        key: Any = None,
        algorithm: str = "RS256",
        drop: tuple[str, ...] = (),
    ) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": "00u1abc",
            "email": EMAIL,
            "groups": ["Specialist"],
            "iat": now,
            "exp": now + 600,
        }
        payload.update(claims or {})
        for name in drop:
            payload.pop(name, None)
        return jwt.encode(
            payload, key if key is not None else rsa_key, algorithm=algorithm, headers={"kid": "k1"}
        )

    return make


def test_a_valid_token_gives_the_caller(reader: OktaTokenReader, make_token: MakeToken) -> None:
    claims = reader.read(make_token({"groups": ["Specialist", "TeamLead"], "sid": "idxSID"}))
    assert claims.subject == "00u1abc"
    assert claims.issuer == ISSUER
    assert claims.email == EMAIL
    assert claims.groups == frozenset({"Specialist", "TeamLead"})
    assert claims.session_id == "idxSID"


def test_the_stable_id_prefers_the_uid_claim_over_sub(
    reader: OktaTokenReader, make_token: MakeToken
) -> None:
    assert reader.read(make_token({"uid": "00uSTABLE", "sub": "a@b.c"})).idp_user_id == "00uSTABLE"
    assert reader.read(make_token()).idp_user_id == "00u1abc"


def test_an_expired_token_is_rejected(reader: OktaTokenReader, make_token: MakeToken) -> None:
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token({"exp": int(time.time()) - 3600}))


def test_a_token_not_yet_valid_is_rejected(reader: OktaTokenReader, make_token: MakeToken) -> None:
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token({"nbf": int(time.time()) + 3600}))


def test_a_small_clock_skew_is_tolerated(reader: OktaTokenReader, make_token: MakeToken) -> None:
    reader.read(make_token({"exp": int(time.time()) - 10}))


def test_another_issuer_is_rejected(reader: OktaTokenReader, make_token: MakeToken) -> None:
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token({"iss": "https://customers.example.test/oauth2/default"}))


def test_another_audience_is_rejected(reader: OktaTokenReader, make_token: MakeToken) -> None:
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token({"aud": "api://bff-customer"}))


@pytest.mark.parametrize("claim", ["aud", "sub", "exp", "iss"])
def test_the_required_claims_are_required(
    reader: OktaTokenReader, make_token: MakeToken, claim: str
) -> None:
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token(drop=(claim,)))


def test_the_email_claim_is_optional(reader: OktaTokenReader, make_token: MakeToken) -> None:
    """A default Okta access token has no email; the user row, not the token, decides access."""
    assert reader.read(make_token(drop=("email",))).email is None


def test_alg_none_is_rejected(reader: OktaTokenReader, make_token: MakeToken) -> None:
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token(key="", algorithm="none"))


def test_a_shared_secret_algorithm_is_rejected(
    reader: OktaTokenReader, make_token: MakeToken
) -> None:
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token(key="a-shared-secret-of-sufficient-length-xx", algorithm="HS256"))


def test_a_token_signed_by_another_key_is_rejected(
    reader: OktaTokenReader, make_token: MakeToken
) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token(key=other))


def test_garbage_is_rejected(reader: OktaTokenReader) -> None:
    for junk in ("", "not.a.jwt", "a.b", "x" * 50):
        with pytest.raises(InvalidOktaToken):
            reader.read(junk)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(["a", "b"], {"a", "b"}), ("a,b", {"a", "b"}), ("a", {"a"}), (None, set())],
)
def test_the_groups_claim_may_be_a_list_a_string_or_absent(
    reader: OktaTokenReader, make_token: MakeToken, raw: Any, expected: set[str]
) -> None:
    assert reader.read(make_token({"groups": raw})).groups == frozenset(expected)


@pytest.mark.parametrize("raw", [{"a": 1}, 7, [["nested"]], [{"a": 1}]])
def test_any_other_groups_shape_is_rejected(
    reader: OktaTokenReader, make_token: MakeToken, raw: Any
) -> None:
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token({"groups": raw}))


def test_group_names_are_not_normalised(reader: OktaTokenReader, make_token: MakeToken) -> None:
    groups = reader.read(make_token({"groups": ["specialist", "Specialist"]})).groups
    assert groups == frozenset({"specialist", "Specialist"})


def test_the_claim_names_are_configurable(rsa_key: Any, make_token: MakeToken) -> None:
    custom = OktaSettings(
        jwks_url=JWKS_URL,
        issuer=ISSUER,
        audience=AUDIENCE,
        groups_claim="roles",
        email_claim="mail",
    )
    public = rsa_key.public_key()
    reader = OktaTokenReader(custom, key_resolver=lambda token: public)
    claims = reader.read(make_token({"roles": ["Admin"], "mail": "x@y.z"}, drop=("email",)))
    assert claims.groups == frozenset({"Admin"})
    assert claims.email == "x@y.z"


@pytest.mark.parametrize("outage", [PyJWKClientConnectionError("unreachable"), OSError("down")])
def test_a_key_set_that_cannot_be_fetched_is_unavailable_not_a_rejection(
    settings: OktaSettings, make_token: MakeToken, outage: Exception
) -> None:
    """Okta being unreachable is retryable (the caller answers 503); the token is not at fault."""

    def boom(token: str) -> Any:
        raise outage

    with pytest.raises(OktaUnavailable):
        OktaTokenReader(settings, key_resolver=boom).read(make_token())


def test_an_unknown_signing_key_is_still_a_rejection(
    settings: OktaSettings, make_token: MakeToken
) -> None:
    def unknown(token: str) -> Any:
        raise PyJWKClientError("Unable to find a signing key that matches")

    with pytest.raises(InvalidOktaToken):
        OktaTokenReader(settings, key_resolver=unknown).read(make_token())


def test_an_unknown_key_id_is_not_fetched_again_on_every_request() -> None:
    calls: list[str] = []

    class FakeClient:
        def get_signing_key_from_jwt(self, token: str) -> Any:
            calls.append(token)
            raise PyJWKClientError("Unable to find a signing key that matches")

    keys = JwksKeys(JWKS_URL, client_factory=lambda url: FakeClient())
    token = jwt.encode({"a": 1}, "secret-of-sufficient-length-for-hs256-x", headers={"kid": "zz"})
    for _ in range(5):
        with pytest.raises(PyJWKClientError):
            keys.resolve(token)
    assert len(calls) == 1


def test_an_outage_is_not_remembered_as_an_unknown_key() -> None:
    calls: list[str] = []

    class FakeClient:
        def get_signing_key_from_jwt(self, token: str) -> Any:
            calls.append(token)
            raise PyJWKClientConnectionError("down")

    keys = JwksKeys(JWKS_URL, client_factory=lambda url: FakeClient())
    token = jwt.encode({"a": 1}, "secret-of-sufficient-length-for-hs256-x", headers={"kid": "zz"})
    for _ in range(3):
        with pytest.raises(PyJWKClientConnectionError):
            keys.resolve(token)
    assert len(calls) == 3  # the next request may succeed, so it is tried


def test_logs_never_contain_the_token_or_the_email(
    reader: OktaTokenReader, make_token: MakeToken, caplog: pytest.LogCaptureFixture
) -> None:
    token = make_token({"exp": int(time.time()) - 3600})
    with caplog.at_level(logging.DEBUG), pytest.raises(InvalidOktaToken):
        reader.read(token)
    assert token not in caplog.text
    assert EMAIL not in caplog.text


# --- settings -------------------------------------------------------------------------------


def _env(**overrides: str) -> dict[str, str]:
    base = {"OIDC_JWKS_URL": JWKS_URL, "OIDC_ISSUER": ISSUER, "OIDC_AUDIENCE": AUDIENCE}
    base.update(overrides)
    return {k: v for k, v in base.items() if v != ""}


def test_settings_come_from_the_environment() -> None:
    settings = OktaSettings.from_env(_env(AUTH_GROUPS_CLAIM="roles"))
    assert (settings.jwks_url, settings.issuer, settings.audience) == (JWKS_URL, ISSUER, AUDIENCE)
    assert settings.groups_claim == "roles"
    assert settings.email_claim == "email"


@pytest.mark.parametrize("name", ["OIDC_JWKS_URL", "OIDC_ISSUER"])
def test_a_missing_key_url_or_issuer_stops_start_up(name: str) -> None:
    with pytest.raises(AuthConfigError, match=name):
        OktaSettings.from_env(_env(**{name: ""}))


def test_the_audience_is_required_outside_a_local_environment() -> None:
    with pytest.raises(AuthConfigError, match="OIDC_AUDIENCE"):
        OktaSettings.from_env(_env(OIDC_AUDIENCE=""))
    with pytest.raises(AuthConfigError, match="OIDC_AUDIENCE"):
        OktaSettings.from_env(_env(OIDC_AUDIENCE="", ENVIRONMENT="dev"))


def test_the_audience_may_be_unset_only_in_local() -> None:
    settings = OktaSettings.from_env(_env(OIDC_AUDIENCE="", ENVIRONMENT="local"))
    assert settings.audience is None


def test_settings_without_an_audience_are_refused_unless_opted_out() -> None:
    with pytest.raises(AuthConfigError):
        OktaSettings(jwks_url=JWKS_URL, issuer=ISSUER, audience=None)
    with pytest.raises(AuthConfigError):
        OktaSettings(jwks_url=JWKS_URL, issuer=ISSUER, audience="")
    OktaSettings(jwks_url=JWKS_URL, issuer=ISSUER, audience=None, allow_missing_audience=True)


def test_from_env_allows_a_missing_audience_only_in_a_local_environment() -> None:
    base = {"OIDC_JWKS_URL": JWKS_URL, "OIDC_ISSUER": ISSUER}
    assert OktaSettings.from_env({**base, "ENVIRONMENT": "local"}).audience is None
    with pytest.raises(AuthConfigError):
        OktaSettings.from_env({**base, "ENVIRONMENT": "dev"})


def _pinned(rsa_key: Any, *client_ids: str) -> OktaTokenReader:
    settings = OktaSettings(
        jwks_url=JWKS_URL, issuer=ISSUER, audience=AUDIENCE, client_ids=frozenset(client_ids)
    )
    public = rsa_key.public_key()
    return OktaTokenReader(settings, key_resolver=lambda token: public)


def test_only_tokens_of_a_pinned_client_are_accepted(rsa_key: Any, make_token: MakeToken) -> None:
    reader = _pinned(rsa_key, "0oaMine")
    assert reader.read(make_token({"cid": "0oaMine"})).subject == "00u1abc"
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token({"cid": "0oaSomeoneElse"}))
    with pytest.raises(InvalidOktaToken):
        reader.read(make_token())  # no cid claim at all


def test_without_a_pin_any_client_of_the_audience_is_accepted(
    reader: OktaTokenReader, make_token: MakeToken
) -> None:
    reader.read(make_token({"cid": "0oaAnything"}))


async def test_the_async_read_gives_the_same_answer(
    reader: OktaTokenReader, make_token: MakeToken
) -> None:
    token = make_token()
    assert await reader.read_async(token) == reader.read(token)
    with pytest.raises(InvalidOktaToken):
        await reader.read_async("not.a.jwt")


def test_client_ids_come_from_the_environment() -> None:
    settings = OktaSettings.from_env(_env(OIDC_CLIENT_IDS="0oaA, 0oaB"))
    assert settings.client_ids == frozenset({"0oaA", "0oaB"})
    assert OktaSettings.from_env(_env()).client_ids == frozenset()


def test_a_token_without_a_uid_claim_is_flagged(
    reader: OktaTokenReader, make_token: MakeToken
) -> None:
    """Without `uid` the stable id falls back to `sub`, which may be a login name or a client id."""
    assert reader.read(make_token()).has_uid is False
    assert reader.read(make_token({"uid": "00uSTABLE"})).has_uid is True


def test_the_reader_warns_when_it_is_less_strict_than_it_should_be(
    rsa_key: Any,
) -> None:
    from structlog.testing import capture_logs

    loose = OktaSettings(
        jwks_url=JWKS_URL, issuer=ISSUER, audience=None, allow_missing_audience=True
    )
    with capture_logs() as logs:
        OktaTokenReader(loose, key_resolver=lambda token: rsa_key.public_key())
    events = {entry["event"] for entry in logs}
    assert {"okta_audience_not_checked", "okta_client_not_pinned"} <= events
    with capture_logs() as quiet:
        OktaTokenReader(
            OktaSettings(JWKS_URL, ISSUER, AUDIENCE, client_ids=frozenset({"0oa"})),
            key_resolver=lambda token: rsa_key.public_key(),
        )
    assert quiet == []
