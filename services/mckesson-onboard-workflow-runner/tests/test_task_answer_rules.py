"""Who may complete a task, and which answers need a permission of their own."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from mckesson_db.access import tenant_scope
from mckesson_db.permission_matrix import VIEW_ALL_IN_TENANT
from mckesson_logging import AccessDenied

from app.deps import Actor
from app.errors import ApiError
from app.routes import tasks
from app.visibility import Viewer

ME = uuid.uuid4()
OTHER = uuid.uuid4()
TENANT = uuid.uuid4()
TASK = uuid.uuid4()
RELEASE = "command_center.case.released"
CANCEL = "command_center.onboarding.cancelled"
ASSIGNED = "command_center.case.assigned"
ANSWERS = [
    {"status": "release", "label": "Release", "event": RELEASE},
    {"status": "cancel", "label": "Cancel", "event": CANCEL},
    {"status": "assign", "label": "Assign", "event": ASSIGNED},
]
SIGNOFF = frozenset({"signoff.business_unit"})


class _Repo:
    """One open task. The locked read finds nothing, so a call that passes every check ends in a
    409 before anything is written."""

    task: Any

    def __init__(self, session: Any) -> None: ...

    async def get(self, uid: uuid.UUID, *, lock: bool = False) -> Any:
        return None if lock else self.task

    async def is_visible(self, uid: uuid.UUID, viewer: Viewer) -> bool:
        return True


async def _approve(
    monkeypatch: pytest.MonkeyPatch,
    *,
    for_role: str,
    roles: set[str],
    permissions: frozenset[str],
    answer: str,
    for_user: uuid.UUID | None = None,
    console: bool = False,
    owner: uuid.UUID | None = None,
) -> str:
    """Run the route: ``"allowed"``, or the reason it was refused."""
    _Repo.task = SimpleNamespace(
        uid=TASK,
        status="open",
        owning_tenant_uid=TENANT,
        for_role=for_role,
        for_user_uid=for_user,
        case_owner_uid=owner,
        answers=ANSWERS,
        completion_event_type=None,
    )

    async def viewer(session: Any, person: Any, scope: Any) -> Viewer:
        return Viewer(
            uid=ME, roles=frozenset(roles), scope=tenant_scope([TENANT]), permissions=permissions
        )

    monkeypatch.setattr(tasks, "TaskRepository", _Repo)
    monkeypatch.setattr(tasks, "build_viewer", viewer)
    request: Any = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(console_api_enabled=console))
    )
    try:
        await tasks.approve_task.__wrapped__(  # type: ignore[attr-defined]
            task_id=TASK,
            body=tasks.ApproveIn(actor="x", answer=answer),
            request=request,
            session=None,
            scope=tenant_scope([TENANT]),
            person=Actor(ME, permissions),
        )
    except AccessDenied as denied:
        return str(denied.reason)
    except ApiError as error:
        assert error.status_code == 409
        return "allowed"
    raise AssertionError("the locked read finds nothing, so the call cannot succeed")


async def test_sales_releases_its_review(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = await _approve(
        monkeypatch,
        for_role="bd.sales_ae",
        roles={"bd.sales_ae"},
        permissions=SIGNOFF | {"case.release"},
        answer="release",
    )
    assert outcome == "allowed"


async def test_a_release_needs_the_release_permission(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = await _approve(
        monkeypatch,
        for_role="bd.sales_ae",
        roles={"onboarding.team_lead"},
        permissions=frozenset({"task.reassign", VIEW_ALL_IN_TENANT}),
        answer="release",
    )
    assert outcome == "answer_permission_missing"


@pytest.mark.parametrize(
    ("permissions", "expected"),
    [(SIGNOFF, "answer_permission_missing"), (SIGNOFF | {"task.reassign"}, "allowed")],
)
async def test_an_assignment_answer_needs_the_reassign_permission(
    monkeypatch: pytest.MonkeyPatch, permissions: frozenset[str], expected: str
) -> None:
    outcome = await _approve(
        monkeypatch,
        for_role="onboarding.team_lead",
        roles={"onboarding.team_lead"},
        permissions=permissions,
        answer="assign",
    )
    assert outcome == expected


async def test_a_cancel_needs_the_tasks_role_only(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = await _approve(
        monkeypatch,
        for_role="bd.sales_ae",
        roles={"bd.sales_ae"},
        permissions=SIGNOFF,
        answer="cancel",
    )
    assert outcome == "allowed"


@pytest.mark.parametrize(
    ("roles", "permissions"),
    [
        ({"credit.specialist"}, SIGNOFF),
        # may reassign, but leads another department and does not see every case
        ({"credit.team_lead"}, SIGNOFF | {"task.reassign"}),
    ],
)
async def test_another_roles_task_is_refused(
    monkeypatch: pytest.MonkeyPatch, roles: set[str], permissions: frozenset[str]
) -> None:
    outcome = await _approve(
        monkeypatch,
        for_role="bd.sales_ae",
        roles=roles,
        permissions=permissions,
        answer="cancel",
    )
    assert outcome == "task_role_not_held"


@pytest.mark.parametrize(
    ("for_role", "roles", "permissions"),
    [
        ("credit.specialist", {"credit.team_lead"}, {"task.reassign"}),
        ("primary", {"onboarding.team_lead"}, {"task.reassign", VIEW_ALL_IN_TENANT}),
        ("simulated_systems", set(), {"signoff.business_unit"}),
    ],
)
async def test_a_stand_in_or_a_simulated_system_task_is_allowed(
    monkeypatch: pytest.MonkeyPatch, for_role: str, roles: set[str], permissions: set[str]
) -> None:
    outcome = await _approve(
        monkeypatch,
        for_role=for_role,
        roles=roles,
        permissions=frozenset(permissions),
        answer="cancel",
    )
    assert outcome == "allowed"


async def test_a_task_given_to_someone_else_is_refused_to_a_holder_of_its_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcome = await _approve(
        monkeypatch,
        for_role="credit.specialist",
        roles={"credit.specialist"},
        permissions=SIGNOFF,
        answer="cancel",
        for_user=OTHER,
    )
    assert outcome == "task_assigned_to_someone_else"


@pytest.mark.parametrize(
    ("console", "expected"), [(True, "allowed"), (False, "task_role_not_held")]
)
async def test_a_console_operator_is_let_through_only_where_the_console_is_on(
    monkeypatch: pytest.MonkeyPatch, console: bool, expected: str
) -> None:
    outcome = await _approve(
        monkeypatch,
        for_role="bd.sales_ae",
        roles={"portal.admin"},
        permissions=frozenset({"roles.manage", "validation.override"}),
        answer="release",
        console=console,
    )
    assert outcome == expected


@pytest.mark.parametrize(
    ("for_role", "owner", "answer", "expected"),
    [
        ("primary", ME, "cancel", "allowed"),
        ("external.accounts_payable", ME, "cancel", "allowed"),
        ("primary", OTHER, "cancel", "task_role_not_held"),
        ("bd.sales_ae", ME, "cancel", "task_role_not_held"),
        ("primary", ME, "release", "answer_permission_missing"),
    ],
)
async def test_the_case_owner_stands_in_for_customer_roles_only(
    monkeypatch: pytest.MonkeyPatch, for_role: str, owner: uuid.UUID, answer: str, expected: str
) -> None:
    outcome = await _approve(
        monkeypatch,
        for_role=for_role,
        roles={"onboarding.specialist"},
        permissions=frozenset({"document.review"}),
        answer=answer,
        owner=owner,
    )
    assert outcome == expected
