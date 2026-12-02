"""B1.6 onboarding save / submit / status endpoints.

Wires the B1.5 state machine and the activation simulator into HTTP
routes. Three operations:

POST /onboarding/save        persist draft fields/documents and (if the
                             body's `step` is the next forward step)
                             advance the state machine.
POST /onboarding/submit      finalize: walk forward to `submitted` if
                             the session isn't there yet, mint a
                             submission_id, return URLs the UI uses to
                             redirect (Execution Hub) and poll (status).
GET  /onboarding/{id}/status read-only view of the simulated activation
                             timeline. `id` is the submission_id minted
                             by /submit.

In-memory session store ownership: 404 (not 403) on cross-user access,
matching `routes/documents.py`. The `id` in the URL is opaque to a
probing user — collapsing "no session" and "someone else's session"
into the same response prevents enumeration.
"""

from __future__ import annotations

import asyncio
import os
import time
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlencode, urlparse

import structlog
from app import debug_controls
from app.access import is_internal, require_customer_access, require_internal
from app.auth import CurrentUser, is_demo_mode
from app.data import customer_repo
from app.email.acs_client import AcsSendOutcome, send_invite_email
from app.limiter import limiter
from app.llm.tools import extract_tool_calls
from app.logging import get_logger
from app.rules.confidence import confidence_to_float
from app.workflow import activation, state_machine
from app.workflow.state_machine import (
    FORWARD_ORDER,
    IdempotencyError,
    InvalidTransitionError,
    OnboardingStep,
)
from app.workflows.engine import EngineResult, resolve_for_fields, sanitize_fields_for_llm
from app.workflows.registry import load_workflow
from app.workflows.runtime import WorkflowContext, evaluate_exception_via_loop
from authz_core import get_caller, requires, requires_any
from fastapi import APIRouter, Body, HTTPException, Path, Request, Response
from fastapi.openapi.models import Example
from onboard_logging import AccessDenied
from shared_api.schemas import (
    ActivationOverride,
    ClassificationConfidence,
    DemoFailureMode,
    ExceptionResolution,
    InternalActionRequest,
    InternalActionType,
    OnboardingStatusResponse,
    RequestClarificationResolution,
    SaveRequest,
    SaveResponse,
    SubmitRequest,
    SubmitResponse,
    SuggestNextStepsResolution,
)

log = get_logger(__name__)

router = APIRouter()

# Per-value byte caps applied to SaveRequest.data inside _persist_data.
# The dict-level scalar union and entry count are Pydantic-enforced;
# field-name length and per-string-value length are route-enforced
# because Pydantic v2 doesn't natively constrain dict keys or values.
_MAX_KEY_LENGTH = 64  # field name length; 64 covers any realistic Markdown field id
_MAX_STRING_VALUE_LENGTH = 4096  # generous for any contact/address/legal text

# F1.9's Execution Hub route. Hardcoded because the API server doesn't
# import frontend route constants — the PoC keeps the link relative so
# the same response works for both deployed and local web origins.
_EXECUTION_HUB_PATH = "/onboarding/execution-hub"

# PoC ONLY — absolute origin for the customer-experience link embedded
# in the invite email. Local default matches Vite's dev server; deployed
# stacks set WEB_APP_URL to the SWA hostname via Pulumi.
_DEFAULT_WEB_APP_URL = "http://localhost:5173"


@lru_cache(maxsize=1)
def _resolve_web_app_url() -> str:
    """Return a validated origin to embed in the invite email link.

    WEB_APP_URL flows in from operator-controlled env (Pulumi or local
    .env). Validate before splicing it into outbound email content: any
    non-http(s) scheme or missing netloc gets replaced with the default
    and logged as a warning. Mitigates a misconfigured or compromised
    env producing a `javascript:` or attacker-domain link.

    Cached because the env is set at process start and doesn't change
    at runtime. Tests that monkeypatch WEB_APP_URL must call
    `_resolve_web_app_url.cache_clear()` (the autouse conftest fixture
    handles this).
    """
    raw = os.environ.get("WEB_APP_URL", _DEFAULT_WEB_APP_URL).strip().rstrip("/")
    if not raw:
        return _DEFAULT_WEB_APP_URL
    try:
        parsed = urlparse(raw)
    except ValueError:
        log.warning("web_app_url_invalid", value=raw, reason="urlparse_failed")
        return _DEFAULT_WEB_APP_URL
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        log.warning(
            "web_app_url_invalid",
            value=raw,
            reason="scheme_or_netloc_unacceptable",
            scheme=parsed.scheme,
        )
        return _DEFAULT_WEB_APP_URL
    return raw


# DEMO_MODE auth posture: under DEMO_MODE the deployed env is an
# "audience playground" — multiple Supabase-authed reviewers should be
# able to drive the seeded fixtures without coordinating who owns
# which session record. /save and /submit coerce every state-machine
# ownership call to this constant so any authed user transparently
# lands on the same shared session. Outside DEMO_MODE the route stays
# strictly user-scoped (the cross-user 404-not-403 contract). Logs
# and contextvars keep the real `user.user_id` for traceability —
# coercion only affects the state-machine ownership lookup.
#
# Kept in lockstep with `apps/bff-customer/src/app/data/seed_sessions.json`,
# which seeds every demo session under this same user_id so the
# fixtures are reachable through the coerced path.
_DEMO_USER_ID = "user-demo"


def _effective_user_id(real_user_id: str) -> str:
    """Return the state-machine ownership key for the current request.

    Coerces to `_DEMO_USER_ID` under DEMO_MODE; otherwise returns the
    real authed user_id. Audit-log fields and structured logs should
    continue to use the *real* `user.user_id` so traces still show
    the actual signed-in user.
    """
    return _DEMO_USER_ID if is_demo_mode() else real_user_id


# Examples target the demo seed's per-customer step so a copy-paste run
# from Swagger UI works without first walking the session forward. The
# three pre-submit fixtures span three archetypes:
#   patel       → review step,    independent_pharmacy
#   midwest     → documents step, healthcare_network
#   riverside   → verify step,    ltc_facility
# See `apps/bff-customer/src/app/data/seed_sessions.json`.
#
# `data` keys MUST match the workflow definition's field names
# (snake_case — see `apps/bff-customer/src/app/workflows/definitions/verify_customer_data.md`).
# The route persists keys verbatim into the field bag, and the engine
# validates against snake_case; camelCase keys are stored but silently
# bypass validation rules. The other top-level request fields go
# through Pydantic's camelCase alias generator as usual.
_SAVE_REQUEST_EXAMPLES: dict[str, Example] = {
    "patel_review_step": Example(
        summary="Patel @ review (independent_pharmacy): persist verify fields",
        value={
            "customerId": "cust-patel-ophthalmology",
            "step": "review",
            "data": {
                "legal_name": "Patel Retina Specialists, LLC",
                "tax_id": "12-3456789",
            },
            "documents": None,
        },
    ),
    "midwest_documents_step": Example(
        summary="Midwest @ documents (healthcare_network): attach upload ID",
        value={
            "customerId": "cust-midwest-health-alliance",
            "step": "documents",
            "data": {},
            "documents": ["9f2a1b3c-7d4e-4f02-a8b1-1234567890ab"],
        },
    ),
    "riverside_verify_step": Example(
        summary="Riverside @ verify (ltc_facility): partial save, single LLM resolution",
        value={
            "customerId": "cust-riverside-care",
            "step": "verify",
            "data": {
                "legal_name": "Riverside Care, LLC",
                "tax_id": "12-3456789",
            },
            "documents": None,
        },
    ),
    "riverside_invalid_format": Example(
        summary="Riverside @ verify: bad tax_id triggers multi-type LLM fan-out",
        value={
            "customerId": "cust-riverside-care",
            "step": "verify",
            "data": {
                "legal_name": "Riverside Care, LLC",
                "tax_id": "123456789",
            },
            "documents": None,
        },
    ),
    "midwest_documents_with_fields": Example(
        summary="Midwest @ documents: persist data and attach upload in one call",
        value={
            "customerId": "cust-midwest-health-alliance",
            "step": "documents",
            "data": {
                "legal_name": "Midwest Health Alliance",
                "phone": "+13125550100",
            },
            "documents": ["9f2a1b3c-7d4e-4f02-a8b1-1234567890ab"],
        },
    ),
}

_SAVE_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "example": {
                    "customerId": "cust-patel-ophthalmology",
                    "currentStep": "review",
                    "updatedAt": "2026-05-05T12:00:00+00:00",
                    "confidenceScore": 0.7,
                    "exceptionResolutions": [
                        {
                            "kind": "suggest_next_steps",
                            "exceptionType": "missing_required_field",
                            "fields": ["npi", "dea", "state_license_number"],
                            "summary": (
                                "Independent pharmacy is missing compliance-critical "
                                "regulatory identifiers."
                            ),
                            "steps": [
                                "Obtain NPI from CMS NPPES.",
                                "Register with the DEA via Form 224.",
                                "Provide the state pharmacy license number.",
                            ],
                            "canDefer": False,
                        }
                    ],
                }
            }
        }
    },
    404: {"description": "Onboarding session not found (or owned by another user)"},
    409: {"description": "Session already submitted, or invalid step transition"},
    422: {
        "description": "Request body failed Pydantic validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "enum",
                            "loc": ["body", "step"],
                            "msg": (
                                "Input should be 'intake', 'verify', "
                                "'documents', 'review' or 'submitted'"
                            ),
                            "input": "complete",
                        }
                    ]
                }
            }
        },
    },
}

_SUBMIT_REQUEST_EXAMPLES: dict[str, Example] = {
    "patel_happy_path": Example(
        summary="Submit without forcing a demo failure",
        value={"customerId": "cust-patel-ophthalmology", "demoFailureMode": None},
    ),
    "force_compliance_hold": Example(
        summary="Demo: force compliance hold during activation",
        value={
            "customerId": "cust-patel-ophthalmology",
            "demoFailureMode": "compliance_hold",
        },
    ),
}

_SUBMIT_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "example": {
                    "submissionId": "sub-7f3a2c1d9a82",
                    "customerId": "cust-patel-ophthalmology",
                    "submittedAt": "2026-05-05T12:00:30+00:00",
                    "statusUrl": "/onboarding/sub-7f3a2c1d9a82/status",
                    "executionHubUrl": "/onboarding/execution-hub?submissionId=sub-7f3a2c1d9a82",
                }
            }
        }
    },
    404: {"description": "Onboarding session not found"},
    422: {
        "description": "Request body failed Pydantic validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "string_too_short",
                            "loc": ["body", "customerId"],
                            "msg": "String should have at least 1 character",
                            "input": "",
                            "ctx": {"min_length": 1},
                        }
                    ]
                }
            }
        },
    },
}

_PATEL_STATUS_PROVISIONING_EXAMPLE = {
    "submissionId": "sub-7f3a2c1d9a82",
    "customerId": "cust-patel-ophthalmology",
    "currentStage": "account_provisioning",
    "stages": [
        {"id": "queued", "label": "Queued", "status": "complete", "failureReason": None},
        {
            "id": "broker_checks",
            "label": "Broker checks",
            "status": "complete",
            "failureReason": None,
        },
        {
            "id": "compliance_review",
            "label": "Compliance review",
            "status": "complete",
            "failureReason": None,
        },
        {
            "id": "account_provisioning",
            "label": "Account provisioning",
            "status": "in_progress",
            "failureReason": None,
        },
        {"id": "activated", "label": "Activated", "status": "pending", "failureReason": None},
    ],
    "submittedAt": "2026-05-05T12:00:30+00:00",
    "completedAt": None,
    "demoFailureMode": None,
}

_PATEL_STATUS_HOLD_EXAMPLE = {
    "submissionId": "sub-7f3a2c1d9a82",
    "customerId": "cust-patel-ophthalmology",
    "currentStage": "compliance_review",
    "stages": [
        {"id": "queued", "label": "Queued", "status": "complete", "failureReason": None},
        {
            "id": "broker_checks",
            "label": "Broker checks",
            "status": "complete",
            "failureReason": None,
        },
        {
            "id": "compliance_review",
            "label": "Compliance review",
            "status": "blocked",
            "failureReason": "Compliance hold — manual review required",
        },
        {
            "id": "account_provisioning",
            "label": "Account provisioning",
            "status": "pending",
            "failureReason": None,
        },
        {"id": "activated", "label": "Activated", "status": "pending", "failureReason": None},
    ],
    "submittedAt": "2026-05-05T12:00:30+00:00",
    "completedAt": None,
    "demoFailureMode": "compliance_hold",
}

_STATUS_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "in_progress": {
                        "summary": "Mid-activation — provisioning in progress",
                        "value": _PATEL_STATUS_PROVISIONING_EXAMPLE,
                    },
                    "compliance_hold": {
                        "summary": "Demo failure mode — blocked at compliance review",
                        "value": _PATEL_STATUS_HOLD_EXAMPLE,
                    },
                }
            }
        }
    },
    404: {"description": "Submission not found"},
    422: {
        "description": "submission_id failed path validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "string_too_long",
                            "loc": ["path", "submission_id"],
                            "msg": "String should have at most 64 characters",
                            "input": "S" * 65,
                            "ctx": {"max_length": 64},
                        }
                    ]
                }
            }
        },
    },
}

_ACTION_REQUEST_EXAMPLES: dict[str, Example] = {
    "approve": Example(
        summary="Approve a submission outright",
        value={"actionType": "approve", "note": "All checks clean."},
    ),
    "request_info": Example(
        summary="Bounce back to the customer asking for more info",
        value={
            "actionType": "request_info",
            "note": "Please re-upload the DEA certificate — image is unreadable.",
        },
    ),
    "place_hold": Example(
        summary="Place a manual compliance hold",
        value={
            "actionType": "place_hold",
            "note": "Holding pending state-board confirmation of the active license.",
        },
    ),
    "override_warning": Example(
        summary="Override a specific verification warning",
        value={
            "actionType": "override_warning",
            "verificationId": "verif-patel-hin-missing",
            "note": "HIN not required for this customer's archetype.",
        },
    ),
}

_ACTION_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "example": _PATEL_STATUS_PROVISIONING_EXAMPLE,
            }
        }
    },
    404: {"description": "Submission not found"},
    409: {"description": "Action conflicts with prior idempotent action"},
    422: {
        "description": "Request body failed discriminated-union validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "missing",
                            "loc": ["body", "request_info", "note"],
                            "msg": "Field required",
                            "input": {"actionType": "request_info"},
                        }
                    ]
                }
            }
        },
    },
}


@router.post(
    "/onboarding/save",
    response_model=SaveResponse,
    responses=_SAVE_RESPONSES,
)
@requires("wizard.access")
@limiter.limit("30/minute")  # type: ignore[untyped-decorator]
async def save_onboarding(
    request: Request,
    response: Response,
    user: CurrentUser,
    body: SaveRequest = Body(openapi_examples=_SAVE_REQUEST_EXAMPLES),
) -> SaveResponse:
    await require_customer_access(body.customer_id, user)
    owner_id = _effective_user_id(user.user_id)
    try:
        record = state_machine.get_or_create(body.customer_id, owner_id)
    except PermissionError:
        # Another user owns this customer_id. Surface as 404 (same as a
        # never-created session) so the response can't be used to
        # enumerate other users' onboardings. Under DEMO_MODE the
        # owner_id is coerced to a shared sentinel so this branch is
        # effectively unreachable for fixture customers.
        raise HTTPException(status_code=404, detail="Onboarding session not found") from None

    if record.current_step == OnboardingStep.submitted:
        # Once submitted, the session is read-only via /status. /save
        # would otherwise let a caller mutate fields after the
        # submission_id was minted.
        raise HTTPException(
            status_code=409,
            detail="Onboarding session is already submitted; cannot save further drafts.",
        )

    # body.step is already typed as OnboardingStep by Pydantic; an
    # unknown value would have produced a 422 before reaching here.

    if body.step != record.current_step:
        requested_idx = FORWARD_ORDER.index(body.step)
        current_idx = FORWARD_ORDER.index(record.current_step)
        if requested_idx > current_idx:
            # Forward transition — enforce the one-step-at-a-time rule.
            try:
                record = state_machine.advance(body.customer_id, owner_id, body.step)
            except InvalidTransitionError as exc:
                log.info(
                    "onboarding_save_invalid_transition",
                    customer_id=body.customer_id,
                    user_id=user.user_id,
                    requested_step=body.step.value,
                    detail=str(exc),
                )
                raise HTTPException(
                    status_code=409,
                    detail="Invalid step transition for this onboarding session.",
                ) from exc
        # else: requested step is already behind current — data-only save, no advance.

    # TODO H1: enforce required requirements server-side before save/submit.
    # Currently the `required` flag in RequirementsConfigItem is client-enforced only
    # (disabled toggle in the UI). At H1, validate that all items where required=True
    # and archetype in applies_to_archetypes are present in body.data before advancing
    # state. Use load_requirements() from app.data.fixtures for the authoritative list.
    record = _persist_data(body.customer_id, owner_id, body.data, record)
    if body.documents:
        for upload_id in body.documents:
            record = state_machine.record_document(body.customer_id, owner_id, upload_id)

    confidence_score, engine_result = await _refresh_engine_confidence(body.customer_id, record)

    exception_resolutions: list[ExceptionResolution] = []
    # The LLM fanout is gated behind an explicit opt-in because its
    # `exception_resolutions` output is currently unused by the UI and
    # the fanout adds 3–10s per /save call. Callers that need the
    # resolutions (e.g. the future smart-suggestion surface) pass
    # `resolveExceptions: true` in the request body.
    if body.resolve_exceptions and engine_result is not None:
        exception_resolutions = await _resolve_exceptions_via_llm(
            body.customer_id, record, engine_result
        )

    log.info(
        "onboarding_save",
        customer_id=body.customer_id,
        user_id=user.user_id,
        step=body.step.value,
        field_count=len(body.data),
        document_count=len(body.documents) if body.documents else 0,
        llm_fanout_requested=body.resolve_exceptions,
        exception_resolution_count=len(exception_resolutions),
    )

    return SaveResponse(
        customer_id=record.customer_id,
        current_step=record.current_step,
        updated_at=record.updated_at.isoformat(),
        confidence_score=confidence_score,
        exception_resolutions=exception_resolutions,
    )


async def _refresh_engine_confidence(
    customer_id: str, record: state_machine._SessionRecord
) -> tuple[float | None, EngineResult | None]:
    """Run the rules engine over the session's accumulated fields and
    return both the float-mapped aggregate confidence and the full
    engine result (for downstream LLM exception resolution).

    Archetype precedence: session value first (set by /intake/classify
    once it persists to the session), falling back to the stored
    customer's archetype. Only when neither is known does the engine
    skip — the brand-new-customer-pre-classify case. Returns
    (None, None) in that skip path.

    The engine's output confidence is NOT written back to the session.
    `record.confidence` represents the *classifier's* reading (immutable
    once set), which `compute_confidence` uses as the ceiling input; the
    engine's per-call output is a transient view, not state. Writing
    back would compound caps across saves — once medium, always medium
    even if the user fixes the missing field on the next call.

    The full `EngineResult` is returned so `_resolve_exceptions_via_llm`
    can route `validation_exceptions` to Claude without re-running
    `resolve_for_fields`. Caller decides whether to invoke that path.
    """
    archetype = record.archetype
    if archetype is None:
        customer = await customer_repo.get(customer_id)
        if customer is not None:
            archetype = customer.archetype
    if archetype is None:
        return None, None
    classifier_confidence = (
        record.confidence if record.confidence is not None else ClassificationConfidence.high
    )
    engine_result = resolve_for_fields(
        archetype,
        record.fields,
        classifier_confidence=classifier_confidence,
    )
    score: float = confidence_to_float(engine_result.confidence)
    return score, engine_result


# verify_customer_data exposes these tool shapes (see app.llm.workflow_tools).
# Map the tool name returned by Claude to the response variant constructor.
# Unknown tool names are dropped with a warning — graceful degradation
# rather than a 500 mid-save.
_VERIFY_WORKFLOW_NAME = "verify_customer_data"
_LLM_RESOLUTION_FANOUT_CAP = 4  # at most 4 unique exception_types per save

# Caps mirror the Pydantic constraints on the resolution schemas in
# `shared_api.schemas`. Truncating at the boundary keeps a chatty Claude
# response from raising ValidationError mid-save; Pydantic remains the
# hard ceiling so a future change that bypasses these helpers still fails
# closed.
_LLM_SUMMARY_MAX = 1000
_LLM_QUESTION_MAX = 1000
_LLM_STEP_MAX = 500
_LLM_CANDIDATE_VALUE_MAX = 256
_LLM_LIST_ITEMS_MAX = 12


def _truncate_str(value: Any, max_len: int) -> str:
    text = str(value)
    return text if len(text) <= max_len else text[:max_len]


def _truncate_list(values: Any, max_items: int, item_max_len: int) -> list[str]:
    if not isinstance(values, list):
        return []
    return [_truncate_str(v, item_max_len) for v in values[:max_items]]


async def _resolve_exceptions_via_llm(
    customer_id: str,
    record: state_machine._SessionRecord,
    engine_result: EngineResult,
) -> list[ExceptionResolution]:
    """Fan out engine `validation_exceptions` to Claude, one call per
    unique `exception_type` (per the runtime contract — see
    `app.workflows.runtime.evaluate_exception` docstring).

    Empty result on the happy path, on a missing-archetype skip, or
    when the LLM fails. Per-type failures (one bad call) drop just
    that resolution; whole-block anthropic errors collapse to an empty
    list so /save stays demo-stable. Mirrors the graceful-degradation
    pattern in `routes/intake.py:181–209`.

    SECURITY: fields are routed through `engine.sanitize_fields_for_llm`
    before reaching `WorkflowContext` — see `engine.py:18–22` for the
    PII contract.
    """
    fields_by_type: dict[str, list[str]] = {}
    for exc in engine_result.validation_exceptions:
        bucket = fields_by_type.setdefault(exc.exception_type, [])
        if exc.field is not None and exc.field not in bucket:
            bucket.append(exc.field)
    if not fields_by_type:
        return []

    workflow_def = load_workflow(_VERIFY_WORKFLOW_NAME)
    context = WorkflowContext(
        fields=sanitize_fields_for_llm(record.fields),
        metadata={"archetype": engine_result.archetype.value},
    )

    semaphore = asyncio.Semaphore(_LLM_RESOLUTION_FANOUT_CAP)

    async def _one(exception_type: str) -> Any:
        async with semaphore:
            return await asyncio.to_thread(
                evaluate_exception_via_loop, context, exception_type, workflow_def
            )

    started = time.perf_counter()
    with structlog.contextvars.bound_contextvars(
        customer_id=customer_id, save_step=record.current_step.value
    ):
        # `return_exceptions=True` captures per-coroutine failures into
        # the results list (anthropic errors, KeyError on an unknown
        # exception_type, etc.) — gather itself never raises. The
        # per-result branch below converts each failure into a logged
        # drop, which is the graceful-degradation contract.
        results = await asyncio.gather(
            *(_one(t) for t in fields_by_type),
            return_exceptions=True,
        )

    resolutions: list[ExceptionResolution] = []
    partial_failures = 0
    for exception_type, result in zip(fields_by_type, results, strict=True):
        if isinstance(result, BaseException):
            partial_failures += 1
            log.warning(
                "onboarding_save_llm_type_error",
                customer_id=customer_id,
                exception_type=exception_type,
                error=str(result),
            )
            continue
        resolution = _map_message_to_resolution(
            exception_type, fields_by_type[exception_type], result
        )
        if resolution is not None:
            resolutions.append(resolution)

    log.info(
        "onboarding_save_llm_resolved",
        customer_id=customer_id,
        unique_type_count=len(fields_by_type),
        resolution_count=len(resolutions),
        partial_failures=partial_failures,
        latency_ms=round((time.perf_counter() - started) * 1000),
    )
    return resolutions


def _map_message_to_resolution(
    exception_type: str, fields: list[str], message: Any
) -> ExceptionResolution | None:
    """Translate Claude's tool_use response into an ExceptionResolution.

    The first tool call wins (the workflow tools are terminal — there
    should only be one per response). Unknown tool names produce a
    warning and a dropped resolution rather than a 500.
    """
    tool_calls = extract_tool_calls(message)
    if not tool_calls:
        log.warning(
            "onboarding_save_llm_no_tool_call",
            exception_type=exception_type,
        )
        return None

    call = tool_calls[0]
    tool_input = call.input if isinstance(call.input, dict) else {}
    if call.name == "suggest_next_steps":
        return SuggestNextStepsResolution(
            kind="suggest_next_steps",
            exception_type=exception_type,
            fields=fields,
            summary=_truncate_str(tool_input.get("summary", ""), _LLM_SUMMARY_MAX),
            steps=_truncate_list(tool_input.get("steps") or [], _LLM_LIST_ITEMS_MAX, _LLM_STEP_MAX),
            can_defer=bool(tool_input.get("can_defer", False)),
        )
    if call.name == "request_clarification":
        # Tool schema requires `field`; defensively guard against an LLM
        # response that omits it. Engine-attributed `fields` (plural) is
        # *not* the right value here — request_clarification is one
        # field per call by design.
        chosen_field = _truncate_str(tool_input.get("field", ""), 64)
        if not chosen_field.strip():
            log.warning(
                "onboarding_save_llm_clarification_missing_field",
                exception_type=exception_type,
            )
            return None
        return RequestClarificationResolution(
            kind="request_clarification",
            exception_type=exception_type,
            field=chosen_field,
            question=_truncate_str(tool_input.get("question", ""), _LLM_QUESTION_MAX),
            candidate_values=_truncate_list(
                tool_input.get("candidate_values") or [],
                _LLM_LIST_ITEMS_MAX,
                _LLM_CANDIDATE_VALUE_MAX,
            ),
        )
    log.warning(
        "onboarding_save_llm_unknown_tool",
        exception_type=exception_type,
        tool_name=call.name,
    )
    return None


@router.post(
    "/onboarding/submit",
    response_model=SubmitResponse,
    responses=_SUBMIT_RESPONSES,
)
@requires("wizard.access")
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def submit_onboarding(
    request: Request,
    response: Response,
    user: CurrentUser,
    body: SubmitRequest = Body(openapi_examples=_SUBMIT_REQUEST_EXAMPLES),
) -> SubmitResponse:
    await require_customer_access(body.customer_id, user)
    owner_id = _effective_user_id(user.user_id)
    record = state_machine.get(body.customer_id, owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Onboarding session not found")

    # Idempotent: a session already at `submitted` returns its existing
    # submission_id without re-minting. Frontend retries (network blip,
    # double-click on the CTA) must not create duplicate submissions.
    # Auto-walk forward through any remaining steps. Strict step-by-step
    # is enforced by advance(); each iteration moves exactly one step.
    # Capture this BEFORE the walk so the email block can distinguish a
    # fresh submission from an idempotent retry and avoid re-sending the
    # invite (ACS billing + duplicate-customer-email concern).
    was_already_submitted = record.current_step == OnboardingStep.submitted
    if not was_already_submitted:
        record = _walk_to_submitted(body.customer_id, owner_id, record.current_step)

    # Only stamp the demo failure mode when DEMO_MODE is active. The
    # field is part of the schema unconditionally so the frontend can
    # use the same payload shape across envs, but the server silently
    # ignores the value outside DEMO_MODE — and warns so a stray demo
    # toggle is visible in logs.
    if body.demo_failure_mode is not None:
        if is_demo_mode():
            record = state_machine.set_demo_failure_mode(
                body.customer_id, owner_id, body.demo_failure_mode
            )
        else:
            log.warning(
                "onboarding_submit_demo_flag_ignored",
                customer_id=body.customer_id,
                user_id=user.user_id,
                requested_mode=body.demo_failure_mode.value,
            )

    if record.submission_id is None or record.submitted_at is None:
        # Unreachable in normal flow: the section above guarantees the
        # record is at `submitted`, which means advance() minted both.
        # Defensive 500 (not assert) so PYTHONOPTIMIZE doesn't strip
        # the guard and let a None field through to the response.
        log.error(
            "onboarding_submit_invariant_broken",
            customer_id=body.customer_id,
            user_id=user.user_id,
            current_step=record.current_step.value,
        )
        raise HTTPException(status_code=500, detail="Submission state corrupted")

    log.info(
        "onboarding_submit",
        customer_id=body.customer_id,
        user_id=user.user_id,
        submission_id=record.submission_id,
        demo_failure_mode=record.demo_failure_mode.value if record.demo_failure_mode else None,
    )

    # PoC ONLY — invite email send. All three fields required; otherwise
    # the route treats this as "email channel off" and skips silently.
    # Failures never break submit; the FE surfaces email_send_status as
    # a non-blocking banner. Skipped on idempotent re-submits so a
    # repeated client call doesn't fire a second ACS send to the same
    # recipient (also gates ACS spend). Default of "skipped" keeps a
    # future early-return path from leaving the variable unbound.
    email_send_status: AcsSendOutcome | Literal["skipped"] = "skipped"
    if (
        not was_already_submitted
        and body.recipient_email
        and body.email_subject
        and body.email_body
    ):
        web_app_url = _resolve_web_app_url()
        link_qs = urlencode({"customerId": record.customer_id})
        link_url = f"{web_app_url}/onboarding/welcome?{link_qs}"
        # send_invite_email is synchronous and calls poller.result(),
        # which blocks for tens of seconds while ACS settles. Off-load
        # to a thread so the uvicorn event loop keeps serving other
        # requests instead of stalling on this one.
        email_send_status = await asyncio.to_thread(
            send_invite_email,
            recipient=body.recipient_email,
            subject=body.email_subject,
            body=body.email_body,
            link_url=link_url,
        )

    qs = urlencode({"submissionId": record.submission_id})
    return SubmitResponse(
        submission_id=record.submission_id,
        customer_id=record.customer_id,
        submitted_at=record.submitted_at.isoformat(),
        status_url=f"/onboarding/{record.submission_id}/status",
        execution_hub_url=f"{_EXECUTION_HUB_PATH}?{qs}",
        email_send_status=email_send_status,
    )


@router.get(
    "/onboarding/{submission_id}/status",
    response_model=OnboardingStatusResponse,
    responses=_STATUS_RESPONSES,
)
@requires_any("wizard.access", "queue.view_own")
@limiter.limit("60/minute")  # type: ignore[untyped-decorator]
async def onboarding_status(
    request: Request,
    response: Response,
    user: CurrentUser,
    submission_id: str = Path(..., min_length=1, max_length=64),
) -> OnboardingStatusResponse:
    # McKesson staff work cases that customers own, so for them ownership is not the test (the route
    # already required a permission). Under DEMO_MODE any authed user can drill into any submission
    # so the audience can poke at seeded fixtures. Everyone else (customers) keeps the user-scoped
    # 404-not-403 ownership contract.
    if is_internal(user):
        record = state_machine.get_by_submission_id_for_staff(submission_id)
    elif is_demo_mode():
        record = state_machine.get_by_submission_id_any_user(submission_id)
    else:
        record = state_machine.get_by_submission_id(submission_id, user.user_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Submission not found")

    return _render_status(record, submission_id)


# The permission each reviewer action needs. PROPOSAL pending product confirmation: change a value
# here (and nothing else) when product decides otherwise.
ACTION_PERMISSION: dict[InternalActionType, str] = {
    InternalActionType.approve: "signoff.business_unit",
    InternalActionType.request_info: "document.review",
    InternalActionType.place_hold: "document.review",
    InternalActionType.override_warning: "validation.override",
}


def _require_action_permission(request: Request, action_type: InternalActionType) -> None:
    """403 unless the caller holds the permission of the submitted action.

    The interceptor admits anyone holding at least one of the codes and puts the codes it read on
    this very call on the caller: no second permission read. Runs after the body is validated (an
    unknown action_type is a 422) and before any state change.
    """
    caller = get_caller(request)
    required = ACTION_PERMISSION[action_type]
    if required in caller.permissions:
        return
    route = request.scope.get("route")
    log.warning(
        "access_denied",
        reason="missing_permission",
        needs="action",
        required=[required],
        user_id=str(caller.user_uid) if caller.user_uid is not None else None,
        route=getattr(route, "path_format", None) or "unmatched",
        method=request.method,
    )
    raise AccessDenied(reason="missing_permission", logged=True)


@router.post(
    "/onboarding/{submission_id}/action",
    response_model=OnboardingStatusResponse,
    responses=_ACTION_RESPONSES,
)
@requires_any(*sorted(set(ACTION_PERMISSION.values())))
@limiter.limit("30/minute")  # type: ignore[untyped-decorator]
async def post_internal_action(
    request: Request,
    response: Response,
    user: CurrentUser,
    body: InternalActionRequest = Body(openapi_examples=_ACTION_REQUEST_EXAMPLES),
    submission_id: str = Path(..., min_length=1, max_length=64),
) -> OnboardingStatusResponse:
    """B1.9 internal McKesson reviewer action against a submitted onboarding.

    Pydantic's discriminated-union dispatch on `body.action_type` rejects
    a missing `note` (or `verification_id` for override) at the 422
    boundary, so the route can assume the payload is well-formed.
    """
    # A reviewer action is for McKesson staff only. Without this a customer, who owns their own
    # submission, passed the ownership check and could approve it themselves.
    require_internal(user)
    _require_action_permission(request, body.action_type)
    try:
        # `actor_user_id` always carries the *real* signed-in user (for the audit log entry).
        # `csr_scope`: ownership is not the test for staff (the caller holds this action's
        # permission, checked above, and a reviewer acts on cases customers own), nor under
        # DEMO_MODE.
        record = state_machine.record_action(
            submission_id, user.user_id, body, csr_scope=is_internal(user) or is_demo_mode()
        )
    except IdempotencyError as exc:
        # state_machine already logs `internal_action_idempotent_reject`
        # with submission_id + actor + action_type; capture the precise
        # state-machine message here as well so a debug grep finds it
        # alongside the route-level decision.
        log.info(
            "onboarding_action_idempotent",
            submission_id=submission_id,
            user_id=user.user_id,
            action_type=body.action_type.value,
            detail=str(exc),
        )
        raise HTTPException(
            status_code=409,
            detail="Action conflicts with prior state of this submission.",
        ) from exc

    if record is None:
        # Same 404-not-403 stance as /status: missing submission and
        # cross-user submission collapse to one observable to prevent
        # enumeration.
        raise HTTPException(status_code=404, detail="Submission not found")

    return _render_status(record, submission_id)


def _render_status(
    record: state_machine._SessionRecord, submission_id: str
) -> OnboardingStatusResponse:
    """Resolve the simulator's inputs from a session record and render.

    Encodes the precedence rule between `approved_at` and any failure
    mode in one place: an approval supersedes a prior compliance hold
    (and any /debug/controls override), so the failure-mode resolution
    is skipped entirely when `approved_at` is set. The simulator
    honors approved_at independently, but doing the short-circuit here
    keeps the precedence explicit at the call site rather than leaking
    out of compute_activation_status.

    `record.submitted_at` is guaranteed non-None by
    state_machine.get_by_submission_id; the assert is a tripwire for
    a future contract regression rather than a runtime guard.
    """
    assert record.submitted_at is not None
    failure_mode = (
        None
        if record.approved_at is not None
        else _effective_failure_mode(record.demo_failure_mode)
    )
    return activation.compute_activation_status(
        submission_id=submission_id,
        customer_id=record.customer_id,
        submitted_at=record.submitted_at,
        demo_failure_mode=failure_mode,
        approved_at=record.approved_at,
    )


def _effective_failure_mode(stamped: DemoFailureMode | None) -> DemoFailureMode | None:
    """Apply B1.7 facilitator override on top of the record's stamped value.

    /debug/controls flips activation outcome mid-poll without re-issuing
    /submit. ActivationOverride.happy clears the record value to force a
    clean timeline; specific failure modes route through DemoFailureMode
    unchanged.
    """
    override = debug_controls.get_activation_override()
    if override is None:
        return stamped
    if override == ActivationOverride.happy:
        return None
    return DemoFailureMode(override.value)


def _persist_data(
    customer_id: str,
    user_id: str,
    data: dict[str, str | int | float | bool | None],
    record: state_machine._SessionRecord,
) -> state_machine._SessionRecord:
    """Persist scalar data fields into the state machine.

    archetype is intentionally NOT routed here — the canonical path is
    /intake/classify, which carries a confidence value the engine
    requires. Callers who pass `archetype` in /save's data get a no-op
    field write and a structlog hint.

    Pydantic enforces the scalar-only value union and the dict's entry
    count; this loop adds the field-name-length and per-string-value
    caps that Pydantic v2 doesn't natively express on dict keys/values.

    Returns the latest record so the caller can serialize updated_at
    without a defensive re-fetch + None check.
    """
    latest = record
    for key, value in data.items():
        if len(key) > _MAX_KEY_LENGTH:
            raise HTTPException(
                status_code=422,
                detail=f"Field name exceeds {_MAX_KEY_LENGTH}-char limit",
            )
        if key == "archetype":
            log.info(
                "onboarding_save_archetype_ignored",
                customer_id=customer_id,
                user_id=user_id,
                hint="set archetype via /intake/classify, not /onboarding/save",
            )
            continue
        if isinstance(value, str) and len(value) > _MAX_STRING_VALUE_LENGTH:
            raise HTTPException(
                status_code=422,
                detail=f"Field '{key}' value exceeds {_MAX_STRING_VALUE_LENGTH}-char limit",
            )
        latest = state_machine.record_field(customer_id, user_id, key, value)
    return latest


def _walk_to_submitted(
    customer_id: str, user_id: str, current: OnboardingStep
) -> state_machine._SessionRecord:
    """Advance the session one step at a time up to `submitted`.

    advance() is strict step-by-step (B1.5 design choice — see its
    docstring). /submit auto-walks rather than 409-ing on
    incomplete state so the frontend can call submit from any prior
    step without first round-tripping through /save for each
    intermediate transition. Iterates the canonical FORWARD_ORDER from
    the state machine so a future step addition lands in one place.
    """
    start_idx = FORWARD_ORDER.index(current)
    record = state_machine.get(customer_id, user_id)
    if record is None:
        # Caller already verified the session exists; reaching None
        # here means the record was evicted between the route's
        # check and this call (TTL race). Surface as 404 rather than
        # 500 since it's the same observable as "no session".
        raise HTTPException(status_code=404, detail="Onboarding session not found")
    for next_step in FORWARD_ORDER[start_idx + 1 :]:
        record = state_machine.advance(customer_id, user_id, next_step)
    return record
