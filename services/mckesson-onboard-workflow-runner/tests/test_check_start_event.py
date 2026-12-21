"""``check_start_event``: the start event's shape, then the existing-customer gate."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.clients.case_service import CaseRef
from app.errors import ApiError
from app.runtime.actions import default_factory
from app.runtime.actions.base import Context
from app.runtime.actions.start_check import CheckStartEvent
from app.runtime.prerequisites import run_prerequisites
from app.schemas import EventIn

EXISTING = CaseRef(uuid.uuid4(), uuid.uuid4())
DEFINITION = SimpleNamespace(uid=uuid.uuid4(), event_type="salesforce.opportunity.secure_voc")


def start(**overrides: Any) -> EventIn:
    body: dict[str, Any] = {
        "event_type": "salesforce.opportunity.secure_voc",
        "dedupe_key": "k",
        "subject": {"opportunity_id": "006-1"},
        "customer_type": "independent_pharmacy",
        "tenant": {"name": "Patel", "salesforce_account_id": "001-1"},
        "contact": {"email": "a@example.invalid"},
    }
    body.update(overrides)
    return EventIn.model_validate(body)


class FakeRepo:
    """The runner's own side: the lock and its inbox. The case is case-service's (FakeCase)."""

    def __init__(self, existing: CaseRef | None = None, started: bool = True) -> None:
        self.existing = existing
        self.started = started  # the existing case has a start event in the inbox
        self.asked: list[str] = []
        self.order: list[str] = []
        self.clients = SimpleNamespace(case=self)

    async def lock_opportunity(self, opportunity_id: str) -> None:
        self.order.append("lock")

    async def case_by_opportunity(self, opportunity_id: str) -> CaseRef | None:
        self.order.append("lookup")
        self.asked.append(opportunity_id)
        return self.existing

    async def has_start_event(self, case_uid: uuid.UUID, event_type: str) -> bool:
        assert event_type == DEFINITION.event_type
        return self.started


def ctx(event: EventIn, repo: FakeRepo) -> Context:
    return Context(repo=repo, event=event, definition=DEFINITION, clients=repo.clients)  # type: ignore[arg-type]


async def run(event: EventIn, repo: FakeRepo) -> Context:
    c = ctx(event, repo)
    await CheckStartEvent(CheckStartEvent.params_model()).execute(c)
    return c


async def test_a_new_opportunity_passes_the_gate() -> None:
    c = await run(start(), FakeRepo())
    assert c.ignored_reason is None


async def test_an_opportunity_that_already_has_a_case_is_ignored_as_an_existing_customer() -> None:
    repo = FakeRepo(EXISTING)
    c = await run(start(), repo)
    assert c.ignored_reason == "existing_customer"
    assert c.case_uid == EXISTING.case_uid, "the log names the case the opportunity already has"
    assert repo.asked == ["006-1"]


async def test_a_case_with_no_start_event_of_ours_is_picked_up_not_ignored() -> None:
    """An earlier attempt made the case and then failed before its inbox row was kept."""
    c = await run(start(), FakeRepo(EXISTING, started=False))
    assert c.ignored_reason is None


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"tenant": None}, "tenant_required"),
        ({"tenant": {"name": "Patel"}}, "salesforce_account_id_required"),
        ({"contact": None}, "contact_required"),
    ],
)
async def test_a_start_event_without_its_tenant_account_or_contact_is_a_422(
    overrides: dict[str, Any], code: str
) -> None:
    repo = FakeRepo(EXISTING)  # even for an opportunity that has a case: the shape comes first
    with pytest.raises(ApiError) as e:
        await run(start(**overrides), repo)
    assert e.value.status_code == 422 and e.value.code == code
    assert repo.asked == []


async def test_a_subject_that_is_not_an_opportunity_is_a_422() -> None:
    with pytest.raises(ApiError) as e:
        await run(start(subject={"onboarding_id": str(uuid.uuid4())}), FakeRepo())
    assert e.value.status_code == 422 and e.value.code == "subject_not_allowed"


async def test_the_runner_stops_at_the_action_that_ignores_the_event() -> None:
    """Nothing after the gate runs for an ignored event (it would create the case it must not)."""

    class Rows:
        position = 1
        action_type = "x"
        params: dict[str, Any] = {}

    class Later:
        ran = False

        async def execute(self, c: Context) -> None:
            Later.ran = True

    class Repo(FakeRepo):
        async def case_by_opportunity(self, opportunity_id: str) -> Any:
            return None  # the runner's own read of its subject: nothing yet

        async def prerequisite_actions(self, _uid: uuid.UUID) -> list[Any]:
            return [Rows(), Rows()]

    class Factory:
        clients = None

        def __init__(self) -> None:
            self.made = 0

        def create(self, *_a: Any, **_k: Any) -> Any:
            self.made += 1
            return CheckStartEvent(CheckStartEvent.params_model()) if self.made == 1 else Later()

    factory = Factory()
    repo = Repo()
    repo.clients = FakeRepo(EXISTING).clients  # case-service knows the opportunity
    factory.clients = repo.clients
    c = await run_prerequisites(  # type: ignore[arg-type]
        repo, DEFINITION, start(), factory, caller_kind="system"
    )
    assert c.ignored_reason == "existing_customer" and not Later.ran


def test_the_factory_builds_the_gate_from_its_action_type() -> None:
    from mckesson_db.workflow_constants import EventActionType

    built = default_factory().create(
        EventActionType.CHECK_START_EVENT, {}, event_type="x", position=1
    )
    assert isinstance(built, CheckStartEvent)


async def test_the_gate_locks_the_opportunity_before_it_looks_for_a_case() -> None:
    """Two starts of one opportunity at once: the second waits, then sees the first's case."""
    repo = FakeRepo()
    await run(start(), repo)
    assert repo.order == ["lock", "lookup"]
