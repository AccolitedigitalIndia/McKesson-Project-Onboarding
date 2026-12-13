"""``assign_owner``: names the user who owns the case, or says so when no user is named."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.errors import ApiError
from app.repository.intake import CaseRef
from app.runtime.actions.assign import AssignOwner
from app.runtime.actions.base import Context


class FakeRepo:
    def __init__(self) -> None:
        self.calls: list[tuple[CaseRef, uuid.UUID]] = []

    async def assign_owner(self, case: CaseRef, user: uuid.UUID) -> None:
        self.calls.append((case, user))


def _ctx(repo: FakeRepo, data: dict[str, Any]) -> Context:
    return Context(
        repo=repo,  # type: ignore[arg-type]
        event=SimpleNamespace(data=data, event_type="x.y"),  # type: ignore[arg-type]
        definition=SimpleNamespace(),  # type: ignore[arg-type]
        case_uid=uuid.uuid4(),
        tenant_uid=uuid.uuid4(),
    )


async def test_the_named_user_becomes_the_owner() -> None:
    repo, user = FakeRepo(), uuid.uuid4()
    await AssignOwner(AssignOwner.params_model()).execute(_ctx(repo, {"owner_user_uid": str(user)}))
    assert [u for _, u in repo.calls] == [user]


@pytest.mark.parametrize("data", [{}, {"owner_user_uid": "not-a-uuid"}])
async def test_no_user_named_is_a_422(data: dict[str, Any]) -> None:
    repo = FakeRepo()
    with pytest.raises(ApiError) as e:
        await AssignOwner(AssignOwner.params_model()).execute(_ctx(repo, data))
    assert e.value.status_code == 422 and not repo.calls
