from __future__ import annotations

import pytest
from auth_core.log import _scrub
from auth_core.oidc import AuthContext, auth_context_from_claims, internal_groups, is_internal


def test_context_from_claims_maps_top_level_claims() -> None:
    ctx = auth_context_from_claims(
        {"sub": "a@b.c", "uid": "00u1", "email": "a@b.c", "groups": ["g1"], "org_id": "o1"},
        access_token="tok",
    )
    assert ctx.link_key == "00u1"
    assert ctx.groups == ["g1"]
    assert "tok" not in repr(ctx)


def test_internal_groups_uses_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_GROUPS", "a, b")
    assert internal_groups() == {"a", "b"}
    assert is_internal(AuthContext(user_id="u", org_id="", email="", groups=["b"]))
    assert not is_internal(AuthContext(user_id="u", org_id="", email="", groups=["c"]))


def test_scrub_redacts_secret_keys() -> None:
    out = _scrub({"refresh_token": "x", "nested": {"client_secret": "y", "ok": 1}})
    assert out == {
        "refresh_token": "[REDACTED]",
        "nested": {"client_secret": "[REDACTED]", "ok": 1},
    }
