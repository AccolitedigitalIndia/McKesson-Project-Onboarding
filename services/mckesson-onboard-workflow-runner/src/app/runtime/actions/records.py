"""``record_values``, ``record_decision``, ``record_identifier``, ``record_value_check``: what
happened, kept as facts."""

from __future__ import annotations

from typing import Literal, Self

from mckesson_db.workflow_constants import (
    EventActionType,
    TenantIdStatus,
    TenantIdType,
    ValueSource,
)
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.errors import ApiError
from app.repository.documents import DocumentRepository
from app.repository.identifiers import TenantIdRepository
from app.repository.intake import coerce
from app.runtime.actions.base import ActionExecutor, Context, NoParams
from app.schemas import KEY

log = get_logger(__name__)


class RecordValuesParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: ValueSource
    # The data fields this event type may write. Left out: any field. A field outside the list
    # refuses the event, and the Workflow Test Console offers the event only for these fields.
    fields: list[str] | None = Field(default=None, min_length=1)
    # A baseline write: a field that already has a value is left alone (the start values of S01, so
    # a late or repeated write never supersedes a correction or a newer edit).
    baseline: bool = False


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
                only_if_absent=self.params.baseline,
            ):
                ctx.values_recorded += 1


class RecordDecisionParams(BaseModel):
    """What decision to record: its kind, and its outcome (fixed, or the event's status)."""

    model_config = ConfigDict(extra="forbid")

    kind: str = Field(pattern=KEY, max_length=60)
    outcome: str | None = Field(default=None, pattern=KEY, max_length=60)
    outcome_from: Literal["status"] | None = None
    # Hold and cancel: the event must carry a reason code of this scope (``reason``), which is kept
    # with the decision. Left out: no reason is asked for.
    reason_scope: Literal["hold", "cancel"] | None = None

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
        details: dict[str, str] | None = None
        scope = self.params.reason_scope
        if scope is not None:
            reason = ctx.event.reason
            if reason is None:
                raise ApiError(422, "reason_required", f"This event needs a {scope} reason")
            if not await ctx.repo.reason_code_exists(scope, reason):
                raise ApiError(422, "unknown_reason", f"No {scope} reason {reason!r}")
            details = {"reason": reason}
            # the person's text for the reason (a termination asks for one); kept with the decision
            note = ctx.event.data.get("note")
            if isinstance(note, str) and note.strip():
                details["note"] = note.strip()[:1000]
        await ctx.repo.record_decision(
            case,
            self.params.kind,
            outcome,
            ctx.event.actor or ctx.definition.source_system,
            details,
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
        account_uid = None
        if ctx.event.account is not None:
            account_uid = await repo.account_uid(case.uid, ctx.event.account)
            if account_uid is None:
                raise ApiError(422, "account_not_found", "The onboarding has no such account")
        for id_type, value in ctx.event.identifiers.items():
            if await repo.record(
                case.tenant_uid,
                case.uid,
                id_type,
                value,
                ctx.definition.source_system,
                self.params.status.value,
                account_uid,
            ):
                ctx.identifiers_recorded += 1


# what each status of the check event sets on the current version of the document
_CHECK_STATUS: dict[str, tuple[str | None, str | None]] = {
    "clean": ("clean", None),
    "infected": ("infected", None),
    "passed": (None, "passed"),
    "failed": (None, "discrepancy"),
    "resolved": (None, "resolved"),
    "rejected": (None, "rejected"),
}


class RecordDocumentParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # uploaded: the event's data names a document type and a file: a new version, scan and check
    # pending. checked: the event's status is the scan or the check of the current version.
    # signed: the event's data names a document type, and its current version is marked signed (a
    # document never uploaded is made: the signed form is the document).
    # received: a document from an outside system, named by ``document_type`` here (the event's
    # data names none): a new current version, not scanned or checked. The event's status, if it
    # has one, is kept in the file name. E14 is the manufacturer's response.
    mode: Literal["uploaded", "checked", "signed", "received"]
    document_type: str | None = Field(default=None, pattern=KEY, max_length=60)
    # Record only when the event's status is this (the signed mark: only for ``passed``). Any
    # other status does nothing. Left out: always record.
    only_status: str | None = None

    @model_validator(mode="after")
    def _type_for_received_only(self) -> Self:
        if (self.mode == "received") != (self.document_type is not None):
            raise ValueError("document_type is given for the mode received, and only for it")
        return self


class RecordDocument(ActionExecutor):
    """A document of the onboarding: its upload, and later its scan and its check.

    The event's ``data`` names the ``document_type`` (and, for an upload, the ``file_name``). A
    check refers to the current version, so an answer for a document that was never uploaded
    refuses the event. The reviewer of a ``resolved`` check is the event's actor.

    TODO(upload): the file is not stored (see ``repository/documents.py``).
    """

    action_type = EventActionType.RECORD_DOCUMENT
    params_model = RecordDocumentParams
    params: RecordDocumentParams

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        if self.params.only_status is not None and ctx.event.status != self.params.only_status:
            log.info(
                "document_not_recorded",
                mode=self.params.mode,
                reason="status_not_matched",
                onboarding_case_uid=str(case.uid),
            )
            return
        repo = DocumentRepository(ctx.repo.session)
        if self.params.mode == "received":
            received_key = self.params.document_type or ""
            received_type = await repo.type_uid(received_key)
            if received_type is None:
                raise ApiError(422, "unknown_document_type", "No document type has this key")
            suffix = f"-{ctx.event.status}" if ctx.event.status else ""
            await repo.add_received(
                case,
                received_key,
                received_type,
                f"received-{received_key}{suffix}",
                ctx.event.actor or ctx.definition.source_system,
            )
            return
        key = ctx.event.data.get("document_type")
        if not isinstance(key, str) or not key:
            raise ApiError(422, "document_type_required", "data.document_type is required")
        if self.params.mode == "signed":
            signed_type = await repo.type_uid(key)
            if signed_type is None:
                raise ApiError(422, "unknown_document_type", "No document type has this key")
            await repo.mark_signed(
                case, key, signed_type, ctx.event.actor or ctx.definition.source_system
            )
            return
        if self.params.mode == "uploaded":
            file_name = ctx.event.data.get("file_name")
            type_uid = await repo.type_uid(key)
            if type_uid is None:
                raise ApiError(422, "unknown_document_type", "No document type has this key")
            if not isinstance(file_name, str) or not file_name:
                raise ApiError(422, "file_name_required", "data.file_name is required")
            await repo.add_version(
                case, key, type_uid, file_name, ctx.event.actor or ctx.definition.source_system
            )
            return
        status = ctx.event.status or ""
        if status not in _CHECK_STATUS:
            raise ApiError(422, "invalid_status", "This event type records the check as its status")
        scan, validation = _CHECK_STATUS[status]
        reviewer = (
            (ctx.event.actor or ctx.definition.source_system)
            if status in ("resolved", "rejected")
            else None
        )
        if not await repo.set_status(
            case, key, scan=scan, validation=validation, reviewed_by=reviewer
        ):
            raise ApiError(409, "document_not_found", "That document has not been uploaded")


# what each status of the value check sets on the current value
_VALUE_CHECK_STATUS = {"passed": "passed", "failed": "discrepancy", "resolved": "resolved"}


class RecordValueCheck(ActionExecutor):
    """The check of one value (step S07): the event's status is the result, its ``data`` names the
    ``field_key``. A failed check marks the value ``discrepancy``; ``resolved`` is a person settling
    it. The answer is for the current value of the field, so a field the onboarding has no value
    for refuses the event.

    TODO(value-check-review): a ``discrepancy`` creates no task for a person; ``resolved`` can only
    be sent by hand (see ``workflow_engine/values.py``).

    TODO(value-check): the answer is not tied to a version of the value, so one that arrives after
    the value changed marks the new version. The real check should name the version it checked.
    """

    action_type = EventActionType.RECORD_VALUE_CHECK
    params_model = NoParams
    params: NoParams

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        key = ctx.event.data.get("field_key")
        if not isinstance(key, str) or not key:
            raise ApiError(422, "field_key_required", "data.field_key is required")
        status = ctx.event.status or ""
        if status not in _VALUE_CHECK_STATUS:
            raise ApiError(422, "invalid_status", "This event type records the check as its status")
        if not await ctx.repo.set_value_check(case, key, _VALUE_CHECK_STATUS[status]):
            raise ApiError(409, "value_not_found", "The onboarding has no value for that field")
