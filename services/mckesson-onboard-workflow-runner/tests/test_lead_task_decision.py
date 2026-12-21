"""MPL-1064 AC8: which dead letter tells the Team Lead. A failure for a reason other than a
connection failure makes one Team Lead task; a connection failure, a failure the workflow models
(its rules raise the Lead's task), a failure of a closed case and a row whose sender owns the task
keyed on it make none. Setup rows keep their own staff task. A replay closes only a task the
executor made. No database: the task repository and the case status are fakes."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.adapters.base import AdapterError, VendorUnavailable
from app.adapters.failures import TIMEOUT_LABEL
from app.adapters.lookups import NpiLookup
from app.clients.errors import ServiceUnavailable
from app.config_client import ConfigUnavailable
from app.errors import ApiError
from app.executor import outbox
from app.executor.base import OutboxItem, PermanentFailure, ValidationFailed, VendorFailure
from app.executor.services import ExecutorServices
from app.identity import IdentityUnavailable
from app.invitation_client import InvitationServiceError


def item(action_type: str = "call_adapter", operation: str | None = "npi.lookup") -> OutboxItem:
    payload: dict[str, Any] = {"operation": operation} if operation else {"title": "x"}
    return OutboxItem(
        uid=uuid.uuid4(),
        tenant_uid=uuid.uuid4(),
        onboarding_case_uid=uuid.uuid4(),
        workflow_step_instance_uid=None,
        action_type=action_type,
        payload=payload,
        retry_count=4,
        idempotency_key="k",
    )


# ------------------------------------------------------------------------ connection failures
@pytest.mark.parametrize(
    "exc",
    [
        VendorUnavailable("RetryableError: http_503"),
        AdapterError("case-service unavailable: status 503"),  # what ``guarded`` raises
        ServiceUnavailable("user-service", "ConnectError"),
        TimeoutError(),  # the send ran past its timeout
        IdentityUnavailable("unreachable (ConnectError)"),  # an internal outage
        ConfigUnavailable("down"),
        ServiceUnavailable("user-service", "status 429"),  # overloaded: not our setup
        InvitationServiceError("timeout", retryable=True),
        InvitationServiceError("unreachable", retryable=True),
        InvitationServiceError("server_error", retryable=True, status_code=503),
        InvitationServiceError("rate_limited", retryable=True, status_code=429),
    ],
)
def test_what_could_not_be_reached_is_a_connection_failure(exc: Exception) -> None:
    assert outbox.is_connection_failure(exc)


@pytest.mark.parametrize(
    "exc",
    [
        PermanentFailure("inputs not valid: npi"),
        ValidationFailed(["primary_user_conflict"]),
        VendorFailure("PermanentError: http_400"),
        VendorFailure(TIMEOUT_LABEL),  # a timeout of a call that may not be repeated: given up
        ApiError(409, "tenant_code_taken", "taken"),
        RuntimeError("a bug"),
        # our token, permission or URL is wrong: a configuration failure
        ServiceUnavailable("user-service", "status 401", misconfigured=True),
        ServiceUnavailable("user-service", "status 403", misconfigured=True),
        ServiceUnavailable("user-service", "status 404", misconfigured=True),
        InvitationServiceError("bad_request", retryable=False, status_code=400),
    ],
)
def test_any_other_failure_is_not_a_connection_failure(exc: Exception) -> None:
    assert not outbox.is_connection_failure(exc)


# ------------------------------------------------------------------------ the decision
def test_a_failure_for_another_reason_tells_the_team_lead() -> None:
    assert (
        outbox._why_no_lead_task(connection_failure=False, modelled=False, case_closed=False)
        is None
    )


@pytest.mark.parametrize(
    ("connection_failure", "modelled", "case_closed", "reason"),
    [
        (True, False, False, "connection_failure"),
        (False, True, False, "modelled_by_workflow"),
        (False, False, True, "case_closed"),
        (True, True, True, "connection_failure"),
    ],
)
def test_no_lead_task(
    connection_failure: bool, modelled: bool, case_closed: bool, reason: str
) -> None:
    assert (
        outbox._why_no_lead_task(
            connection_failure=connection_failure, modelled=modelled, case_closed=case_closed
        )
        == reason
    )


def test_a_row_whose_sender_owns_its_task_gets_no_lead_task_whatever_else() -> None:
    assert (
        outbox._why_no_lead_task(
            connection_failure=False, modelled=False, case_closed=False, sender_task=True
        )
        == "sender_owns_task"
    )


# ------------------------------------------------------------------------ sender-owned tasks
def services(*, manual: bool, live: tuple[str, ...] = ()) -> ExecutorServices:
    adapters = ExecutorServices().adapters
    adapters.register(NpiLookup, None)
    adapters.manual = manual
    adapters._live.update(live)
    return ExecutorServices(adapters=adapters)


@pytest.mark.parametrize(
    ("row", "svc", "owned"),
    [
        (item("create_task", None), services(manual=False), True),  # always its own task
        (item("invite_user", None), services(manual=True), True),  # a person's task
        (item("invite_user", None), services(manual=False), False),
        (item("call_adapter", "npi.lookup"), services(manual=True), True),
        (item("call_adapter", "npi.lookup"), services(manual=True, live=("npi.lookup",)), False),
        (item("call_adapter", "npi.lookup"), services(manual=False), False),
        (item("send_notice", None), services(manual=True), False),
        # the mode is not known: the rows that may own a task count as owning one
        (item("create_task", None), None, True),
        (item("invite_user", None), None, True),
        (item("call_adapter", "npi.lookup"), None, True),
        (item("send_notice", None), None, False),
    ],
)
def test_which_sender_owns_the_task_keyed_on_its_row(
    row: OutboxItem, svc: ExecutorServices | None, owned: bool
) -> None:
    assert outbox.sender_owns_task(row, svc) is owned


@pytest.mark.parametrize(
    ("row", "svc", "executors"),
    [
        (item("create_task", None), services(manual=False), False),  # the real workflow task
        (item("call_adapter", "npi.lookup"), services(manual=True), False),  # a person's task
        (item("call_adapter", "npi.lookup"), services(manual=False), True),  # the Lead's
        (item("call_adapter", "onboard.create_user"), services(manual=True), True),  # setup
        (item("call_adapter", "contact_email.check"), None, True),  # setup
        (item("send_notice", None), None, True),
    ],
)
def test_a_replay_closes_only_a_task_the_executor_made(
    row: OutboxItem, svc: ExecutorServices | None, executors: bool
) -> None:
    assert outbox.executor_made_task(row, svc) is executors


# ------------------------------------------------------------------------ _raise_staff_task
class FakeTasks:
    made: list[dict[str, Any]]

    def __init__(self, session: Any) -> None:
        pass

    async def for_outbox(self, uid: uuid.UUID) -> uuid.UUID | None:
        return None

    async def create(self, case: uuid.UUID, title: str, **kwargs: Any) -> uuid.UUID:
        FakeTasks.made.append({"title": title, **kwargs})
        return uuid.uuid4()


@pytest.fixture
def made(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    FakeTasks.made = []
    monkeypatch.setattr(outbox, "TaskRepository", FakeTasks)
    return FakeTasks.made


def closed(value: bool) -> Any:
    async def case_closed(session: Any, case_uid: uuid.UUID) -> bool:
        return value

    return case_closed


async def test_a_non_connection_failure_makes_one_task_for_the_team_lead(
    made: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(outbox, "_case_closed", closed(False))
    assert await outbox._raise_staff_task(None, item(), "PermanentFailure")  # type: ignore[arg-type]
    [task] = made
    assert task["role"] == outbox.LEAD_ROLE == "onboarding.team_lead"
    assert task["title"] == "An action failed: npi.lookup"
    assert task["context"]["Why"] == "PermanentFailure"


@pytest.mark.parametrize(
    ("kwargs", "is_closed"),
    [
        ({"connection_failure": True}, False),
        ({"modelled": True}, False),
        ({"sender_task": True}, False),
        ({}, True),
    ],
)
async def test_no_lead_task_is_made(
    made: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    kwargs: dict[str, bool],
    is_closed: bool,
) -> None:
    monkeypatch.setattr(outbox, "_case_closed", closed(is_closed))
    assert not await outbox._raise_staff_task(None, item(), "X", **kwargs)  # type: ignore[arg-type]
    assert made == []


@pytest.mark.parametrize("operation", ["onboard.create_user", "contact_email.check"])
async def test_a_setup_row_keeps_its_staff_task_even_for_a_connection_failure(
    made: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    async def never(session: Any, case_uid: uuid.UUID) -> bool:
        raise AssertionError("a setup row does not read the case status")

    monkeypatch.setattr(outbox, "_case_closed", never)
    raised = await outbox._raise_staff_task(
        None,  # type: ignore[arg-type]
        item(operation=operation),
        "AdapterError",
        connection_failure=True,
    )
    assert raised
    [task] = made
    assert task["role"] == outbox.STAFF_ROLE == "onboarding.specialist"


# ------------------------------------------------------------------------ _after_dead_letter
class _Nested:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _Session:
    def begin_nested(self) -> _Nested:
        return _Nested()


@pytest.mark.parametrize("answered", [True, False])
async def test_modelled_is_whether_a_new_failure_answer_went_in(
    monkeypatch: pytest.MonkeyPatch, answered: bool
) -> None:
    """The answer is tried before the staff task. A refused or duplicate answer (False) falls
    through to the executor's own Team Lead task; a new one (True) leaves it to the workflow."""
    order: list[str] = []
    seen: dict[str, Any] = {}

    async def controller(session: Any, row: Any, error_type: str) -> None:
        order.append("controller_event")

    async def answer(session: Any, row: Any, svc: Any) -> bool:
        order.append("failure_answer")
        return answered

    async def staff(session: Any, row: Any, error_type: str, **kwargs: Any) -> bool:
        order.append("staff_task")
        seen.update(kwargs)
        return True

    monkeypatch.setattr(outbox, "_tell_the_controller", controller)
    monkeypatch.setattr(outbox, "_raise_failure_answer", answer)
    monkeypatch.setattr(outbox, "_raise_staff_task", staff)
    await outbox._after_dead_letter(
        _Session(),  # type: ignore[arg-type]
        item(),
        "VendorFailure",
        services=services(manual=False),
        vendor_failure=True,
    )
    assert order == ["controller_event", "failure_answer", "staff_task"]
    assert seen == {"connection_failure": False, "modelled": answered, "sender_task": False}


async def test_a_create_task_row_is_told_its_sender_owns_the_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    async def nothing(*args: Any, **kwargs: Any) -> None:
        return None

    async def staff(session: Any, row: Any, error_type: str, **kwargs: Any) -> bool:
        seen.update(kwargs)
        return False

    monkeypatch.setattr(outbox, "_tell_the_controller", nothing)
    monkeypatch.setattr(outbox, "_raise_staff_task", staff)
    await outbox._after_dead_letter(
        _Session(),  # type: ignore[arg-type]
        item("create_task", None),
        "RuntimeError",
        services=services(manual=False),
    )
    assert seen["sender_task"] is True and seen["modelled"] is False


# ------------------------------------------------------------------------ _tell_replay_succeeded
@pytest.mark.parametrize(
    ("row", "closes"),
    [(item("create_task", None), False), (item("call_adapter", "npi.lookup"), True)],
)
async def test_a_replay_leaves_a_senders_task_open(
    monkeypatch: pytest.MonkeyPatch, row: OutboxItem, closes: bool
) -> None:
    resolved: list[uuid.UUID] = []

    class Tasks:
        def __init__(self, session: Any) -> None:
            pass

        async def resolve_for_outbox(self, uid: uuid.UUID, note: str) -> int:
            resolved.append(uid)
            return 1

    async def generations(session: Any, row: Any, kind: str) -> int:
        return 1 if kind == "dead_letter" else 0

    async def no_event(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(outbox, "TaskRepository", Tasks)
    monkeypatch.setattr(outbox, "_generations", generations)
    monkeypatch.setattr(outbox, "_raise_event", no_event)
    await outbox._tell_replay_succeeded(None, row, services(manual=False))  # type: ignore[arg-type]
    assert resolved == ([row.uid] if closes else [])
