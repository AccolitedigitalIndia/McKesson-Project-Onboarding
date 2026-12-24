from __future__ import annotations

import re
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator
from pydantic.alias_generators import to_camel

_UNICODE_CONTROL_RE = re.compile("[​-‍‪-‮⁦-⁩﻿]")


class ArchetypeEnum(StrEnum):
    healthcare_network = "healthcare_network"
    gpo = "gpo"
    independent_pharmacy = "independent_pharmacy"
    ltc_facility = "ltc_facility"
    other = "other"


class VerificationStatusEnum(StrEnum):
    passed = "passed"
    warning = "warning"
    failed = "failed"
    pending = "pending"


class VerificationTypeEnum(StrEnum):
    dea = "dea"
    npi = "npi"
    state_license = "state_license"
    accreditation = "accreditation"
    credit = "credit"
    gln = "gln"
    hin = "hin"


class OnboardingStatusEnum(StrEnum):
    draft = "draft"
    in_review = "in_review"
    submitted = "submitted"
    approved = "approved"
    rejected = "rejected"


class OnboardingStep(StrEnum):
    # The five wizard steps the customer walks through. Lives in the
    # contract layer (not in state_machine.py) so SaveRequest.step is
    # typed against the same source frontend and backend agree on.
    # The state machine still owns the transition tuple and the
    # validation rules — this enum is just the names.
    intake = "intake"
    verify = "verify"
    documents = "documents"
    review = "review"
    submitted = "submitted"


class InsightTypeEnum(StrEnum):
    suggestion = "suggestion"
    warning = "warning"
    info = "info"


class ContactRoleEnum(StrEnum):
    primary = "primary"
    legal = "legal"
    secondary = "secondary"


class RiskProfileEnum(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"


class RequirementCategoryEnum(StrEnum):
    financial_documentation = "financial_documentation"
    regulatory_verification = "regulatory_verification"


class ClassificationConfidence(StrEnum):
    high = "high"
    medium = "medium"
    low = "low"
    needs_clarification = "needs_clarification"


# strict=False allows JSON → enum coercion ("other" → ArchetypeEnum.other), which
# both fixture loading and FastAPI's body-validation path rely on. The PoC routes
# accept this lenient coercion. H1: tighten untrusted-input paths by using
# `model_validate(..., strict=True)` explicitly or Annotated validators with
# per-field types (e.g. `StrictStr`), rather than flipping this global.
_CAMEL = ConfigDict(strict=False, alias_generator=to_camel, populate_by_name=True)


class Address(BaseModel):
    model_config = _CAMEL

    line_1: str
    line_2: str | None = None
    city: str
    state: str
    zip: str


class Contact(BaseModel):
    model_config = _CAMEL

    role: ContactRoleEnum
    first_name: str
    last_name: str
    title: str | None = None
    phone: str | None = None
    email: EmailStr | None = None


class BusinessInfo(BaseModel):
    model_config = _CAMEL

    legal_name: str
    dba: str | None = None
    specialty: str | None = None
    tax_id: str
    npi: str | None = None
    dea: str | None = None
    gln: str | None = None
    hin: str | None = None
    state_license_number: str | None = None
    state_license_expiry: str | None = None
    website: str | None = None
    estimated_annual_purchase_usd: float | None = None


class RegulatoryVerificationRecord(BaseModel):
    model_config = _CAMEL

    # Stable per-record handle. Distinct from `identifier` (which carries the
    # regulator's external value, eg. a DEA number) — `id` identifies the
    # verification record itself so B1.9's override_warning action can target
    # one specific warning without a (customer_id, type) tuple.
    id: str = Field(min_length=1, max_length=64)
    type: VerificationTypeEnum
    # Nullable: for identifiers the customer has not yet provided (e.g. a HIN
    # request the AI auto-initiates), the record still captures the status and
    # follow-up, but has no identifier to echo back.
    identifier: str | None = None
    status: VerificationStatusEnum
    source: str | None = None
    issues: list[str] = Field(default_factory=list)
    checked_at: str | None = None
    details: str | None = None


class CurrentSubmission(BaseModel):
    """Per-customer projection of the active onboarding submission.

    Surfaced on GET /customer/{id} (and the list view) so the M1 dashboard can
    show high-level submission state and reach action endpoints without a
    second round-trip to resolve submission_id from customer_id. `status` is
    derived from the state machine record (see `derive_onboarding_status`);
    `current_stage` is taken from the activation simulator's view.
    """

    model_config = _CAMEL

    submission_id: str = Field(min_length=1, max_length=64)
    status: OnboardingStatusEnum
    # PEP 563 (`from __future__ import annotations`) defers annotation
    # evaluation to string form; Pydantic v2 resolves the ForwardRef on first
    # validation, so ActivationStage being defined further down is fine.
    current_stage: ActivationStage
    submitted_at: str
    approved_at: str | None = None


class ValidationResponse(BaseModel):
    model_config = _CAMEL

    records: list[RegulatoryVerificationRecord]
    confidence_score: float | None = None


class CustomerProfile(BaseModel):
    model_config = _CAMEL

    id: str
    business_info: BusinessInfo
    legal_address: Address
    ship_to_addresses: list[Address] = Field(default_factory=list)
    contacts: list[Contact] = Field(default_factory=list)
    archetype: ArchetypeEnum
    verifications: list[RegulatoryVerificationRecord] = Field(default_factory=list)
    # Populated by routes/customer.py from the state machine; null when no
    # session for this (customer_id, user_id) has been submitted yet.
    current_submission: CurrentSubmission | None = None
    created_at: str
    updated_at: str


class MeResponse(BaseModel):
    """GET /me — who the caller is and which customer their login belongs to.

    `linked` is false when the Okta identity is not (yet) tied to a customer;
    the web app then shows a "no access" page instead of guessing a customer.
    `is_internal` marks McKesson staff (group-based), who use the internal app.
    """

    model_config = _CAMEL

    user_id: str
    email: str | None = None
    linked: bool
    is_internal: bool = False
    customer_id: str | None = None
    customer_name: str | None = None
    role: str | None = None


class RequirementsConfigItem(BaseModel):
    model_config = _CAMEL

    id: str
    label: str
    description: str
    category: RequirementCategoryEnum
    scope_note: str | None = None
    field_ref: str | None = None
    required: bool = False
    preselected: bool = False
    applies_to_archetypes: list[ArchetypeEnum] = Field(default_factory=list)


class ArchetypeDefinition(BaseModel):
    model_config = _CAMEL

    id: ArchetypeEnum
    label: str
    description: str
    required_fields: list[str] = Field(default_factory=list)
    required_documents: list[str] = Field(default_factory=list)
    risk_profile: RiskProfileEnum
    default_requirements: list[str] = Field(default_factory=list)


class AIInsightItem(BaseModel):
    model_config = _CAMEL

    id: str
    customer_id: str
    type: InsightTypeEnum
    summary_bullets: list[str] = Field(default_factory=list)
    field: str | None = None
    confidence: float = Field(..., ge=0, le=1)
    source: str


# H1: `data` is an unconstrained blob. Define typed per-step sub-schemas
# before persisting to Postgres/JSONB. Untrusted nested structures here could
# reach template/LLM prompts — route on the input side.
class OnboardingState(BaseModel):
    model_config = _CAMEL

    id: str
    customer_id: str
    archetype: ArchetypeEnum
    status: OnboardingStatusEnum
    completed_steps: list[str] = Field(default_factory=list)
    current_step: str
    data: dict[str, Any] = Field(default_factory=dict)
    insights: list[AIInsightItem] = Field(default_factory=list)
    confidence_score: float | None = None
    created_at: str
    updated_at: str


class DemoFailureMode(StrEnum):
    # Failure modes that map to specific activation stages in the simulator (see
    # app.workflow.activation). A reviewer's place_hold action sets compliance_hold.
    broker_timeout = "broker_timeout"
    compliance_hold = "compliance_hold"
    activation_failure = "activation_failure"


class ActivationStage(StrEnum):
    queued = "queued"
    broker_checks = "broker_checks"
    compliance_review = "compliance_review"
    account_provisioning = "account_provisioning"
    activated = "activated"


class ActivationStageStatus(StrEnum):
    pending = "pending"
    in_progress = "in_progress"
    complete = "complete"
    failed = "failed"
    blocked = "blocked"


class ActivationStageItem(BaseModel):
    model_config = _CAMEL

    id: ActivationStage
    label: str
    status: ActivationStageStatus
    failure_reason: str | None = None

    @field_validator("failure_reason", mode="before")
    @classmethod
    def strip_unicode_control(cls, v: object) -> object:
        if isinstance(v, str):
            return _UNICODE_CONTROL_RE.sub("", v)
        return v


class SaveRequest(BaseModel):
    model_config = _CAMEL

    # 64-char ceiling matches the /onboarding/{id}/status Path constraint
    # and the document upload route. min_length=1 keeps an empty string
    # from creating an unkeyable session record. The cap on `data` is
    # entry count (Pydantic v2 max_length on dict); per-value byte
    # length is enforced in routes/onboarding.py:_persist_data because
    # Pydantic v2 doesn't natively cap dict values.
    #
    # `data` carries scalar field values only — the previous shape mixed
    # in upload IDs under a magic `documents` key, which advertised
    # `list[str]` as valid for any key while only being honored for
    # `documents` at the route layer. Lifting documents to its own
    # top-level field collapses that schema/runtime asymmetry.
    customer_id: str = Field(min_length=1, max_length=64)
    step: OnboardingStep
    data: dict[str, str | int | float | bool | None] = Field(max_length=64)
    # Annotated string element carries the per-upload-id length cap so
    # OpenAPI advertises both bounds (list size + element size) — no
    # additional route-level checks needed.
    documents: list[Annotated[str, Field(max_length=64)]] | None = Field(
        default=None, max_length=32
    )
    # Opt-in flag for the LLM exception-resolution fanout. Default off
    # because the resulting `exception_resolutions` field is currently
    # unused by the UI and the fanout adds 3–10s per /save call. Flip on
    # at the callsite when the smart-suggestion UI lands.
    resolve_exceptions: bool = False


# Caps on LLM-generated free-text fields. Bounds are well within the
# `max_tokens=1024` ceiling on the underlying Claude call (see
# `runtime.evaluate_exception_via_loop`), so a well-behaved model never
# trips them; the constraints catch a chatty/runaway response before it
# reaches the wire. The route truncates inputs to these caps before
# constructing the model so a slightly oversized field doesn't fail the
# whole resolution.
_LLM_SUMMARY_MAX = 1000
_LLM_QUESTION_MAX = 1000
_LLM_STEP_MAX = 500
_LLM_CANDIDATE_VALUE_MAX = 256
_LLM_LIST_ITEMS_MAX = 12
# `fields` is server-attached from the engine; verify_customer_data.md
# carries ~17 distinct fields, so 32 is comfortable headroom.
_LLM_FIELDS_LIST_MAX = 32


class SuggestNextStepsResolution(BaseModel):
    """LLM-resolved suggestion for a verify_customer_data exception.

    Mirrors the `suggest_next_steps` tool shape from
    `app.llm.workflow_tools.suggest_next_steps_tool`. `exception_type` and
    `fields` are server-attached from the engine result so the FE can
    correlate the suggestion back to the offending field(s) without a
    second deduplication pass — `fields` is a list because the engine
    dedupes multiple field-level exceptions into one LLM call per type.
    """

    model_config = _CAMEL

    kind: Literal["suggest_next_steps"]
    exception_type: str
    fields: list[str] = Field(default_factory=list, max_length=_LLM_FIELDS_LIST_MAX)
    summary: str = Field(max_length=_LLM_SUMMARY_MAX)
    steps: list[Annotated[str, Field(max_length=_LLM_STEP_MAX)]] = Field(
        default_factory=list, max_length=_LLM_LIST_ITEMS_MAX
    )
    can_defer: bool


class RequestClarificationResolution(BaseModel):
    """LLM-resolved clarifying-question for an exception that needs user input.

    Mirrors the `request_clarification` tool shape from
    `app.llm.workflow_tools.request_clarification_tool`. The tool schema
    requires Claude to nominate a single `field` to clarify — that
    intent is preserved here as the singular `field` so the FE knows
    which input to highlight. Contrast with `SuggestNextStepsResolution`,
    which carries the full engine-attributed `fields` list because
    next-step suggestions naturally span multiple missing fields.
    """

    model_config = _CAMEL

    kind: Literal["request_clarification"]
    exception_type: str
    field: str = Field(max_length=64)
    question: str = Field(max_length=_LLM_QUESTION_MAX)
    candidate_values: list[Annotated[str, Field(max_length=_LLM_CANDIDATE_VALUE_MAX)]] = Field(
        default_factory=list, max_length=_LLM_LIST_ITEMS_MAX
    )


# Discriminated union on `kind` mirrors the InternalActionRequest precedent
# below — Pydantic dispatches per-variant validation so a future tool shape
# can be added by extending the union without growing optional fields on the
# existing variants.
ExceptionResolution = Annotated[
    SuggestNextStepsResolution | RequestClarificationResolution,
    Field(discriminator="kind"),
]


class SaveResponse(BaseModel):
    model_config = _CAMEL

    customer_id: str
    current_step: OnboardingStep
    updated_at: str
    confidence_score: float | None = None
    # Empty list when the engine produced no exceptions, when the LLM call
    # failed (graceful-degradation contract — see routes/onboarding.py),
    # or when the archetype isn't yet known.
    exception_resolutions: list[ExceptionResolution] = Field(default_factory=list)


class SubmitRequest(BaseModel):
    model_config = _CAMEL

    customer_id: str = Field(min_length=1, max_length=64)
    # PoC ONLY — frontend hands the backend exactly what to send. Real
    # product would manage templates + recipient server-side. All three
    # nullish so existing callers (tests, etc.) keep working unchanged.
    recipient_email: EmailStr | None = None
    email_subject: str | None = Field(default=None, max_length=200)
    email_body: str | None = Field(default=None, max_length=5000)


class SubmitResponse(BaseModel):
    model_config = _CAMEL

    submission_id: str
    customer_id: str
    submitted_at: str
    # Two URLs because F1.4 redirects to /onboarding/execution-hub on success
    # while F1.9 polls /onboarding/{id}/status — frontend picks whichever
    # fits the call site rather than reconstructing paths from submission_id.
    status_url: str
    execution_hub_url: str
    # PoC ONLY. "skipped" = email channel off or fields absent;
    # "skipped_non_deliverable" = RFC 2606 reserved address (.example etc.);
    # "failed" = ACS rejected/errored (submit still succeeds); "sent" = ACS
    # accepted. None when the field was never set by the route.
    email_send_status: Literal["sent", "failed", "skipped", "skipped_non_deliverable"] | None = None


class OnboardingStatusResponse(BaseModel):
    model_config = _CAMEL

    submission_id: str
    customer_id: str
    current_stage: ActivationStage
    stages: list[ActivationStageItem]
    submitted_at: str
    completed_at: str | None = None
    # Echoed back so the UI can label a held submission (e.g. "Compliance hold"). Set when a
    # reviewer places a hold.
    demo_failure_mode: DemoFailureMode | None = None


# SECURITY: free_text_description reaches Claude via evaluate_exception and is
# wrapped in <runtime_fields> by the runtime's context prompt (see
# app.workflows.runtime._build_context_prompt). Values are bounded by
# Pydantic max_length to cap blast radius. All fields are optional — the
# deterministic classifier works off whichever identifiers are present.
class ClassifyRequest(BaseModel):
    model_config = _CAMEL

    legal_name: str | None = Field(default=None, max_length=256)
    tax_id: str | None = Field(default=None, max_length=32)
    npi: str | None = Field(default=None, max_length=32)
    dea: str | None = Field(default=None, max_length=32)
    gln: str | None = Field(default=None, max_length=32)
    hin: str | None = Field(default=None, max_length=32)
    state_license_number: str | None = Field(default=None, max_length=64)
    specialty: str | None = Field(default=None, max_length=128)
    practice_type_hint: str | None = Field(default=None, max_length=128)
    free_text_description: str | None = Field(default=None, max_length=2000)


class ClassifyResponse(BaseModel):
    model_config = _CAMEL

    archetype: ArchetypeEnum | None = None
    confidence: ClassificationConfidence
    reasoning: str
    candidates: list[ArchetypeEnum] = Field(default_factory=list)
    clarifying_question: str | None = None


class DocumentUploadStatusEnum(StrEnum):
    accepted = "accepted"
    validating = "validating"
    ready = "ready"
    issues_detected = "issues_detected"


class DeaLookupStatusEnum(StrEnum):
    valid = "valid"
    expired = "expired"
    not_found = "not_found"
    invalid = "invalid"


class AccreditationLookupStatusEnum(StrEnum):
    active = "active"
    inactive = "inactive"
    expired = "expired"
    not_found = "not_found"


class CreditLookupStatusEnum(StrEnum):
    good = "good"
    watch = "watch"
    poor = "poor"
    not_found = "not_found"


class DocumentUploadResponse(BaseModel):
    model_config = _CAMEL

    upload_id: str
    customer_id: str | None = None
    filename: str
    content_type: str
    size_bytes: int
    status: DocumentUploadStatusEnum
    issues: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class IntakeQuestionOut(BaseModel):
    """One question of an intake step: ``field_key`` names a data field (``config.data_field``)."""

    model_config = _CAMEL

    field_key: str
    label: str
    required: bool = False
    help_text: str | None = None


class IntakeDocumentOut(BaseModel):
    """One document an intake step asks for: ``document_type`` names a ``config.document_type``."""

    model_config = _CAMEL

    document_type: str
    required: bool = True
    # shown instead of the document type's own name, when set
    label: str | None = None


class IntakeStepOut(BaseModel):
    """One step of the intake wizard: questions or documents, as ``kind`` says (MK2-03-02)."""

    model_config = _CAMEL

    key: str
    title: str
    description: str | None = None
    kind: Literal["questions", "documents"]
    questions: list[IntakeQuestionOut] = Field(default_factory=list)
    documents: list[IntakeDocumentOut] = Field(default_factory=list)


class IntakeSettingsResponse(BaseModel):
    """The saved intake settings of a customer type: what the intake wizard shows (MK2-03-02)."""

    model_config = _CAMEL

    customer_type: ArchetypeEnum
    version_no: int
    steps: list[IntakeStepOut]


class DocumentTypeRuleOut(BaseModel):
    """The upload rule of one document type: the size and the types allowed for it (MK2-03-02)."""

    model_config = _CAMEL

    document_type: str
    name: str
    version_no: int
    max_file_bytes: int
    allowed_content_types: list[str]
    allowed_extensions: list[str]


class DocumentUploadSettingsResponse(BaseModel):
    """What an upload is checked against, per document type (MK2-03-02).

    The browser checks a file against the rule of the type it is uploading first; the server checks
    it again, because a browser check can be bypassed. A type missing from the list has no published
    rule yet, and an upload of it is refused.
    """

    model_config = _CAMEL

    document_types: list[DocumentTypeRuleOut]


class DeaLookupResponse(BaseModel):
    model_config = _CAMEL

    # Bounds mirror the route's path-param validators (defense in depth: if
    # the path validator is removed or widened, response model still rejects
    # an oversized echo).
    license_number: str = Field(max_length=64)
    status: DeaLookupStatusEnum
    registrant_name: str | None = None
    expires_on: str | None = None
    source: str
    checked_at: str


class AccreditationLookupResponse(BaseModel):
    model_config = _CAMEL

    npi: str = Field(max_length=32)
    status: AccreditationLookupStatusEnum
    accrediting_body: str | None = None
    expires_on: str | None = None
    source: str
    checked_at: str


class CreditLookupResponse(BaseModel):
    model_config = _CAMEL

    tax_id: str = Field(max_length=32)
    status: CreditLookupStatusEnum
    score_band: str | None = None
    source: str
    checked_at: str


class InternalActionType(StrEnum):
    # Reviewer actions for B1.9 POST /onboarding/{submission_id}/action.
    approve = "approve"
    request_info = "request_info"
    place_hold = "place_hold"
    override_warning = "override_warning"


# Per-action variants in the discriminated union. `note` is required for
# every action except approve — the variant types encode that constraint
# so Pydantic catches a missing note at the 422 boundary, not in the
# route handler. Length cap of 2000 is generous for a human-typed
# reviewer note and well below the 4096-char per-string-value cap on
# /onboarding/save's data dict.
class ApproveAction(BaseModel):
    model_config = _CAMEL

    action_type: Literal[InternalActionType.approve]
    note: str | None = Field(default=None, max_length=2000)


class RequestInfoAction(BaseModel):
    model_config = _CAMEL

    action_type: Literal[InternalActionType.request_info]
    note: str = Field(min_length=1, max_length=2000)


class PlaceHoldAction(BaseModel):
    model_config = _CAMEL

    action_type: Literal[InternalActionType.place_hold]
    note: str = Field(min_length=1, max_length=2000)


class OverrideWarningAction(BaseModel):
    model_config = _CAMEL

    action_type: Literal[InternalActionType.override_warning]
    note: str = Field(min_length=1, max_length=2000)
    # 64-char ceiling matches RegulatoryVerificationRecord.id and the
    # existing path-param caps elsewhere in the API.
    verification_id: str = Field(min_length=1, max_length=64)


# FastAPI request body for POST /onboarding/{submission_id}/action. The
# discriminator drives Pydantic's per-variant validation so a missing
# `note` on a `request_info` payload is rejected at the 422 boundary.
InternalActionRequest = Annotated[
    ApproveAction | RequestInfoAction | PlaceHoldAction | OverrideWarningAction,
    Field(discriminator="action_type"),
]


class ActionAuditEntry(BaseModel):
    """Server-side log entry for an internal action.

    Held on the in-memory session record so the state machine can answer
    idempotency questions (was this submission already approved?) and
    overlay overridden verification ids on the customer surface. Not
    serialized over the wire — there is no GET /actions endpoint.
    """

    model_config = _CAMEL

    action_type: InternalActionType
    note: str | None = None
    verification_id: str | None = None
    actor_user_id: str
    applied_at: str


# ---------------------------------------------------------------------------
# Customer sign-in (custom screens: email -> password or passkey -> emailed code)
# ---------------------------------------------------------------------------


class SigninStep(StrEnum):
    """Which screen the web app should show next."""

    EMAIL = "email"  # 0.1: no attempt in progress
    PASSWORD = "password"  # 3.1 / 3.2
    CODE = "code"  # 3.4
    NOT_FOUND = "not_found"  # 0.2 (explicit enumeration mode only)
    STAFF = "staff"  # 1.1: a McKesson address; go to redirect_to (staff sign-in)
    # 3.3: choose the first factor, password or passkey (accounts with a passkey). The emailed
    # code (CODE) follows either one.
    PASSKEY = "passkey"
    NOT_ACTIVATED = "not_activated"  # 3.16
    LOCKED = "locked"  # 3.5
    FAILED = "failed"  # 3.14, with a support reference
    DONE = "done"  # signed in; go to redirect_to
    INVITATION_SENT = "invitation_sent"  # 3.16 / 2.4 / 2.5: a new invitation is on its way
    # Invitation and activation (2.x)
    ACTIVATION_SIGNIN = "activation_signin"  # 0.1 Log In for the invited email
    CREATE_PASSWORD = "create_password"  # 2.8, step 1 of 3
    # 2.7, step 2 of 3 (passkey_options set; error=passkey_failed: 2.10, may skip)
    CREATE_PASSKEY = "create_passkey"
    ENROLL_MFA = "enroll_mfa"  # 2.9, step 3 of 3: the one emailed code
    ACCOUNT_READY = "account_ready"  # 2.11: activated and signed in
    INVITATION_EXPIRED = "invitation_expired"  # 2.5
    EXISTING_ACCOUNT = "existing_account"  # 2.2b
    VERIFICATION_LOCKED = "verification_locked"  # 2.4
    # Password recovery (3.6 to 3.10)
    RESET_SENT = "reset_sent"  # 3.7
    SET_NEW_PASSWORD = "set_new_password"  # 3.8
    RESET_EXPIRED = "reset_expired"  # 3.9
    PASSWORD_UPDATED = "password_updated"  # 3.10
    # 3.12: signed in with the password because the passkey was lost or unavailable (3.11);
    # offers a new passkey on this device, which replaces the old ones, or "Not now".
    REPLACE_PASSKEY = "replace_passkey"


class SigninError(StrEnum):
    INVALID_PASSWORD = "invalid_password"
    INVALID_CODE = "invalid_code"
    CODE_EXPIRED = "code_expired"
    RESEND_TOO_SOON = "resend_too_soon"
    PASSKEY_FAILED = "passkey_failed"  # the passkey could not be used or created
    PASSWORD_POLICY = "password_policy"  # see failed_rules
    PASSWORD_REUSED = "password_reused"  # the new password is the current one
    PASSWORD_REJECTED = "password_rejected"  # a rejection with no copy of ours; see error_message


class SigninIdentifyRequest(BaseModel):
    model_config = _CAMEL

    email: EmailStr = Field(max_length=254)


class SigninPasswordRequest(BaseModel):
    model_config = _CAMEL

    # Upper bound only stops oversized bodies; the IdP owns the password rules.
    password: str = Field(min_length=1, max_length=1024, repr=False)


class SigninCodeRequest(BaseModel):
    model_config = _CAMEL

    code: str = Field(pattern=r"^\d{6}$", repr=False)


_B64URL = re.compile(r"^[A-Za-z0-9_-]{1,4096}$")


class SigninPasskeyRequest(BaseModel):
    """A WebAuthn credential from navigator.credentials (binary fields base64url)."""

    model_config = _CAMEL

    credential: dict[str, Any]

    @field_validator("credential")
    @classmethod
    def _bounded_credential(cls, value: dict[str, Any]) -> dict[str, Any]:
        # Shape and size limits: a real credential is a few KB at most.
        cred_id = value.get("id")
        response = value.get("response")
        if not isinstance(cred_id, str) or not _B64URL.match(cred_id):
            raise ValueError("credential.id must be base64url (max 4096 chars)")
        if not isinstance(response, dict):
            raise ValueError("credential.response is required")
        for key, item in response.items():
            if isinstance(item, str) and len(item) > 16384:
                raise ValueError(f"credential.response.{key} is too long")
        if len(str(value)) > 32768:
            raise ValueError("credential is too large")
        return value


class ActivationStartRequest(BaseModel):
    model_config = _CAMEL

    # From the invitation link; sent in the body, never logged.
    token: str = Field(min_length=8, max_length=512, repr=False)


class NewPasswordRequest(BaseModel):
    model_config = _CAMEL

    password: str = Field(min_length=1, max_length=1024, repr=False)


class RecoveryStartRequest(BaseModel):
    model_config = _CAMEL

    email: EmailStr = Field(max_length=254)


class RecoveryTokenRequest(BaseModel):
    model_config = _CAMEL

    token: str = Field(min_length=8, max_length=512, repr=False)


class OktaStartRequest(BaseModel):
    """okta_js transport: the email the browser is about to sign in with."""

    model_config = _CAMEL

    email: EmailStr = Field(max_length=254)


class OktaStartResponse(BaseModel):
    """`staff`: go to redirect_to. `idx`: drive Okta in the browser, echo `state` to complete.

    `not_found`: no active account has this email (explicit enumeration mode only).
    """

    model_config = _CAMEL

    step: Literal["staff", "idx", "not_found"]
    redirect_to: str | None = None
    state: str | None = None


class OktaCompleteRequest(BaseModel):
    """okta_js transport: the interaction code and PKCE verifier from the browser."""

    model_config = _CAMEL

    state: str = Field(min_length=1, max_length=256)
    interaction_code: str = Field(min_length=1, max_length=2048, repr=False)
    code_verifier: str = Field(min_length=43, max_length=128, repr=False)


class OktaRecoveryFinishRequest(BaseModel):
    """okta_js password recovery: closes the reset. `state` is the one /start returned for this
    attempt; without it any later password change on the account could be claimed by whoever
    started a reset for that address."""

    model_config = _CAMEL

    state: str = Field(min_length=1, max_length=256)


class SigninStepResponse(BaseModel):
    """Every /auth/signin/* call answers with the next step.

    Expected outcomes (wrong password, wrong code) are 200s with `error` set,
    so the screen can show the inline message from the designs.
    """

    model_config = _CAMEL

    step: SigninStep
    masked_email: str | None = None
    # The full email, only with activation_signin: the invitation's login screen
    # shows it in the email field. Every other step sends masked_email only.
    email: str | None = None
    error: SigninError | None = None
    # Wrong-code attempts used so far and allowed in total ("Attempt 2 of 3").
    attempt: int | None = None
    max_attempts: int | None = None
    retry_after_seconds: int | None = None
    reference: str | None = None
    redirect_to: str | None = None
    # Passkeys: whether the account has one (3.1 "Use a passkey instead"),
    # and WebAuthn options for navigator.credentials.get/create (3.3, 2.7).
    has_passkey: bool | None = None
    passkey_options: dict[str, Any] | None = None
    # 3.11: the customer said they can't use their passkey; the password screen says a new
    # one can be set up after the code.
    lost_passkey: bool | None = None
    # Activation: names for the screen copy ("your Customer Co. account").
    customer_name: str | None = None
    # Password policy rules that failed (2.8, 3.8).
    failed_rules: list[str] | None = None
    # With password_rejected: the identity provider's own text for the rejection.
    error_message: str | None = Field(default=None, max_length=200)


class ErrorDetail(BaseModel):
    """Body of the standard unhandled-error response (ADR-0005, AC2).

    `reference` is the request correlation ID — quote it to support to find the matching log lines.
    Emitted by `mckesson_logging.error_envelope`; keep the two in sync.
    """

    code: str
    message: str
    reference: str


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


class TenantRef(BaseModel):
    """An internal tenant a staff member belongs to (bff-internal /api/access and /me/access)."""

    code: str
    name: str


class StaffAccess(BaseModel):
    """bff-internal ``GET /api/access``: which staff screen applies and the tenants in scope.

    bff-internal builds this response without importing this package (it ships without it), so
    ``apps/mckesson-onboard-bff-internal/tests`` validates the live response against this model:
    that is what keeps the two, and the Zod ``StaffAccessSchema``, from drifting. ``is_super`` is
    for display only; the services enforce visibility with ``mckesson_db.access.tenant_scope``.
    """

    status: str
    roles: list[str]
    groups: list[str]
    permissions: list[str]
    name: str
    email: str
    tenants: list[TenantRef]
    is_super: bool
    # The role whose dashboard the person works in (the one they chose and still hold, else their
    # highest-priority role); None for someone with no dashboard role.
    current_role: str | None = None


class LegalDocumentSlugEnum(StrEnum):
    """The legal documents the portal shows on its own pages (/legal/<slug>)."""

    terms_of_use = "terms-of-use"
    privacy_notice = "privacy-notice"
    do_not_sell = "do-not-sell"


class LegalSection(BaseModel):
    """One section of a legal document: an optional heading over sanitised HTML.

    `html` holds only p, br, strong, b, em, i, u, a (href), ul, ol, li and tables.
    """

    model_config = _CAMEL

    heading: str | None = None
    html: str


class LegalDocument(BaseModel):
    """GET /legal/{slug}: a legal document's text, from the configured content source.

    Mirrors `LegalDocumentSchema` in @mckesson/api-types. `last_updated` is the date as
    published ("May 12, 2023"), or null when the source has none. `embed_url` is set
    when the document is a page to embed (e.g. OneTrust's Do Not Sell request form)
    rather than text; `sections` is then usually empty.
    """

    model_config = _CAMEL

    slug: LegalDocumentSlugEnum
    title: str
    last_updated: str | None = None
    sections: list[LegalSection]
    embed_url: str | None = None


# ---------------------------------------------------------------------------
# Staff (internal) roles: the Command Center dashboards (bff-internal)
# ---------------------------------------------------------------------------


class StaffRole(StrEnum):
    """A McKesson staff role in the internal app. Mirrors `StaffRoleEnum` in @mckesson/api-types.

    The value is the role's name in the portal's own tables (`onboard.auth_group.group_name`,
    seeded by the permission matrix: migrations 0011 and CCD_0001, `mckesson_db.permission_matrix`).
    An administrator gives a staff member their roles there; nothing comes from Okta groups.
    Show `STAFF_ROLE_LABELS` to people, never the key.
    """

    onboarding_team_lead = "onboarding.team_lead"
    onboarding_specialist = "onboarding.specialist"
    bd_sales_ae = "bd.sales_ae"
    credit_specialist = "credit.specialist"
    gpo_specialist = "gpo.specialist"
    mdm_specialist = "mdm.specialist"
    admin = "portal.admin"


STAFF_ROLE_LABELS: dict[StaffRole, str] = {
    StaffRole.onboarding_team_lead: "Onboarding Team Lead",
    StaffRole.onboarding_specialist: "Onboarding Specialist",
    StaffRole.bd_sales_ae: "Sales / Account Manager",
    StaffRole.credit_specialist: "Credit / Underwriting Specialist",
    StaffRole.gpo_specialist: "GPO Specialist",
    StaffRole.mdm_specialist: "MDM Specialist",
    StaffRole.admin: "Portal administrator",
}

# A staff member may hold several roles. The first of theirs in this order is the one whose
# Command Center dashboard they land on, so the order is a priority: a Team Lead who is also a
# Specialist lands on the Team Lead dashboard.
STAFF_ROLE_ORDER: tuple[StaffRole, ...] = tuple(StaffRole)


# ── Command Center: the per-role work queue (bff-internal GET /api/queue) ──────────────────────
# Mirrors packages/js/api-types/src/schemas/queue.ts. The BFF decides which cases a role sees and
# what each case's next action is; the web app summarises and filters what it is given, so every
# number on the dashboard comes from the rows it leads to.

QUEUE_STAFF_ROLES: tuple[StaffRole, ...] = tuple(
    r for r in STAFF_ROLE_ORDER if r != StaffRole.admin
)
"""Roles with a My Queue dashboard. Admin manages roles in its own interface (not built yet)."""


class CaseStatus(StrEnum):
    # Released by Sales ("Start onboarding") the case is `in_progress`: the workflow invites the
    # customer at once, so there is no "not started" status between the two (WF v2, Step 1-2).
    ready_for_review = "ready_for_review"
    in_progress = "in_progress"
    waiting_on_customer = "waiting_on_customer"
    with_credit = "with_credit"
    credit_info_requested = "credit_info_requested"
    with_gpo = "with_gpo"
    with_mdm = "with_mdm"
    returned = "returned"
    complete = "complete"
    declined = "declined"


class CaseHealth(StrEnum):
    """Whether a case is on pace for its go-live date (the dashboard's "Status")."""

    on_track = "on_track"
    at_risk = "at_risk"
    overdue = "overdue"


class CasePriority(StrEnum):
    high = "high"
    standard = "standard"


class WorkFunction(StrEnum):
    """A team a case can wait on or be blocked by."""

    customer = "customer"
    onboarding = "onboarding"
    sales = "sales"
    credit = "credit"
    gpo = "gpo"
    mdm = "mdm"
    tech = "tech"


class WaitingOnParty(StrEnum):
    customer = "customer"
    mckesson = "mckesson"
    nobody = "nobody"


class FunctionProgressState(StrEnum):
    ok = "ok"
    at_risk = "at_risk"
    blocked = "blocked"


class PacketStatus(StrEnum):
    not_sent = "not_sent"
    sent = "sent"
    received = "received"
    completed = "completed"


class CaseOutcome(StrEnum):
    completed = "completed"
    declined = "declined"
    # Ended by a person (the workflow's `command_center.onboarding.cancelled`, reason
    # `terminated_by_person`): Sales cancelled it at review, or Onboarding terminated it.
    cancelled = "cancelled"


class CaseAction(StrEnum):
    """A dashboard action the caller may take on a case now."""

    assign_owner = "assign_owner"  # Onboarding Team Lead
    release = "release"  # Sales / Account Manager: "Start onboarding"


class QueueTab(StrEnum):
    my_queue = "my_queue"
    all_onboarding = "all_onboarding"
    archived = "archived"
    team_overview = "team_overview"
    incoming = "incoming"
    credit_queue = "credit_queue"
    gpo_queue = "gpo_queue"
    start_onboarding = "start_onboarding"
    pending = "pending"
    mdm_queue = "mdm_queue"


class QueueStaffMember(BaseModel):
    """A staff member as the queue shows them (`open_cases`: Team Lead's assignee list only)."""

    model_config = _CAMEL

    id: str
    name: str
    open_cases: int | None = None


class CaseBlocker(BaseModel):
    model_config = _CAMEL

    team: WorkFunction
    text: str


class CaseStage(BaseModel):
    """Where a case stands for the caller's function (Credit, GPO or MDM), with help text."""

    model_config = _CAMEL

    key: str
    label: str
    description: str


class FunctionProgress(BaseModel):
    model_config = _CAMEL

    function: WorkFunction
    percent: int = Field(ge=0, le=100)
    state: FunctionProgressState


class ManufacturerPacket(BaseModel):
    model_config = _CAMEL

    manufacturer: str
    status: PacketStatus


class DataPackage(BaseModel):
    """What Onboarding handed to MDM."""

    model_config = _CAMEL

    fields: int
    documents_received: int
    documents_total: int


class WaitingOn(BaseModel):
    """Is the case waiting on the customer or on a McKesson team (and which)?"""

    model_config = _CAMEL

    party: WaitingOnParty
    team: WorkFunction | None = None
    label: str


class NextAction(BaseModel):
    """What happens next on a case, and who owns it (`mine` when that is the caller)."""

    model_config = _CAMEL

    label: str
    owner_label: str
    mine: bool


class QueueCase(BaseModel):
    """One case as a role's queue shows it."""

    model_config = _CAMEL

    id: str
    case_number: str
    practice: str
    specialty: str
    priority: CasePriority
    estimated_value: float
    owner: QueueStaffMember | None = None
    owner_is_me: bool = False
    reassigned: bool = False
    # The sales rep's name; null when the case system does not know the rep.
    sales_rep: str | None = None
    status: CaseStatus
    health: CaseHealth
    sla_paused: bool = False
    # Null until the case has a go-live date.
    go_live_date: date | None = None
    # When the case's next action is due; null when nothing on the case is dated.
    next_action_date: date | None = None
    days_in_queue: int
    progress: int = Field(ge=0, le=100)
    function_progress: list[FunctionProgress]
    blocker: CaseBlocker | None = None
    stalled: bool = False
    open_issue_count: int = 0
    overdue_issue: bool = False
    other_issues: list[str] = Field(default_factory=list)
    waiting_on: WaitingOn
    next_action: NextAction
    stage: CaseStage | None = None
    packets: list[ManufacturerPacket] = Field(default_factory=list)
    release_issue_count: int = 0
    data_package: DataPackage | None = None
    outcome: CaseOutcome | None = None
    closed_on: date | None = None
    actions: list[CaseAction] = Field(default_factory=list)
    # Who this case may be assigned to (ids from the queue's `assignees`), decided by the
    # server: empty unless the caller may assign its owner.
    assignee_ids: list[str] = Field(default_factory=list)


class IncomingPractice(BaseModel):
    """A practice created in Salesforce that has not reached a specialist yet (Team Lead)."""

    model_config = _CAMEL

    id: str
    practice: str
    owner_name: str | None = None
    size: str
    expected_arrival: date
    sales_rep: str
    priority: CasePriority
    estimated_value: float


class QueueTabView(BaseModel):
    """A tab of the role's queue and the cases (or, for Incoming, practices) in it."""

    model_config = _CAMEL

    id: QueueTab
    case_ids: list[str]


class QueueSourceStatus(BaseModel):
    """How fresh the case data is (Salesforce sync)."""

    model_config = _CAMEL

    stale: bool = False
    last_synced_at: datetime | None = None


class RoleQueueResponse(BaseModel):
    """GET /api/queue?role=: the caller's queue for one of the roles they hold."""

    model_config = _CAMEL

    role: StaffRole
    me: QueueStaffMember
    generated_at: datetime
    tabs: list[QueueTabView]
    cases: list[QueueCase]
    incoming: list[IncomingPractice] = Field(default_factory=list)
    assignees: list[QueueStaffMember] = Field(default_factory=list)
    # Credit only: cases Credit declined in the last 30 days (they leave the queue).
    declined_recently: int = 0
    source: QueueSourceStatus


class AssignCaseRequest(BaseModel):
    model_config = _CAMEL

    owner_id: str = Field(min_length=1, max_length=64)


class CaseActionResult(BaseModel):
    model_config = _CAMEL

    case_id: str
    # Set by assign and release: the case's owner after the change (None = no owner).
    owner_id: str | None = None


class StaffNotification(BaseModel):
    model_config = _CAMEL

    id: str
    case_id: str
    text: str
    created_at: datetime
    read: bool
    action_label: str


class StaffNotificationsResponse(BaseModel):
    """GET /api/notifications?role=: the newest notifications for the caller's role."""

    model_config = _CAMEL

    items: list[StaffNotification]
    unread: int


class StaffViewRequest(BaseModel):
    """PUT /api/me/view: work in this role (one the caller holds)."""

    model_config = _CAMEL

    role: StaffRole


class StaffViewResponse(BaseModel):
    """The role the caller now works in. The server keeps it with the session."""

    model_config = _CAMEL

    role: StaffRole


class MarkNotificationsReadRequest(BaseModel):
    model_config = _CAMEL

    ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(max_length=100)


# ---------------------------------------------------------------------------
# Command Center Case Details (bff-internal GET /api/cases/{case_id})
# ---------------------------------------------------------------------------
# One case as the role it is opened in sees it. The BFF decides what that role may see: a part
# the role does not get is left out (an empty list, or null), never sent and hidden.


class CaseTone(StrEnum):
    """The colour family of a status: the web app's pill tones."""

    blue = "blue"
    amber = "amber"
    red = "red"
    teal = "teal"
    gray = "gray"


class CaseProgressTone(StrEnum):
    default = "default"
    amber = "amber"  # at risk, and the viewer has to act
    red = "red"  # overdue, and the viewer has to act


class CaseNoticeTone(StrEnum):
    info = "info"
    warning = "warning"
    error = "error"
    success = "success"


class AttentionKind(StrEnum):
    issue = "issue"  # an open exception inside its time limit
    overdue_issue = "overdue_issue"  # an open exception past its limit
    waiting_on_customer = "waiting_on_customer"
    customer_access = "customer_access"  # invitation or account problem
    unassigned = "unassigned"
    action = "action"  # the viewer's own next piece of work
    declined = "declined"
    waiting_on_team = "waiting_on_team"


class HandoffStepState(StrEnum):
    done = "done"
    current = "current"  # the next milestone
    todo = "todo"
    blocked = "blocked"


class HandoffStatus(StrEnum):
    not_started = "not_started"
    in_progress = "in_progress"
    complete = "complete"
    blocked = "blocked"
    declined = "declined"


class CustomerAccessState(StrEnum):
    """A customer contact's portal access (Okta invitation and account), as one state."""

    active = "active"
    invited = "invited"
    not_invited = "not_invited"
    invitation_expired = "invitation_expired"
    locked = "locked"
    provisioning_failed = "provisioning_failed"
    signer_only = "signer_only"  # signs documents, has no portal account


class CaseNotice(BaseModel):
    """A banner above the page: read-only, closed, credit declined."""

    model_config = _CAMEL

    tone: CaseNoticeTone
    title: str
    body: str


class CaseNextStep(BaseModel):
    """What the viewer should do next. Sent only when the next action is theirs."""

    model_config = _CAMEL

    title: str
    text: str | None = None
    # The step is a task of the viewer's: the page links it to the Tasks page.
    has_task: bool = False


class CaseWaiting(BaseModel):
    """Who holds the case now, for how long and why."""

    model_config = _CAMEL

    party: WaitingOnParty
    title: str
    days: int
    # Customer side: documents and answers the customer still owes.
    items: int = 0
    sla_paused: bool = False
    reason: str | None = None


class CaseAttentionItem(BaseModel):
    model_config = _CAMEL

    id: str
    kind: AttentionKind
    tone: CaseTone
    title: str
    detail: str | None = None
    # The item the viewer's next step is about.
    next: bool = False
    # A task of the case answers it: the page links the item to the Tasks page.
    has_task: bool = False


class CaseFunctionProgress(BaseModel):
    """Progress of one function, coloured for the viewer: a risk shows only to the people who
    have to act on it (the Team Lead sees all)."""

    model_config = _CAMEL

    function: WorkFunction
    label: str
    percent: int = Field(ge=0, le=100)
    tone: CaseProgressTone = CaseProgressTone.default
    note: str | None = None


class HandoffStep(BaseModel):
    model_config = _CAMEL

    label: str
    state: HandoffStepState
    note: str | None = None


class HandoffCard(BaseModel):
    """The milestones a function needs before the case reaches it."""

    model_config = _CAMEL

    function: WorkFunction
    title: str
    status: HandoffStatus
    done: int
    total: int
    steps: list[HandoffStep]


class CaseContact(BaseModel):
    """A person on the customer's side. `email` and `phone` are how staff reach them (the Email
    and Call buttons); they are sent only to the roles that see the customer's people, and are
    never logged."""

    model_config = _CAMEL

    id: str
    name: str
    title: str | None = None
    primary: bool = False
    access: CustomerAccessState
    access_detail: str | None = None
    last_activity: str | None = None
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)


class CaseDates(BaseModel):
    model_config = _CAMEL

    created_on: date
    days_with_team: int
    sla_note: str
    last_updated_at: datetime | None = None
    last_updated_by: str | None = None


class CaseRecordLink(BaseModel):
    """A record in the system of record (Salesforce). `value` null: not created yet; `url` null:
    no link to open."""

    model_config = _CAMEL

    label: str
    value: str | None = None
    url: str | None = None


class CaseActivityEntry(BaseModel):
    model_config = _CAMEL

    id: str
    at: datetime
    actor: str
    text: str


class ReleaseCheck(StrEnum):
    """How a field of the opportunity compares with what the lookups found."""

    match = "match"
    differs = "differs"
    resolved = "resolved"
    overridden = "overridden"


class ReleaseField(BaseModel):
    model_config = _CAMEL

    label: str
    opportunity: str
    external: str
    # Where the other value came from ("LexisNexis", "NPI registry").
    source: str
    check: ReleaseCheck


class ReleaseIssue(BaseModel):
    """A difference Sales should look at before releasing. It does not stop a release."""

    model_config = _CAMEL

    id: str
    field: str
    text: str
    opportunity: str
    external: str
    source: str
    # Set once settled: `resolved` (one value chosen) or `overridden` (kept, with a reason).
    settled: ReleaseCheck | None = None
    note: str | None = None


class ReleaseConfigItem(BaseModel):
    """One onboarding setting the system preset from the opportunity."""

    model_config = _CAMEL

    key: str
    label: str
    value: str
    options: list[str]


class CaseReleaseReview(BaseModel):
    """Case Details "Review & release" (Sales): the opportunity beside the lookups' data, the
    differences to look at and the onboarding configuration."""

    model_config = _CAMEL

    fields: list[ReleaseField] = Field(default_factory=list)
    issues: list[ReleaseIssue] = Field(default_factory=list)
    config: list[ReleaseConfigItem] = Field(default_factory=list)
    open_issues: int = 0
    # The viewer may settle a difference and change the configuration.
    can_edit: bool = False
    # Who the invitation goes to on release.
    contact: str | None = None


class ReleaseIssueAction(StrEnum):
    resolve = "resolve"
    override = "override"


class ReleaseValueSource(StrEnum):
    opportunity = "opportunity"
    external = "external"


class SettleReleaseIssueRequest(BaseModel):
    """POST /api/cases/{case_id}/release-review/issues/{issue_id}. Resolve: the value to use
    (a note optional). Override: the opportunity's value stays, with a reason."""

    model_config = _CAMEL

    action: ReleaseIssueAction
    use: ReleaseValueSource | None = None
    note: str | None = Field(default=None, max_length=1000)


class ChangeReleaseConfigRequest(BaseModel):
    """POST /api/cases/{case_id}/release-review/config/{key}."""

    model_config = _CAMEL

    value: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=1000)


class CaseDetailResponse(BaseModel):
    """GET /api/cases/{case_id}?role=: one case, for the role it is opened in."""

    model_config = _CAMEL

    role: StaffRole
    me: QueueStaffMember
    generated_at: datetime
    case: QueueCase
    # Closed, or not the viewer's to work on: nothing on the page can be changed.
    read_only: bool = False
    notices: list[CaseNotice] = Field(default_factory=list)
    next_step: CaseNextStep | None = None
    waiting: CaseWaiting
    attention: list[CaseAttentionItem] = Field(default_factory=list)
    function_progress: list[CaseFunctionProgress]
    handoff: list[HandoffCard] = Field(default_factory=list)
    # Null: this role does not see the customer's people.
    contacts: list[CaseContact] | None = None
    dates: CaseDates
    records: list[CaseRecordLink] = Field(default_factory=list)
    # The newest entries only; the full history is the Activity page.
    recent_activity: list[CaseActivityEntry] = Field(default_factory=list)
    # Open tasks the role sees on the Tasks page (its navigation count). Null: no Tasks page.
    open_tasks: int | None = None
    # Sales, on a case waiting for its release: what to review first. Null for everyone else.
    release_review: CaseReleaseReview | None = None
    source: QueueSourceStatus


# ── Case Details: tasks ───────────────────────────────────────────────────────────────────────


class TaskStatus(StrEnum):
    """A task's status, as the workflow engine keeps it (`workflow.task.status`)."""

    open = "open"
    in_progress = "in_progress"
    done = "done"
    cancelled = "cancelled"


class CaseTaskAnswer(BaseModel):
    """One answer a person may give a task (the engine's `answer_options`)."""

    model_config = _CAMEL

    status: str
    label: str
    # The answer needs a text giving the reason.
    requires_note: bool = False
    # Data fields to type in with this answer (e.g. the corrected legal name).
    ask_values: list[str] = Field(default_factory=list)
    # The person picks the Onboarding Specialist who owns the case.
    ask_owner: bool = False
    # The answer ends the onboarding (cancel, terminate): it cannot be undone.
    ends_case: bool = False


class CaseTask(BaseModel):
    model_config = _CAMEL

    id: str
    title: str
    # The workflow step, e.g. "Step 1".
    step: str | None = None
    # Who the task is for: the team as people know it ("Sales", "Onboarding Team Lead",
    # "Customer"), never the role key.
    team: str
    status: TaskStatus
    # What is not decided about the task yet (the workflow's open items).
    open_question: str | None = None
    note: str | None = None
    answers: list[CaseTaskAnswer] = Field(default_factory=list)
    # What the viewer may do with it now.
    can_answer: bool = False
    # Done: how and by whom.
    outcome: str | None = None
    completed_by: str | None = None
    completed_at: datetime | None = None


class CaseTasksResponse(BaseModel):
    """GET /api/cases/{case_id}/tasks?role=: the tasks of one case the role sees."""

    model_config = _CAMEL

    role: StaffRole
    read_only: bool = False
    # The function a function role is shown (its tasks only); null: every team's.
    function: WorkFunction | None = None
    open: list[CaseTask] = Field(default_factory=list)
    completed: list[CaseTask] = Field(default_factory=list)
    # The Onboarding Specialists a task or the case may go to, with their open cases.
    assignees: list[QueueStaffMember] = Field(default_factory=list)


TaskValueKey = Annotated[str, StringConstraints(min_length=1, max_length=60)]
TaskValue = Annotated[str, StringConstraints(max_length=500)]


class AnswerTaskRequest(BaseModel):
    """POST /api/cases/{case_id}/tasks/{task_id}/answer: what the engine's approve takes."""

    model_config = _CAMEL

    answer: str = Field(min_length=1, max_length=60)
    note: str | None = Field(default=None, max_length=1000)
    values: dict[TaskValueKey, TaskValue] = Field(default_factory=dict, max_length=20)
    owner_id: str | None = Field(default=None, min_length=1, max_length=64)


# ── Case Details: the Credit, GPO and MDM views ───────────────────────────────────────────────


# ── Case Details: Documents (step 4 of the workflow) ─────────────────────────────────────────────


# ── Case Details: Activity ───────────────────────────────────────────────────────────────────────


# ── Case Details: Data verification ──────────────────────────────────────────────────────────────
