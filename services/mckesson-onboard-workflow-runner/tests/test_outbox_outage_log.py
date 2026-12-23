"""``action_outage_gave_up``: ERROR/failure only when the row is dead-lettered (MPL-1183).

An outage that outlived the give-up time is counted as an attempt. The row is tried again
(WARNING, ``retry``) unless that attempt was its last (``dead_letter``: ERROR, ``failure``). No
database: the session is a fake and ``_record_failure`` is replaced.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from structlog.testing import capture_logs

from app.executor import outbox
from app.executor.base import OutboxItem
from app.executor.services import ExecutorServices
from app.identity import IdentityUnavailable


class _Session:
    async def rollback(self) -> None:
        return None


class _Scope:
    async def __aenter__(self) -> _Session:
        return _Session()

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _Factory:
    def create(self, _action_type: str, _payload: dict[str, Any]) -> Any:
        raise IdentityUnavailable("the user service is down")


def _item() -> OutboxItem:
    # the first outage of the run was long ago: past the give-up time
    return OutboxItem(
        uid=uuid.uuid4(),
        tenant_uid=uuid.uuid4(),
        onboarding_case_uid=uuid.uuid4(),
        workflow_step_instance_uid=None,
        action_type="call_adapter",
        payload={},
        retry_count=1,
        idempotency_key="key-1",
        last_error="IdentityUnavailable (outage 9 since 2020-01-01T00:00:00Z)",
    )


@pytest.mark.parametrize(
    ("row_outcome", "level", "outcome"),
    [("dead_letter", "error", "failure"), ("failed", "warning", "retry")],
)
async def test_an_outage_that_gave_up_is_an_error_only_when_the_row_is_dead(
    monkeypatch: pytest.MonkeyPatch, row_outcome: str, level: str, outcome: str
) -> None:
    async def record_failure(*_a: Any, **_k: Any) -> str:
        return row_outcome

    monkeypatch.setattr(outbox, "_record_failure", record_failure)
    with capture_logs() as logs:
        result = await outbox.execute_one(
            lambda: _Scope(),  # type: ignore[arg-type]
            _item(),
            _Factory(),  # type: ignore[arg-type]
            ExecutorServices(),
        )

    assert result == row_outcome
    [line] = [e for e in logs if e["event"] == "action_outage_gave_up"]
    assert (line["log_level"], line["outcome"], line["category"]) == (level, outcome, "job")
    assert line["retry_count"] == 1
