"""The customer API's read side of the saved settings (MK2-03-02): what happens with no database,
and what happens when the database fails (never a silent fallback)."""

from __future__ import annotations

import asyncio

import pytest
from app import settings_store
from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError


def test_with_no_database_the_upload_rule_is_the_built_in_one_for_any_type() -> None:
    found = asyncio.run(settings_store.upload_rule_for("w_9"))
    assert found.rule.max_file_bytes == 10_000_000
    assert found.rule.allows("application/pdf") and found.rule.allows("image/jpeg")
    assert not found.rule.allows("application/zip")
    assert found.document_type_uid is None and found.version_uid is None


def test_with_no_database_a_missing_document_type_is_still_allowed() -> None:
    assert asyncio.run(settings_store.upload_rule_for(None)).rule.version_no == 0


def test_with_no_database_there_are_no_published_rules_to_list() -> None:
    assert asyncio.run(settings_store.current_upload_rules()) == []


def test_with_no_database_there_are_no_intake_settings() -> None:
    assert asyncio.run(settings_store.current_intake_settings("gpo")) is None


class _BrokenSession:
    async def __aenter__(self) -> None:
        raise SQLAlchemyError("connection refused")

    async def __aexit__(self, *exc: object) -> None:
        return None


def _broken_sessionmaker() -> object:
    return lambda: _BrokenSession()


def test_a_database_failure_is_a_503_for_an_upload_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings_store, "is_db_enabled", lambda: True)
    monkeypatch.setattr(settings_store, "get_sessionmaker", _broken_sessionmaker)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(settings_store.upload_rule_for("w_9"))
    assert caught.value.status_code == 503


def test_a_database_failure_is_a_503_for_the_rule_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings_store, "is_db_enabled", lambda: True)
    monkeypatch.setattr(settings_store, "get_sessionmaker", _broken_sessionmaker)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(settings_store.current_upload_rules())
    assert caught.value.status_code == 503


def test_with_a_database_the_document_type_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings_store, "is_db_enabled", lambda: True)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(settings_store.upload_rule_for(None))
    assert caught.value.status_code == 422


def test_a_database_failure_is_a_503_for_the_intake_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings_store, "is_db_enabled", lambda: True)
    monkeypatch.setattr(settings_store, "get_sessionmaker", _broken_sessionmaker)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(settings_store.current_intake_settings("gpo"))
    assert caught.value.status_code == 503
