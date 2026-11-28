"""``record_values``, ``record_decision``, ``record_identifier``: what happened, kept as facts."""

from __future__ import annotations

from typing import Literal, Self

from mckesson_db.workflow_constants import (
    EventActionType,
    TenantIdStatus,
    TenantIdType,
    ValueSource,
)
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.errors import ApiError
from app.repository.identifiers import TenantIdRepository
from app.repository.intake import coerce
from app.runtime.actions.base import ActionExecutor, Context
from app.schemas import KEY


class RecordValuesParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: ValueSource
    # The data fields this event type may write. Left out: any field. A field outside the list
    # refuses the event, and the test screen offers the event only for these fields.
    fields: list[str] | None = Field(default=None, min_length=1)


class RecordValues(ActionExecutor):
    """The event's ``values`` as new versions of the onboarding's values.

    Every key must be a data field and every value of its type, or the whole event is refused. A
    value equal to the current one changes nothing; a different one supersedes it.
    """

    action_type = EventActionType.RECORD_VALUES
    params_model = RecordValuesParams
    params: RecordValuesParams

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        values = ctx.event.values
        allowed = self.params.fields
        if allowed is not None and (outside := sorted(set(values) - set(allowed))):
            raise ApiError(
                422,
                "values_not_allowed",
                f"This event type may only set: {', '.join(allowed)}. "
                f"Not allowed: {', '.join(outside)}",
            )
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
                self.params.source.value,
                ctx.definition.source_system,
            ):
                ctx.values_recorded += 1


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


class RecordDecision(ActionExecutor):
    """A decision about the onboarding, as a new version. The same outcome again changes nothing.

    Made by the event's ``actor``, or by its source system if the event names none.
    """

    action_type = EventActionType.RECORD_DECISION
    params_model = RecordDecisionParams
    params: RecordDecisionParams

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        outcome = self.params.outcome or ctx.event.status
        if outcome is None:
            raise ApiError(
                422, "status_required", "This event type records its status as the outcome"
            )
        await ctx.repo.record_decision(
            case, self.params.kind, outcome, ctx.event.actor or ctx.definition.source_system
        )


class RecordIdentifierParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The identifier types this event type may record. Left out: any type. One outside the list
    # refuses the event.
    types: list[TenantIdType] | None = Field(default=None, min_length=1)
    # Whether what this event type reports is already confirmed by the party that issues it:
    # HIBCC's own event, or its lookup answer, is ``verified``. A number given by anyone else
    # (a customer, Sales) would be ``unverified`` until HIBCC confirms it. The default is the
    # careful one.
    status: TenantIdStatus = TenantIdStatus.UNVERIFIED


class RecordIdentifier(ActionExecutor):
    """The event's ``identifiers`` as numbers of the customer: a row of ``runtime.tenant_id`` for
    the tenant of the onboarding, kept after the onboarding ends. The same value again changes
    nothing, unless it was unverified and this event verifies it (a verified one is never made
    unverified). The source is the event's source system (HIBCC, for a HIN it issued)."""

    action_type = EventActionType.RECORD_IDENTIFIER
    params_model = RecordIdentifierParams
    params: RecordIdentifierParams

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        allowed = {t.value for t in self.params.types} if self.params.types else None
        if allowed is not None and (outside := sorted(set(ctx.event.identifiers) - allowed)):
            raise ApiError(
                422,
                "identifier_not_allowed",
                f"This event type may only record: {', '.join(sorted(allowed))}. "
                f"Not allowed: {', '.join(outside)}",
            )
        repo = TenantIdRepository(ctx.repo.session)
        for id_type, value in ctx.event.identifiers.items():
            if await repo.record(
                case.tenant_uid,
                case.uid,
                id_type,
                value,
                ctx.definition.source_system,
                self.params.status.value,
            ):
                ctx.identifiers_recorded += 1
