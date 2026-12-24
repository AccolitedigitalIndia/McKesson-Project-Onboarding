"""A retried outbox action wakes its case's workflow; a closed case is not retried."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.errors import ApiError
from app.routes import outbox

CASE = uuid.uuid4()
ACTION = uuid.uuid4()


@pytest.mark.parametrize(
    ("status", "retried"), [("active", True), ("cancelled", False), ("complete", False)]
)
async def test_retry(monkeypatch: pytest.MonkeyPatch, status: str, retried: bool) -> None:
    calls: list[str] = []

    class Repo:
        def __init__(self, session: Any) -> None: ...

        async def get(self, uid: uuid.UUID) -> Any:
            return SimpleNamespace(
                uid=ACTION, onboarding_case_uid=CASE, action_type="x", status="dead_letter"
            )

        async def case_status(self, case_uid: uuid.UUID) -> str:
            return status

        async def requeue(self, uid: uuid.UUID) -> None:
            calls.append("requeue")

    class Intake:
        def __init__(self, session: Any) -> None: ...

        async def owning_tenant_uid(self, uid: uuid.UUID) -> uuid.UUID:
            return uuid.uuid4()

    class Session:
        async def commit(self) -> None:
            calls.append("commit")

    async def viewer(session: Any, person: Any, scope: Any) -> str:
        return "viewer"

    async def visible(session: Any, case_uid: Any, viewer: Any) -> bool:
        return True

    async def wake(app_state: Any, case_uid: uuid.UUID) -> bool:
        assert case_uid == CASE
        calls.append("wake")
        return True

    monkeypatch.setattr(outbox, "OutboxRepository", Repo)
    monkeypatch.setattr(outbox, "IntakeRepository", Intake)
    monkeypatch.setattr(outbox, "build_viewer", viewer)
    monkeypatch.setattr(outbox, "case_visible", visible)
    monkeypatch.setattr(outbox, "wake_after_commit", wake)
    call = outbox.retry_action(
        action_id=ACTION,
        request=SimpleNamespace(app=SimpleNamespace(state=None)),  # type: ignore[arg-type]
        session=Session(),  # type: ignore[arg-type]
        scope=SimpleNamespace(allows=lambda tenant: True),  # type: ignore[arg-type]
        person=None,
    )
    if retried:
        assert (await call).status == "pending"
        assert calls == ["requeue", "commit", "wake"]
    else:
        with pytest.raises(ApiError) as refused:
            await call
        assert refused.value.status_code == 409
        assert calls == []
