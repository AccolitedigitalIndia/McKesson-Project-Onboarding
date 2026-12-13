from __future__ import annotations

import pytest
from auth_core.oidc import (
    AuthContext,
    auth_context_from_claims,
    internal_groups,
    is_development_env,
    is_internal,
)
from mckesson_logging import scrub


def test_context_from_claims_maps_top_level_claims() -> None:
    ctx = auth_context_from_claims(
        {"sub": "a@b.c", "uid": "00u1", "email": "a@b.c", "groups": ["g1"], "org_id": "o1"},
        access_token="tok",
    )
    assert ctx.link_key == "00u1"
    assert ctx.groups == ["g1"]
    assert "tok" not in repr(ctx)


@pytest.mark.parametrize(
    ("claims", "email"),
    [
        ({"email": "a@b.c", "email_verified": False}, ""),  # the IdP says it is not verified
        ({"email": "a@b.c", "email_verified": True}, "a@b.c"),
        ({"email": "a@b.c"}, "a@b.c"),  # Okta access tokens usually omit the claim
    ],
)
def test_an_unverified_email_is_dropped(claims: dict[str, object], email: str) -> None:
    assert auth_context_from_claims({"sub": "s", **claims}).email == email


def test_internal_groups_uses_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_GROUPS", "a, b")
    assert internal_groups() == {"a", "b"}
    assert is_internal(AuthContext(user_id="u", org_id="", email="", groups=["b"]))
    assert not is_internal(AuthContext(user_id="u", org_id="", email="", groups=["c"]))


def test_is_internal_prefers_explicit_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_GROUPS", "onboarding:admin")
    # Server-side sessions keep no group list: the flag is the answer, whatever `groups` holds.
    assert is_internal(AuthContext(user_id="u", org_id="", email="", groups=[], is_internal=True))
    assert not is_internal(
        AuthContext(
            user_id="u", org_id="", email="", groups=["onboarding:admin"], is_internal=False
        )
    )


def test_is_internal_falls_back_to_groups_when_flag_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTERNAL_GROUPS", "a")
    assert AuthContext(user_id="u", org_id="", email="", groups=["a"]).is_internal is None
    assert is_internal(AuthContext(user_id="u", org_id="", email="", groups=["a"]))
    assert not is_internal(AuthContext(user_id="u", org_id="", email="", groups=["z"]))


def test_scrub_redacts_secret_keys() -> None:
    out = scrub({"refresh_token": "x", "nested": {"client_secret": "y", "ok": 1}})
    assert out == {
        "refresh_token": "[REDACTED]",
        "nested": {"client_secret": "[REDACTED]", "ok": 1},
    }


def _signed(client_claims: dict[str, object]) -> tuple[str, dict[str, object]]:
    import json
    import time

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from jwt.algorithms import RSAAlgorithm

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": "k1", "alg": "RS256", "use": "sig"})
    now = int(time.time())
    claims = {"iss": "https://i.test", "aud": "api://default", "exp": now + 600, **client_claims}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"}), {"keys": [jwk]}


def test_client_id_pins_token_to_one_app(monkeypatch: pytest.MonkeyPatch) -> None:
    import jwt
    from auth_core.oidc import jwks_clients, verify_oidc_token
    from jwt import PyJWKClient

    jwks_clients.clear()
    token, jwk_set = _signed({"cid": "app-a"})
    monkeypatch.setattr(PyJWKClient, "fetch_data", lambda _self: jwk_set)
    common = {
        "jwks_url": "https://i.test/keys",
        "issuer": "https://i.test",
        "audience": "api://default",
    }

    assert verify_oidc_token(token, client_id="app-a", **common)["cid"] == "app-a"
    with pytest.raises(jwt.InvalidTokenError):
        verify_oidc_token(token, client_id="app-b", **common)
    # No client_id configured: no cid check.
    assert verify_oidc_token(token, **common)["cid"] == "app-a"
    jwks_clients.clear()


def test_small_clock_skew_is_tolerated_but_a_large_one_is_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    import jwt
    from auth_core.oidc import CLOCK_SKEW_LEEWAY_SECONDS, jwks_clients, verify_oidc_token
    from jwt import PyJWKClient

    common = {
        "jwks_url": "https://i.test/keys",
        "issuer": "https://i.test",
        "audience": "api://default",
    }
    now = int(time.time())

    def verify(claims: dict[str, object]) -> dict[str, object]:
        jwks_clients.clear()
        token, jwk_set = _signed(claims)
        monkeypatch.setattr(PyJWKClient, "fetch_data", lambda _self: jwk_set)
        return verify_oidc_token(token, **common)

    # Okta's clock a few seconds ahead of ours: the token's iat/nbf look like the future.
    assert verify({"iat": now + 5, "nbf": now + 5})
    # Just expired, inside the allowance.
    assert verify({"exp": now - 5})
    # Well outside it, in both directions: still rejected.
    with pytest.raises(jwt.ImmatureSignatureError):
        verify({"iat": now + CLOCK_SKEW_LEEWAY_SECONDS + 120})
    with pytest.raises(jwt.ExpiredSignatureError):
        verify({"exp": now - CLOCK_SKEW_LEEWAY_SECONDS - 120})
    jwks_clients.clear()


def test_is_development_env_trims_and_ignores_case(monkeypatch: pytest.MonkeyPatch) -> None:
    for value in ("local", " LOCAL ", "Local"):
        monkeypatch.setenv("ENVIRONMENT", value)
        assert is_development_env(), value
    # `dev` and `development` are deployed environments, not a developer's machine.
    for value in (" dev", "DEV ", " development ", "production", "staging", "dev-prod", ""):
        monkeypatch.setenv("ENVIRONMENT", value)
        assert not is_development_env(), value
    monkeypatch.delenv("ENVIRONMENT")
    assert not is_development_env()  # unset is production
