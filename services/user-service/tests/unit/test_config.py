import json

import pytest

from app.config import get_settings

_TOKENS = json.dumps({"bff-internal": "x" * 24})


def test_missing_database_url_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        get_settings()


def test_reads_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    monkeypatch.setenv("USER_SERVICE_TOKENS", _TOKENS)
    assert get_settings().database_url == "postgresql://u:p@h:5432/d"


def test_create_app_without_database_url_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """uvicorn calls create_app() at startup (--factory), so a missing URL stops the boot."""
    from app.main import create_app

    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        create_app()


@pytest.mark.parametrize("tokens", [None, "", '{"bff-internal": "short"}'])
def test_missing_or_short_service_keys_fail_fast(
    monkeypatch: pytest.MonkeyPatch, tokens: str | None
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    if tokens is None:
        monkeypatch.delenv("USER_SERVICE_TOKENS", raising=False)
    else:
        monkeypatch.setenv("USER_SERVICE_TOKENS", tokens)
    with pytest.raises(RuntimeError, match="USER_SERVICE_TOKENS"):
        get_settings()


def test_bad_pool_size_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    monkeypatch.setenv("USER_SERVICE_TOKENS", _TOKENS)
    monkeypatch.setenv("DB_POOL_SIZE", "lots")
    with pytest.raises(RuntimeError, match="DB_POOL_SIZE"):
        get_settings()


def test_settings_cannot_be_built_without_service_keys() -> None:
    """A hand-built Settings must not leave the service unprotected (no keys: no Settings)."""
    from app.config import Settings

    with pytest.raises(TypeError, match="service_tokens"):
        Settings(database_url="postgresql://u:p@h:5432/d")  # type: ignore[call-arg]
    for bad in ({}, {"bff-internal": ""}, {"bff-internal": "short"}, None):
        with pytest.raises(RuntimeError, match="USER_SERVICE_TOKENS"):
            Settings(database_url="postgresql://u:p@h:5432/d", service_tokens=bad)  # type: ignore[arg-type]
