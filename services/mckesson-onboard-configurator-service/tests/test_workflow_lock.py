"""The lock that numbers a new draft is the workflow's row, FOR UPDATE.

WFR_0005 (and every later release revision) takes the same row lock before it checks for a draft
with its version number, so a draft cannot appear between that check and the load.
"""

from __future__ import annotations

from typing import Any

from app.repository.configurator import ConfiguratorRepository


class Result:
    def first(self) -> tuple[str] | None:
        return ("uid",)


class RecordingSession:
    def __init__(self) -> None:
        self.statements: list[str] = []

    async def execute(self, statement: Any, params: Any = None) -> Result:
        self.statements.append(str(statement))
        return Result()


async def test_the_draft_is_numbered_under_the_workflow_row_lock() -> None:
    session = RecordingSession()
    repo = ConfiguratorRepository.__new__(ConfiguratorRepository)
    repo.session = session  # type: ignore[assignment]
    assert await repo.lock_workflow("onboarding_v2") is True
    locking = [s for s in session.statements if "FROM config.workflow " in s]
    assert len(locking) == 1
    assert "FOR UPDATE" in locking[0]
    assert "workflow_key = :k" in locking[0]
