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

**These are real, not simulated.** Each calls the service that owns the record (case-service for the
case and what is recorded on it, user-service for the contact), over HTTP, with routes that are safe
to repeat. The start event they are made from is read from the runner's own inbox (the envelope is
kept there), so nothing is passed through the action. A service that refuses (a taken id, a bad
value) fails the action for good (``PermanentFailure``: a dead letter and a task for staff);
one that does not answer (5xx, timeout) is tried again by the outbox.

Nothing here logs a value: ids, event types and operation keys only (ADR-0005).
"""

from __future__ import annotations

import json
from collections.abc import Awaitable
from typing import Any, TypeVar

from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.adapters.base import AdapterContext, AdapterOperation, AdapterResult
from app.clients import ServiceClients, ServiceUnavailable
from app.errors import ApiError
from app.executor.base import PermanentFailure, ValidationFailed
from app.schemas import EventIn

log = get_logger(__name__)
T = TypeVar("T")

START_EVENT = "salesforce.opportunity.secure_voc"


class EntityInputs(BaseModel):
    """What an S01 action may set. Both are optional: the defaults are the start event and the
    operation's own parameters."""

    model_config = ConfigDict(extra="forbid")

    # the event whose envelope the entity is created from (the start event)
    event_type: str = Field(default=START_EVENT, min_length=3, max_length=120)
    # the parameters of the prerequisite action the operation runs (see ``default_params``)
    params: dict[str, Any] = Field(default_factory=dict)


class OnboardServices:
    """The client every S01 operation holds: the two services it calls."""

    def __init__(self, clients: ServiceClients) -> None:
        self.clients = clients


async def load_start_event(ctx: AdapterContext, event_type: str) -> tuple[EventIn, str]:
    """The start event of the onboarding as the inbox kept it (the runner's own table), and the
    system that sent it (the event definition's source)."""
    if ctx.session is None:  # the sender always gives it: this is a wiring mistake
        raise PermanentFailure("the onboarding operation has no database session")
    row = (
        await ctx.session.execute(
            text(
                "SELECT dedupe_key, payload, source FROM runtime.event_inbox "
                "WHERE onboarding_case_uid = :c AND event_type = :t "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"c": ctx.onboarding_case_uid, "t": event_type},
        )
    ).first()
    if row is None:
        raise PermanentFailure(f"no {event_type} event is kept for this onboarding")
    payload = row[1] if isinstance(row[1], dict) else json.loads(row[1])
    event = EventIn.model_validate({**payload, "event_type": event_type, "dedupe_key": row[0]})
    return event, str(row[2])


async def guarded(key: str, call: Awaitable[T]) -> T:
    """Await a service call and say what its failure means to the executor: a refusal of the
    service is final (``PermanentFailure``, the code only); an outage is a 503
    ``service_unavailable`` that the executor defers without counting an attempt."""
    try:
        return await call
    except ApiError as exc:
        raise PermanentFailure(f"{key} was refused: {exc.code}") from None
    except ServiceUnavailable as exc:
        raise exc.to_api_error() from None


class EntityOperation(AdapterOperation):
    """An operation that records one kind of entity from the start event by calling the service
    that owns it. A subclass says how in ``make`` and what it did in ``note``."""

    inputs_model = EntityInputs
    inputs: EntityInputs
    client: OnboardServices
    mock = False  # real records, kept by the services

    # the parameters the step may set (``inputs.params``) over these
    default_params: dict[str, Any] = {}

    def note(self, event: EventIn) -> str:
        """What was created, in words, for the inbox: field KEYS and counts, never a value."""
        return ""

    async def make(self, event: EventIn, ctx: AdapterContext, params: dict[str, Any]) -> None:
        raise NotImplementedError

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        params = {**self.default_params, **self.inputs.params}
        event, source_system = await load_start_event(ctx, self.inputs.event_type)
        params = {"source_system": source_system, **params}
        await guarded(self.key, self.make(event, ctx, params))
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

    async def make(self, event: EventIn, ctx: AdapterContext, params: dict[str, Any]) -> None:
        contact = event.contact
        if contact is None:
            raise ApiError(422, "contact_required", "A start event needs contact.email")
        clients = self.client.clients
        case = await clients.case.get_case(ctx.onboarding_case_uid)
        result = await clients.users.primary_contact(
            ctx.tenant_uid,
            email=contact.email.strip(),
            first_name=contact.first_name,
            last_name=contact.last_name,
            current_user_uid=case.primary_user_uid if case else None,
        )
        if result.is_primary:
            await clients.case.set_primary_user(ctx.onboarding_case_uid, result.user_uid)
        log.info(
            "primary_contact_recorded",
            onboarding_case_uid=str(ctx.onboarding_case_uid),
            tenant_uid=str(ctx.tenant_uid),
            user_uid=str(result.user_uid),
            outcome=result.outcome,
            is_primary=result.is_primary,
        )

    def note(self, event: EventIn) -> str:
        return "the contact, as the main user"


class CreateAccountOperation(EntityOperation):
    """The parent account and the child sites on the start event."""

    key = "onboard.create_account"
    response_event = "onboard.account.created"

    async def make(self, event: EventIn, ctx: AdapterContext, params: dict[str, Any]) -> None:
        if not event.accounts:
            return  # an event with no accounts makes none
        accounts = [a.model_dump(mode="json", exclude_none=True) for a in event.accounts]
        await self.client.clients.case.put_accounts(
            ctx.onboarding_case_uid,
            {"accounts": accounts, "source_system": params["source_system"]},
        )

    def note(self, event: EventIn) -> str:
        sites = sum(1 for a in event.accounts if a.parent is not None)
        return f"the customer's account and {sites} site account{'s' if sites != 1 else ''}"


class RecordStartValuesOperation(EntityOperation):
    """Every value the start event carries (legal name, address, contact email), as version 1."""

    key = "onboard.record_start_values"
    response_event = "onboard.values.recorded"
    default_params = {"source": "sales"}

    async def make(self, event: EventIn, ctx: AdapterContext, params: dict[str, Any]) -> None:
        await self.client.clients.case.put_start_values(
            ctx.onboarding_case_uid,
            {
                "values": {k: v for k, v in event.values.items()},
                "source": params["source"],
                "source_system": params["source_system"],
            },
        )

    def note(self, event: EventIn) -> str:
        return f"values: {_keys(event.values)}"


class RecordStartIdentifiersOperation(EntityOperation):
    """Every number the start event gives for the customer (the NPI ...), unverified."""

    key = "onboard.record_start_identifiers"
    response_event = "onboard.identifiers.recorded"
    default_params = {"types": ["npi"], "status": "unverified"}

    async def make(self, event: EventIn, ctx: AdapterContext, params: dict[str, Any]) -> None:
        wanted = set(params["types"])
        if not event.identifiers.keys() <= wanted:
            raise ApiError(
                422,
                "identifier_not_allowed",
                f"The start event takes only these numbers: {_keys(wanted)}",
            )
        await self.client.clients.case.put_identifiers(
            ctx.onboarding_case_uid,
            {
                "identifiers": dict(event.identifiers),
                "source_system": params["source_system"],
                "status": params["status"],  # case-service refuses a status it does not know
            },
        )

    def note(self, event: EventIn) -> str:
        return f"identifiers: {_keys(event.identifiers)}"


class AddExternalRefOperation(EntityOperation):
    """The opportunity's id, and the Salesforce id of each account, kept against the onboarding."""

    key = "onboard.add_external_ref"
    response_event = "onboard.external_ref.added"

    async def make(self, event: EventIn, ctx: AdapterContext, params: dict[str, Any]) -> None:
        if event.subject.kind == "onboarding":
            raise ApiError(
                422,
                "subject_not_allowed",
                "There is no outside id to record: the subject is the case",
            )
        await self.client.clients.case.put_external_refs(
            ctx.onboarding_case_uid,
            {"system": params.get("system") or params["source_system"], "id": event.subject.ident},
        )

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
    client: OnboardServices

    async def check(self, ctx: AdapterContext) -> list[str]:
        """The codes of what is wrong with the records the other actions made (nothing is
        written). case-service answers for the case; the contact and primary-user checks need
        user-service. Codes only, never a value (ADR-0005)."""
        clients = self.client.clients
        problems = await clients.case.validate_records(
            ctx.onboarding_case_uid,
            {
                "required_values": list(self.inputs.required_values),
                "required_identifiers": list(self.inputs.required_identifiers),
            },
        )
        users = await clients.users.primary_users(ctx.tenant_uid)
        if users.member_count == 0:
            problems.append("contact_user_missing")
        # exactly one primary user in the tenant, and it is the one this onboarding linked
        case = await clients.case.get_case(ctx.onboarding_case_uid)
        linked = case.primary_user_uid if case else None
        # Only a tenant that has members can have the wrong primary user: with none, the one
        # problem is the missing contact.
        if users.member_count and (
            len(users.user_uids) != 1 or (linked is not None and linked not in users.user_uids)
        ):
            problems.append("primary_user_conflict")
        return problems

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        problems = await guarded(self.key, self.check(ctx))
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
    client: OnboardServices

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await guarded(self.key, self.client.clients.case.init_workflow(ctx.onboarding_case_uid))
        log.info("workflow_initialised", onboarding_case_uid=str(ctx.onboarding_case_uid))
        return AdapterResult("created")


class StartWorkflow(AdapterOperation):
    """Marks the workflow as started."""

    key = "onboard.start_wf"
    mock = False
    inputs_model = NoInputs
    response_event = "onboard.workflow.started"
    client: OnboardServices

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await guarded(self.key, self.client.clients.case.start_workflow(ctx.onboarding_case_uid))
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
