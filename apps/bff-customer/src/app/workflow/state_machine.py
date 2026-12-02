"""Per-customer onboarding session state machine.

In-memory session store keyed on `customer_id`. Tracks where in the
five-step flow a customer is, the data they've accumulated, and the
upload IDs they've referenced. B1.6's /onboarding/save and /submit
mutate this store; /onboarding/{id}/status reads it.

Counterpart to `app.data.customers_store`: that store holds the
*customer record* (business info, archetype, verifications) and is
globally readable. This store holds the *wizard's per-user draft* and
is ownership-checked against `user_id` — a different rep gets 404, not
someone else's session. Both are keyed by customer_id but model
different things: customer = "what's true on file," session = "where
in the workflow." The PoC doesn't create customers; every session is
keyed against an existing fixture customer in customers_store (lead →
customer is H1 scope).

In-memory only — sessions vanish on process restart. 24-hour TTL
keeps the store from growing without bound; resume-later within the
TTL works because state survives across HTTP requests in a single
process. H1 will replace this with a persistent store.

Mirrors `_UPLOAD_STORE` patterns in `routes/documents.py`:
- module-level dict so tests can clear via autouse fixture
- `_evict_expired(now)` runs at every read entry (`get`, `get_or_create`);
  mutators inherit it via `_require → get`
- ownership check returns None (not 403) on cross-user access

A secondary index `_SUBMISSION_INDEX` (submission_id → customer_id) lets
B1.6's `/onboarding/{id}/status` resolve from a submission_id without
scanning the store. Eviction clears both — the index never outlives its
session.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.auth import is_demo_mode
from app.logging import get_logger
from shared_api.schemas import (
    ActionAuditEntry,
    ArchetypeEnum,
    ClassificationConfidence,
    DemoFailureMode,
    InternalActionRequest,
    InternalActionType,
    OnboardingStatusEnum,
    OnboardingStep,
    OverrideWarningAction,
)

# Re-export so existing `from app.workflow.state_machine import OnboardingStep`
# imports keep working — the canonical definition now lives in shared_api so
# SaveRequest.step is typed against the same source. Listed in __all__ for
# tools that walk public surface.
__all__ = [
    "FORWARD_ORDER",
    "IdempotencyError",
    "InvalidTransitionError",
    "OnboardingStep",
    "advance",
    "derive_onboarding_status",
    "get",
    "get_by_submission_id",
    "get_by_submission_id_any_user",
    "get_by_submission_id_for_staff",
    "get_or_create",
    "get_session_for_customer",
    "record_action",
    "record_document",
    "record_field",
    "reset",
    "set_archetype",
    "set_demo_failure_mode",
]

log = get_logger(__name__)


# Forward-only transitions plus self-loops (idempotent advance to the same
# step is fine). `submitted` is terminal — `reset()` is the only way back.
# Public so callers (B1.6's /onboarding/submit auto-walk) iterate the
# canonical sequence rather than redeclaring it.
FORWARD_ORDER: tuple[OnboardingStep, ...] = (
    OnboardingStep.intake,
    OnboardingStep.verify,
    OnboardingStep.documents,
    OnboardingStep.review,
    OnboardingStep.submitted,
)
_FORWARD_ORDER = FORWARD_ORDER  # back-compat alias for in-module readers


class InvalidTransitionError(Exception):
    """Raised when `advance()` is asked to move backward or jump steps.

    B1.6's routes catch this and return 409. Plain Exception subclass
    rather than HTTPException so the state machine stays HTTP-agnostic.
    """


class IdempotencyError(Exception):
    """Raised when an internal action is reapplied to a record already in
    the action's terminal state (e.g. double-approve, double-hold).

    B1.9's route catches this and returns 409. Plain Exception subclass
    so the state machine stays HTTP-agnostic.
    """


@dataclass
class _SessionRecord:
    customer_id: str
    user_id: str
    archetype: ArchetypeEnum | None = None
    confidence: ClassificationConfidence | None = None
    current_step: OnboardingStep = OnboardingStep.intake
    fields: dict[str, Any] = field(default_factory=dict)
    documents: list[str] = field(default_factory=list)
    submission_id: str | None = None
    submitted_at: datetime | None = None
    # Carries B1.7 demo failure injection AND B1.9's place_hold action target —
    # the action route sets `compliance_hold` here regardless of DEMO_MODE so
    # the existing activation simulator's compliance_review→blocked path
    # renders the held state without bespoke wiring. The "demo_" prefix is a
    # historical artifact; rename is a cleanup follow-up.
    demo_failure_mode: DemoFailureMode | None = None
    # B1.9 internal action state. `approved_at` doubles as the approval flag
    # (None ↔ not approved) AND the stable timestamp the activation simulator
    # uses to keep the post-approve OnboardingStatusResponse idempotent across
    # polls (we can't use _now_utc() per call — completed_at would walk
    # forward on every read).
    approved_at: datetime | None = None
    audit_log: list[ActionAuditEntry] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    # Demo-seed fixtures set this so `_evict_expired` skips them. The dashboard
    # read path (`get_session_for_customer`) doesn't refresh `updated_at`, so
    # without pinning every seeded session would expire together at 24h of
    # container uptime — see `apply_seeded_sessions` in devtools/demo_seed.py.
    pinned: bool = False


_SESSION_STORE: dict[str, _SessionRecord] = {}
_SUBMISSION_INDEX: dict[str, str] = {}

# 24h. Longer than the upload store's 1h because resume-later is a stated
# capability and humans can take days to gather the docs they need.
_TTL = timedelta(hours=24)


def get_or_create(customer_id: str, user_id: str) -> _SessionRecord:
    """Fetch the session for `customer_id`, or create one owned by `user_id`.

    If a session exists owned by a different user, raise — different
    callers (eg. two M1 reps) must not silently merge state. Routes that
    treat ownership mismatch as 404 should call `get()` instead.
    """
    now = _now_utc()
    _evict_expired(now)
    record = _SESSION_STORE.get(customer_id)
    if record is None:
        record = _SessionRecord(customer_id=customer_id, user_id=user_id)
        _SESSION_STORE[customer_id] = record
        log.info(
            "session_created",
            customer_id=customer_id,
            user_id=user_id,
        )
        return record
    if record.user_id != user_id:
        raise PermissionError(f"Session for customer '{customer_id}' is owned by a different user")
    return record


def get(customer_id: str, user_id: str) -> _SessionRecord | None:
    """Return the session if it exists and is owned by `user_id`, else None.

    Returning None on ownership mismatch lets routes uniformly map "no
    session" and "someone else's session" to 404, which avoids leaking
    existence to a probing user. Same pattern as `routes/documents.py`.
    """
    now = _now_utc()
    _evict_expired(now)
    record = _SESSION_STORE.get(customer_id)
    if record is None or record.user_id != user_id:
        return None
    return record


def get_session_for_customer(customer_id: str) -> _SessionRecord | None:
    """Return the session for `customer_id` regardless of ownership.

    Internal-only read used by the M1 CSR-facing customer surface. The
    customer-self-service write paths (`/onboarding/save`, `/onboarding/submit`,
    `/onboarding/{id}/status`) still go through `get()` / `get_by_submission_id()`,
    which enforce the (customer_id, user_id) ACL. This helper deliberately
    bypasses it because a CSR pipeline review needs to see whichever user's
    session is in flight for the customer they're reviewing.

    H1: once CSRs and customers have distinct identities, replace this with
    a role check (`requires_internal_role`) rather than no check.
    """
    now = _now_utc()
    _evict_expired(now)
    return _SESSION_STORE.get(customer_id)


def set_archetype(
    customer_id: str,
    user_id: str,
    archetype: ArchetypeEnum,
    confidence: ClassificationConfidence,
) -> _SessionRecord:
    record = _require(customer_id, user_id)
    record.archetype = archetype
    record.confidence = confidence
    record.updated_at = _now_utc()
    return record


def record_field(customer_id: str, user_id: str, name: str, value: Any) -> _SessionRecord:
    record = _require(customer_id, user_id)
    record.fields[name] = value
    record.updated_at = _now_utc()
    return record


def record_document(customer_id: str, user_id: str, upload_id: str) -> _SessionRecord:
    record = _require(customer_id, user_id)
    if upload_id not in record.documents:
        record.documents.append(upload_id)
    record.updated_at = _now_utc()
    return record


def advance(customer_id: str, user_id: str, target_step: OnboardingStep) -> _SessionRecord:
    """Move the session forward by exactly one step (or stay put).

    `target_step` must be `current_step` (idempotent no-op aside from
    refreshing `updated_at`) or the immediate next entry in
    `_FORWARD_ORDER`. Backward transitions and forward jumps over
    intermediate steps both raise `InvalidTransitionError` — the state
    machine is the structural enforcement that a session can't reach
    `submitted` without passing through verify, documents, and review
    first.

    B1.7 demo controls that need to force a non-adjacent state must do so
    out-of-band (a DEMO_MODE-gated helper that mutates the record
    directly), not through this function.

    Transitioning to `submitted` assigns a `submission_id` and stamps
    `submitted_at` if not already set, and registers the id in
    `_SUBMISSION_INDEX` for B1.6's /status route lookup.
    """
    record = _require(customer_id, user_id)
    current_idx = _FORWARD_ORDER.index(record.current_step)
    target_idx = _FORWARD_ORDER.index(target_step)
    if target_idx not in (current_idx, current_idx + 1):
        raise InvalidTransitionError(
            f"Cannot advance from '{record.current_step.value}' to '{target_step.value}'"
        )
    now = _now_utc()
    record.current_step = target_step
    record.updated_at = now
    if target_step == OnboardingStep.submitted and record.submission_id is None:
        record.submission_id = f"sub-{uuid.uuid4().hex[:12]}"
        record.submitted_at = now
        _SUBMISSION_INDEX[record.submission_id] = customer_id
        log.info(
            "session_submitted",
            customer_id=customer_id,
            user_id=user_id,
            submission_id=record.submission_id,
        )
    return record


def get_by_submission_id(submission_id: str, user_id: str) -> _SessionRecord | None:
    """Resolve a submission_id back to its session, with ownership check.

    Returns None on unknown id, cross-user access, or any record whose
    `submitted_at` is None — same 404-not-403 contract as `get()`.
    /onboarding/{id}/status and the B1.9 action route both use this;
    the index is populated by `advance(submitted)`, which also stamps
    `submitted_at`, so the index→record→submitted_at invariant lives
    here rather than relying on every caller to re-check.

    Bumps `updated_at` on every successful read because TTL eviction
    keys off `updated_at` and /status is the only path that touches a
    submitted session post-submit. Without this, an actively-polled
    Execution Hub would silently age out at 24h since /submit. The
    field semantically becomes "last activity" once a submission_id is
    minted; SaveResponse.updated_at on a non-submitted session still
    reflects last write.
    """
    customer_id = _SUBMISSION_INDEX.get(submission_id)
    if customer_id is None:
        return None
    record = get(customer_id, user_id)
    if record is None or record.submitted_at is None:
        return None
    record.updated_at = _now_utc()
    return record


def get_by_submission_id_any_user(submission_id: str) -> _SessionRecord | None:
    """CSR-scope lookup — same contract as `get_by_submission_id` minus
    the ownership check. Used by routes that intentionally relax
    user-scoping under DEMO_MODE so an audience of Supabase-authed
    reviewers can drill into any seeded submission. Outside DEMO_MODE,
    callers should keep using the user-scoped `get_by_submission_id` so
    the cross-user 404-not-403 contract remains in force.

    Mirrors `get_session_for_customer`'s posture for /customers and
    /customer/{id} reads.

    Raises `RuntimeError` outside DEMO_MODE — convention is too easy to
    drift past and a missing ownership check is hard to spot in review.
    Fail loud at runtime instead.
    """
    if not is_demo_mode():
        raise RuntimeError(
            "get_by_submission_id_any_user is DEMO_MODE-only; "
            "outside DEMO_MODE use the user-scoped get_by_submission_id "
            "to enforce the cross-user 404-not-403 ownership contract."
        )
    return _submitted_record(submission_id)


def get_by_submission_id_for_staff(submission_id: str) -> _SessionRecord | None:
    """Staff-scope lookup: the same contract as `get_by_submission_id` minus the ownership check.

    A McKesson reviewer works cases that customers own, so ownership cannot be the test for them.
    The CALLER must have established that the user is staff and holds the permission the route
    needs (the route's `@requires*` plus `require_internal`); this function only skips ownership.
    Customers keep using the user-scoped `get_by_submission_id`.
    """
    return _submitted_record(submission_id)


def _submitted_record(submission_id: str) -> _SessionRecord | None:
    customer_id = _SUBMISSION_INDEX.get(submission_id)
    if customer_id is None:
        return None
    record = _SESSION_STORE.get(customer_id)
    if record is None or record.submitted_at is None:
        return None
    record.updated_at = _now_utc()
    return record


# Actions that shift a submission into the in_review status. `approve` is
# terminal (handled before this set is consulted); `override_warning` clears a
# specific verification warning without changing the lifecycle position, so a
# submission that has only override_warning entries stays at `submitted`.
_REVIEW_SHIFTING_ACTIONS: frozenset[InternalActionType] = frozenset(
    {InternalActionType.place_hold, InternalActionType.request_info}
)


def derive_onboarding_status(record: _SessionRecord) -> OnboardingStatusEnum:
    """Project a session record onto the coarse OnboardingStatusEnum.

    The state machine internally tracks fine-grained timestamps and an action
    audit log; the M1 dashboard needs the high-level lifecycle status (which
    drives action-button visibility on the customer surface). `rejected` is
    unreachable from today's action set — the H1 review surface will likely
    add a reject action and this helper will grow a branch for it.

    Branch order matters: `approved_at` is checked before the audit-log scan
    so a place_hold-then-approve sequence resolves to `approved`, not the
    earlier `in_review`. The audit-log iteration is first-match because
    actions are append-only and irreversible — there's no inverse-place_hold
    or revoke-request_info, so once a review-shifting action is recorded the
    submission is in review until something terminal lands.
    """
    if record.submitted_at is None:
        return OnboardingStatusEnum.draft
    if record.approved_at is not None:
        return OnboardingStatusEnum.approved
    for entry in record.audit_log:
        if entry.action_type in _REVIEW_SHIFTING_ACTIONS:
            return OnboardingStatusEnum.in_review
    return OnboardingStatusEnum.submitted


def set_demo_failure_mode(
    customer_id: str, user_id: str, mode: DemoFailureMode | None
) -> _SessionRecord:
    """Stamp the per-submission failure-injection knob on the record.

    /onboarding/submit calls this only when DEMO_MODE is active (gate
    lives in the route, not here, so tests can exercise both paths
    without env mutation). Idempotent overwrite — last writer wins.
    """
    record = _require(customer_id, user_id)
    record.demo_failure_mode = mode
    record.updated_at = _now_utc()
    return record


def record_action(
    submission_id: str,
    user_id: str,
    action: InternalActionRequest,
    *,
    csr_scope: bool = False,
) -> _SessionRecord | None:
    """Apply an internal reviewer action against a submitted onboarding.

    Returns None on unknown submission_id or, when `csr_scope` is False,
    cross-user access — same 404-not-403 contract as `get_by_submission_id`,
    so a probing user can't enumerate existing submissions. Routes map
    None → 404.

    `csr_scope=True` (staff, who act on cases customers own, and DEMO_MODE)
    skips the ownership check; the route must have established that the
    caller may do so. The audit-log entry still records `actor_user_id` from
    the `user_id` parameter, so traces show the *real* user who clicked
    even when ownership was bypassed.

    Raises `IdempotencyError` on double-approve / double-hold (the
    record is already in the action's terminal state). request_info and
    override_warning are not idempotency-checked: re-asking for info or
    re-overriding the same warning are both legitimate audit events.

    Mutations applied per action_type:
      approve            → stamps `approved_at` (a single source of truth
                           for "is this approved" + the stable completion
                           timestamp the simulator needs to stay idempotent
                           across polls).
      request_info       → audit-only.
      place_hold         → sets `demo_failure_mode = compliance_hold`.
      override_warning   → audit-only; the audit entry's verification_id
                           captures which warning was overridden.

    Every call appends an `ActionAuditEntry` capturing actor + applied_at
    so subsequent debugging can reconstruct the action history (no
    GET endpoint surfaces this — the log is server-side only).
    """
    record = (
        get_by_submission_id_for_staff(submission_id)
        if csr_scope
        else get_by_submission_id(submission_id, user_id)
    )
    if record is None:
        return None

    now = _now_utc()

    if action.action_type == InternalActionType.approve:
        if record.approved_at is not None:
            # Static detail in the exception (the route's 409 body keeps it
            # generic) — submission_id stays in server logs only so a probing
            # caller can't confirm an id by triggering the 409 path.
            log.warning(
                "internal_action_idempotent_reject",
                submission_id=submission_id,
                actor_user_id=user_id,
                action_type=action.action_type.value,
            )
            raise IdempotencyError("Submission is already approved")
        record.approved_at = now
    elif action.action_type == InternalActionType.place_hold:
        if record.demo_failure_mode == DemoFailureMode.compliance_hold:
            log.warning(
                "internal_action_idempotent_reject",
                submission_id=submission_id,
                actor_user_id=user_id,
                action_type=action.action_type.value,
            )
            raise IdempotencyError("Submission is already on compliance hold")
        record.demo_failure_mode = DemoFailureMode.compliance_hold
    # request_info / override_warning are audit-only — no record mutation
    # beyond the log append below.

    verification_id = action.verification_id if isinstance(action, OverrideWarningAction) else None
    record.audit_log.append(
        ActionAuditEntry(
            action_type=action.action_type,
            note=action.note,
            verification_id=verification_id,
            actor_user_id=user_id,
            applied_at=now.isoformat(),
        )
    )
    record.updated_at = now

    log.info(
        "internal_action_recorded",
        submission_id=submission_id,
        actor_user_id=user_id,
        action_type=action.action_type.value,
        # Truncated preview only — the full note can be up to 2000 chars
        # of reviewer free text and may carry PII or sensitive compliance
        # reasoning that doesn't belong in log aggregation. The complete
        # note is preserved in the in-memory audit_log entry above for
        # debugging; the log line is for breadcrumb / traceability only.
        note_preview=action.note[:100] if action.note else None,
        verification_id=verification_id,
    )
    return record


def reset(customer_id: str, user_id: str) -> _SessionRecord:
    """Clear accumulated state but keep the record (and ownership).

    Returns the session to `intake` with empty fields/documents and no
    archetype. The customer_id stays valid so the same human can
    re-onboard without minting a new id; the ownership / created_at
    remain so audit logs link the original session to its restart.

    Drops any stale entry in `_SUBMISSION_INDEX` for the previous
    submission_id so it can't be resolved post-reset.
    """
    record = _require(customer_id, user_id)
    if record.submission_id is not None:
        _SUBMISSION_INDEX.pop(record.submission_id, None)
    record.archetype = None
    record.confidence = None
    record.current_step = OnboardingStep.intake
    record.fields.clear()
    record.documents.clear()
    record.submission_id = None
    record.submitted_at = None
    record.demo_failure_mode = None
    record.approved_at = None
    record.audit_log.clear()
    # Drop pin status too — a reset session is no longer a fixture; it should
    # follow the normal 24h TTL like any other intake-stage draft. Leaving
    # this True would make a demo-reset record permanently un-evictable.
    record.pinned = False
    record.updated_at = _now_utc()
    return record


def _require(customer_id: str, user_id: str) -> _SessionRecord:
    """Internal helper: fetch the session, raise if missing or unowned.

    Mutating helpers use this so they don't silently no-op on a typo or
    a cross-user access. Routes that need 404-on-miss should call
    `get()` first and decide how to respond.
    """
    record = get(customer_id, user_id)
    if record is None:
        raise KeyError(f"No session for customer '{customer_id}' owned by user '{user_id}'")
    return record


def _evict_expired(now: datetime) -> None:
    cutoff = now - _TTL
    stale = [k for k, v in _SESSION_STORE.items() if not v.pinned and v.updated_at < cutoff]
    for k in stale:
        record = _SESSION_STORE.pop(k)
        # Drop the secondary index entry for any session that had reached
        # `submitted` — otherwise the index would outlive the session and
        # /status lookups would resolve to a record that no longer exists.
        if record.submission_id is not None:
            _SUBMISSION_INDEX.pop(record.submission_id, None)


def _now_utc() -> datetime:
    return datetime.now(UTC)
