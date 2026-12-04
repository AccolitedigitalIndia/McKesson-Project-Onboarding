from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.db import get_session
from app.repository import UserRepository


class RecordingSession:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def __aenter__(self) -> RecordingSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.calls.append("close")

    async def commit(self) -> None:
        self.calls.append("commit")

    async def rollback(self) -> None:
        self.calls.append("rollback")


def _request(session: RecordingSession) -> Any:
    return SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(session_factory=lambda: session))
    )


async def test_get_session_rolls_back_on_error_and_never_commits() -> None:
    session = RecordingSession()
    gen = get_session(_request(session))
    await gen.__anext__()
    with pytest.raises(RuntimeError):
        await gen.athrow(RuntimeError("boom"))
    assert "rollback" in session.calls
    assert "commit" not in session.calls  # commits belong to the repository, before the response


@pytest.mark.parametrize("field", ["tenant_uid", "user_type", "created_by", "uid"])
async def test_repository_update_rejects_fields_outside_the_allow_list(field: str) -> None:
    repo = UserRepository(None)
    with pytest.raises(ValueError, match=field):
        await repo.update(uuid.uuid4(), {field: "x"}, None)


@pytest.mark.parametrize("days", [10**6, 10**12])
async def test_an_inactivity_window_longer_than_any_date_lists_nobody(days: int) -> None:
    """There is no upper limit on days; one that reaches before year 1 must be empty, not a 500.

    The repository returns before it touches the (absent) session.
    """
    repo = UserRepository(None)  # type: ignore[arg-type]
    assert await repo.list_inactive(days=days, user_type=None, limit=50, offset=0) == ([], 0)
