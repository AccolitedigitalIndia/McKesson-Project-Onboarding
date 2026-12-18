"""``create_customer_tenant`` with a scripted session: how it reads a database error.

No database: the session is a stand-in whose INSERT raises the violation under test. The real
constraints are exercised in ``itests/test_create_tenant.py``.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import IntegrityError
from structlog.testing import capture_logs

from app.errors import ApiError
from app.repository import UserRepository


class _Violation(Exception):
    def __init__(self, constraint: str) -> None:
        super().__init__("violates " + constraint)
        self.constraint_name = constraint


class _Result:
    def __init__(self, row: Any = None, scalar: Any = None) -> None:
        self._row, self._scalar = row, scalar

    def first(self) -> Any:
        return self._row

    def scalar_one(self) -> Any:
        return self._scalar


def _session(constraint: str, winner: uuid.UUID | None) -> Any:
    """Locks pass, the tenant code is free, the INSERT of the tenant violates ``constraint``."""

    async def execute(statement: Any, params: Any = None) -> _Result:
        sql = str(statement)
        if sql.startswith("INSERT INTO onboard.tenant"):
            raise IntegrityError(sql, params, _Violation(constraint))
        return _Result()

    session = MagicMock()
    session.execute = AsyncMock(side_effect=execute)
    # the number is unknown on the first look, and is the winner's after a lost race
    session.scalar = AsyncMock(side_effect=[None, winner])
    session.commit = AsyncMock()

    @asynccontextmanager
    async def nested() -> Any:
        yield

    session.begin_nested = nested
    return session


async def test_a_bad_actor_is_actor_not_found_not_tenant_code_taken() -> None:
    repo = UserRepository(_session("tenant_created_by_fk", winner=None))
    with capture_logs() as logs, pytest.raises(ApiError) as caught:
        await repo.create_customer_tenant("TC1", "Patel", "001A", uuid.uuid4())
    assert (caught.value.status_code, caught.value.code) == (422, "actor_not_found")
    assert "tenant_code_taken" not in [e["event"] for e in logs]


async def test_an_unrelated_violation_is_not_reported_as_a_taken_code() -> None:
    repo = UserRepository(_session("tenant_name_ck", winner=None))
    with pytest.raises(IntegrityError):
        await repo.create_customer_tenant("TC1", "Patel", "001A", None)


async def test_a_taken_code_is_409_and_one_warning_with_ids_only() -> None:
    repo = UserRepository(_session("tenant_code_uk", winner=None))
    with capture_logs() as logs, pytest.raises(ApiError) as caught:
        await repo.create_customer_tenant("TCSECRET", "Patel Ophthalmology", "001A", None)
    assert (caught.value.status_code, caught.value.code) == (409, "tenant_code_taken")
    [warning] = [e for e in logs if e["event"] == "tenant_code_taken"]
    assert warning["log_level"] == "warning"
    assert "TCSECRET" not in repr(logs) and "Patel" not in repr(logs)


async def test_a_lost_race_on_the_number_returns_the_winners_tenant() -> None:
    winner = uuid.uuid4()
    repo = UserRepository(_session("tenant_id_salesforce_account_uk", winner=winner))
    assert await repo.create_customer_tenant("TC1", "Patel", "001A", None) == (winner, False)
