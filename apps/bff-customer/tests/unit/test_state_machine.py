"""B1.5 onboarding state machine.

Tests cover ownership semantics, transition guards, idempotent
re-onboarding, and the 24h TTL eviction path. The store is module-level
so an autouse fixture clears it between tests.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from app.workflow import state_machine
from app.workflow.state_machine import (
    IdempotencyError,
    InvalidTransitionError,
    OnboardingStep,
    advance,
    derive_onboarding_status,
    get,
    get_by_submission_id,
    get_by_submission_id_any_user,
    get_or_create,
    get_session_for_customer,
    record_action,
    record_document,
    record_field,
    reset,
    set_archetype,
    set_demo_failure_mode,
)
from shared_api.schemas import (
    ApproveAction,
    ArchetypeEnum,
    ClassificationConfidence,
    DemoFailureMode,
    InternalActionType,
    OnboardingStatusEnum,
    OverrideWarningAction,
    PlaceHoldAction,
    RequestInfoAction,
)


@pytest.fixture(autouse=True)
def _clear_session_store() -> Iterator[None]:
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()
    yield
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()


def test_get_or_create_returns_initial_state() -> None:
    s = get_or_create("cust-test", "user-1")
    assert s.customer_id == "cust-test"
    assert s.user_id == "user-1"
    assert s.archetype is None
    assert s.confidence is None
    assert s.current_step == OnboardingStep.intake
    assert s.fields == {}
    assert s.documents == []
    assert s.submission_id is None
    assert s.submitted_at is None
    assert s.demo_failure_mode is None


def test_get_or_create_is_idempotent_for_same_user() -> None:
    a = get_or_create("cust-test", "user-1")
    b = get_or_create("cust-test", "user-1")
    # Same record (not just equal) — preserves any state already accumulated.
    assert a is b


def test_get_or_create_rejects_cross_user_collision() -> None:
    # Two callers fighting over the same customer_id is a bug; raise loudly
    # rather than silently merging or overwriting.
    get_or_create("cust-test", "user-1")
    with pytest.raises(PermissionError):
        get_or_create("cust-test", "user-2")


def test_get_returns_none_for_other_users_session() -> None:
    # Unlike get_or_create, get() is the read API used by routes — they
    # surface "owned by someone else" as 404, so this returns None.
    get_or_create("cust-test", "user-1")
    assert get("cust-test", "user-2") is None


def test_get_returns_none_for_unknown_customer() -> None:
    assert get("cust-nope", "user-1") is None


def test_set_archetype_persists_across_calls() -> None:
    get_or_create("cust-test", "user-1")
    set_archetype(
        "cust-test",
        "user-1",
        ArchetypeEnum.independent_pharmacy,
        ClassificationConfidence.high,
    )
    s = get("cust-test", "user-1")
    assert s is not None
    assert s.archetype == ArchetypeEnum.independent_pharmacy
    assert s.confidence == ClassificationConfidence.high


def test_record_field_accumulates_data() -> None:
    get_or_create("cust-test", "user-1")
    record_field("cust-test", "user-1", "dea", "DE9876543")
    record_field("cust-test", "user-1", "npi", "1234567890")
    s = get("cust-test", "user-1")
    assert s is not None
    assert s.fields == {"dea": "DE9876543", "npi": "1234567890"}


def test_record_document_dedupes() -> None:
    # Re-recording the same upload_id is a no-op rather than appending —
    # mirrors how the upload flow may retry under network blips.
    get_or_create("cust-test", "user-1")
    record_document("cust-test", "user-1", "upl-abc")
    record_document("cust-test", "user-1", "upl-abc")
    record_document("cust-test", "user-1", "upl-def")
    s = get("cust-test", "user-1")
    assert s is not None
    assert s.documents == ["upl-abc", "upl-def"]


def test_advance_moves_through_forward_order() -> None:
    get_or_create("cust-test", "user-1")
    s = advance("cust-test", "user-1", OnboardingStep.verify)
    assert s.current_step == OnboardingStep.verify
    s = advance("cust-test", "user-1", OnboardingStep.documents)
    assert s.current_step == OnboardingStep.documents


def test_advance_to_same_step_is_idempotent() -> None:
    get_or_create("cust-test", "user-1")
    advance("cust-test", "user-1", OnboardingStep.verify)
    s = advance("cust-test", "user-1", OnboardingStep.verify)
    assert s.current_step == OnboardingStep.verify


def test_advance_rejects_backward_transition() -> None:
    get_or_create("cust-test", "user-1")
    advance("cust-test", "user-1", OnboardingStep.verify)
    advance("cust-test", "user-1", OnboardingStep.documents)
    with pytest.raises(InvalidTransitionError):
        advance("cust-test", "user-1", OnboardingStep.intake)


def test_advance_rejects_forward_jump_over_intermediate_steps() -> None:
    # Strict step-by-step. The state machine is the structural enforcement
    # that a session can't reach `submitted` without passing through verify,
    # documents, and review first. If you find yourself loosening this,
    # check whether you actually need a separate force-state helper for
    # the demo path instead.
    get_or_create("cust-test", "user-1")
    with pytest.raises(InvalidTransitionError):
        advance("cust-test", "user-1", OnboardingStep.documents)
    with pytest.raises(InvalidTransitionError):
        advance("cust-test", "user-1", OnboardingStep.submitted)


def _walk_to(customer_id: str, user_id: str, target: OnboardingStep) -> None:
    """Walk a session from its current step up to `target` one step at a time.

    Tests need this because `advance()` is strict step-by-step. Keeping
    the helper inline rather than module-level so it stays adjacent to
    the tests that depend on it.
    """
    forward = (
        OnboardingStep.intake,
        OnboardingStep.verify,
        OnboardingStep.documents,
        OnboardingStep.review,
        OnboardingStep.submitted,
    )
    target_idx = forward.index(target)
    for step in forward[1 : target_idx + 1]:
        advance(customer_id, user_id, step)


def test_advance_to_submitted_assigns_submission_id() -> None:
    get_or_create("cust-test", "user-1")
    _walk_to("cust-test", "user-1", OnboardingStep.submitted)
    s = state_machine._SESSION_STORE["cust-test"]
    assert s.current_step == OnboardingStep.submitted
    assert s.submission_id is not None
    assert s.submission_id.startswith("sub-")
    # submitted_at stamps once when the id is minted — subsequent reads
    # of the timeline (via /status) read this value, not wall-clock now.
    assert s.submitted_at is not None


def test_advance_to_submitted_registers_submission_index() -> None:
    # /onboarding/{id}/status resolves submission_id → customer_id via
    # this index. Advance must populate it eagerly.
    get_or_create("cust-test", "user-1")
    _walk_to("cust-test", "user-1", OnboardingStep.submitted)
    submission_id = state_machine._SESSION_STORE["cust-test"].submission_id
    assert submission_id is not None
    assert state_machine._SUBMISSION_INDEX[submission_id] == "cust-test"


def test_advance_to_submitted_is_idempotent_about_id() -> None:
    # Re-advancing to submitted should NOT mint a new submission_id —
    # the original is the artifact that was returned to the caller.
    get_or_create("cust-test", "user-1")
    _walk_to("cust-test", "user-1", OnboardingStep.submitted)
    first_id = state_machine._SESSION_STORE["cust-test"].submission_id
    first_at = state_machine._SESSION_STORE["cust-test"].submitted_at
    advance("cust-test", "user-1", OnboardingStep.submitted)  # idempotent self-loop
    second_id = state_machine._SESSION_STORE["cust-test"].submission_id
    second_at = state_machine._SESSION_STORE["cust-test"].submitted_at
    assert first_id == second_id
    assert first_at == second_at


def test_get_by_submission_id_returns_session_for_owner() -> None:
    get_or_create("cust-test", "user-1")
    _walk_to("cust-test", "user-1", OnboardingStep.submitted)
    submission_id = state_machine._SESSION_STORE["cust-test"].submission_id
    assert submission_id is not None
    s = get_by_submission_id(submission_id, "user-1")
    assert s is not None
    assert s.customer_id == "cust-test"


def test_get_by_submission_id_returns_none_for_other_user() -> None:
    # Same 404-not-403 contract as get(): cross-user lookup returns None.
    get_or_create("cust-test", "user-1")
    _walk_to("cust-test", "user-1", OnboardingStep.submitted)
    submission_id = state_machine._SESSION_STORE["cust-test"].submission_id
    assert submission_id is not None
    assert get_by_submission_id(submission_id, "user-2") is None


def test_get_by_submission_id_returns_none_for_unknown_id() -> None:
    assert get_by_submission_id("sub-does-not-exist", "user-1") is None


def test_get_by_submission_id_any_user_refuses_outside_demo_mode() -> None:
    # Hard guard against silent ownership bypass: the CSR-scope helper
    # must raise outside DEMO_MODE so a future caller can't drop the
    # ownership check by switching helpers without also gating on
    # is_demo_mode(). The autouse `_mock_auth_env` fixture in
    # tests/conftest.py keeps DEMO_MODE delenv'd by default.
    with pytest.raises(RuntimeError, match="DEMO_MODE-only"):
        get_by_submission_id_any_user("sub-anything")


def test_get_by_submission_id_any_user_works_under_demo_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")
    get_or_create("cust-test", "user-a")
    _walk_to("cust-test", "user-a", OnboardingStep.submitted)
    submission_id = state_machine._SESSION_STORE["cust-test"].submission_id
    assert submission_id is not None
    # Lookup by ANY user_id (or none at all) succeeds — that's the point.
    record = get_by_submission_id_any_user(submission_id)
    assert record is not None
    assert record.customer_id == "cust-test"
    assert record.user_id == "user-a"  # original owner preserved on the record


def test_get_by_submission_id_bumps_updated_at_to_keep_polling_alive() -> None:
    # /status polls call get_by_submission_id; without bumping updated_at,
    # a session that's only being polled (post-submit, no further /save)
    # would age out at 24h. The bump turns updated_at into "last activity"
    # for submitted records. Verifies the contract documented on the helper.
    get_or_create("cust-test", "user-1")
    _walk_to("cust-test", "user-1", OnboardingStep.submitted)
    submission_id = state_machine._SESSION_STORE["cust-test"].submission_id
    assert submission_id is not None

    # Backdate updated_at well past a poll-only session would survive.
    stale = datetime.now(UTC) - timedelta(hours=20)
    state_machine._SESSION_STORE["cust-test"].updated_at = stale

    s = get_by_submission_id(submission_id, "user-1")
    assert s is not None
    assert s.updated_at > stale


def test_set_demo_failure_mode_persists() -> None:
    get_or_create("cust-test", "user-1")
    set_demo_failure_mode("cust-test", "user-1", DemoFailureMode.broker_timeout)
    s = get("cust-test", "user-1")
    assert s is not None
    assert s.demo_failure_mode == DemoFailureMode.broker_timeout


def test_set_demo_failure_mode_can_clear() -> None:
    # Passing None clears any previously-set mode — supports a "retry
    # without failure" demo path.
    get_or_create("cust-test", "user-1")
    set_demo_failure_mode("cust-test", "user-1", DemoFailureMode.compliance_hold)
    set_demo_failure_mode("cust-test", "user-1", None)
    s = get("cust-test", "user-1")
    assert s is not None
    assert s.demo_failure_mode is None


def test_advance_requires_existing_session() -> None:
    # Calling advance without first creating the session should fail loudly,
    # not silently create one — that path goes through get_or_create.
    with pytest.raises(KeyError):
        advance("cust-nope", "user-1", OnboardingStep.verify)


def test_reset_clears_fields_and_archetype_but_keeps_record() -> None:
    get_or_create("cust-test", "user-1")
    set_archetype(
        "cust-test",
        "user-1",
        ArchetypeEnum.independent_pharmacy,
        ClassificationConfidence.high,
    )
    record_field("cust-test", "user-1", "dea", "DE9876543")
    record_document("cust-test", "user-1", "upl-abc")
    _walk_to("cust-test", "user-1", OnboardingStep.submitted)
    set_demo_failure_mode("cust-test", "user-1", DemoFailureMode.broker_timeout)
    pre_reset_submission_id = state_machine._SESSION_STORE["cust-test"].submission_id
    assert pre_reset_submission_id is not None

    s = reset("cust-test", "user-1")
    assert s.archetype is None
    assert s.confidence is None
    assert s.current_step == OnboardingStep.intake
    assert s.fields == {}
    assert s.documents == []
    assert s.submission_id is None
    assert s.submitted_at is None
    assert s.demo_failure_mode is None
    # Index entry for the discarded submission_id is dropped — otherwise
    # /status would resolve to a now-unrelated session post-reset.
    assert pre_reset_submission_id not in state_machine._SUBMISSION_INDEX
    # Same customer_id remains accessible to the same user — no second mint.
    assert get("cust-test", "user-1") is s


def test_reset_clears_pinned_flag() -> None:
    # A reset session is no longer a fixture — it's an empty, intake-stage
    # record that should follow the normal 24h TTL. Leaving `pinned=True`
    # after reset would make a demo-reset record permanently un-evictable,
    # leaking it past the lifecycle it was meant to model.
    get_or_create("cust-test", "user-1")
    state_machine._SESSION_STORE["cust-test"].pinned = True
    s = reset("cust-test", "user-1")
    assert s.pinned is False


def test_other_user_cannot_mutate_session() -> None:
    # Mutators use _require, which calls get() — cross-user reads return
    # None and _require raises KeyError.
    get_or_create("cust-test", "user-1")
    with pytest.raises(KeyError):
        set_archetype(
            "cust-test",
            "user-2",
            ArchetypeEnum.independent_pharmacy,
            ClassificationConfidence.high,
        )


def test_evicts_records_older_than_ttl() -> None:
    # Eviction runs at every public function entry. Backdate one record
    # past the 24h TTL and trigger eviction by reading a different customer.
    get_or_create("cust-old", "user-1")
    state_machine._SESSION_STORE["cust-old"].updated_at = datetime.now(UTC) - timedelta(hours=25)
    # Any public call evicts.
    get_or_create("cust-fresh", "user-2")
    assert "cust-old" not in state_machine._SESSION_STORE
    assert "cust-fresh" in state_machine._SESSION_STORE


def test_eviction_clears_submission_index_entry() -> None:
    # If a submitted session ages out, its index entry must go too —
    # otherwise the index would point at a now-evicted record.
    get_or_create("cust-old", "user-1")
    _walk_to("cust-old", "user-1", OnboardingStep.submitted)
    submission_id = state_machine._SESSION_STORE["cust-old"].submission_id
    assert submission_id is not None
    state_machine._SESSION_STORE["cust-old"].updated_at = datetime.now(UTC) - timedelta(hours=25)
    get_or_create("cust-fresh", "user-2")  # triggers eviction
    assert submission_id not in state_machine._SUBMISSION_INDEX


def test_get_evicts_then_returns_none_for_expired_record() -> None:
    # A long-lived poll session never re-enters get_or_create; eviction
    # must still run from the read path.
    get_or_create("cust-test", "user-1")
    state_machine._SESSION_STORE["cust-test"].updated_at = datetime.now(UTC) - timedelta(hours=25)
    assert get("cust-test", "user-1") is None
    assert "cust-test" not in state_machine._SESSION_STORE


def test_pinned_record_survives_eviction_past_ttl() -> None:
    # Demo-seed fixtures pin their records so a long-running dev container
    # doesn't silently lose the seeded pipeline view at the 24h boundary —
    # the dashboard read path (`get_session_for_customer`) doesn't refresh
    # `updated_at`, so seeded sessions would otherwise expire in one pass.
    get_or_create("cust-pinned", "user-1")
    state_machine._SESSION_STORE["cust-pinned"].pinned = True
    state_machine._SESSION_STORE["cust-pinned"].updated_at = datetime.now(UTC) - timedelta(hours=25)
    state_machine._evict_expired(datetime.now(UTC))
    assert "cust-pinned" in state_machine._SESSION_STORE


def test_pinned_submitted_record_keeps_submission_index_entry() -> None:
    # The submission-index drop is wired to eviction; pinned records must
    # also keep their index entry so /onboarding/{id}/status keeps resolving.
    get_or_create("cust-pinned", "user-1")
    _walk_to("cust-pinned", "user-1", OnboardingStep.submitted)
    state_machine._SESSION_STORE["cust-pinned"].pinned = True
    submission_id = state_machine._SESSION_STORE["cust-pinned"].submission_id
    assert submission_id is not None
    state_machine._SESSION_STORE["cust-pinned"].updated_at = datetime.now(UTC) - timedelta(hours=25)
    state_machine._evict_expired(datetime.now(UTC))
    assert submission_id in state_machine._SUBMISSION_INDEX


# ─── record_action — B1.9 internal-action endpoint backing helper ──────────


def _submitted_session(customer_id: str, user_id: str) -> str:
    """Walk a session to `submitted` and return its minted submission_id."""
    get_or_create(customer_id, user_id)
    _walk_to(customer_id, user_id, OnboardingStep.submitted)
    submission_id = state_machine._SESSION_STORE[customer_id].submission_id
    assert submission_id is not None
    return submission_id


def test_record_action_returns_none_for_unknown_submission() -> None:
    # Same 404-not-403 contract as get_by_submission_id: route maps None → 404
    # so a probing user can't enumerate by id.
    approve = ApproveAction(action_type=InternalActionType.approve)
    assert record_action("sub-nope", "user-1", approve) is None


def test_record_action_returns_none_for_foreign_user() -> None:
    submission_id = _submitted_session("cust-test", "user-1")
    approve = ApproveAction(action_type=InternalActionType.approve)
    assert record_action(submission_id, "user-2", approve) is None


def test_record_action_approve_sets_approved_at_and_appends_audit() -> None:
    submission_id = _submitted_session("cust-test", "user-1")
    record = record_action(
        submission_id, "user-1", ApproveAction(action_type=InternalActionType.approve, note="LGTM")
    )
    assert record is not None
    assert record.approved_at is not None
    assert len(record.audit_log) == 1
    entry = record.audit_log[0]
    assert entry.action_type == InternalActionType.approve
    assert entry.note == "LGTM"
    assert entry.actor_user_id == "user-1"
    assert entry.verification_id is None


def test_record_action_double_approve_raises_idempotency_error() -> None:
    submission_id = _submitted_session("cust-test", "user-1")
    approve = ApproveAction(action_type=InternalActionType.approve)
    record_action(submission_id, "user-1", approve)
    with pytest.raises(IdempotencyError):
        record_action(submission_id, "user-1", approve)


def test_record_action_request_info_appends_audit_only() -> None:
    # No flags change; only the audit log grows. status response would be
    # identical to a status read with no action.
    submission_id = _submitted_session("cust-test", "user-1")
    before = state_machine._SESSION_STORE["cust-test"]
    snapshot_approved_at = before.approved_at
    snapshot_demo_failure_mode = before.demo_failure_mode
    record = record_action(
        submission_id,
        "user-1",
        RequestInfoAction(action_type=InternalActionType.request_info, note="Need W-9"),
    )
    assert record is not None
    assert record.approved_at == snapshot_approved_at
    assert record.demo_failure_mode == snapshot_demo_failure_mode
    assert len(record.audit_log) == 1
    assert record.audit_log[0].action_type == InternalActionType.request_info
    assert record.audit_log[0].note == "Need W-9"


def test_record_action_place_hold_sets_demo_failure_mode() -> None:
    # Reuses DemoFailureMode.compliance_hold so the existing activation
    # simulator's compliance_review → blocked path renders the held state.
    submission_id = _submitted_session("cust-test", "user-1")
    record = record_action(
        submission_id,
        "user-1",
        PlaceHoldAction(action_type=InternalActionType.place_hold, note="Pending diligence"),
    )
    assert record is not None
    assert record.demo_failure_mode == DemoFailureMode.compliance_hold
    assert len(record.audit_log) == 1
    assert record.audit_log[0].action_type == InternalActionType.place_hold


def test_record_action_double_hold_raises_idempotency_error() -> None:
    submission_id = _submitted_session("cust-test", "user-1")
    record_action(
        submission_id,
        "user-1",
        PlaceHoldAction(action_type=InternalActionType.place_hold, note="hold"),
    )
    with pytest.raises(IdempotencyError):
        record_action(
            submission_id,
            "user-1",
            PlaceHoldAction(action_type=InternalActionType.place_hold, note="hold again"),
        )


def test_record_action_override_warning_records_verification_id_in_audit_log() -> None:
    submission_id = _submitted_session("cust-test", "user-1")
    record = record_action(
        submission_id,
        "user-1",
        OverrideWarningAction(
            action_type=InternalActionType.override_warning,
            note="Patel HIN auto-initiated; safe to override",
            verification_id="verif-patel-hin",
        ),
    )
    assert record is not None
    assert record.audit_log[0].action_type == InternalActionType.override_warning
    assert record.audit_log[0].verification_id == "verif-patel-hin"


def test_record_action_override_warning_can_repeat_without_409() -> None:
    # Overrides stack — a reviewer might revisit and re-justify. The audit
    # log captures every call; there's no idempotency check because
    # re-overriding the same warning is a legitimate audit event.
    submission_id = _submitted_session("cust-test", "user-1")
    for _ in range(2):
        record_action(
            submission_id,
            "user-1",
            OverrideWarningAction(
                action_type=InternalActionType.override_warning,
                note="override",
                verification_id="verif-patel-hin",
            ),
        )
    record = state_machine._SESSION_STORE["cust-test"]
    assert len(record.audit_log) == 2
    assert all(e.verification_id == "verif-patel-hin" for e in record.audit_log)


# B1.9 follow-on: high-level OnboardingStatusEnum projection used by the
# customer surface. Covers the four reachable states plus the
# override_warning carve-out.


def _walk_to_submitted(customer_id: str = "cust-test", user_id: str = "user-1") -> None:
    get_or_create(customer_id, user_id)
    for step in ("verify", "documents", "review", "submitted"):
        advance(customer_id, user_id, OnboardingStep(step))


def test_derive_status_draft_when_not_submitted() -> None:
    record = get_or_create("cust-test", "user-1")
    assert derive_onboarding_status(record) == OnboardingStatusEnum.draft


def test_derive_status_submitted_when_no_actions() -> None:
    _walk_to_submitted()
    record = state_machine._SESSION_STORE["cust-test"]
    assert derive_onboarding_status(record) == OnboardingStatusEnum.submitted


def test_derive_status_in_review_after_place_hold() -> None:
    _walk_to_submitted()
    record_action(
        state_machine._SESSION_STORE["cust-test"].submission_id or "",
        "user-1",
        PlaceHoldAction(
            action_type=InternalActionType.place_hold,
            note="needs compliance review",
        ),
    )
    record = state_machine._SESSION_STORE["cust-test"]
    assert derive_onboarding_status(record) == OnboardingStatusEnum.in_review


def test_derive_status_in_review_after_request_info() -> None:
    _walk_to_submitted()
    record_action(
        state_machine._SESSION_STORE["cust-test"].submission_id or "",
        "user-1",
        RequestInfoAction(
            action_type=InternalActionType.request_info,
            note="please re-upload DEA cert",
        ),
    )
    record = state_machine._SESSION_STORE["cust-test"]
    assert derive_onboarding_status(record) == OnboardingStatusEnum.in_review


def test_derive_status_approved_after_approve() -> None:
    _walk_to_submitted()
    record_action(
        state_machine._SESSION_STORE["cust-test"].submission_id or "",
        "user-1",
        ApproveAction(action_type=InternalActionType.approve, note="LGTM"),
    )
    record = state_machine._SESSION_STORE["cust-test"]
    assert derive_onboarding_status(record) == OnboardingStatusEnum.approved


def test_derive_status_approved_supersedes_prior_place_hold() -> None:
    # Branch order: approved_at is checked before the audit-log scan, so a
    # submission that was held then approved resolves to `approved` (not
    # `in_review`). Guards against a refactor that reorders the branches —
    # the audit log is append-only, so the place_hold entry sticks around.
    _walk_to_submitted()
    submission_id = state_machine._SESSION_STORE["cust-test"].submission_id or ""
    record_action(
        submission_id,
        "user-1",
        PlaceHoldAction(
            action_type=InternalActionType.place_hold,
            note="awaiting compliance review",
        ),
    )
    record_action(
        submission_id,
        "user-1",
        ApproveAction(action_type=InternalActionType.approve, note="cleared"),
    )
    record = state_machine._SESSION_STORE["cust-test"]
    # Sanity: the place_hold entry is still in the audit log; the helper just
    # short-circuits on approved_at before reaching it.
    assert any(e.action_type == InternalActionType.place_hold for e in record.audit_log)
    assert derive_onboarding_status(record) == OnboardingStatusEnum.approved


def test_derive_status_override_warning_alone_keeps_submitted() -> None:
    # override_warning clears a specific verification flag but doesn't
    # shift the lifecycle — a submission with only override_warning
    # entries still presents as `submitted`.
    _walk_to_submitted()
    record_action(
        state_machine._SESSION_STORE["cust-test"].submission_id or "",
        "user-1",
        OverrideWarningAction(
            action_type=InternalActionType.override_warning,
            note="HIN not required for this archetype",
            verification_id="verif-patel-hin",
        ),
    )
    record = state_machine._SESSION_STORE["cust-test"]
    assert derive_onboarding_status(record) == OnboardingStatusEnum.submitted


# get_session_for_customer is the no-ACL read used by the M1 CSR surface.


def test_get_session_for_customer_returns_record_regardless_of_owner() -> None:
    get_or_create("cust-test", "user-1")
    # Different user from the session owner — the user-scoped get() returns
    # None for this caller, but get_session_for_customer should still find
    # the record because it bypasses the ACL.
    assert get("cust-test", "user-2") is None
    record = get_session_for_customer("cust-test")
    assert record is not None
    assert record.customer_id == "cust-test"
    assert record.user_id == "user-1"


def test_get_session_for_customer_returns_none_for_unknown_customer() -> None:
    assert get_session_for_customer("cust-nope") is None
