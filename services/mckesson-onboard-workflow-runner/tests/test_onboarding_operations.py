"""The operations that create the onboarding's entities (S01): their shape, and how they fail.

They call case-service and user-service; the routes themselves are covered in those services.
Here fake clients stand in for them.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.adapters.base import AdapterContext
from app.adapters.factory import default_adapters
from app.adapters.onboarding import ENTITY_OPERATIONS
from app.clients import ServiceClients, ServiceUnavailable
from app.clients.case_service import CaseRef
from app.clients.user_service import ContactResult, PrimaryUsers
from app.errors import ApiError, is_outage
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
        "contact": {"email": "a@b.com", "first_name": "A"},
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


USER, CASE_USER = uuid.uuid4(), uuid.uuid4()


class FakeCase:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.refuse: ApiError | ServiceUnavailable | None = None
        self.problems: list[str] = []
        self.primary_user_uid: uuid.UUID | None = None

    def _go(self, name: str, arg: Any = None) -> None:
        if self.refuse:
            raise self.refuse
        self.calls.append((name, arg))

    async def get_case(self, case_uid: Any) -> CaseRef:
        return CaseRef(case_uid, CTX.tenant_uid, primary_user_uid=self.primary_user_uid)

    async def set_primary_user(self, case_uid: Any, user_uid: Any) -> None:
        self._go("set_primary_user", user_uid)

    async def put_accounts(self, case_uid: Any, body: Any) -> None:
        self._go("put_accounts", body)

    async def put_start_values(self, case_uid: Any, body: Any) -> None:
        self._go("put_start_values", body)

    async def put_identifiers(self, case_uid: Any, body: Any) -> None:
        self._go("put_identifiers", body)

    async def put_external_refs(self, case_uid: Any, body: Any) -> None:
        self._go("put_external_refs", body)

    async def init_workflow(self, case_uid: Any) -> None:
        self._go("init")

    async def start_workflow(self, case_uid: Any) -> None:
        self._go("start")

    async def validate_records(self, case_uid: Any, body: Any) -> list[str]:
        self._go("validate", body)
        return list(self.problems)


class FakeUsers:
    def __init__(self) -> None:
        self.contact: dict[str, Any] | None = None
        self.is_primary = True
        self.user_uids: list[uuid.UUID] = [USER]
        self.member_count = 1

    async def primary_contact(self, tenant_uid: Any, **kw: Any) -> ContactResult:
        self.contact = kw
        return ContactResult(USER, "created", self.is_primary)

    async def primary_users(self, tenant_uid: Any) -> PrimaryUsers:
        return PrimaryUsers(self.user_uids, self.member_count)


class FakeService:
    """The client every operation holds, with fake services behind it."""

    def __init__(self) -> None:
        self.case = FakeCase()
        self.users = FakeUsers()
        self.clients = SimpleNamespace(case=self.case, users=self.users)


@pytest.fixture(autouse=True)
def _start_event(monkeypatch: pytest.MonkeyPatch) -> None:
    """The start event comes from the runner's own inbox: here it is START."""

    async def load(ctx: Any, event_type: str) -> tuple[EventIn, str]:
        return START, "salesforce"

    monkeypatch.setattr("app.adapters.onboarding.load_start_event", load)


def operation(key: str, inputs: dict[str, Any] | None = None) -> tuple[Any, FakeService]:
    service = FakeService()
    op = default_adapters("off", ServiceClients.unconnected()).create(key, inputs or {})
    op.client = service
    return op, service


def test_every_operation_raises_its_own_created_event() -> None:
    assert {op.key: op.response_event for op in ENTITY_OPERATIONS} == EXPECTED


@pytest.mark.parametrize("mode", ["off", "simulated", "manual"])
def test_the_entity_operations_are_registered_in_every_mode(mode: str) -> None:
    assert set(EXPECTED) <= default_adapters(mode, ServiceClients.unconnected()).operations


def test_the_outside_systems_are_not_registered_when_the_adapters_are_off() -> None:
    # our own entities, and the contact email check (it asks user-service): nothing outside
    assert default_adapters("off", ServiceClients.unconnected()).operations == frozenset(
        EXPECTED
    ) | {"contact_email.check"}


async def test_create_user_asks_user_service_and_links_the_primary() -> None:
    op, service = operation("onboard.create_user")
    service.case.primary_user_uid = CASE_USER
    await op.call(CTX)
    assert service.users.contact == {
        "email": "a@b.com",
        "first_name": "A",
        "last_name": None,
        "current_user_uid": CASE_USER,
    }
    assert service.case.calls == [("set_primary_user", USER)]


async def test_a_contact_who_is_not_primary_is_not_linked() -> None:
    op, service = operation("onboard.create_user")
    service.users.is_primary = False
    await op.call(CTX)
    assert service.case.calls == []


async def test_the_record_operations_send_the_start_event_data() -> None:
    sent: dict[str, Any] = {}
    for key, route in (
        ("onboard.create_account", "put_accounts"),
        ("onboard.record_start_values", "put_start_values"),
        ("onboard.record_start_identifiers", "put_identifiers"),
        ("onboard.add_external_ref", "put_external_refs"),
    ):
        op, service = operation(key)
        assert (await op.call(CTX)).outcome == "created"
        assert [c[0] for c in service.case.calls] == [route]
        sent[key] = service.case.calls[0][1]
    assert [a["key"] for a in sent["onboard.create_account"]["accounts"]] == ["main", "s1"]
    assert sent["onboard.record_start_values"]["source"] == "sales"
    assert sent["onboard.record_start_values"]["values"]["legal_name"] == "Patel Ophthalmology"
    assert sent["onboard.record_start_identifiers"]["identifiers"] == {"npi": "1234567893"}
    assert sent["onboard.record_start_identifiers"]["status"] == "unverified"
    assert sent["onboard.add_external_ref"]["id"] == "006-1"


async def test_the_parameters_of_the_action_can_be_set_by_the_step() -> None:
    op, service = operation(
        "onboard.record_start_values", {"params": {"source": "employee"}, "event_type": "x.y"}
    )
    await op.call(CTX)
    assert service.case.calls[0][1]["source"] == "employee"


async def test_add_external_ref_takes_the_system_from_its_parameters_else_the_source() -> None:
    op, service = operation("onboard.add_external_ref")
    await op.call(CTX)
    assert service.case.calls[0][1]["system"] == "salesforce"
    op, service = operation(
        "onboard.add_external_ref", {"params": {"system": "sap"}, "event_type": "x.y"}
    )
    await op.call(CTX)
    assert service.case.calls[0][1]["system"] == "sap"


async def test_a_refused_entity_is_a_failure_that_trying_again_cannot_mend() -> None:
    op, service = operation("onboard.create_account")
    service.case.refuse = ApiError(409, "salesforce_id_in_use", "taken")
    with pytest.raises(PermanentFailure, match="salesforce_id_in_use"):
        await op.call(CTX)


async def test_a_service_that_does_not_answer_is_tried_again() -> None:
    for key in (
        "onboard.create_account",
        "onboard.record_start_values",
        "onboard.init_wf",
        "onboard.start_wf",
        "onboard.validate_records",
    ):
        op, service = operation(key)
        service.case.refuse = ServiceUnavailable("case-service", "status 503")
        with pytest.raises(ApiError) as caught:
            await op.call(CTX)
        assert is_outage(caught.value)


def test_an_unknown_input_is_refused() -> None:
    with pytest.raises(PermanentFailure):
        operation("onboard.create_user", {"nonsense": 1})
    with pytest.raises(PermanentFailure):
        operation("onboard.init_wf", {"nonsense": 1})


async def test_the_workflow_is_initialised_and_started_by_their_own_operations() -> None:
    service = None
    for key in ("onboard.init_wf", "onboard.start_wf"):
        op, svc = operation(key)
        assert (await op.call(CTX)).outcome == "created"
        assert svc.case.calls[0][0] in ("init", "start")
        service = svc
    assert service is not None


def test_the_inbox_says_in_words_what_an_onboarding_operation_did() -> None:
    from app.executor.senders.adapter import answer_text

    assert answer_text("onboard.create_user", "created") == "Onboarding create user answered: done"
    assert answer_text("onboard.init_wf", "created") == "Onboarding init wf answered: done"


async def test_valid_records_pass_and_raise_the_validated_event() -> None:
    op, service = operation("onboard.validate_records")
    result = await op.call(CTX)
    assert result.outcome == "passed"
    assert op.response_event == "onboard.records.validated"
    assert service.case.calls == [
        (
            "validate",
            {
                "required_values": ["legal_name", "address", "primary_contact_email"],
                "required_identifiers": ["npi"],
            },
        )
    ], "by default it insists on what S02's lookups and S21 cannot go on without"


async def test_what_the_validation_insists_on_can_be_set_by_the_step() -> None:
    op, service = operation(
        "onboard.validate_records", {"required_values": ["legal_name"], "required_identifiers": []}
    )
    await op.call(CTX)
    assert service.case.calls[0][1] == {
        "required_values": ["legal_name"],
        "required_identifiers": [],
    }


async def test_invalid_records_fail_for_good_naming_the_problems_not_the_values() -> None:
    from app.executor.base import ValidationFailed

    op, service = operation("onboard.validate_records")
    service.case.problems = ["npi_missing"]
    service.users.member_count = 0
    with pytest.raises(ValidationFailed) as caught:
        await op.call(CTX)
    assert isinstance(caught.value, PermanentFailure), "retrying cannot mend the data"
    assert caught.value.problems == ("npi_missing", "contact_user_missing")


async def test_the_primary_user_must_be_one_and_the_one_the_case_links() -> None:
    other = uuid.uuid4()
    for primaries, linked, ok in (
        ([USER], None, True),
        ([USER], USER, True),
        ([USER], other, False),
        ([USER, other], USER, False),
        ([], None, False),
    ):
        op, service = operation("onboard.validate_records")
        service.users.user_uids = primaries
        service.case.primary_user_uid = linked
        if ok:
            assert (await op.call(CTX)).outcome == "passed"
        else:
            from app.executor.base import ValidationFailed

            with pytest.raises(ValidationFailed) as caught:
                await op.call(CTX)
            assert "primary_user_conflict" in caught.value.problems


async def test_a_tenant_with_no_member_is_missing_its_contact_and_has_no_primary_conflict() -> None:
    from app.executor.base import ValidationFailed

    op, service = operation("onboard.validate_records")
    service.users.user_uids = []
    service.users.member_count = 0
    with pytest.raises(ValidationFailed) as caught:
        await op.call(CTX)
    assert "contact_user_missing" in caught.value.problems
    assert "primary_user_conflict" not in caught.value.problems


async def test_the_status_of_the_start_identifiers_is_a_parameter_of_the_step() -> None:
    op, service = operation(
        "onboard.record_start_identifiers",
        {"params": {"status": "verified"}, "event_type": "x.y"},
    )
    await op.call(CTX)
    assert service.case.calls[0][1]["status"] == "verified"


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
    op, _ = operation(key)
    result = await op.call(CTX)
    assert result.note == note
    assert "Patel" not in result.note and "1234567893" not in result.note


def test_the_inbox_line_carries_the_note() -> None:
    from app.executor.senders.adapter import answer_text

    assert (
        answer_text("onboard.record_start_values", "created", "values: address, legal_name")
        == "Onboarding record start values answered: done (values: address, legal_name)"
    )
    assert answer_text("hibcc.lookup", "found") == "HIBCC lookup answered: found"
