"""B1.7 facilitator control surface.

`/debug/controls` is a single-state switchboard the demo runner can flip
mid-presentation to force document rejection, broker failures, Claude
API timeouts, or activation failures — and flip back to restore the
happy path. Every override is read by the consuming route on each
request, so a flip applied while the UI is polling /status takes effect
on the next poll without re-issuing the original submit.

Gating: every handler short-circuits to 404 when DEMO_MODE is off (or
ENVIRONMENT is not local/dev/development — see app.auth.is_demo_mode).
404 (not 403) so the route is invisible to a probing user in prod.
/openapi.json + /docs are already gated to dev in main.py, so this
endpoint never appears in production schema either.

State scope: single global state. The facilitator switchboard is not
per-user — any authed user with DEMO_MODE on can flip switches and any
other authed user observes them. Auth is still required (mirrors the
rest of the API surface).
"""

from __future__ import annotations

from typing import Any

from app import debug_controls
from app.auth import CurrentUser, is_demo_mode
from app.data import customer_repo
from app.devtools import demo_seed
from app.limiter import limiter
from app.logging import get_logger
from app.routes import documents as documents_module
from app.workflow import state_machine
from authz_core import public
from fastapi import APIRouter, Body, HTTPException, Request, Response
from fastapi.openapi.models import Example
from shared_api.schemas import DebugControlsState, ReseedResponse

log = get_logger(__name__)

router = APIRouter()

_NOT_FOUND_DETAIL = "Not Found"

_DEBUG_DEFAULT_STATE_EXAMPLE = {
    "documentRejection": None,
    "deaStatus": None,
    "accreditationStatus": None,
    "creditStatus": None,
    "claudeTimeout": False,
    "activationFailure": None,
}

_DEBUG_FORCED_STATE_EXAMPLE = {
    "documentRejection": True,
    "deaStatus": "expired",
    "accreditationStatus": None,
    "creditStatus": None,
    "claudeTimeout": True,
    "activationFailure": "compliance_hold",
}

_DEBUG_GET_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "default_state": {
                        "summary": "All overrides cleared — natural triggers win",
                        "value": _DEBUG_DEFAULT_STATE_EXAMPLE,
                    },
                    "forced_failures": {
                        "summary": (
                            "Facilitator forced doc rejection + DEA expired + Claude timeout"
                        ),
                        "value": _DEBUG_FORCED_STATE_EXAMPLE,
                    },
                }
            }
        }
    },
    404: {"description": "DEMO_MODE off in this environment"},
}

_DEBUG_PUT_REQUEST_EXAMPLES: dict[str, Example] = {
    "force_compliance_hold": Example(
        summary="Pin compliance-hold + DEA expired for the next demo",
        value={
            "documentRejection": None,
            "deaStatus": "expired",
            "accreditationStatus": None,
            "creditStatus": None,
            "claudeTimeout": False,
            "activationFailure": "compliance_hold",
        },
    ),
    "force_document_rejection": Example(
        summary="Reject every upload — drives the issues_detected path on /documents",
        value={
            "documentRejection": True,
            "deaStatus": None,
            "accreditationStatus": None,
            "creditStatus": None,
            "claudeTimeout": False,
            "activationFailure": None,
        },
    ),
    "force_claude_timeout": Example(
        summary="Synthetic LLM timeout — exercises /intake/classify graceful degradation",
        value={
            "documentRejection": None,
            "deaStatus": None,
            "accreditationStatus": None,
            "creditStatus": None,
            "claudeTimeout": True,
            "activationFailure": None,
        },
    ),
    "force_broker_failures": Example(
        summary="All three brokers fail — DEA expired, accreditation expired, credit poor",
        value={
            "documentRejection": None,
            "deaStatus": "expired",
            "accreditationStatus": "expired",
            "creditStatus": "poor",
            "claudeTimeout": False,
            "activationFailure": None,
        },
    ),
    "force_happy_activation": Example(
        summary="Override any session-stamped failure and force a clean activation timeline",
        value={
            "documentRejection": False,
            "deaStatus": "valid",
            "accreditationStatus": "active",
            "creditStatus": "good",
            "claudeTimeout": False,
            "activationFailure": "happy",
        },
    ),
}

_DEBUG_PUT_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "example": _DEBUG_FORCED_STATE_EXAMPLE,
            }
        }
    },
    404: {"description": "DEMO_MODE off in this environment"},
    422: {
        "description": "Request body failed Pydantic validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "enum",
                            "loc": ["body", "deaStatus"],
                            "msg": ("Input should be 'valid', 'expired', 'not_found' or 'invalid'"),
                            "input": "lapsed",
                        }
                    ]
                }
            }
        },
    },
}

_DEBUG_DELETE_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "example": _DEBUG_DEFAULT_STATE_EXAMPLE,
            }
        }
    },
    404: {"description": "DEMO_MODE off in this environment"},
}

_DEBUG_RESEED_RESPONSE_EXAMPLE = {
    "sessionsSeeded": 5,
    "customerIds": [
        "cust-patel-ophthalmology",
        "cust-midwest-health-alliance",
        "cust-novamed-gpo",
        "cust-riverside-care",
        "cust-horizon-medical-supply",
    ],
    "uploadsCleared": 0,
}

_DEBUG_RESEED_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {"example": _DEBUG_RESEED_RESPONSE_EXAMPLE},
        }
    },
    404: {"description": "DEMO_MODE off in this environment"},
}


def _require_demo_mode() -> None:
    """404 (not 403) so the route is indistinguishable from a non-existent
    path in prod — a probing user can't confirm the surface even exists.
    """
    if not is_demo_mode():
        raise HTTPException(status_code=404, detail=_NOT_FOUND_DETAIL)


@router.get(
    "/debug/controls",
    response_model=DebugControlsState,
    responses=_DEBUG_GET_RESPONSES,
    summary="Read the demo facilitator switchboard",
)
@public
@limiter.limit("60/minute")  # type: ignore[untyped-decorator]
async def get_debug_controls(
    # response: Response looks unused inside the body but slowapi's
    # headers_enabled=True (set in app/limiter.py) requires the parameter
    # so the limiter can attach X-RateLimit-* / Retry-After headers.
    # Same shape on every rate-limited handler in the codebase.
    request: Request,
    response: Response,
    user: CurrentUser,
) -> DebugControlsState:
    """Return the current override state.

    Single global state shared across all authed users — flips made by
    one user are visible to every other user on their next request. All
    fields default to None / False, meaning "no override applied —
    natural triggers win".
    """
    _require_demo_mode()
    return debug_controls.get_state()


@router.put(
    "/debug/controls",
    response_model=DebugControlsState,
    responses=_DEBUG_PUT_RESPONSES,
    summary="Replace the demo facilitator switchboard",
)
@public
@limiter.limit("60/minute")  # type: ignore[untyped-decorator]
async def put_debug_controls(
    request: Request,
    response: Response,
    user: CurrentUser,
    body: DebugControlsState = Body(openapi_examples=_DEBUG_PUT_REQUEST_EXAMPLES),
) -> DebugControlsState:
    """Replace the entire override state with the inbound body.

    PUT semantics, not PATCH: any field omitted from the body resets to
    its default (None / False). Effect is immediate — the next request
    to a consuming route (intake, brokers, documents, onboarding/status)
    reads the new state. Single global state, so the flip affects every
    authed user's next request, including in-flight demo runs.
    """
    _require_demo_mode()
    state = debug_controls.set_state(body)
    log.info(
        "debug_controls_set",
        user_id=user.user_id,
        document_rejection=state.document_rejection,
        dea_status=state.dea_status.value if state.dea_status else None,
        accreditation_status=(
            state.accreditation_status.value if state.accreditation_status else None
        ),
        credit_status=state.credit_status.value if state.credit_status else None,
        claude_timeout=state.claude_timeout,
        activation_failure=(state.activation_failure.value if state.activation_failure else None),
    )
    return state


@router.delete(
    "/debug/controls",
    response_model=DebugControlsState,
    responses=_DEBUG_DELETE_RESPONSES,
    summary=(
        "Clear the demo facilitator switchboard (overrides only — does not reset application state)"
    ),
)
@public
@limiter.limit("60/minute")  # type: ignore[untyped-decorator]
async def delete_debug_controls(
    request: Request, response: Response, user: CurrentUser
) -> DebugControlsState:
    """Reset every override to its default (None / False).

    Restores natural-trigger behavior across documents, brokers, intake,
    and activation. Equivalent to a PUT with a default-constructed body.

    Does NOT reset application state — onboarding sessions, submission
    records, customer fixtures, uploaded documents, and audit-log
    entries all survive. To wipe seeded state, restart the Container App
    revision; the lifespan hook re-runs `seed_if_enabled()` on boot.
    """
    _require_demo_mode()
    state = debug_controls.clear_state()
    log.info("debug_controls_cleared", user_id=user.user_id)
    return state


@router.post(
    "/debug/reseed",
    response_model=ReseedResponse,
    responses=_DEBUG_RESEED_RESPONSES,
    summary="Reset in-memory data and re-apply the demo seed fixtures",
)
@public
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def post_debug_reseed(
    request: Request,
    response: Response,
    user: CurrentUser,
) -> ReseedResponse:
    """Operator recovery — restore in-memory data to its boot-time shape.

    Wipes `_SESSION_STORE`, `_SUBMISSION_INDEX`, `_UPLOAD_STORE`, and
    `customers_store._STORE`, then re-applies the demo seed fixtures
    (the same pipeline a fresh Container App revision would produce on
    lifespan startup). `customers_store` is in the reset set because
    `/validation` upserts engine-derived verification records into the
    customer record (`routes/validation.py:113`), so a session-only
    reseed would leave prior-run broker verdicts attached to the
    fixture customers.

    Calls `apply_seeded_sessions()` directly rather than going through
    `seed_if_enabled()` — the module-level `ENABLED` flag exists to
    keep test processes clean, and a facilitator clicking reseed
    shouldn't have to know about it.

    Does NOT clear `_DEBUG_CONTROLS_STATE` — use `DELETE /debug/controls`
    to clear the facilitator switchboard separately. The two surfaces
    are independent so a facilitator can wipe data while keeping a
    pre-armed failure mode for the next demo run.

    Tighter rate limit than the switchboard (10/min vs 60/min) because
    each call clears the state of every in-flight session in the
    process — accidental loops shouldn't be cheap.
    """
    _require_demo_mode()
    uploads_cleared = len(documents_module._UPLOAD_STORE)
    documents_module._UPLOAD_STORE.clear()
    # Drops verification drift from `/validation` upserts so the
    # post-reseed customer records match the JSON fixture exactly.
    await customer_repo.reset()
    # apply_seeded_sessions() clears _SESSION_STORE + _SUBMISSION_INDEX
    # internally before walking the fixtures — no separate clear needed
    # here, but the dependency on that side effect is worth flagging.
    demo_seed.apply_seeded_sessions()
    customer_ids = list(state_machine._SESSION_STORE.keys())
    # Loud, human-readable event message matches the boot-time posture for
    # DEMO_SEED / DEBUG_CONTROLS / MOCK_AUTH so a log scan for
    # "not production-safe" surfaces every reseed call alongside the
    # startup warnings — quiet event names like "debug_reseed" hide too
    # easily in a busy dev environment's log stream.
    log.warning(
        "DEBUG RESEED — in-memory state wiped and demo fixtures re-applied; not production-safe",
        user_id=user.user_id,
        sessions_seeded=len(customer_ids),
        uploads_cleared=uploads_cleared,
    )
    return ReseedResponse(
        sessions_seeded=len(customer_ids),
        customer_ids=customer_ids,
        uploads_cleared=uploads_cleared,
    )
