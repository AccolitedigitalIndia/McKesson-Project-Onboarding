"""MPL-1064 AC8: which dead letter tells the Team Lead. A failure for a reason other than a
connection failure makes one Team Lead task; a connection failure, a failure the workflow models
(its rules raise the Lead's task) and a failure of a closed case make none. Setup rows keep their
own staff task. No database: the task repository and the case status are fakes."""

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


def test_a_failure_is_modelled_only_for_an_operation_whose_failure_the_workflow_answers() -> None:
    adapters = ExecutorServices().adapters
    adapters.register(NpiLookup, None)
    services = ExecutorServices(adapters=adapters)
    assert outbox._modelled(item(operation="npi.lookup"), services)
    assert not outbox._modelled(item(operation="hibcc.request_hin"), services), "not registered"
    assert not outbox._modelled(item("create_task", None), services)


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
