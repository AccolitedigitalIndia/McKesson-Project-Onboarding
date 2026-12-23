"""save_draft: an unknown code is refused before a lock is taken; the lock comes first."""

from __future__ import annotations

from typing import Any

import pytest

from app.errors import ApiError
from app.routes import case_views as routes


class FakeRepo:
    def __init__(self, known: bool) -> None:
        self.known = known
        self.calls: list[str] = []

    async def get(self, code: str, status: str) -> object | None:
        self.calls.append(f"get:{status}")
        return object() if self.known and status == "published" else None

    async def lock(self, code: str) -> None:
        self.calls.append("lock")

    async def not_showable(self, keys: list[str]) -> list[str]:
        self.calls.append("not_showable")
        return []

    async def save_draft(self, *args: Any) -> Any:
        self.calls.append("save_draft")
        raise RuntimeError("stop here: the order is what is tested")


class FakeSession:
    async def commit(self) -> None:  # pragma: no cover - not reached
        raise AssertionError("not reached")


def body() -> routes.DraftIn:
    return routes.DraftIn(name="Credit", header_fields=[], fields=[])


async def test_an_unknown_code_is_refused_without_taking_a_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = FakeRepo(known=False)
    monkeypatch.setattr(routes, "_repo", lambda session, person: repo)
    with pytest.raises(ApiError) as caught:
        await routes.save_draft("nope", body(), FakeSession(), None)  # type: ignore[arg-type]
    assert caught.value.status_code == 404
    assert "lock" not in repo.calls


async def test_the_lock_is_taken_before_the_fields_are_checked_and_the_draft_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = FakeRepo(known=True)
    monkeypatch.setattr(routes, "_repo", lambda session, person: repo)
    with pytest.raises(RuntimeError):
        await routes.save_draft("credit", body(), FakeSession(), None)  # type: ignore[arg-type]
    calls = repo.calls
    assert calls.index("lock") < calls.index("not_showable") < calls.index("save_draft")
    # the existence check ran before the lock and again after it
    assert calls[0].startswith("get:")
    assert calls[calls.index("lock") + 1].startswith("get:")
