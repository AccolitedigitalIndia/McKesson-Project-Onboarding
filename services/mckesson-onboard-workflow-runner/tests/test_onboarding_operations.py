"""The operations that create the onboarding's entities (S01): their shape, and how they fail.

They write to the database through ``InProcessOnboardService``; the writing itself is covered with
the database in ``itests``. Here a fake client stands in for the service.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.adapters.base import AdapterContext
from app.adapters.factory import default_adapters
from app.adapters.onboarding import ENTITY_OPERATIONS, START_EVENT, EntityOperation
from app.errors import ApiError
from app.executor.base import PermanentFailure
from app.schemas import EventIn

CTX = AdapterContext(uuid.uuid4(), "T1", uuid.uuid4())

# a start event with two values, one number and a parent with one child site
START = EventIn.model_validate(
    {
        "event_type": "salesforce.opportunity.secure_voc",
        "dedupe_key": "k",
        "subject": {"opportunity_id": "006-1"},
        "values": {"legal_name": "Patel Ophthalmology", "address": {"city": "Austin"}},
        "identifiers": {"npi": "1234567893"},
        "accounts": [
            {"key": "main", "name": "Patel Ophthalmology", "salesforce_id": "001-A"},
            {"key": "s1", "name": "Site 1", "parent": "main", "salesforce_id": "001-B"},
        ],
    }
)

EXPECTED = {
    "onboard.validate_records": "onboard.records.validated",
    "onboard.create_user": "onboard.user.created",
    "onboard.create_account": "onboard.account.created",
    "onboard.record_start_values": "onboard.values.recorded",
    "onboard.record_start_identifiers": "onboard.identifiers.recorded",
    "onboard.add_external_ref": "onboard.external_ref.added",
    "onboard.init_wf": "onboard.workflow.initialised",
    "onboard.start_wf": "onboard.workflow.started",
}


class FakeService:
    def __init__(self, refuse: ApiError | None = None) -> None:
        self.refuse = refuse
        self.problems: list[str] = []
        self.validated: tuple[list[str], list[str]] | None = None
        self.made: list[tuple[str, dict[str, Any], str]] = []
        self.steps: list[str] = []

    async def make(
        self, executor: Any, params: dict[str, Any], ctx: Any, event_type: str
    ) -> EventIn:
        if self.refuse:
            raise self.refuse
        self.made.append((executor.__name__, params, event_type))
        return START

    async def validate_records(
        self, ctx: Any, required_values: Any, required_identifiers: Any
    ) -> list[str]:
        self.validated = (list(required_values), list(required_identifiers))
        return list(self.problems)

    async def init_workflow(self, ctx: Any) -> None:
        self.steps.append("init")

    async def start_workflow(self, ctx: Any) -> None:
        self.steps.append("start")


def test_every_operation_raises_its_own_created_event() -> None:
    assert {op.key: op.response_event for op in ENTITY_OPERATIONS} == EXPECTED


@pytest.mark.parametrize("mode", ["off", "simulated", "manual"])
def test_the_entity_operations_are_registered_in_every_mode(mode: str) -> None:
    assert set(EXPECTED) <= default_adapters(mode).operations


def test_the_outside_systems_are_not_registered_when_the_adapters_are_off() -> None:
    assert default_adapters("off").operations == frozenset(EXPECTED)


@pytest.mark.parametrize(
    "key",
    [
        k
        for k in EXPECTED
        if k not in ("onboard.validate_records", "onboard.init_wf", "onboard.start_wf")
    ],
)
async def test_an_entity_is_made_from_the_start_event_with_its_default_parameters(key: str) -> None:
    service = FakeService()
    operation = default_adapters("manual").create(key, {})
    operation.client = service
    result = await operation.call(CTX)
    assert result.outcome == "created"
    assert isinstance(operation, EntityOperation)
    assert service.made == [(operation.executor.__name__, operation.default_params, START_EVENT)]
    assert operation.human_task(CTX) is None, "nothing for a person to decide: not a task in manual"


async def test_the_parameters_of_the_action_can_be_set_by_the_step() -> None:
    service = FakeService()
    operation = default_adapters("off").create(
        "onboard.record_start_values", {"params": {"source": "employee"}, "event_type": "x.y"}
    )
    operation.client = service
    await operation.call(CTX)
    # the step sets the source; the operation keeps its baseline flag
    assert service.made == [("RecordValues", {"source": "employee", "baseline": True}, "x.y")]


async def test_a_refused_entity_is_a_failure_that_trying_again_cannot_mend() -> None:
    operation = default_adapters("off").create("onboard.create_account", {})
    operation.client = FakeService(ApiError(409, "salesforce_id_in_use", "taken"))
    with pytest.raises(PermanentFailure, match="salesforce_id_in_use"):
        await operation.call(CTX)


def test_an_unknown_input_is_refused() -> None:
    with pytest.raises(PermanentFailure):
        default_adapters("off").create("onboard.create_user", {"nonsense": 1})
    with pytest.raises(PermanentFailure):
        default_adapters("off").create("onboard.init_wf", {"nonsense": 1})


async def test_the_workflow_is_initialised_and_started_by_their_own_operations() -> None:
    service = FakeService()
    for key in ("onboard.init_wf", "onboard.start_wf"):
        operation = default_adapters("off").create(key, {})
        operation.client = service
        assert (await operation.call(CTX)).outcome == "created"
    assert service.steps == ["init", "start"]


def test_the_inbox_says_in_words_what_an_onboarding_operation_did() -> None:
    from app.executor.senders.adapter import _answer_text

    assert _answer_text("onboard.create_user", "created") == "Onboarding create user answered: done"
    assert _answer_text("onboard.init_wf", "created") == "Onboarding init wf answered: done"


async def test_valid_records_pass_and_raise_the_validated_event() -> None:
    service = FakeService()
    operation = default_adapters("off").create("onboard.validate_records", {})
    operation.client = service
    result = await operation.call(CTX)
    assert result.outcome == "passed"
    assert operation.response_event == "onboard.records.validated"
    assert service.validated == (
        ["legal_name", "address", "primary_contact_email"],
        ["npi"],
    ), "by default it insists on what S02's lookups and S21 cannot go on without"


async def test_what_the_validation_insists_on_can_be_set_by_the_step() -> None:
    service = FakeService()
    operation = default_adapters("off").create(
        "onboard.validate_records", {"required_values": ["legal_name"], "required_identifiers": []}
    )
    operation.client = service
    await operation.call(CTX)
    assert service.validated == (["legal_name"], [])


async def test_invalid_records_fail_for_good_naming_the_problems_not_the_values() -> None:
    from app.executor.base import ValidationFailed

    service = FakeService()
    service.problems = ["contact_user_missing", "npi_missing"]
    operation = default_adapters("off").create("onboard.validate_records", {})
    operation.client = service
    with pytest.raises(ValidationFailed) as caught:
        await operation.call(CTX)
    assert isinstance(caught.value, PermanentFailure), "retrying cannot mend the data"
    assert caught.value.problems == ("contact_user_missing", "npi_missing")
    assert caught.value.label == "ValidationFailed: contact_user_missing, npi_missing"


def test_the_validation_is_the_last_operation_a_failed_one_restarts_s01() -> None:
    from app.executor.outbox import _STAFF_TASKS

    title, what_to_do, completion_event = _STAFF_TASKS["onboard.validate_records"]
    assert title == "The onboarding details need correcting"
    assert completion_event == "onboard.setup.restarted", "completing the task restarts S01"
    assert "complete this task" in what_to_do


def test_the_restart_step_action_is_one_the_worker_can_run_and_takes_a_step_code() -> None:
    from mckesson_db.workflow_constants import EventActionType

    from app.runtime.actions import default_factory

    factory = default_factory()
    assert EventActionType.RESTART_STEP in factory.types
    action = factory.create("restart_step", {"step": "S01"}, event_type="x.y", position=1)
    assert action.params.step == "S01"  # type: ignore[attr-defined]
    for bad in ({}, {"step": "s1"}, {"step": "S01", "extra": 1}):
        with pytest.raises(ApiError):
            factory.create("restart_step", bad, event_type="x.y", position=1)


@pytest.mark.parametrize(
    ("key", "note"),
    [
        ("onboard.create_user", "the contact, as the main user"),
        ("onboard.create_account", "the customer's account and 1 site account"),
        ("onboard.record_start_values", "values: address, legal_name"),
        ("onboard.record_start_identifiers", "identifiers: npi"),
        ("onboard.add_external_ref", "the opportunity id and 2 Salesforce account ids"),
    ],
)
async def test_each_entity_answer_says_which_keys_it_recorded_and_never_a_value(
    key: str, note: str
) -> None:
    operation = default_adapters("off").create(key, {})
    operation.client = FakeService()
    result = await operation.call(CTX)
    assert result.note == note
    assert "Patel" not in result.note and "1234567893" not in result.note


def test_the_inbox_line_carries_the_note() -> None:
    from app.executor.senders.adapter import _answer_text

    assert (
        _answer_text("onboard.record_start_values", "created", "values: address, legal_name")
        == "Onboarding record start values answered: done (values: address, legal_name)"
    )
    assert _answer_text("hibcc.lookup", "found") == "HIBCC lookup answered: found"
