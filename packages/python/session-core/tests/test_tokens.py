from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from session_core.errors import AuthConfigError, InvalidServiceToken, TooManyTenants
from session_core.policy import SessionPolicy
from session_core.tokens import KeySet, ServiceTokenIssuer, ServiceTokenVerifier

ISSUER = "bff-internal"
AUDIENCE = "user-service"
USER = uuid.uuid4()
SESSION = uuid.uuid4()
TENANTS = [uuid.uuid4(), uuid.uuid4()]


def pems() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return private, public


@pytest.fixture
def key_pair() -> tuple[str, str]:
    return pems()


@pytest.fixture
def policy() -> SessionPolicy:
    return SessionPolicy.from_env({})


@pytest.fixture
def issuer(key_pair: tuple[str, str], policy: SessionPolicy) -> ServiceTokenIssuer:
    return ServiceTokenIssuer(KeySet.from_pem(key_pair[0], "k1"), ISSUER, policy)


@pytest.fixture
def verifier(key_pair: tuple[str, str]) -> ServiceTokenVerifier:
    return ServiceTokenVerifier({"k1": key_pair[1]}, ISSUER, AUDIENCE)


def raw_token(
    key_pem: str, claims: dict[str, Any], kid: str | None = "k1", alg: str = "ES256"
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": str(USER),
        "sid": str(SESSION),
        "tenants": [str(t) for t in TENANTS],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=60)).timestamp()),
        "jti": "j1",
    }
    payload.update(claims)
    payload = {k: v for k, v in payload.items() if v is not None}
    headers = {"kid": kid} if kid else {}
    return jwt.encode(payload, key_pem, algorithm=alg, headers=headers)


def test_roundtrip(issuer: ServiceTokenIssuer, verifier: ServiceTokenVerifier) -> None:
    claims = verifier.verify(issuer.mint(USER, SESSION, AUDIENCE, TENANTS))
    assert claims.user_uid == USER
    assert claims.session_uid == SESSION
    assert claims.tenant_uids == frozenset(TENANTS)
    assert claims.expires_at > datetime.now(UTC)


def test_a_user_with_no_tenants_still_gets_a_token(
    issuer: ServiceTokenIssuer, verifier: ServiceTokenVerifier
) -> None:
    assert verifier.verify(issuer.mint(USER, SESSION, AUDIENCE)).tenant_uids == frozenset()


def test_the_token_lives_for_the_configured_time(
    issuer: ServiceTokenIssuer, verifier: ServiceTokenVerifier
) -> None:
    claims = verifier.verify(issuer.mint(USER, SESSION, AUDIENCE))
    assert timedelta(seconds=50) < claims.expires_at - datetime.now(UTC) <= timedelta(seconds=60)


def test_two_tokens_have_different_ids(
    issuer: ServiceTokenIssuer, verifier: ServiceTokenVerifier
) -> None:
    a = verifier.verify(issuer.mint(USER, SESSION, AUDIENCE))
    b = verifier.verify(issuer.mint(USER, SESSION, AUDIENCE))
    assert a.jti != b.jti


def test_no_private_key_material_in_the_token(issuer: ServiceTokenIssuer) -> None:
    token = issuer.mint(USER, SESSION, AUDIENCE, TENANTS)
    assert "PRIVATE" not in token


def test_a_rejected_token_is_logged_without_the_token(
    issuer: ServiceTokenIssuer,
    verifier: ServiceTokenVerifier,
    caplog: pytest.LogCaptureFixture,
) -> None:
    token = issuer.mint(USER, SESSION, AUDIENCE, now=datetime.now(UTC) - timedelta(hours=1))
    with pytest.raises(InvalidServiceToken):
        verifier.verify(token)
    assert "service_token_rejected" in caplog.text
    assert token not in caplog.text


def test_an_expired_token_is_rejected(
    issuer: ServiceTokenIssuer, verifier: ServiceTokenVerifier
) -> None:
    old = datetime.now(UTC) - timedelta(hours=1)
    with pytest.raises(InvalidServiceToken):
        verifier.verify(issuer.mint(USER, SESSION, AUDIENCE, now=old))


def test_a_token_from_the_future_is_rejected(
    issuer: ServiceTokenIssuer, verifier: ServiceTokenVerifier
) -> None:
    future = datetime.now(UTC) + timedelta(hours=1)
    with pytest.raises(InvalidServiceToken):
        verifier.verify(issuer.mint(USER, SESSION, AUDIENCE, now=future))


def test_a_token_for_another_service_is_rejected(
    issuer: ServiceTokenIssuer, key_pair: tuple[str, str]
) -> None:
    other = ServiceTokenVerifier({"k1": key_pair[1]}, ISSUER, "tenant-service")
    with pytest.raises(InvalidServiceToken):
        other.verify(issuer.mint(USER, SESSION, AUDIENCE))


def test_a_token_from_another_issuer_is_rejected(
    issuer: ServiceTokenIssuer, key_pair: tuple[str, str]
) -> None:
    other = ServiceTokenVerifier({"k1": key_pair[1]}, "bff-customer", AUDIENCE)
    with pytest.raises(InvalidServiceToken):
        other.verify(issuer.mint(USER, SESSION, AUDIENCE))


@pytest.mark.parametrize("claim", ["iss", "aud", "sub", "sid", "exp", "iat", "jti", "tenants"])
def test_every_claim_is_required(
    key_pair: tuple[str, str], verifier: ServiceTokenVerifier, claim: str
) -> None:
    with pytest.raises(InvalidServiceToken):
        verifier.verify(raw_token(key_pair[0], {claim: None}))


def test_a_token_that_lives_for_hours_is_rejected_even_if_signed(
    key_pair: tuple[str, str], verifier: ServiceTokenVerifier
) -> None:
    long_lived = int((datetime.now(UTC) + timedelta(hours=8)).timestamp())
    with pytest.raises(InvalidServiceToken):
        verifier.verify(raw_token(key_pair[0], {"exp": long_lived}))


def test_alg_none_is_rejected(verifier: ServiceTokenVerifier) -> None:
    unsigned = raw_token("", {}, alg="none")
    with pytest.raises(InvalidServiceToken):
        verifier.verify(unsigned)


def test_a_shared_secret_algorithm_is_rejected(verifier: ServiceTokenVerifier) -> None:
    hs = raw_token("a-shared-secret-of-sufficient-length-xx", {}, alg="HS256")
    with pytest.raises(InvalidServiceToken):
        verifier.verify(hs)


def test_a_token_signed_by_another_key_is_rejected(verifier: ServiceTokenVerifier) -> None:
    other_private, _ = pems()
    with pytest.raises(InvalidServiceToken):
        verifier.verify(raw_token(other_private, {}))


def test_an_unknown_key_id_is_rejected(
    key_pair: tuple[str, str], verifier: ServiceTokenVerifier
) -> None:
    with pytest.raises(InvalidServiceToken):
        verifier.verify(raw_token(key_pair[0], {}, kid="unknown"))


def test_a_missing_key_id_is_rejected(
    key_pair: tuple[str, str], verifier: ServiceTokenVerifier
) -> None:
    with pytest.raises(InvalidServiceToken):
        verifier.verify(raw_token(key_pair[0], {}, kid=None))


def test_tenants_must_be_a_list_of_uuids(
    key_pair: tuple[str, str], verifier: ServiceTokenVerifier
) -> None:
    for bad in ("not-a-list", ["not-a-uuid"], [1, 2], {"a": "b"}):
        with pytest.raises(InvalidServiceToken):
            verifier.verify(raw_token(key_pair[0], {"tenants": bad}))


def test_a_tampered_token_is_rejected(
    issuer: ServiceTokenIssuer, verifier: ServiceTokenVerifier
) -> None:
    head, body, signature = issuer.mint(USER, SESSION, AUDIENCE).split(".")
    swapped = body[:-2] + ("AA" if not body.endswith("AA") else "BB")
    with pytest.raises(InvalidServiceToken):
        verifier.verify(".".join([head, swapped, signature]))


def test_keys_rotate_without_dropping_live_tokens(
    key_pair: tuple[str, str], policy: SessionPolicy
) -> None:
    new_private, new_public = pems()
    old_issuer = ServiceTokenIssuer(KeySet.from_pem(key_pair[0], "k1"), ISSUER, policy)
    new_issuer = ServiceTokenIssuer(KeySet.from_pem(new_private, "k2"), ISSUER, policy)
    verifier = ServiceTokenVerifier({"k1": key_pair[1], "k2": new_public}, ISSUER, AUDIENCE)
    assert verifier.verify(old_issuer.mint(USER, SESSION, AUDIENCE)).user_uid == USER
    assert verifier.verify(new_issuer.mint(USER, SESSION, AUDIENCE)).user_uid == USER


def test_more_tenants_than_the_limit_are_refused(key_pair: tuple[str, str]) -> None:
    small = SessionPolicy.from_env({"SERVICE_TOKEN_MAX_TENANTS": "2"})
    issuer = ServiceTokenIssuer(KeySet.from_pem(key_pair[0], "k1"), ISSUER, small)
    issuer.mint(USER, SESSION, AUDIENCE, [uuid.uuid4(), uuid.uuid4()])
    with pytest.raises(TooManyTenants):
        issuer.mint(USER, SESSION, AUDIENCE, [uuid.uuid4() for _ in range(3)])


def test_a_key_that_is_not_an_ec_p256_private_key_is_refused() -> None:
    with pytest.raises(AuthConfigError):
        KeySet.from_pem("not a key", "k1")


def test_the_header_marks_the_token_as_a_service_token(issuer: ServiceTokenIssuer) -> None:
    assert jwt.get_unverified_header(issuer.mint(USER, SESSION, AUDIENCE))["typ"] == "svc+jwt"


def test_a_signed_token_of_another_type_is_rejected(
    key_pair: tuple[str, str], verifier: ServiceTokenVerifier
) -> None:
    # valid signature, valid claims, but no "svc+jwt" type: not a service token
    with pytest.raises(InvalidServiceToken):
        verifier.verify(raw_token(key_pair[0], {}))


def test_a_naive_time_is_refused(issuer: ServiceTokenIssuer) -> None:
    with pytest.raises(ValueError):
        issuer.mint(USER, SESSION, AUDIENCE, now=datetime(2026, 1, 1, 12, 0, 0))


def test_the_token_id_must_have_the_shape_the_issuer_makes(
    key_pair: tuple[str, str], verifier: ServiceTokenVerifier
) -> None:
    now = datetime.now(UTC)
    payload = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": str(USER),
        "sid": str(SESSION),
        "tenants": [],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=60)).timestamp()),
        "jti": "not-a-token-id",
    }
    token = jwt.encode(
        payload, key_pair[0], algorithm="ES256", headers={"kid": "k1", "typ": "svc+jwt"}
    )
    with pytest.raises(InvalidServiceToken):
        verifier.verify(token)
