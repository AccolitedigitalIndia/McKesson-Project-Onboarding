"""The customer API's read side of the saved settings (MK2-03-02): what happens with no database,
and what happens when the database fails (never a silent fallback)."""

from __future__ import annotations

import asyncio

import pytest
from app import settings_store
from fastapi import HTTPException
from mckesson_db.portal_settings import DEFAULT_UPLOAD_SETTINGS
from sqlalchemy.exc import SQLAlchemyError


def test_with_no_database_the_upload_rules_are_the_built_in_ones() -> None:
    assert asyncio.run(settings_store.current_upload_settings()) is DEFAULT_UPLOAD_SETTINGS


def test_with_no_database_there_are_no_intake_settings() -> None:
    assert asyncio.run(settings_store.current_intake_settings("gpo")) is None


class _BrokenSession:
    async def __aenter__(self) -> None:
        raise SQLAlchemyError("connection refused")

    async def __aexit__(self, *exc: object) -> None:
        return None


def _broken_sessionmaker() -> object:
    return lambda: _BrokenSession()


def test_a_database_failure_is_a_503_for_the_upload_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings_store, "is_db_enabled", lambda: True)
    monkeypatch.setattr(settings_store, "get_sessionmaker", _broken_sessionmaker)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(settings_store.current_upload_settings())
    assert caught.value.status_code == 503


def test_a_database_failure_is_a_503_for_the_intake_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings_store, "is_db_enabled", lambda: True)
    monkeypatch.setattr(settings_store, "get_sessionmaker", _broken_sessionmaker)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(settings_store.current_intake_settings("gpo"))
    assert caught.value.status_code == 503
