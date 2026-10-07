"""Simulated post-submission activation timeline.

Pure-function consumer of `(submitted_at, demo_failure_mode, now)`. Returns
an `OnboardingStatusResponse` with five stages whose statuses are derived
solely from elapsed wall-clock time since submission. No mutable state,
no counters, no per-poll side effects — calling
`compute_activation_status` twice for the same `now` returns identical
output (the "demo-stable under repeated calls" half of B1.6's acceptance
criterion).

Demo timing — 25s end-to-end:

    queued                  t=0..4s
    broker_checks           t=4..10s
    compliance_review       t=10..18s
    account_provisioning    t=18..25s
    activated               t=25s+

Failure modes (set by /onboarding/submit only when DEMO_MODE is active)
override the natural completion of one stage and block everything
downstream:

    broker_timeout      → broker_checks fails at t=10s
    compliance_hold     → compliance_review blocks at t=18s
    activation_failure  → account_provisioning fails at t=25s

Time is read via the module-level `_now_utc` seam, mirroring
`routes/documents.py:_now_utc` — tests monkeypatch it to drive the
timeline deterministically.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from shared_api.schemas import (
    ActivationStage,
    ActivationStageItem,
    ActivationStageStatus,
    DemoFailureMode,
    OnboardingStatusResponse,
)


@dataclass(frozen=True)
class _StageDef:
    stage: ActivationStage
    label: str
    # Stage is `in_progress` when start_at <= elapsed < end_at, `complete`
    # when elapsed >= end_at, `pending` otherwise. The terminal `activated`
    # stage uses start_at == end_at — it transitions straight from
    # `pending` to `complete` with no in_progress window.
    start_at: timedelta
    end_at: timedelta


_STAGES: tuple[_StageDef, ...] = (
    _StageDef(ActivationStage.queued, "Queued", timedelta(seconds=0), timedelta(seconds=4)),
    _StageDef(
        ActivationStage.broker_checks,
        "Broker checks",
        timedelta(seconds=4),
        timedelta(seconds=10),
    ),
    _StageDef(
        ActivationStage.compliance_review,
        "Compliance review",
        timedelta(seconds=10),
        timedelta(seconds=18),
    ),
    _StageDef(
        ActivationStage.account_provisioning,
        "Account provisioning",
        timedelta(seconds=18),
        timedelta(seconds=25),
    ),
    _StageDef(
        ActivationStage.activated,
        "Activated",
        timedelta(seconds=25),
        timedelta(seconds=25),
    ),
)


# Failure mode → (target stage, terminal status, human-readable reason).
# `failed` is for outright errors; `blocked` is "stalled awaiting manual
# action" — F1.10's ActionRequiredAlert keys off blocked items.
_FAILURE_MAP: dict[DemoFailureMode, tuple[ActivationStage, ActivationStageStatus, str]] = {
    DemoFailureMode.broker_timeout: (
        ActivationStage.broker_checks,
        ActivationStageStatus.failed,
        "Broker check timed out — manual review required.",
    ),
    DemoFailureMode.compliance_hold: (
        ActivationStage.compliance_review,
        ActivationStageStatus.blocked,
        "Compliance hold — awaiting manual review.",
    ),
    DemoFailureMode.activation_failure: (
        ActivationStage.account_provisioning,
        ActivationStageStatus.failed,
        "Account provisioning failed — please contact support.",
    ),
}


def compute_activation_status(
    submission_id: str,
    customer_id: str,
    submitted_at: datetime,
    demo_failure_mode: DemoFailureMode | None,
    now: datetime | None = None,
    approved_at: datetime | None = None,
) -> OnboardingStatusResponse:
    """Render the activation timeline as of `now` (defaults to wall clock).

    Idempotent for any fixed `now` — repeat calls return equal responses.

    `approved_at` is the B1.9 approve-action override: when set, every
    stage flips to `complete` and `completed_at` anchors on the approval
    timestamp rather than the natural simulator timeline. It supersedes
    `demo_failure_mode` (an approval clears a prior compliance hold from
    the customer's perspective) and is itself stable across polls.
    """
    if approved_at is not None:
        return _approved_response(submission_id, customer_id, submitted_at, approved_at)

    when = now if now is not None else _now_utc()
    elapsed = when - submitted_at
    if elapsed < timedelta(0):
        # A submitted_at in the future is a clock-skew or test-fixture
        # bug; treat it as t=0 rather than blowing up.
        elapsed = timedelta(0)

    failure: tuple[ActivationStage, ActivationStageStatus, str] | None = None
    if demo_failure_mode is not None:
        failure = _FAILURE_MAP.get(demo_failure_mode)

    items: list[ActivationStageItem] = []
    cascading_block = False
    for stage_def in _STAGES:
        if cascading_block:
            items.append(
                ActivationStageItem(
                    id=stage_def.stage,
                    label=stage_def.label,
                    status=ActivationStageStatus.blocked,
                )
            )
            continue

        status = _natural_status(stage_def, elapsed)

        if failure is not None and stage_def.stage == failure[0] and elapsed >= stage_def.end_at:
            status = failure[1]
            items.append(
                ActivationStageItem(
                    id=stage_def.stage,
                    label=stage_def.label,
                    status=status,
                    failure_reason=failure[2],
                )
            )
            cascading_block = True
            continue

        items.append(ActivationStageItem(id=stage_def.stage, label=stage_def.label, status=status))

    current_stage = _current_stage(items)
    completed_at: str | None = None
    if items[-1].status == ActivationStageStatus.complete:
        # The "activated" milestone landed at submitted_at + final end_at.
        # Use that wall-clock moment rather than `now`, otherwise polling
        # would shift `completedAt` forward on every poll.
        completed_at = (submitted_at + _STAGES[-1].end_at).isoformat()

    return OnboardingStatusResponse(
        submission_id=submission_id,
        customer_id=customer_id,
        current_stage=current_stage,
        stages=items,
        submitted_at=submitted_at.isoformat(),
        completed_at=completed_at,
        demo_failure_mode=demo_failure_mode,
    )


def _approved_response(
    submission_id: str,
    customer_id: str,
    submitted_at: datetime,
    approved_at: datetime,
) -> OnboardingStatusResponse:
    """Render an all-stages-complete response anchored on approved_at.

    Demo failure modes don't surface here — an explicit reviewer approval
    overrides any prior hold. completed_at uses approved_at (not _now_utc())
    so post-approve polls stay idempotent.
    """
    items = [
        ActivationStageItem(
            id=stage_def.stage,
            label=stage_def.label,
            status=ActivationStageStatus.complete,
        )
        for stage_def in _STAGES
    ]
    return OnboardingStatusResponse(
        submission_id=submission_id,
        customer_id=customer_id,
        current_stage=ActivationStage.activated,
        stages=items,
        submitted_at=submitted_at.isoformat(),
        completed_at=approved_at.isoformat(),
        demo_failure_mode=None,
    )


def _natural_status(stage_def: _StageDef, elapsed: timedelta) -> ActivationStageStatus:
    if elapsed < stage_def.start_at:
        return ActivationStageStatus.pending
    # Terminal milestone (start_at == end_at): no in_progress window.
    if stage_def.start_at == stage_def.end_at:
        return ActivationStageStatus.complete
    if elapsed < stage_def.end_at:
        return ActivationStageStatus.in_progress
    return ActivationStageStatus.complete


def _current_stage(items: list[ActivationStageItem]) -> ActivationStage:
    """Pick the 'current' stage for the UI's progress indicator.

    Priority order:
    1. earliest in_progress (the active timeline position),
    2. earliest failed (point of actual breakage — the cascade past it
       is `blocked` only because of the upstream failure, so the user
       wants to see WHERE it broke, not the tail),
    3. earliest blocked (action-required holds),
    4. latest complete (timeline finished cleanly),
    5. first pending (timeline hasn't started).
    """
    for status in (
        ActivationStageStatus.in_progress,
        ActivationStageStatus.failed,
        ActivationStageStatus.blocked,
    ):
        for item in items:
            if item.status == status:
                return item.id
    for item in reversed(items):
        if item.status == ActivationStageStatus.complete:
            return item.id
    return items[0].id


def _now_utc() -> datetime:
    return datetime.now(UTC)
