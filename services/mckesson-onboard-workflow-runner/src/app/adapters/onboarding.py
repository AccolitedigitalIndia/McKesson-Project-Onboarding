"""The onboarding's own entities, created by actions of step S01.

Each entity of a new onboarding (the contact's user, the accounts, the values, the numbers, the
outside ids) is created by its own action, which raises its own ``*.created`` event. Another action
waits for the event of its parent entity (an ``on_event`` action with ``when``), so the order is
the events', not a script's. When all are created, ``onboard.init_wf`` creates what the workflow
framework needs and ``onboard.start_wf`` marks the workflow as started.

* ``onboard.validate_records``: the LAST action: checks the records the others created (a
  contact, the
  parent account, each site's Salesforce id, the required values and numbers), writing nothing;
  ``onboard.records.validated``. Something wrong: a ``ValidationFailed`` and a task for staff
* ``onboard.create_user``: the contact, the tenant's primary user; raises ``onboard.user.created``
* ``onboard.create_account``: the parent account and the child sites; ``onboard.account.created``
* ``onboard.record_start_values``: every value the start event carries, as version 1;
  ``onboard.values.recorded``
* ``onboard.record_start_identifiers``: the numbers (the NPI) the event gives;
  ``onboard.identifiers.recorded``
* ``onboard.add_external_ref``: the opportunity id, so later events find it;
  ``onboard.external_ref.added``
* ``onboard.init_wf``: what the framework needs (the parent account);
  ``onboard.workflow.initialised``
* ``onboard.start_wf``: the time the workflow started; ``onboard.workflow.started``

The tenant and the onboarding itself are created before S01 (a step needs an onboarding, and an
onboarding a tenant), by the start event's prerequisite actions.

**These are real, not simulated.** They write the records, in the database, in the sender's
transaction, with the same classes the start event's prerequisite actions use, so a record is
created the same way whoever asks. They read the start event from the inbox (the envelope is kept
there), so nothing is passed through the action.

TODO(service): the operations live in the worker for now. Each is to call its own microservice
(``OnboardServiceClient``): replace ``InProcessOnboardService`` with an HTTP client, and the
operations and their events do not change. ``AdapterContext.session`` goes away then.

Nothing here logs a value: ids, event types and operation keys only (ADR-0005).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from typing import Any, ClassVar, Protocol

from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.adapters.base import AdapterContext, AdapterOperation, AdapterResult
from app.errors import ApiError
from app.executor.base import PermanentFailure, ValidationFailed
from app.repository.intake import IntakeRepository
from app.repository.writes import DecisionWriter
from app.runtime.actions.base import ActionExecutor, Context
from app.runtime.actions.onboarding import AddExternalRef, CreateAccount
from app.runtime.actions.records import RecordIdentifier, RecordValues
from app.runtime.actions.tenant import CreateUser
from app.schemas import EventIn

log = get_logger(__name__)

START_EVENT = "salesforce.opportunity.secure_voc"
SYSTEM = uuid.UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")


class EntityInputs(BaseModel):
    """What an S01 action may set. Both are optional: the defaults are the start event and the
    operation's own parameters."""

    model_config = ConfigDict(extra="forbid")

    # the event whose envelope the entity is created from (the start event)
    event_type: str = Field(default=START_EVENT, min_length=3, max_length=120)
    # the parameters of the prerequisite action the operation runs (see ``default_params``)
    params: dict[str, Any] = Field(default_factory=dict)


class OnboardServiceClient(Protocol):
    """How the onboarding's entities are created.

    TODO(service): an HTTP client of the microservice.
    """

    async def make(
        self,
        executor: type[ActionExecutor],
        params: dict[str, Any],
        ctx: AdapterContext,
        event_type: str,
    ) -> EventIn:
        """Create the entity from the start event; returns that event, so the operation can say in
        words what it created."""
        ...

    async def validate_records(
        self,
        ctx: AdapterContext,
        required_values: Sequence[str],
        required_identifiers: Sequence[str],
    ) -> list[str]: ...

    async def init_workflow(self, ctx: AdapterContext) -> None: ...

    async def start_workflow(self, ctx: AdapterContext) -> None: ...


class InProcessOnboardService:
    """The onboard service, living in the worker. TODO(service): move out (see the module note)."""

    @staticmethod
    def _session(ctx: AdapterContext) -> Any:
        if ctx.session is None:  # the sender always gives it: this is a wiring mistake
            raise PermanentFailure("the onboarding operation has no database session")
        return ctx.session

    async def _start_event(self, ctx: AdapterContext, event_type: str) -> EventIn:
        row = (
            await self._session(ctx).execute(
                text(
                    "SELECT dedupe_key, payload FROM runtime.event_inbox "
                    "WHERE onboarding_case_uid = :c AND event_type = :t "
                    "ORDER BY created_at DESC LIMIT 1"
                ),
                {"c": ctx.onboarding_case_uid, "t": event_type},
            )
        ).first()
        if row is None:
            raise PermanentFailure(f"no {event_type} event is kept for this onboarding")
        payload = row[1] if isinstance(row[1], dict) else json.loads(row[1])
        return EventIn.model_validate({**payload, "event_type": event_type, "dedupe_key": row[0]})

    async def make(
        self,
        executor: type[ActionExecutor],
        params: dict[str, Any],
        ctx: AdapterContext,
        event_type: str,
    ) -> EventIn:
        repo = IntakeRepository(self._session(ctx))
        event = await self._start_event(ctx, event_type)
        definition = await repo.definition(event_type)
        if definition is None:
            raise PermanentFailure(f"no event definition {event_type}")
        action = executor(executor.params_model.model_validate(params))
        shared = Context(
            repo=repo,
            event=event,
            definition=definition,
            case_uid=ctx.onboarding_case_uid,
            tenant_uid=ctx.tenant_uid,
        )
        await action.execute(shared)
        return event

    async def validate_records(
        self,
        ctx: AdapterContext,
        required_values: Sequence[str],
        required_identifiers: Sequence[str],
    ) -> list[str]:
        """The codes of what is wrong with the records the other actions created (nothing is
        written).

        It reads what is in the database now, so it checks the records, not the request. What
        refuses the request itself (a taken Salesforce id, a value of the wrong type) already
        failed the action that created it. Codes only, never a value (ADR-0005).
        """
        session = self._session(ctx)
        case, tenant = ctx.onboarding_case_uid, ctx.tenant_uid
        problems: list[str] = []

        async def one(sql: str, **args: Any) -> Any:
            return (await session.execute(text(sql), args)).scalar_one()

        if not await one(
            'SELECT count(*) FROM onboard.user_tenant ut JOIN onboard."user" u '
            "ON u.uid = ut.user_uid WHERE ut.tenant_uid = :t AND u.user_type = 'external'",
            t=tenant,
        ):
            problems.append("contact_user_missing")
        # exactly one primary user in the tenant, and it is the one this onboarding made
        primaries = [
            r[0]
            for r in await session.execute(
                text(
                    "SELECT u.uid FROM onboard.user_tenant ut "
                    'JOIN onboard."user" u ON u.uid = ut.user_uid '
                    "JOIN onboard.user_addon_info a ON a.user_uid = u.uid "
                    "WHERE ut.tenant_uid = :t AND u.user_type = 'external' AND a.is_primary"
                ),
                {"t": tenant},
            )
        ]
        linked = await one(
            "SELECT primary_user_uid FROM runtime.onboarding_case WHERE uid = :c", c=case
        )
        if len(primaries) != 1 or (linked is not None and linked not in primaries):
            problems.append("primary_user_conflict")
        if not await one(
            "SELECT count(*) FROM runtime.onboarding_case_account "
            "WHERE onboarding_case_uid = :c AND parent_account_uid IS NULL",
            c=case,
        ):
            problems.append("parent_account_missing")
        if await one(
            "SELECT count(*) FROM runtime.onboarding_case_account a "
            "WHERE a.onboarding_case_uid = :c AND a.parent_account_uid IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM runtime.external_ref r "
            "WHERE r.onboarding_case_account_uid = a.uid AND r.system = 'salesforce')",
            c=case,
        ):
            problems.append("site_salesforce_id_missing")
        have_values = {
            r[0]
            for r in await session.execute(
                text(
                    "SELECT f.field_key FROM runtime.onboarding_case_value v "
                    "JOIN config.data_field f ON f.uid = v.data_field_uid "
                    "WHERE v.onboarding_case_uid = :c AND v.is_current "
                    "AND v.onboarding_case_account_uid IS NULL"
                ),
                {"c": case},
            )
        }
        problems += [f"{key}_missing" for key in required_values if key not in have_values]
        have_numbers = {
            r[0]
            for r in await session.execute(
                text("SELECT id_type FROM runtime.tenant_id WHERE tenant_uid = :t"), {"t": tenant}
            )
        }
        problems += [f"{key}_missing" for key in required_identifiers if key not in have_numbers]
        return problems

    async def init_workflow(self, ctx: AdapterContext) -> None:
        """What the framework needs to run the onboarding: its parent account, which every
        account-scope step runs for. Created from the tenant if the event named no accounts."""
        await DecisionWriter(self._session(ctx)).parent_account(
            ctx.onboarding_case_uid, ctx.tenant_uid
        )

    async def start_workflow(self, ctx: AdapterContext) -> None:
        """The workflow starts now, not when the (empty) onboarding was created at intake."""
        await self._session(ctx).execute(
            text(
                "UPDATE runtime.onboarding_case SET started_at = now(), updated_by = :sys "
                "WHERE uid = :c"
            ),
            {"sys": SYSTEM, "c": ctx.onboarding_case_uid},
        )


class EntityOperation(AdapterOperation):
    """An operation that creates one kind of entity by running the prerequisite action of that kind
    on the start event. A subclass names the action class, its default parameters and its event."""

    inputs_model = EntityInputs
    inputs: EntityInputs
    client: OnboardServiceClient
    mock = False  # real records in the database (TODO(service): in its own microservice)

    executor: ClassVar[type[ActionExecutor]]
    default_params: ClassVar[dict[str, Any]] = {}

    def note(self, event: EventIn) -> str:
        """What was created, in words, for the inbox: field KEYS and counts, never a value."""
        return ""

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        params = {**self.default_params, **self.inputs.params}
        try:
            event = await self.client.make(self.executor, params, ctx, self.inputs.event_type)
        except ApiError as exc:
            # the event's own data is refused (a taken id, a bad value): trying again cannot mend it
            raise PermanentFailure(f"{self.key} was refused: {exc.code}") from None
        log.info(
            "onboarding_entity_made",
            operation=self.key,
            onboarding_case_uid=str(ctx.onboarding_case_uid),
        )
        return AdapterResult("created", note=self.note(event))


def _keys(keys: Any) -> str:
    return ", ".join(sorted(keys)) or "none"


class CreateUserOperation(EntityOperation):
    """The contact on the start event, created the primary user of the tenant."""

    key = "onboard.create_user"
    response_event = "onboard.user.created"
    executor = CreateUser
    default_params = {"is_primary": True}

    def note(self, event: EventIn) -> str:
        return "the contact, as the main user"


class CreateAccountOperation(EntityOperation):
    """The parent account and the child sites on the start event."""

    key = "onboard.create_account"
    response_event = "onboard.account.created"
    executor = CreateAccount

    def note(self, event: EventIn) -> str:
        sites = sum(1 for a in event.accounts if a.parent is not None)
        return f"the customer's account and {sites} site account{'s' if sites != 1 else ''}"


class RecordStartValuesOperation(EntityOperation):
    """Every value the start event carries (legal name, address, contact email), as version 1."""

    key = "onboard.record_start_values"
    response_event = "onboard.values.recorded"
    executor = RecordValues
    default_params = {"source": "sales", "baseline": True}

    def note(self, event: EventIn) -> str:
        return f"values: {_keys(event.values)}"


class RecordStartIdentifiersOperation(EntityOperation):
    """Every number the start event gives for the customer (the NPI ...), unverified."""

    key = "onboard.record_start_identifiers"
    response_event = "onboard.identifiers.recorded"
    executor = RecordIdentifier
    default_params = {"types": ["npi"], "status": "unverified"}

    def note(self, event: EventIn) -> str:
        return f"identifiers: {_keys(event.identifiers)}"


class AddExternalRefOperation(EntityOperation):
    """The opportunity's id, and the Salesforce id of each account, kept against the onboarding."""

    key = "onboard.add_external_ref"
    response_event = "onboard.external_ref.added"
    executor = AddExternalRef

    def note(self, event: EventIn) -> str:
        ids = sum(1 for a in event.accounts if a.salesforce_id)
        return f"the opportunity id and {ids} Salesforce account id{'s' if ids != 1 else ''}"


class NoInputs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ValidateInputs(BaseModel):
    """What the validation insists on. The defaults are what the next steps cannot go on without:
    S02's lookups need the legal name, the address and the NPI, and S21 the contact's email."""

    model_config = ConfigDict(extra="forbid")

    required_values: list[str] = Field(
        default_factory=lambda: ["legal_name", "address", "primary_contact_email"]
    )
    required_identifiers: list[str] = Field(default_factory=lambda: ["npi"])


class ValidateRecords(AdapterOperation):
    """The LAST action of S01: is what the others created complete and consistent?

    Raises ``onboard.records.validated`` (status ``passed``) when it is, which S01's done condition
    and S02 wait for. If not it fails for good with the codes of the problems
    (``ValidationFailed``) and the executor creates a task for staff. The task is the chance to
    correct the details and restart S01: completing it raises ``onboard.setup.restarted``, which
    runs S01 again (``restart_step``), from the latest start request.
    """

    key = "onboard.validate_records"
    mock = False
    inputs_model = ValidateInputs
    inputs: ValidateInputs
    response_event = "onboard.records.validated"
    client: OnboardServiceClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        problems = await self.client.validate_records(
            ctx, self.inputs.required_values, self.inputs.required_identifiers
        )
        if problems:
            log.warning(
                "onboarding_records_invalid",
                onboarding_case_uid=str(ctx.onboarding_case_uid),
                problems=problems,
            )
            raise ValidationFailed(problems)
        log.info("onboarding_records_validated", onboarding_case_uid=str(ctx.onboarding_case_uid))
        return AdapterResult("passed")


class InitWorkflow(AdapterOperation):
    """Creates what the workflow framework needs, once every entity exists."""

    key = "onboard.init_wf"
    mock = False
    inputs_model = NoInputs
    response_event = "onboard.workflow.initialised"
    client: OnboardServiceClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await self.client.init_workflow(ctx)
        log.info("workflow_initialised", onboarding_case_uid=str(ctx.onboarding_case_uid))
        return AdapterResult("created")


class StartWorkflow(AdapterOperation):
    """Marks the workflow as started."""

    key = "onboard.start_wf"
    mock = False
    inputs_model = NoInputs
    response_event = "onboard.workflow.started"
    client: OnboardServiceClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await self.client.start_workflow(ctx)
        log.info("workflow_started", onboarding_case_uid=str(ctx.onboarding_case_uid))
        return AdapterResult("created")


ENTITY_OPERATIONS: tuple[type[AdapterOperation], ...] = (
    CreateUserOperation,
    CreateAccountOperation,
    RecordStartValuesOperation,
    RecordStartIdentifiersOperation,
    AddExternalRefOperation,
    InitWorkflow,
    StartWorkflow,
    ValidateRecords,
)
