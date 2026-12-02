"""Tests for production safety guards in app.main and related endpoints.

Covers:
  - _require_safe_prod_config refuses to boot with dangerous env combos
  - create_app gates /docs, /redoc, /openapi.json on ENVIRONMENT
  - /auth/mock-token returns 404 (not 403) when mock mode is off, so the
    endpoint is not enumerable in production
  - /auth/mock-token fails closed (500) when JWT_SECRET is unset rather
    than using a hardcoded default
"""

from __future__ import annotations

import pytest
import structlog
from app import main as main_module
from app.main import _require_safe_prod_config, create_app, lifespan
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _database_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Outside local development the app refuses to start without DATABASE_URL (the customer
    isolation boot check, tests/integration/test_isolation_boot_check.py). These tests are about
    other start-up rules and only build the app, so a DSN is set; nothing connects to it."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:pw@127.0.0.1:1/none")


# --- Boot guard -------------------------------------------------------------


def test_boot_guard_raises_when_production_and_mock_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("MOCK_AUTH", "true")
    monkeypatch.delenv("DEMO_MODE", raising=False)
    with pytest.raises(RuntimeError, match="DEMO_MODE/MOCK_AUTH"):
        _require_safe_prod_config()


def test_boot_guard_raises_when_production_and_demo_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    with pytest.raises(RuntimeError, match="DEMO_MODE/MOCK_AUTH"):
        _require_safe_prod_config()


def test_boot_guard_passes_in_production_when_flags_are_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    _require_safe_prod_config()  # should not raise


def test_boot_guard_passes_in_local_even_with_flags_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # DEMO_MODE / MOCK_AUTH are fine on a developer's machine — that's what they're for.
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("MOCK_AUTH", "true")
    _require_safe_prod_config()  # should not raise


@pytest.mark.parametrize("environment", ["dev", "development"])
@pytest.mark.parametrize("flag", ["DEMO_MODE", "MOCK_AUTH"])
def test_boot_guard_refuses_the_flags_in_a_deployed_dev(
    monkeypatch: pytest.MonkeyPatch, environment: str, flag: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    monkeypatch.setenv(flag, "true")
    with pytest.raises(RuntimeError, match="outside ENVIRONMENT=local"):
        _require_safe_prod_config()


def test_boot_guard_raises_in_staging_with_demo_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Fail-safe regression: any non-dev ENVIRONMENT value with the flags
    # on must refuse to boot — not just literal "production".
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    with pytest.raises(RuntimeError, match="DEMO_MODE/MOCK_AUTH"):
        _require_safe_prod_config()


def test_boot_guard_raises_when_environment_is_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # An unset ENVIRONMENT must not be treated as dev — the auth helper
    # defaults to "production" precisely so the boot guard catches it.
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("MOCK_AUTH", "true")
    monkeypatch.delenv("DEMO_MODE", raising=False)
    with pytest.raises(RuntimeError, match="DEMO_MODE/MOCK_AUTH"):
        _require_safe_prod_config()


# --- Docs gating ------------------------------------------------------------


def _safe_prod_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Full production env setup that passes the boot guard: ENVIRONMENT
    # set AND the mock flags explicitly unset.
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    # Production keeps sessions in the database (SESSION_BACKEND=db, which needs a database and
    # keys: see the session-backend tests below). These tests are about other things, so the
    # database backend is stood in for by the in-process one.
    monkeypatch.delenv("SESSION_BACKEND", raising=False)
    monkeypatch.setattr(main_module, "build_session_backend", lambda *_a, **_k: None)


def test_docs_routes_available_in_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    client = TestClient(create_app())
    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_docs_routes_404_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    _safe_prod_env(monkeypatch)
    client = TestClient(create_app())
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404


# --- Where sessions live (ADR-0006, MPL-351) --------------------------------


def test_the_default_session_backend_is_the_database(monkeypatch: pytest.MonkeyPatch) -> None:
    # No SESSION_BACKEND: db, which refuses to boot without its database and keys.
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    monkeypatch.delenv("SESSION_BACKEND", raising=False)
    # DATABASE_URL stays set (the autouse fixture): the keys it still lacks stop the boot here.
    with pytest.raises(RuntimeError, match="SESSION_BACKEND=db needs"):
        create_app()


@pytest.mark.parametrize("environment", ["production", "staging", ""])
def test_in_memory_sessions_refuse_to_boot_outside_local_development(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    with pytest.raises(RuntimeError, match="SESSION_BACKEND=memory is only allowed"):
        create_app()


def test_in_memory_sessions_are_allowed_in_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    create_app()  # should not raise


@pytest.mark.parametrize("environment", ["development", "dev"])
def test_in_memory_sessions_are_refused_in_deployed_dev(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    # "dev" is a deployed environment: sessions stay in the database there.
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/db")
    monkeypatch.delenv(
        "MOCK_AUTH", raising=False
    )  # the suite turns it on; a deployed env has it off
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    with pytest.raises(RuntimeError, match="only allowed with ENVIRONMENT=local"):
        create_app()


# --- /auth/mock-token security behaviors ------------------------------------


def test_mock_token_returns_404_when_mock_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    # 403 would confirm the endpoint exists; 404 keeps it unenumerable.
    _safe_prod_env(monkeypatch)
    client = TestClient(create_app())
    r = client.post("/auth/mock-token", json={"email": "test@example.com"})
    assert r.status_code == 404


def test_mock_token_fails_closed_when_jwt_secret_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Mock mode enabled but JWT_SECRET missing must NOT fall back to a
    # hardcoded default — return 500 instead.
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("MOCK_AUTH", "true")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    client = TestClient(create_app())
    r = client.post("/auth/mock-token", json={"email": "test@example.com"})
    assert r.status_code == 500


# --- ADR-0003 startup warn lines --------------------------------------------


async def _drain_lifespan() -> list[dict[str, object]]:
    """Run the lifespan startup phase under a structlog capture so tests
    can inspect the warn lines emitted at boot.

    Yields then drains immediately — we only care about the startup pass.
    A throwaway FastAPI app stands in for the real app.state contract.
    """
    from fastapi import FastAPI

    with structlog.testing.capture_logs() as captured:
        async with lifespan(FastAPI()):
            pass
    return captured


@pytest.mark.asyncio
async def test_startup_warns_when_demo_mode_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    captured = await _drain_lifespan()
    messages = [c["event"] for c in captured if c.get("log_level") == "warning"]
    assert any("DEBUG CONTROLS ENABLED" in m for m in messages)


@pytest.mark.asyncio
async def test_startup_warns_when_mock_auth_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("MOCK_AUTH", "true")
    monkeypatch.delenv("DEMO_MODE", raising=False)
    captured = await _drain_lifespan()
    messages = [c["event"] for c in captured if c.get("log_level") == "warning"]
    assert any("MOCK AUTH ENABLED" in m for m in messages)


@pytest.mark.asyncio
async def test_startup_no_warn_when_flags_off(monkeypatch: pytest.MonkeyPatch) -> None:
    # Production-shaped env (with the dev flags off) should produce a
    # clean startup with no dev-flag warnings.
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    captured = await _drain_lifespan()
    warns = [c for c in captured if c.get("log_level") == "warning"]
    for c in warns:
        assert "DEBUG CONTROLS ENABLED" not in c["event"]
        assert "MOCK AUTH ENABLED" not in c["event"]


@pytest.mark.asyncio
async def test_startup_never_says_permissions_are_not_enforced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The permission check is always on (MPL-351): even the in-memory login in mock mode reads
    # the permissions from the database, so there is no gap left to warn about.
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("MOCK_AUTH", "true")
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    captured = await _drain_lifespan()
    assert all(c["event"] != "permissions_not_enforced" for c in captured)
