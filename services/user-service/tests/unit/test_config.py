import pytest

from app.config import get_settings


def test_missing_database_url_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        get_settings()


def test_reads_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    assert get_settings().database_url == "postgresql://u:p@h:5432/d"


def test_create_app_without_database_url_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """uvicorn calls create_app() at startup (--factory), so a missing URL stops the boot."""
    from app.main import create_app

    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        create_app()


def test_bad_pool_size_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    monkeypatch.setenv("DB_POOL_SIZE", "lots")
    with pytest.raises(RuntimeError, match="DB_POOL_SIZE"):
        get_settings()
