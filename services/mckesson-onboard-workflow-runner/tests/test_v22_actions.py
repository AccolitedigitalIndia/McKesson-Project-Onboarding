"""The guards of ``restart_step`` and ``record_document``, and ``complete_tasks`` (Flow v2.2)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from app.adapters.base import AdapterContext
from app.adapters.factory import default_adapters
from app.adapters.signatures import CHECK_EVENT, SignatureCheck, SimulatedSignatureClient
from app.clients import ServiceClients
from app.repository.documents import DocumentRow
from app.runtime.actions import records, restart, tasks
from app.runtime.actions.base import Context
from app.runtime.actions.records import RecordDocument
from app.runtime.actions.restart import RestartStep
from app.runtime.actions.tasks import CompleteTasks


class FakeRepo:
    def __init__(self) -> None:
        self.restarts: list[str] = []
        self.session = object()

    async def restart_step(self, case: Any, step: str) -> bool:
        self.restarts.append(step)
        return True


def _ctx(repo: Any, status: str | None, data: dict[str, Any]) -> Context:
    return Context(
        repo=repo,
        event=SimpleNamespace(status=status, data=data, event_type="x.y", actor=None),  # type: ignore[arg-type]
        definition=SimpleNamespace(source_system="s"),  # type: ignore[arg-type]
        case_uid=uuid.uuid4(),
        tenant_uid=uuid.uuid4(),
    )


class FakeTasks:
    closed: list[tuple[str, str]] = []
    cancelled: list[str] = []

    def __init__(self, session: Any) -> None:
        pass

    async def complete_by_title(self, case: uuid.UUID, step: str, title: str) -> int:
        FakeTasks.closed.append((step, title))
        return 1

    async def cancel_open_for_step(self, case: uuid.UUID, step: str) -> int:
        FakeTasks.cancelled.append(step)
        return 2


@pytest.fixture(autouse=True)
def _fake_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeTasks.closed, FakeTasks.cancelled = [], []
    monkeypatch.setattr(restart, "TaskRepository", FakeTasks)
    monkeypatch.setattr(tasks, "TaskRepository", FakeTasks)


# ------------------------------------------------------------------------------ restart_step
def _restart(**params: Any) -> RestartStep:
    return RestartStep(RestartStepParams(step="S09", **params))


RestartStepParams = RestartStep.params_model


async def test_restart_without_guards_runs_as_before() -> None:
    repo = FakeRepo()
    await _restart().execute(_ctx(repo, None, {}))
    assert repo.restarts == ["S09"] and FakeTasks.cancelled == []


@pytest.mark.parametrize(
    ("status", "data", "ran"),
    [
        ("failed", {"document_type": "w_9"}, True),
        ("passed", {"document_type": "w_9"}, False),
        ("failed", {"document_type": "other"}, False),
        ("failed", {}, False),
    ],
)
async def test_restart_guards(status: str, data: dict[str, Any], ran: bool) -> None:
    repo = FakeRepo()
    await _restart(only_status="failed", only_document="w_9").execute(_ctx(repo, status, data))
    assert bool(repo.restarts) is ran


async def test_restart_cancels_open_tasks_only_when_asked_and_restarted() -> None:
    repo = FakeRepo()
    await _restart(cancel_open_tasks=True).execute(_ctx(repo, None, {}))
    assert FakeTasks.cancelled == ["S09"]
    FakeTasks.cancelled.clear()
    await _restart(cancel_open_tasks=True, only_status="x").execute(_ctx(repo, "y", {}))
    assert FakeTasks.cancelled == []


# ------------------------------------------------------------------------------ record_document
class FakeDocs:
    marked: list[str] = []

    def __init__(self, session: Any) -> None:
        pass

    async def type_uid(self, key: str) -> uuid.UUID:
        return uuid.uuid4()

    async def mark_signed(self, case: Any, key: str, type_uid: Any, by: str) -> None:
        FakeDocs.marked.append(key)


async def test_record_document_only_status(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(records, "DocumentRepository", FakeDocs)
    FakeDocs.marked = []
    action = RecordDocument(RecordDocument.params_model(mode="signed", only_status="passed"))
    await action.execute(_ctx(FakeRepo(), "failed", {"document_type": "w_9"}))
    assert FakeDocs.marked == []
    await action.execute(_ctx(FakeRepo(), "passed", {"document_type": "w_9"}))
    assert FakeDocs.marked == ["w_9"]


# ------------------------------------------------------------------------------ complete_tasks
def _doc(key: str, validation: str = "passed", signed: bool = True) -> DocumentRow:
    return DocumentRow(key, 1, "clean", validation, signed, "f.pdf")


def _docs(monkeypatch: pytest.MonkeyPatch, rows: list[DocumentRow]) -> None:
    class Docs:
        def __init__(self, session: Any) -> None:
            pass

        async def current(self, case: uuid.UUID) -> list[DocumentRow]:
            return rows

    monkeypatch.setattr(tasks, "DocumentRepository", Docs)


def _complete(**params: Any) -> CompleteTasks:
    return CompleteTasks(CompleteTasks.params_model(step="S09", title="Sign", **params))


async def test_complete_tasks_with_no_requirements_closes_the_matching_tasks() -> None:
    await _complete().execute(_ctx(FakeRepo(), None, {}))
    assert FakeTasks.closed == [("S09", "Sign")]


async def test_complete_tasks_waits_for_every_document(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [_doc("a"), _doc("b", signed=False)]
    _docs(monkeypatch, rows)
    action = _complete(require_passed=["a", "b"], require_signed=["a", "b"])
    await action.execute(_ctx(FakeRepo(), "passed", {}))
    assert FakeTasks.closed == []
    rows[1] = _doc("b")
    await action.execute(_ctx(FakeRepo(), "passed", {}))
    assert FakeTasks.closed == [("S09", "Sign")]


@pytest.mark.parametrize("rows", [[], [_doc("a", validation="failed")], [_doc("a", signed=False)]])
async def test_a_missing_failed_or_unsigned_document_is_not_satisfied(
    monkeypatch: pytest.MonkeyPatch, rows: list[DocumentRow]
) -> None:
    _docs(monkeypatch, rows)
    await _complete(require_passed=["a"], require_signed=["a"]).execute(_ctx(FakeRepo(), None, {}))
    assert FakeTasks.closed == []


async def test_complete_tasks_guards() -> None:
    action = _complete(only_status="passed", only_document="a")
    await action.execute(_ctx(FakeRepo(), "failed", {"document_type": "a"}))
    await action.execute(_ctx(FakeRepo(), "passed", {"document_type": "b"}))
    assert FakeTasks.closed == []
    await action.execute(_ctx(FakeRepo(), "passed", {"document_type": "a"}))
    assert len(FakeTasks.closed) == 1


def test_complete_tasks_params_are_checked() -> None:
    with pytest.raises(ValidationError):
        CompleteTasks.params_model(step="9", title="x")
    with pytest.raises(ValidationError):
        CompleteTasks.params_model(step="S09", title="x", extra=1)


# ---------------------------------------------------------- docusign.check_signature
def _ctx_adapter() -> AdapterContext:
    return AdapterContext(uuid.uuid4(), "OPP_1", uuid.uuid4())


@pytest.mark.parametrize(("doc", "outcome"), [("w_9", "passed"), ("an_invalid_form", "failed")])
async def test_the_simulated_signature_check(doc: str, outcome: str) -> None:
    op = SignatureCheck(SignatureCheck.inputs_model(document_type=doc), SimulatedSignatureClient())
    assert (await op.call(_ctx_adapter())).outcome == outcome
    assert op.response_event == CHECK_EVENT == "docusign.signature.checked"
    assert op.event_data() == {"document_type": doc}


def test_the_signature_check_has_a_human_task_and_is_registered_in_both_modes() -> None:
    op = SignatureCheck(
        SignatureCheck.inputs_model(document_type="w_9"), SimulatedSignatureClient()
    )
    human = op.human_task(_ctx_adapter())
    assert [o.status for o in human.options] == ["passed", "failed", "error"]
    assert human.context == {"Document type": "w_9"}
    for mode in ("simulated", "manual"):
        assert isinstance(
            default_adapters(mode, ServiceClients.unconnected()).create(
                "docusign.check_signature", {"document_type": "w_9"}
            ),
            SignatureCheck,
        )
    assert (
        default_adapters("simulated", ServiceClients.unconnected()).is_mock(
            "docusign.check_signature"
        )
        is True
    )


@pytest.mark.parametrize(
    "operation", ["docusign.send_prefilled_form", "docusign.send_declarations"]
)
def test_the_sends_take_no_inputs_in_every_mode(operation: str) -> None:
    for mode in ("simulated", "manual"):
        default_adapters(mode, ServiceClients.unconnected()).create(operation, {})
