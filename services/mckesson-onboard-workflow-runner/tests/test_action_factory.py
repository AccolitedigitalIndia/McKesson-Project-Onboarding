"""The prerequisite actions and their factory, without a database.

The factory builds an action from a configured row: the class registered for its type, with its
parameters checked. The runner builds all of an event's actions before it runs the first.
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar, cast

import pytest
from mckesson_db.workflow_constants import EventActionType
from pydantic import BaseModel, ConfigDict

from app.errors import ApiError
from app.repository.intake import CaseRef, ConfiguredAction, Definition, IntakeRepository
from app.runtime.actions import (
    ActionExecutor,
    ActionFactory,
    AddExternalRef,
    Context,
    CreateAccount,
    CreateOnboarding,
    CreateTenant,
    CreateUser,
    NoParams,
    RecordDecision,
    RecordDocument,
    RecordIdentifier,
    RecordValueCheck,
    RecordValues,
    default_factory,
)
from app.runtime.prerequisites import run_prerequisites
from app.schemas import EventIn

WRITTEN = {
    EventActionType.CREATE_TENANT,
    EventActionType.CREATE_ONBOARDING,
    EventActionType.CREATE_USER,
    EventActionType.RECORD_VALUES,
    EventActionType.RECORD_DECISION,
    EventActionType.RECORD_IDENTIFIER,
    EventActionType.RECORD_DOCUMENT,
    EventActionType.RECORD_VALUE_CHECK,
    EventActionType.CREATE_ACCOUNT,
    EventActionType.ADD_EXTERNAL_REF,
    EventActionType.RESTART_STEP,
    EventActionType.ASSIGN_OWNER,
    EventActionType.COMPLETE_TASKS,
}
PLANNED = set(EventActionType) - WRITTEN


def create(factory: ActionFactory, kind: str, params: dict[str, Any]) -> ActionExecutor:
    return factory.create(kind, params, event_type="x.y", position=1)


# ---------------------------------------------------------------- the default factory
def test_the_default_factory_has_every_action_that_is_written_and_no_other() -> None:
    assert default_factory().types == WRITTEN
    assert PLANNED == set(), "every kind of action is written"


def test_each_class_is_registered_under_the_type_it_declares() -> None:
    classes = {
        EventActionType.CREATE_TENANT: CreateTenant,
        EventActionType.CREATE_ONBOARDING: CreateOnboarding,
        EventActionType.CREATE_USER: CreateUser,
        EventActionType.RECORD_VALUES: RecordValues,
        EventActionType.RECORD_DECISION: RecordDecision,
        EventActionType.RECORD_IDENTIFIER: RecordIdentifier,
        EventActionType.RECORD_DOCUMENT: RecordDocument,
        EventActionType.RECORD_VALUE_CHECK: RecordValueCheck,
        EventActionType.CREATE_ACCOUNT: CreateAccount,
        EventActionType.ADD_EXTERNAL_REF: AddExternalRef,
    }
    factory = default_factory()
    for kind, cls in classes.items():
        assert cls.action_type == kind
        made = create(factory, kind.value, _VALID[kind])
        assert type(made) is cls and made.action_type == kind


_VALID: dict[EventActionType, dict[str, Any]] = {
    EventActionType.CREATE_TENANT: {},
    EventActionType.CREATE_ONBOARDING: {},
    EventActionType.CREATE_USER: {"is_primary": False},
    EventActionType.RECORD_VALUES: {"source": "sales"},
    EventActionType.RECORD_DECISION: {"kind": "contact_approval", "outcome_from": "status"},
    EventActionType.RECORD_IDENTIFIER: {"types": ["hin"]},
    EventActionType.RECORD_DOCUMENT: {"mode": "uploaded"},
    EventActionType.RECORD_VALUE_CHECK: {},
    EventActionType.CREATE_ACCOUNT: {},
    EventActionType.ADD_EXTERNAL_REF: {"system": "docusign"},
    EventActionType.COMPLETE_TASKS: {"step": "S09", "title": "Sign"},
}


def test_the_action_gets_its_parameters_checked_and_typed() -> None:
    factory = default_factory()
    values = cast(RecordValues, create(factory, "record_values", {"source": "sales"}))
    assert values.params.source.value == "sales"
    user = cast(CreateUser, create(factory, "create_user", {}))
    assert user.params.is_primary is True, "the default of the parameter"
    decision = cast(
        RecordDecision, create(factory, "record_decision", {"kind": "k", "outcome": "done"})
    )
    assert (decision.params.kind, decision.params.outcome) == ("k", "done")


# ---------------------------------------------------------------- what the factory refuses
@pytest.mark.parametrize("kind", sorted(k.value for k in EventActionType))
def test_a_row_for_an_action_that_is_not_registered_is_refused_not_skipped(kind: str) -> None:
    with pytest.raises(ApiError) as caught:
        create(ActionFactory(), kind, {})
    assert (caught.value.status_code, caught.value.code) == (500, "action_not_implemented")


@pytest.mark.parametrize(
    ("kind", "params"),
    [
        ("create_tenant", {"anything": 1}),
        ("create_onboarding", {"anything": 1}),
        ("create_user", {"is_primary": "maybe"}),
        ("create_user", {"extra": 1}),
        ("record_values", {}),
        ("record_values", {"source": "nobody"}),
        ("record_values", {"source": "sales", "extra": 1}),
        ("record_decision", {}),
        ("record_decision", {"kind": "k"}),
        ("record_decision", {"kind": "k", "outcome": "a", "outcome_from": "status"}),
        ("record_decision", {"kind": "Bad Kind", "outcome": "a"}),
        ("record_decision", {"kind": "k", "outcome_from": "actor"}),
        ("add_external_ref", {"system": "Not A System"}),
        ("add_external_ref", {"extra": 1}),
    ],
)
def test_bad_parameters_are_a_configuration_error_that_names_nothing(
    kind: str, params: dict[str, Any]
) -> None:
    with pytest.raises(ApiError) as caught:
        create(default_factory(), kind, params)
    assert (caught.value.status_code, caught.value.code) == (500, "definition_invalid")
    assert "Bad Kind" not in caught.value.message and "nobody" not in caught.value.message


def test_a_type_has_one_class_and_a_second_is_a_mistake() -> None:
    factory = default_factory()
    with pytest.raises(ValueError, match="create_tenant already has an action: CreateTenant"):
        factory.register(CreateTenant)


# ------------------------------------------------- a new kind of action: a class, one register
def make_stub(ran: list[str]) -> type[ActionExecutor]:
    class StubParams(BaseModel):
        model_config = ConfigDict(extra="forbid")

        label: str

    class Stub(ActionExecutor):
        action_type = EventActionType.CREATE_ACCOUNT  # a planned type that has no class yet
        params_model = StubParams
        params: StubParams

        async def execute(self, ctx: Context) -> None:
            ran.append(f"{self.params.label}:{ctx.event.event_type}")

    return Stub


def without_create_account() -> ActionFactory:
    """The default factory minus one kind, to stand for a kind that is not written yet."""
    return ActionFactory(
        [
            CreateTenant,
            CreateOnboarding,
            CreateUser,
            RecordValues,
            RecordDecision,
            RecordIdentifier,
            RecordDocument,
            AddExternalRef,
        ]
    )


def test_a_new_action_is_a_class_and_one_registration() -> None:
    ran: list[str] = []
    factory = without_create_account()
    assert EventActionType.CREATE_ACCOUNT not in factory.types
    stub = factory.register(make_stub(ran))  # works as a decorator too: it returns the class
    assert stub.action_type in factory.types
    made = create(factory, "create_account", {"label": "one"})
    assert type(made) is stub
    with pytest.raises(ApiError, match="bad parameters"):
        create(factory, "create_account", {})


def test_one_factory_does_not_leak_into_another() -> None:
    first, second = without_create_account(), without_create_account()
    first.register(make_stub([]))
    assert EventActionType.CREATE_ACCOUNT in first.types
    assert EventActionType.CREATE_ACCOUNT not in second.types


def test_an_empty_factory_runs_nothing() -> None:
    assert ActionFactory().types == frozenset()
    with pytest.raises(ApiError) as caught:
        create(ActionFactory(), "create_tenant", {})
    assert caught.value.code == "action_not_implemented"


# ---------------------------------------------------------------- the runner
class FakeRepo:
    """Only what the runner asks for: the configured rows and the onboarding of the subject."""

    def __init__(self, rows: list[ConfiguredAction], existing: CaseRef | None = None) -> None:
        self.rows = rows
        self.existing = existing

    async def prerequisite_actions(self, definition_uid: uuid.UUID) -> list[ConfiguredAction]:
        return self.rows

    async def case_by_opportunity(self, opportunity_id: str) -> CaseRef | None:
        return self.existing

    async def case_by_uid(self, case_uid: uuid.UUID) -> CaseRef | None:
        return self.existing

    async def case_by_external_ref(self, system: str, external_id: str) -> CaseRef | None:
        return self.existing


DEFINITION = Definition(uuid.uuid4(), "x.y", "salesforce", None)


def event() -> EventIn:
    return EventIn.model_validate(
        {"event_type": "x.y", "dedupe_key": "k", "subject": {"opportunity_id": "006-1"}}
    )


async def run(
    rows: list[ConfiguredAction], factory: ActionFactory, existing: CaseRef | None = None
) -> Context:
    repo = cast(IntakeRepository, FakeRepo(rows, existing))
    return await run_prerequisites(repo, DEFINITION, event(), factory, caller_kind="system")


class Order(ActionExecutor):
    """Records the order its parameters name, and what the context held when it ran."""

    action_type = EventActionType.CREATE_ACCOUNT
    params_model = NoParams
    log: ClassVar[list[str]] = []

    async def execute(self, ctx: Context) -> None:
        Order.log.append(f"saw tenant {ctx.tenant_uid is not None}")
        ctx.tenant_uid = uuid.uuid4()


async def test_the_runner_runs_the_actions_in_the_order_of_the_rows() -> None:
    Order.log.clear()
    factory = ActionFactory([Order])
    rows = [ConfiguredAction(1, "create_account", {}), ConfiguredAction(2, "create_account", {})]
    ctx = await run(rows, factory)
    assert Order.log == ["saw tenant False", "saw tenant True"], "the second sees the first"
    assert ctx.tenant_uid is not None


async def test_the_runner_starts_from_the_onboarding_the_subject_names() -> None:
    Order.log.clear()
    case = CaseRef(uuid.uuid4(), uuid.uuid4())
    ctx = await run([ConfiguredAction(1, "create_account", {})], ActionFactory([Order]), case)
    assert Order.log == ["saw tenant True"]
    assert ctx.case_uid == case.uid


async def test_with_no_rows_the_runner_only_looks_the_onboarding_up() -> None:
    case = CaseRef(uuid.uuid4(), uuid.uuid4())
    ctx = await run([], ActionFactory(), case)
    assert ctx.case == case and ctx.created is False
    assert (await run([], ActionFactory())).case is None


async def test_a_bad_row_anywhere_refuses_the_event_before_the_first_action_runs() -> None:
    Order.log.clear()
    rows = [ConfiguredAction(1, "create_account", {}), ConfiguredAction(2, "record_values", {})]
    factory = ActionFactory([Order, RecordValues])
    with pytest.raises(ApiError) as caught:
        await run(rows, factory)
    assert caught.value.code == "definition_invalid"
    assert Order.log == [], "nothing was run: every row is built first"
