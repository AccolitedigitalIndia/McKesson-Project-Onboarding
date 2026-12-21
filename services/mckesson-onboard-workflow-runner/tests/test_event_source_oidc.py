"""The event door's check of the ingest's access token (OAuth 2.0 client credentials)."""

from __future__ import annotations

import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app import event_source_oidc as oidc
from app.event_source_oidc import EventSourceOidc, is_event_source_token

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
CONFIG = EventSourceOidc(
    jwks_url="https://idp.example/keys",
    issuer="https://idp.example",
    audience="api://runner",
    client_id="ingest",
)


class FakeKeys:
    def get_signing_key_from_jwt(self, token: str) -> Any:
        class Key:
            key = KEY.public_key()

        return Key()


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(oidc._clients, CONFIG.jwks_url, FakeKeys())  # type: ignore[arg-type]


def token(**overrides: object) -> str:
    claims: dict[str, object] = {
        "iss": CONFIG.issuer,
        "aud": CONFIG.audience,
        "exp": int(time.time()) + 600,
        "cid": "ingest",
    }
    claims.update(overrides)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, KEY, algorithm="RS256")


async def test_a_token_of_the_configured_client_is_accepted() -> None:
    assert await is_event_source_token(CONFIG, token())
    assert await is_event_source_token(CONFIG, token(cid=None, azp="ingest"))


@pytest.mark.parametrize(
    "bad",
    [
        {"exp": int(time.time()) - 600},
        {"iss": "https://other.example"},
        {"aud": "api://other"},
        {"cid": "someone-else"},
        {"cid": None},
        {"exp": None},
    ],
)
async def test_any_other_token_is_refused(bad: dict[str, object]) -> None:
    assert not await is_event_source_token(CONFIG, token(**bad))


async def test_a_token_signed_with_another_key_or_not_a_token_is_refused() -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode(
        {
            "iss": CONFIG.issuer,
            "aud": CONFIG.audience,
            "exp": int(time.time()) + 60,
            "cid": "ingest",
        },
        other,
        algorithm="RS256",
    )
    assert not await is_event_source_token(CONFIG, forged)
    assert not await is_event_source_token(CONFIG, "not-a-jwt")


async def test_an_unsigned_token_is_refused() -> None:
    claims = {
        "iss": CONFIG.issuer,
        "aud": CONFIG.audience,
        "exp": int(time.time()) + 60,
        "cid": "ingest",
    }
    assert not await is_event_source_token(CONFIG, jwt.encode(claims, None, algorithm="none"))


def test_the_settings_come_together_or_not_at_all() -> None:
    assert EventSourceOidc.from_env({}) is None
    with pytest.raises(ValueError, match="EVENT_SOURCE_OIDC_ISSUER"):
        EventSourceOidc.from_env({"EVENT_SOURCE_OIDC_JWKS_URL": "https://idp.example/keys"})
    with pytest.raises(ValueError, match="https"):
        EventSourceOidc.from_env(
            {
                "EVENT_SOURCE_OIDC_JWKS_URL": "http://idp.example/keys",
                "EVENT_SOURCE_OIDC_ISSUER": "i",
                "EVENT_SOURCE_OIDC_AUDIENCE": "a",
                "EVENT_SOURCE_OIDC_CLIENT_ID": "c",
            }
        )


async def test_the_guard_takes_a_valid_bearer_as_event_source_and_refuses_a_bad_one() -> None:
    from types import SimpleNamespace

    from app.errors import ApiError
    from app.guard import ServiceTokenResolver

    def request(authorization: str | None, service_token: str | None = None) -> Any:
        headers = {}
        if authorization:
            headers["authorization"] = authorization
        if service_token:
            headers["x-service-token"] = service_token
        state = SimpleNamespace(service_tokens={"bff-internal": "k" * 24}, event_source_oidc=CONFIG)
        return SimpleNamespace(
            app=SimpleNamespace(state=state), headers=headers, scope={}, method="POST"
        )

    resolver = ServiceTokenResolver()
    caller = await resolver.resolve(request(f"Bearer {token()}"), trusted_only=True)
    assert caller.service_name == "event-source"
    with pytest.raises(ApiError) as refused:
        await resolver.resolve(request(f"Bearer {token(cid='x')}"), trusted_only=True)
    assert refused.value.status_code == 401
    # the key of another caller still works beside it
    other = await resolver.resolve(request(None, "k" * 24), trusted_only=True)
    assert other.service_name == "bff-internal"
