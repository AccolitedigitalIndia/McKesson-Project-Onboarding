"""Activation simulator — pure-function timeline tests.

Covers natural progression at representative time points and each
demo-failure mapping. The simulator is a pure function of `(submitted_at,
demo_failure_mode, now)` so tests pass `now` directly rather than
monkeypatching the wall clock.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from app.workflow.activation import compute_activation_status
from shared_api.schemas import ActivationStage, ActivationStageStatus, DemoFailureMode

_T0 = datetime(2026, 4, 28, 12, 0, 0, tzinfo=UTC)


def _at(seconds: float) -> datetime:
    return _T0 + timedelta(seconds=seconds)


def _status_by_stage(response, stage: ActivationStage) -> ActivationStageStatus:
    for item in response.stages:
        if item.id == stage:
            return item.status
    raise AssertionError(f"stage {stage} not in response")


def test_at_t_zero_only_queued_is_in_progress() -> None:
    r = compute_activation_status("sub-1", "cust-1", _T0, None, _at(0))
    assert r.current_stage == ActivationStage.queued
    assert _status_by_stage(r, ActivationStage.queued) == ActivationStageStatus.in_progress
    assert _status_by_stage(r, ActivationStage.broker_checks) == ActivationStageStatus.pending
    assert _status_by_stage(r, ActivationStage.activated) == ActivationStageStatus.pending
    assert r.completed_at is None


def test_mid_timeline_progression() -> None:
    # t=12s: queued/broker_checks complete, compliance_review in_progress.
    r = compute_activation_status("sub-1", "cust-1", _T0, None, _at(12))
    assert r.current_stage == ActivationStage.compliance_review
    assert _status_by_stage(r, ActivationStage.queued) == ActivationStageStatus.complete
    assert _status_by_stage(r, ActivationStage.broker_checks) == ActivationStageStatus.complete
    assert (
        _status_by_stage(r, ActivationStage.compliance_review) == ActivationStageStatus.in_progress
    )
    assert (
        _status_by_stage(r, ActivationStage.account_provisioning) == ActivationStageStatus.pending
    )
    assert _status_by_stage(r, ActivationStage.activated) == ActivationStageStatus.pending
    assert r.completed_at is None


def test_at_t_complete_all_stages_complete() -> None:
    # t=30s: past final end_at (25s). All stages complete; completed_at set.
    r = compute_activation_status("sub-1", "cust-1", _T0, None, _at(30))
    assert r.current_stage == ActivationStage.activated
    for stage in ActivationStage:
        assert _status_by_stage(r, stage) == ActivationStageStatus.complete
    # completedAt is anchored to submitted_at + 25s — not `now`. Otherwise
    # polling shifts the timestamp on every poll, breaking the
    # "demo-stable under repeated calls" contract.
    assert r.completed_at == (_T0 + timedelta(seconds=25)).isoformat()


def test_idempotent_for_fixed_now() -> None:
    # Same (submitted_at, failure_mode, now) → equal response. This is the
    # contract that makes /status pollable without race conditions.
    a = compute_activation_status("sub-1", "cust-1", _T0, None, _at(7))
    b = compute_activation_status("sub-1", "cust-1", _T0, None, _at(7))
    assert a == b


def test_negative_elapsed_is_clamped_to_zero() -> None:
    # Clock skew: now is BEFORE submitted_at. Treat as t=0 rather than
    # crashing — the request shouldn't 500 because of seconds of drift.
    r = compute_activation_status("sub-1", "cust-1", _T0, None, _T0 - timedelta(seconds=5))
    assert r.current_stage == ActivationStage.queued
    assert _status_by_stage(r, ActivationStage.queued) == ActivationStageStatus.in_progress


def test_broker_timeout_fails_at_stage_end_and_blocks_downstream() -> None:
    # Pre-end_at: stage is still in_progress (the demo audience sees it
    # spinning before it reports failure).
    r_mid = compute_activation_status(
        "sub-1", "cust-1", _T0, DemoFailureMode.broker_timeout, _at(6)
    )
    assert (
        _status_by_stage(r_mid, ActivationStage.broker_checks) == ActivationStageStatus.in_progress
    )

    # Post-end_at: failure surfaces; downstream cascades to blocked.
    r = compute_activation_status("sub-1", "cust-1", _T0, DemoFailureMode.broker_timeout, _at(12))
    assert r.current_stage == ActivationStage.broker_checks
    assert _status_by_stage(r, ActivationStage.queued) == ActivationStageStatus.complete
    assert _status_by_stage(r, ActivationStage.broker_checks) == ActivationStageStatus.failed
    assert _status_by_stage(r, ActivationStage.compliance_review) == ActivationStageStatus.blocked
    assert (
        _status_by_stage(r, ActivationStage.account_provisioning) == ActivationStageStatus.blocked
    )
    assert _status_by_stage(r, ActivationStage.activated) == ActivationStageStatus.blocked
    # No completedAt — timeline broke.
    assert r.completed_at is None
    # Echo the mode back so the UI can label the demo path.
    assert r.demo_failure_mode == DemoFailureMode.broker_timeout
    # Failure reason attaches to the failing stage only.
    failing = next(s for s in r.stages if s.id == ActivationStage.broker_checks)
    assert failing.failure_reason is not None


def test_compliance_hold_invisible_before_end_at() -> None:
    # Pre-end_at (t<18s): compliance_review is in_progress with no
    # indication of the upcoming hold. This is intentional — the demo
    # audience sees the stage spinning before the hold announces
    # itself — so pin the behavior.
    r = compute_activation_status("sub-1", "cust-1", _T0, DemoFailureMode.compliance_hold, _at(15))
    assert (
        _status_by_stage(r, ActivationStage.compliance_review) == ActivationStageStatus.in_progress
    )
    # Cascade hasn't fired yet — downstream still pending.
    assert (
        _status_by_stage(r, ActivationStage.account_provisioning) == ActivationStageStatus.pending
    )
    # No failure_reason on the in_progress stage.
    by_id = {s.id: s for s in r.stages}
    assert by_id[ActivationStage.compliance_review].failure_reason is None


def test_compliance_hold_blocks_review_and_downstream() -> None:
    r = compute_activation_status("sub-1", "cust-1", _T0, DemoFailureMode.compliance_hold, _at(20))
    assert r.current_stage == ActivationStage.compliance_review
    assert _status_by_stage(r, ActivationStage.broker_checks) == ActivationStageStatus.complete
    assert _status_by_stage(r, ActivationStage.compliance_review) == ActivationStageStatus.blocked
    assert (
        _status_by_stage(r, ActivationStage.account_provisioning) == ActivationStageStatus.blocked
    )


def test_activation_failure_invisible_before_end_at() -> None:
    # Pre-end_at (t<25s): account_provisioning is in_progress, activated
    # is pending — same demo-narrative reason as compliance_hold.
    r = compute_activation_status(
        "sub-1", "cust-1", _T0, DemoFailureMode.activation_failure, _at(22)
    )
    assert (
        _status_by_stage(r, ActivationStage.account_provisioning)
        == ActivationStageStatus.in_progress
    )
    assert _status_by_stage(r, ActivationStage.activated) == ActivationStageStatus.pending


def test_activation_failure_fails_provisioning() -> None:
    r = compute_activation_status(
        "sub-1", "cust-1", _T0, DemoFailureMode.activation_failure, _at(30)
    )
    assert r.current_stage == ActivationStage.account_provisioning
    assert _status_by_stage(r, ActivationStage.account_provisioning) == ActivationStageStatus.failed
    assert _status_by_stage(r, ActivationStage.activated) == ActivationStageStatus.blocked


@pytest.mark.parametrize(
    ("seconds", "expected_current"),
    [
        (0, ActivationStage.queued),
        (3.9, ActivationStage.queued),
        (4, ActivationStage.broker_checks),
        (9.9, ActivationStage.broker_checks),
        (10, ActivationStage.compliance_review),
        (17.9, ActivationStage.compliance_review),
        (18, ActivationStage.account_provisioning),
        (24.9, ActivationStage.account_provisioning),
        (25, ActivationStage.activated),
        (1000, ActivationStage.activated),
    ],
)
def test_current_stage_at_boundaries(seconds: float, expected_current: ActivationStage) -> None:
    r = compute_activation_status("sub-1", "cust-1", _T0, None, _at(seconds))
    assert r.current_stage == expected_current


def test_approved_at_short_circuits_to_all_stages_complete() -> None:
    # B1.9 approve action: even early in the natural timeline, an explicit
    # approval flips every stage to complete. The simulator no longer cares
    # about elapsed time once approved_at is set.
    approved_at = _at(2)
    r = compute_activation_status("sub-1", "cust-1", _T0, None, _at(3), approved_at=approved_at)
    assert r.current_stage == ActivationStage.activated
    for stage in ActivationStage:
        assert _status_by_stage(r, stage) == ActivationStageStatus.complete
    # completedAt anchors on approved_at, not `now` — otherwise post-approve
    # polls would walk the timestamp forward forever.
    assert r.completed_at == approved_at.isoformat()


def test_approved_at_supersedes_compliance_hold() -> None:
    # If a hold was placed and later overridden by approve, approve wins.
    # The activation simulator treats approved_at as terminal regardless of
    # demo_failure_mode.
    approved_at = _at(20)
    r = compute_activation_status(
        "sub-1",
        "cust-1",
        _T0,
        DemoFailureMode.compliance_hold,
        _at(30),
        approved_at=approved_at,
    )
    assert r.current_stage == ActivationStage.activated
    assert _status_by_stage(r, ActivationStage.compliance_review) == ActivationStageStatus.complete
    assert r.completed_at == approved_at.isoformat()
