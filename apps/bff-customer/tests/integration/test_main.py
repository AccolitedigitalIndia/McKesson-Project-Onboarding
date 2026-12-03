"""Tests for production safety guards in app.main and related endpoints.

Covers:
  - create_app gates /docs, /redoc, /openapi.json on ENVIRONMENT
"""

from __future__ import annotations

import pytest
import structlog
from app import main as main_module
from app.main import create_app, lifespan
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _database_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Outside local development the app refuses to start without DATABASE_URL (the customer
    isolation boot check, tests/integration/test_isolation_boot_check.py). These tests are about
    other start-up rules and only build the app, so a DSN is set; nothing connects to it."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:pw@127.0.0.1:1/none")


# --- Docs gating ------------------------------------------------------------


def _safe_prod_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Full production env setup that passes the boot guard: ENVIRONMENT
    # set.
    monkeypatch.setenv("ENVIRONMENT", "production")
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
    monkeypatch.delenv("SESSION_BACKEND", raising=False)
    # DATABASE_URL stays set (the autouse fixture): the keys it still lacks stop the boot here.
    with pytest.raises(RuntimeError, match="SESSION_BACKEND=db needs"):
        create_app()


@pytest.mark.parametrize("environment", ["production", "staging", ""])
def test_in_memory_sessions_refuse_to_boot_outside_local_development(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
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
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    with pytest.raises(RuntimeError, match="only allowed with ENVIRONMENT=local"):
        create_app()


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
async def test_startup_never_says_permissions_are_not_enforced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The permission check is always on (MPL-351): even the in-memory login reads
    # the permissions from the database, so there is no gap left to warn about.
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    captured = await _drain_lifespan()
    assert all(c["event"] != "permissions_not_enforced" for c in captured)
