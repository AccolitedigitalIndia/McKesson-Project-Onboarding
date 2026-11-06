from __future__ import annotations

import pytest
from app.config import Settings, get_settings
from app.db.engine import normalize_url
from pydantic import ValidationError


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("postgresql://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        ("postgres://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("postgresql+asyncpg://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        (
            "postgresql://u:p@x.postgres.database.azure.com:5432/db?sslmode=require",
            "postgresql+asyncpg://u:p@x.postgres.database.azure.com:5432/db?ssl=require",
        ),
        ("  postgresql://u:p@h/db  ", "postgresql+asyncpg://u:p@h/db"),
    ],
)
def test_normalize_url(raw: str, expected: str) -> None:
    assert normalize_url(raw) == expected


def test_normalize_url_rejects_non_postgres() -> None:
    with pytest.raises(ValueError, match="PostgreSQL"):
        normalize_url("sqlite:///x.db")


def test_database_url_is_required() -> None:
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)


def test_settings_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:secret@h/db")
    monkeypatch.setenv("DB_POOL_SIZE", "7")
    settings = get_settings()
    assert settings.db_pool_size == 7
    assert settings.database_url.get_secret_value() == "postgresql://u:secret@h/db"
    # The password never shows up in a repr (and so never in a log line).
    assert "secret" not in repr(settings)
