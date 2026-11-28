"""The prerequisite actions: what the worker does before it passes an event on.

Which actions run for an event type, in what order, and with which parameters, is **data**: rows of
``config.event_prerequisite_action``. Changing it is an edit of that table (the rows are authored
and approved like the rest of the configuration, and ``enabled`` is the kill switch). The worker
reads the rows for each event, so a change applies to the next event with **no deployment and no
restart**.

What an action *can* do is code, and is a closed list (``EventActionType``): a new kind of action
is the one thing that needs a release. They are written to be generic so that new events rarely
need one:

``create_tenant``      the customer's new tenant, for the opportunity (no params)
``create_onboarding``  the onboarding for the opportunity, in that tenant (no params)
``record_values``      the envelope's ``values`` as new versions, ``{"source": "sales"}``
``add_external_ref``   the subject's id against the onboarding, ``{"system": "docusign"}`` (the
                       system defaults to the event definition's source system)
``create_user``        the contact as a user of the tenant, ``{"is_primary": true}``, in the status
                       ``pending_approval``: recorded, not invited
``record_decision``    a decision about the onboarding, ``{"kind": "contact_approval",
                       "outcome_from": "status"}`` (or a fixed ``"outcome"``)
``create_account``, ``record_document``  planned, not written: a row for one of them is refused
                       (500 ``action_not_implemented``), never skipped

They run in order, in the transaction that stores the event in the inbox, so they all happen or
none does. An action only writes facts about the world (a tenant, an onboarding, a user, a value
or a decision). The step state, the status and the outbox are the controller's: it is the only
writer of those. Every runtime row carries the tenant of its onboarding.

Nothing here logs an envelope or a value: ids, event types, action types and field keys only.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Self

from mckesson_db.constants import UserStatus
from mckesson_db.workflow_constants import EventActionType, ValueSource
from onboard_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.errors import ApiError
from app.repository.intake import (
    CaseRef,
    Definition,
    IntakeRepository,
    PrerequisiteAction,
    coerce,
)
from app.schemas import KEY, EventIn
from app.tenant_code import tenant_code_for

log = get_logger(__name__)


@dataclass
class Context:
    """What the actions of one event share."""

    repo: IntakeRepository
    event: EventIn
    definition: Definition
    case_uid: uuid.UUID | None = None
    tenant_uid: uuid.UUID | None = None
    created: bool = False  # this event created the onboarding
    tenant_created: bool = False
    user_created: bool = False
    values_recorded: int = 0

    @property
    def case(self) -> CaseRef | None:
        if self.case_uid is None or self.tenant_uid is None:
            return None
        return CaseRef(self.case_uid, self.tenant_uid)


class NoParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RecordValuesParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: ValueSource


class AddExternalRefParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    system: str | None = Field(default=None, pattern=KEY, max_length=60)


class CreateUserParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_primary: bool = True


class RecordDecisionParams(BaseModel):
    """What decision to record: its kind, and its outcome (fixed, or the event's status)."""

    model_config = ConfigDict(extra="forbid")

    kind: str = Field(pattern=KEY, max_length=60)
    outcome: str | None = Field(default=None, pattern=KEY, max_length=60)
    outcome_from: Literal["status"] | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.outcome is None) == (self.outcome_from is None):
            raise ValueError("give exactly one of outcome and outcome_from")
        return self


Action = Callable[[Context, Any], Awaitable[None]]


def _need_tenant(ctx: Context, action: str) -> uuid.UUID:
    """The tenant the action works in: ``create_tenant``'s, or the onboarding's own."""
    if ctx.tenant_uid is None:
        log.error(
            "prerequisite_action_needs_tenant", action_type=action, event_type=ctx.event.event_type
        )
        raise ApiError(
            500, "definition_invalid", f"{action} needs create_tenant before it for this event type"
        )
    return ctx.tenant_uid


def _need_onboarding(ctx: Context) -> CaseRef:
    """The onboarding an action works on. Without one the event cannot be taken yet: the sender is
    told, and tries again, which gives a start event time to arrive."""
    case = ctx.case
    if case is None:
        raise ApiError(409, "onboarding_not_found", "The event names no onboarding that exists yet")
    return case


async def create_tenant(ctx: Context, _params: NoParams) -> None:
    event = ctx.event
    if event.subject.kind != "opportunity":
        raise ApiError(422, "subject_not_allowed", "A start event needs subject.opportunity_id")
    if event.tenant is None:
        raise ApiError(422, "tenant_required", "A start event needs tenant.name")
    ctx.tenant_uid, ctx.tenant_created = await ctx.repo.create_tenant(
        tenant_code_for(event.subject.ident), event.tenant.name
    )


async def create_onboarding(ctx: Context, _params: NoParams) -> None:
    event = ctx.event
    tenant_uid = _need_tenant(ctx, EventActionType.CREATE_ONBOARDING.value)
    if event.subject.kind != "opportunity":
        raise ApiError(422, "subject_not_allowed", "A start event needs subject.opportunity_id")
    if event.customer_type is None:
        raise ApiError(422, "customer_type_required", "A start event needs customer_type")
    customer_type = await ctx.repo.customer_type_uid(event.customer_type)
    if customer_type is None:
        raise ApiError(422, "unknown_customer_type", "The customer type is not known")
    version = await ctx.repo.current_version_uid(customer_type)
    if version is None:
        raise ApiError(
            409, "no_workflow", "No published workflow version is assigned to this customer type"
        )
    case, ctx.created = await ctx.repo.create_case(
        tenant_uid, event.subject.ident, customer_type, version
    )
    ctx.case_uid, ctx.tenant_uid = case.uid, case.tenant_uid


async def record_values(ctx: Context, params: RecordValuesParams) -> None:
    case = _need_onboarding(ctx)
    values = ctx.event.values
    fields = await ctx.repo.data_fields(list(values))
    unknown = sorted(set(values) - set(fields))
    stored = {k: coerce(fields[k].data_type, v) for k, v in values.items() if k in fields}
    wrong_type = sorted(k for k, s in stored.items() if s is None)
    if unknown or wrong_type:
        raise ApiError(
            422,
            "invalid_values",
            "values must be data fields of their type. "
            f"Unknown: {', '.join(unknown) or 'none'}. "
            f"Wrong type: {', '.join(wrong_type) or 'none'}",
        )
    for key, pair in stored.items():
        assert pair is not None  # checked above
        if await ctx.repo.record_value(
            case,
            fields[key],
            pair[0],
            pair[1],
            params.source.value,
            ctx.definition.source_system,
        ):
            ctx.values_recorded += 1


async def add_external_ref(ctx: Context, params: AddExternalRefParams) -> None:
    case = _need_onboarding(ctx)
    if ctx.event.subject.kind == "onboarding":
        raise ApiError(
            422, "subject_not_allowed", "There is no outside id to record: the subject is the case"
        )
    await ctx.repo.add_external_ref(
        case, params.system or ctx.definition.source_system, ctx.event.subject.ident
    )


async def create_user(ctx: Context, params: CreateUserParams) -> None:
    tenant_uid = _need_tenant(ctx, EventActionType.CREATE_USER.value)
    contact = ctx.event.contact
    if contact is None:
        raise ApiError(422, "contact_required", "A start event needs contact.email")
    display_name = " ".join(x for x in (contact.first_name, contact.last_name) if x)
    _, ctx.user_created = await ctx.repo.create_user(
        tenant_uid,
        contact.email,
        display_name or contact.email.split("@", 1)[0],
        params.is_primary,
        UserStatus.PENDING_APPROVAL.value,
    )


async def record_decision(ctx: Context, params: RecordDecisionParams) -> None:
    case = _need_onboarding(ctx)
    outcome = params.outcome or ctx.event.status
    if outcome is None:
        raise ApiError(422, "status_required", "This event type records its status as the outcome")
    await ctx.repo.record_decision(
        case, params.kind, outcome, ctx.event.actor or ctx.definition.source_system
    )


# action type -> (parameters model, what it does). Only what is written is here.
ACTIONS: dict[EventActionType, tuple[type[BaseModel], Action]] = {
    EventActionType.CREATE_TENANT: (NoParams, create_tenant),
    EventActionType.CREATE_ONBOARDING: (NoParams, create_onboarding),
    EventActionType.RECORD_VALUES: (RecordValuesParams, record_values),
    EventActionType.ADD_EXTERNAL_REF: (AddExternalRefParams, add_external_ref),
    EventActionType.CREATE_USER: (CreateUserParams, create_user),
    EventActionType.RECORD_DECISION: (RecordDecisionParams, record_decision),
}


def _plan(
    rows: list[PrerequisiteAction], event_type: str
) -> list[tuple[EventActionType, Action, BaseModel]]:
    """Check every row before anything is written: a bad row is a configuration error."""
    plan: list[tuple[EventActionType, Action, BaseModel]] = []
    for row in rows:
        action_type = EventActionType(row.action_type)
        if action_type not in ACTIONS:
            log.error(
                "prerequisite_action_not_implemented",
                event_type=event_type,
                action_type=action_type.value,
                position=row.position,
            )
            raise ApiError(
                500, "action_not_implemented", "A configured action for this event is not written"
            )
        params_model, action = ACTIONS[action_type]
        try:
            params = params_model.model_validate(row.params)
        except ValidationError:
            log.error(
                "prerequisite_action_params_invalid",
                event_type=event_type,
                action_type=action_type.value,
                position=row.position,
            )
            raise ApiError(
                500, "definition_invalid", "A configured action for this event has bad parameters"
            ) from None
        plan.append((action_type, action, params))
    return plan


async def _existing_onboarding(repo: IntakeRepository, event: EventIn) -> CaseRef | None:
    subject = event.subject
    if subject.kind == "opportunity":
        return await repo.case_by_opportunity(subject.ident)
    if subject.onboarding_id is not None:
        return await repo.case_by_uid(subject.onboarding_id)
    assert subject.external_ref is not None
    return await repo.case_by_external_ref(subject.external_ref.system, subject.external_ref.id)


async def run_prerequisites(
    repo: IntakeRepository, definition: Definition, event: EventIn
) -> Context:
    """Run the event type's actions in order. Returns what they found or made.

    The onboarding the subject names is looked up first, for the actions that need one and for an
    event with no actions at all. ``create_tenant`` and ``create_onboarding`` replace it with the
    ones they make or find.
    """
    plan = _plan(await repo.prerequisite_actions(definition.uid), event.event_type)
    ctx = Context(repo=repo, event=event, definition=definition)
    existing = await _existing_onboarding(repo, event)
    if existing is not None:
        ctx.case_uid, ctx.tenant_uid = existing.uid, existing.tenant_uid
    for action_type, action, params in plan:
        await action(ctx, params)
        log.info(
            "prerequisite_action_done",
            event_type=event.event_type,
            action_type=action_type.value,
            onboarding_case_uid=str(ctx.case_uid) if ctx.case_uid else None,
            tenant_uid=str(ctx.tenant_uid) if ctx.tenant_uid else None,
        )
    return ctx
