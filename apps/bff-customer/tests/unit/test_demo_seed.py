"""Unit coverage for the fixture-driven demo seeder.

Validates JSON-shape assumptions and the discriminated-union dispatch
without going through TestClient/lifespan (those paths are exercised in
tests/integration/test_demo_seed.py).
"""

from __future__ import annotations

import pytest
from app.workflow.demo_seed import (
    _build_action,
    _load_seed_sessions,
    _SeedAction,
    _SeedSession,
)
from shared_api.schemas import (
    ApproveAction,
    InternalActionType,
    OverrideWarningAction,
    PlaceHoldAction,
    RequestInfoAction,
)


def test_load_seed_sessions_reads_fixture_with_expected_customers() -> None:
    sessions = _load_seed_sessions()
    customer_ids = [s.customer_id for s in sessions]
    assert customer_ids == [
        "cust-patel-ophthalmology",
        "cust-midwest-health-alliance",
        "cust-novamed-gpo",
        "cust-riverside-care",
        "cust-horizon-medical-supply",
    ]
    # Three pre-submit (no actions); NovaMed in_review via request_info;
    # Horizon approved. Mirrors the FE narrative in
    # `apps/web-customer/src/lib/internal/mockCustomerReview.ts`.
    by_id = {s.customer_id: s for s in sessions}
    assert by_id["cust-patel-ophthalmology"].actions == []
    assert by_id["cust-midwest-health-alliance"].actions == []
    assert by_id["cust-novamed-gpo"].actions[0].action_type == InternalActionType.request_info
    assert by_id["cust-riverside-care"].actions == []
    assert by_id["cust-horizon-medical-supply"].actions[0].action_type == InternalActionType.approve

    # Every seed entry binds to "user-demo", the constant the route
    # coerces to under DEMO_MODE (see _effective_user_id in
    # routes/onboarding.py). A future seed-file rename must update
    # both sides in lockstep — pin the contract here.
    assert all(s.user_id == "user-demo" for s in sessions)


def test_build_action_dispatches_each_variant() -> None:
    approve = _build_action(_SeedAction(action_type=InternalActionType.approve, note="ok"))
    assert isinstance(approve, ApproveAction)

    request = _build_action(
        _SeedAction(action_type=InternalActionType.request_info, note="re-upload")
    )
    assert isinstance(request, RequestInfoAction)

    hold = _build_action(_SeedAction(action_type=InternalActionType.place_hold, note="pending"))
    assert isinstance(hold, PlaceHoldAction)

    override = _build_action(
        _SeedAction(
            action_type=InternalActionType.override_warning,
            note="not required",
            verification_id="verif-x",
        )
    )
    assert isinstance(override, OverrideWarningAction)
    assert override.verification_id == "verif-x"


def test_build_action_requires_note_for_review_shifting_actions() -> None:
    # request_info, place_hold, and override_warning all require a note —
    # mirrors the discriminated-union schema's per-variant constraint.
    # Raised as ValueError (not assert) so PYTHONOPTIMIZE doesn't strip the check.
    for action_type in (
        InternalActionType.request_info,
        InternalActionType.place_hold,
    ):
        with pytest.raises(ValueError):
            _build_action(_SeedAction(action_type=action_type, note=None))


def test_build_action_override_warning_requires_verification_id() -> None:
    with pytest.raises(ValueError):
        _build_action(
            _SeedAction(
                action_type=InternalActionType.override_warning,
                note="..",
                verification_id=None,
            )
        )


def test_seed_session_model_validates_action_list() -> None:
    s = _SeedSession.model_validate(
        {
            "customer_id": "cust-x",
            "user_id": "user-1",
            "actions": [
                {"action_type": "approve", "note": "yes"},
            ],
        }
    )
    assert s.actions[0].action_type == InternalActionType.approve
