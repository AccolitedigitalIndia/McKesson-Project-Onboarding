"""MPL-1184: the task routes that change a task are audited, with no personal data in the record."""

from __future__ import annotations

import inspect
import uuid
from typing import Any

import pytest

from app.routes import tasks as task_routes

CASE = uuid.uuid4()
TENANT = uuid.uuid4()
TASK = uuid.uuid4()

ROW = {
    "uid": TASK,
    "onboarding_case_uid": CASE,
    "tenant_uid": TENANT,
    "status": "open",
    "outcome": None,
    "for_role": "credit.team_lead",
    "for_user_uid": None,
    "task_type": None,
    "completion_event_type": "x.decided",
    "completion_event_status": None,
}


class FakeResult:
    def __init__(self, row: dict[str, Any] | None) -> None:
        self._row = row

    def mappings(self) -> FakeResult:
        return self

    def first(self) -> dict[str, Any] | None:
        return self._row


class FakeSession:
    """Answers the one plain SELECT of the audit loader and remembers what it was asked."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    async def execute(self, statement: Any, params: dict[str, Any]) -> FakeResult:
        self.statements.append(str(statement))
        return FakeResult(ROW if params["u"] == TASK else None)


async def test_the_audit_view_of_a_task_is_one_plain_read_with_the_case_and_state() -> None:
    session = FakeSession()

    view = await task_routes.load_task_for_audit(session, TASK)  # type: ignore[arg-type]

    assert view == ROW
    # one statement on the runtime tables: no catalog or identity lookup that could fail after the
    # change is made, and nothing the title, the context or a person's name could leak through
    (statement,) = session.statements
    for column in ("title", "context", "completed_by", "for_user_name"):
        assert f"t.{column}" not in statement
    assert await task_routes.load_task_for_audit(session, uuid.uuid4()) is None  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("handler", "action"),
    [(task_routes.approve_task, "approve"), (task_routes.assign_task, "update")],
)
def test_approving_and_assigning_a_task_are_audited(handler: object, action: str) -> None:
    spec = handler.__audit_spec__  # type: ignore[attr-defined]
    assert (spec.entity, spec.action) == ("task", action)
    # the route still takes the arguments FastAPI fills in (the decorator only adds the request)
    params = inspect.signature(handler).parameters  # type: ignore[arg-type]
    assert {"task_id", "body", "session", "scope", "person"} <= params.keys()


def test_the_audit_select_reads_only_columns_the_task_repository_already_reads() -> None:
    """No itest runs the audit read here, so its columns are held to those of the repository's own
    (working) task SELECT: a column renamed or dropped there breaks this test, not a deployment."""
    import re

    from app.repository.tasks import _SELECT

    wanted = set(re.findall(r"\bt\.([a-z_]+)", task_routes._AUDIT_SELECT))
    known = set(re.findall(r"\bt\.([a-z_]+)", _SELECT))
    assert wanted - {"onboarding_case_uid"} <= known
    assert "c.owning_tenant_uid" in _SELECT
