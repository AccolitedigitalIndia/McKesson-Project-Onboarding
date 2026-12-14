"""Settings: nothing opens by default; a deployment without its keys or database will not boot."""

from __future__ import annotations

import json

import pytest
from onboard_rules import config
from onboard_rules.config import get_settings, parse_service_tokens

KEY = "k" * 30


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never let a developer's .env or exported variables leak into a test."""
    monkeypatch.setattr(config, "_load_dotenv", lambda: None)
    for name in (
        "ENVIRONMENT",
        "DATABASE_URL",
        "ONBOARD_RULES_DATABASE_URL",
        "ONBOARD_RULES_TOKENS",
        "ONBOARD_RULES_SEED_ON_START",
        "ONBOARD_RULES_ENABLE_DOCS",
    ):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_database_url_is_required_everywhere(monkeypatch: pytest.MonkeyPatch) -> None:
    for env in ("local", "production", ""):
        monkeypatch.setenv("ENVIRONMENT", env)
        get_settings.cache_clear()
        with pytest.raises(RuntimeError, match="DATABASE_URL"):
            get_settings()


def test_sqlite_is_not_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///x.db")
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        get_settings()


def test_unset_environment_counts_as_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    with pytest.raises(RuntimeError, match="ONBOARD_RULES_TOKENS"):
        get_settings()
    monkeypatch.setenv("ONBOARD_RULES_TOKENS", json.dumps({"onboard-mcp": KEY}))
    get_settings.cache_clear()
    s = get_settings()
    assert not s.is_local and s.database_url.startswith("postgresql+psycopg://")
    assert s.seed_on_start is False and s.enable_docs is False


def test_local_may_run_without_keys_and_every_call_is_then_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    assert get_settings().service_tokens == {}


def test_seed_and_docs_are_local_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    monkeypatch.setenv("ONBOARD_RULES_TOKENS", json.dumps({"onboard-mcp": KEY}))
    monkeypatch.setenv("ONBOARD_RULES_SEED_ON_START", "true")
    assert get_settings().seed_on_start is False  # not local: ignored
    monkeypatch.setenv("ONBOARD_RULES_ENABLE_DOCS", "true")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="local"):
        get_settings()


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "[]",
        "{}",
        json.dumps({"onboard-mcp": 5}),
        json.dumps({"nobody": KEY}),
        json.dumps({"onboard-mcp": "short"}),
    ],
)
def test_bad_tokens_are_rejected(raw: str) -> None:
    with pytest.raises(RuntimeError, match="ONBOARD_RULES_TOKENS"):
        parse_service_tokens(raw, required=False)


def test_tokens_parse() -> None:
    raw = json.dumps({"onboard-mcp": KEY, "bff-internal": KEY + "2"})
    assert parse_service_tokens(raw, required=True) == {
        "onboard-mcp": KEY,
        "bff-internal": KEY + "2",
    }
    assert parse_service_tokens("", required=False) == {}
