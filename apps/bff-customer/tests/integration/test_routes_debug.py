"""B1.7 /debug/controls route tests.

Route-level coverage: GET / PUT / DELETE happy paths, DEMO_MODE gating,
auth requirement, schema validation, and global (non-per-user) state.

The autouse `_clear_debug_controls` fixture (conftest.py) resets module
state between tests so order-dependence can't sneak in.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.limiter import limiter
from app.main import create_app
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_limiter() -> Iterator[None]:
    # /debug/controls is capped at 60/min; rate-limit tests rely on a
    # clean bucket per test.
    limiter.reset()
    yield
    limiter.reset()


# Owned by this file (rather than conftest) because conftest.py's autouse
# default delenvs DEMO_MODE for the project at large, and this file's
# `test_get_404_when_demo_mode_off` etc. need the freedom to delenv it
# again per-test. Lifting to conftest would make the off-tests fight the
# autouse default. Same rationale in test_debug_controls_integration.py.
@pytest.fixture(autouse=True)
def _enable_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")


def test_get_returns_default_state_when_unset(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(create_app()) as client:
        r = client.get("/debug/controls", headers=mock_jwt_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["documentRejection"] is None
    assert body["deaStatus"] is None
    assert body["accreditationStatus"] is None
    assert body["creditStatus"] is None
    assert body["claudeTimeout"] is False
    assert body["activationFailure"] is None


def test_put_replaces_state(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(create_app()) as client:
        r = client.put(
            "/debug/controls",
            headers=mock_jwt_headers,
            json={"documentRejection": True, "deaStatus": "expired"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["documentRejection"] is True
        assert r.json()["deaStatus"] == "expired"

        r2 = client.get("/debug/controls", headers=mock_jwt_headers)
    body = r2.json()
    assert body["documentRejection"] is True
    assert body["deaStatus"] == "expired"


def test_put_partial_resets_omitted_fields(mock_jwt_headers: dict[str, str]) -> None:
    # Replace-style: a second PUT that omits previously-set fields must
    # reset them to defaults.
    with TestClient(create_app()) as client:
        client.put(
            "/debug/controls",
            headers=mock_jwt_headers,
            json={"documentRejection": True, "deaStatus": "expired"},
        )
        r = client.put(
            "/debug/controls",
            headers=mock_jwt_headers,
            json={"claudeTimeout": True},
        )
    body = r.json()
    assert body["claudeTimeout"] is True
    assert body["documentRejection"] is None  # reset
    assert body["deaStatus"] is None  # reset


def test_delete_clears_state(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(create_app()) as client:
        client.put(
            "/debug/controls",
            headers=mock_jwt_headers,
            json={"documentRejection": True, "claudeTimeout": True},
        )
        r = client.delete("/debug/controls", headers=mock_jwt_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["documentRejection"] is None
    assert body["claudeTimeout"] is False


def test_invalid_activation_override_value_422s(mock_jwt_headers: dict[str, str]) -> None:
    # Covers the new `happy` sentinel + the three failure values being
    # the only accepted ActivationOverride values.
    with TestClient(create_app()) as client:
        r = client.put(
            "/debug/controls",
            headers=mock_jwt_headers,
            json={"activationFailure": "garbage"},
        )
    assert r.status_code == 422


def test_invalid_dea_status_value_422s(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(create_app()) as client:
        r = client.put(
            "/debug/controls",
            headers=mock_jwt_headers,
            json={"deaStatus": "totally_made_up"},
        )
    assert r.status_code == 422


def test_get_404_when_demo_mode_off(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    monkeypatch.delenv("DEMO_MODE", raising=False)
    with TestClient(create_app()) as client:
        r = client.get("/debug/controls", headers=mock_jwt_headers)
    assert r.status_code == 404


def test_put_404_when_demo_mode_off(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    monkeypatch.delenv("DEMO_MODE", raising=False)
    with TestClient(create_app()) as client:
        r = client.put(
            "/debug/controls",
            headers=mock_jwt_headers,
            json={"documentRejection": True},
        )
    assert r.status_code == 404


def test_delete_404_when_demo_mode_off(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    monkeypatch.delenv("DEMO_MODE", raising=False)
    with TestClient(create_app()) as client:
        r = client.delete("/debug/controls", headers=mock_jwt_headers)
    assert r.status_code == 404


def test_router_not_registered_when_demo_mode_off(monkeypatch: pytest.MonkeyPatch) -> None:
    # ADR-0003 requires the routes to not exist in the ASGI app at all
    # when DEMO_MODE is off — not merely 404 from a per-handler gate.
    # Inspect app.routes directly so a future regression that flips this
    # back to always-registered + per-handler-gate is caught.
    monkeypatch.delenv("DEMO_MODE", raising=False)
    app = create_app()
    paths = {getattr(r, "path", None) for r in app.routes}
    assert "/debug/controls" not in paths


def test_get_requires_auth() -> None:
    with TestClient(create_app()) as client:
        r = client.get("/debug/controls")
    assert r.status_code == 401


def test_put_requires_auth() -> None:
    with TestClient(create_app()) as client:
        r = client.put("/debug/controls", json={})
    assert r.status_code == 401


def test_delete_requires_auth() -> None:
    with TestClient(create_app()) as client:
        r = client.delete("/debug/controls")
    assert r.status_code == 401


def test_state_persists_across_requests(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(create_app()) as client:
        client.put(
            "/debug/controls",
            headers=mock_jwt_headers,
            json={"claudeTimeout": True},
        )
        # New HTTP request reads the same module-level state.
        r = client.get("/debug/controls", headers=mock_jwt_headers)
    assert r.json()["claudeTimeout"] is True


def test_state_is_global_not_per_user(
    mock_jwt_headers: dict[str, str], mock_other_user_headers: dict[str, str]
) -> None:
    # Facilitator switchboard is shared. User A flips, user B sees it.
    with TestClient(create_app()) as client:
        client.put(
            "/debug/controls",
            headers=mock_jwt_headers,
            json={"documentRejection": True},
        )
        r = client.get("/debug/controls", headers=mock_other_user_headers)
    assert r.json()["documentRejection"] is True


def test_rate_limited(mock_jwt_headers: dict[str, str]) -> None:
    # 60/min cap; flood until 429.
    limiter.reset()
    with TestClient(create_app()) as client:
        last = None
        for _ in range(70):
            last = client.get("/debug/controls", headers=mock_jwt_headers)
            if last.status_code == 429:
                break
    assert last is not None and last.status_code == 429
