import pytest

from app.config import get_settings


def test_missing_database_url_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        get_settings()


def test_reads_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    monkeypatch.setenv("USER_SERVICE_TOKEN", "x" * 24)
    assert get_settings().database_url == "postgresql://u:p@h:5432/d"


def test_create_app_without_database_url_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """uvicorn calls create_app() at startup (--factory), so a missing URL stops the boot."""
    from app.main import create_app

    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        create_app()


@pytest.mark.parametrize("token", [None, "", "short"])
def test_missing_or_short_service_token_fails_fast(
    monkeypatch: pytest.MonkeyPatch, token: str | None
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    if token is None:
        monkeypatch.delenv("USER_SERVICE_TOKEN", raising=False)
    else:
        monkeypatch.setenv("USER_SERVICE_TOKEN", token)
    with pytest.raises(RuntimeError, match="USER_SERVICE_TOKEN"):
        get_settings()


def test_bad_pool_size_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    monkeypatch.setenv("USER_SERVICE_TOKEN", "x" * 24)
    monkeypatch.setenv("DB_POOL_SIZE", "lots")
    with pytest.raises(RuntimeError, match="DB_POOL_SIZE"):
        get_settings()


def test_settings_cannot_be_built_without_a_service_token() -> None:
    """A hand-built Settings must not leave the service unprotected (no token: no Settings)."""
    from app.config import Settings

    with pytest.raises(TypeError, match="service_token"):
        Settings(database_url="postgresql://u:p@h:5432/d")  # type: ignore[call-arg]
    for bad in ("", "short", None):
        with pytest.raises(RuntimeError, match="USER_SERVICE_TOKEN"):
            Settings(database_url="postgresql://u:p@h:5432/d", service_token=bad)  # type: ignore[arg-type]
