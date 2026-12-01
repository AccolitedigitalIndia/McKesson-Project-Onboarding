"""Demo onboarding-session seed.

Loads `app/data/seed_sessions.json` and applies each entry to the state
machine via the same `advance()` / `record_action()` calls the live HTTP
routes use. Gives the M1 dashboard a populated pipeline immediately on
startup, with each fixture's lifecycle state (in_review / submitted /
approved) chosen to match its verification narrative in `customers.json`.

Ownership convention: every seeded session is owned by `user-demo` (see
`seed_sessions.json`). The state-machine ownership check on
`/onboarding/save`, `/onboarding/submit`, `/onboarding/{id}/status`,
and `/onboarding/{id}/action` will 404 a request against a seeded
session unless one of two conditions holds:

  1. The caller's `sub` is `user-demo`. The mock-token route derives `sub`
     from the email's local-part, so `demo@example.com` → `user-demo`.
     Real IdP tokens would need their `sub` claim provisioned to match.
  2. DEMO_MODE is on. `/save` and `/submit` coerce the ownership key to
     `user-demo` via `_effective_user_id` (see
     `routes/onboarding.py:_DEMO_USER_ID`); `/status` switches to
     `state_machine.get_by_submission_id_any_user` and `/action` passes
     `csr_scope=True` to `state_machine.record_action`. Same outcome,
     different mechanisms.

Gated on the module-level `ENABLED` flag rather than an env var. Tests
flip it to False via an autouse fixture in `tests/conftest.py` so the
process-wide state machine stays clean across runs; tests that want
the seed (e.g. `test_demo_seed.py`) flip it back to True for the
duration via `monkeypatch.setattr`. Removed at H1 along with the
fixture customer store.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.auth import is_development_env
from app.data import customers_store
from app.logging import get_logger
from app.workflow import state_machine
from app.workflow.state_machine import IdempotencyError, OnboardingStep
from pydantic import BaseModel
from shared_api.schemas import (
    ApproveAction,
    InternalActionRequest,
    InternalActionType,
    OverrideWarningAction,
    PlaceHoldAction,
    RequestInfoAction,
)

log = get_logger(__name__)

# Module-level toggle. Default True so a fresh `uvicorn` boot seeds the
# state machine without any extra config. The conftest autouse fixture
# flips this to False for the test session (and individual tests that
# need the seed flip it back via monkeypatch.setattr).
ENABLED: bool = True

# `__file__` is `app/devtools/demo_seed.py`; .parent.parent → `app/`.
_SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "seed_sessions.json"


class _SeedAction(BaseModel):
    """One CSR action to apply after a session reaches `submitted`.

    Snake-case fields match the JSON fixture verbatim — no alias
    generator. The fixture is internal, so we don't carry the camelCase
    alias machinery the wire schemas use.
    """

    action_type: InternalActionType
    note: str | None = None
    verification_id: str | None = None


class _SeedSession(BaseModel):
    """One seeded onboarding session.

    `target_step` is the wizard step the seed walks the session up to —
    not every fixture should land at `submitted`. The pipeline narrative
    has customers spread across draft/in_review/approved (see the FE
    mock at `apps/web-customer/src/lib/internal/mockCustomerReview.ts`); this
    field lets the seed match that distribution. Default of `submitted`
    preserves earlier seed semantics for any fixture that omits it.

    `actions` may only be non-empty when `target_step == submitted` —
    record_action requires a submission_id, which is minted only on
    the submitted transition. Validated in `apply_seeded_sessions`.
    """

    customer_id: str
    user_id: str
    target_step: OnboardingStep = OnboardingStep.submitted
    actions: list[_SeedAction] = []


def _load_seed_sessions() -> list[_SeedSession]:
    with _SEED_PATH.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return [_SeedSession.model_validate(item) for item in raw]


def _build_action(seed: _SeedAction) -> InternalActionRequest:
    """Project a seed entry onto the discriminated-union request shape.

    The discriminator-by-action_type dispatch lives here so the seed
    fixture can keep a flat shape; pulling each variant's required fields
    out of the seed at this layer keeps the loader's Pydantic model from
    re-implementing the union's per-variant constraints.
    """
    if seed.action_type == InternalActionType.approve:
        return ApproveAction(action_type=seed.action_type, note=seed.note)
    if seed.action_type == InternalActionType.request_info:
        if seed.note is None:
            raise ValueError("request_info action requires a note")
        return RequestInfoAction(action_type=seed.action_type, note=seed.note)
    if seed.action_type == InternalActionType.place_hold:
        if seed.note is None:
            raise ValueError("place_hold action requires a note")
        return PlaceHoldAction(action_type=seed.action_type, note=seed.note)
    if seed.action_type == InternalActionType.override_warning:
        if seed.note is None or seed.verification_id is None:
            raise ValueError("override_warning action requires note + verification_id")
        return OverrideWarningAction(
            action_type=seed.action_type,
            note=seed.note,
            verification_id=seed.verification_id,
        )
    raise ValueError(f"Unknown action_type: {seed.action_type}")


def _walk_path(target: OnboardingStep) -> tuple[OnboardingStep, ...]:
    """Forward steps to advance through to land on `target`.

    Sessions start at `intake` (the default in `_SessionRecord`), so the
    walk skips `intake` and includes every step from `verify` up to and
    including `target`. Returns an empty tuple when the caller wants the
    session to stay at `intake`.
    """
    forward = (
        OnboardingStep.verify,
        OnboardingStep.documents,
        OnboardingStep.review,
        OnboardingStep.submitted,
    )
    if target == OnboardingStep.intake:
        return ()
    end = forward.index(target) + 1
    return forward[:end]


def apply_seeded_sessions() -> None:
    """Walk every fixture session through the state machine.

    Clears `_SESSION_STORE` first so a re-run produces deterministic
    state regardless of what the previous startup left behind. Uses the
    same per-step `advance()` calls the wizard uses — keeps the seed
    honest about transition rules rather than poking record fields.

    Raises ValueError if the fixture references a customer_id that isn't
    in `customers.json` — a typo'd seed entry would otherwise create a
    dangling state-machine session that 404s on `/customer/{id}`.
    """
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()

    sessions = _load_seed_sessions()
    known_customer_ids = {c.id for c in customers_store.list_all()}
    for session in sessions:
        if session.customer_id not in known_customer_ids:
            raise ValueError(
                f"seed_sessions.json references unknown customer_id "
                f"{session.customer_id!r}; fix the fixture or add the customer"
            )

    for session in sessions:
        if session.actions and session.target_step != OnboardingStep.submitted:
            # record_action needs a submission_id, which is minted only when
            # the session reaches `submitted`. Catch the inconsistency at
            # load time so a fixture typo doesn't silently drop the actions.
            raise ValueError(
                f"seed for {session.customer_id!r} declares actions but "
                f"target_step={session.target_step.value!r}; actions require "
                f"target_step='submitted'"
            )
        record = state_machine.get_or_create(session.customer_id, session.user_id)
        # Pin so the 24h TTL doesn't sweep every seed in one pass — the
        # dashboard read path doesn't refresh `updated_at`, so without
        # this the seeded pipeline silently disappears after a day of
        # container uptime. See `_evict_expired` in state_machine.py.
        record.pinned = True
        for step in _walk_path(session.target_step):
            state_machine.advance(session.customer_id, session.user_id, step)
        if session.target_step != OnboardingStep.submitted:
            # Pre-submit fixture — no submission_id, no actions to apply.
            # Skip the action loop and move on to the next seed entry.
            continue
        record = state_machine.get(session.customer_id, session.user_id)
        if record is None or record.submission_id is None:
            # Defensive: walking to `submitted` always mints a submission_id,
            # so reaching this branch indicates a state-machine bug rather
            # than a fixture issue. Warn loudly and skip — actions for this
            # session would silently no-op otherwise.
            log.warning(
                "seed_session_walk_incomplete",
                customer_id=session.customer_id,
                has_record=record is not None,
            )
            continue
        for seed_action in session.actions:
            try:
                applied = state_machine.record_action(
                    record.submission_id,
                    session.user_id,
                    _build_action(seed_action),
                )
            except IdempotencyError as exc:
                raise ValueError(
                    f"seed action {seed_action.action_type} for customer "
                    f"{session.customer_id!r} is idempotent: {exc}; "
                    f"check fixture for duplicate or conflicting actions"
                ) from exc
            if applied is None:
                # `record_action` returns None on unknown submission_id or
                # cross-user access. Either is a fixture-integrity bug
                # (we just minted the id and own the user_id) — fail loud
                # rather than let the action silently disappear.
                raise RuntimeError(
                    f"seed action {seed_action.action_type} no-op'd for "
                    f"submission {record.submission_id}; check fixture "
                    f"user_id consistency"
                )

    log.info("seeded_demo_sessions", count=len(state_machine._SESSION_STORE))


def seed_if_enabled() -> None:
    """Module-flag-gated entrypoint for `app.main`'s lifespan hook.

    Reads `ENABLED` at call time (not at import) so a test that flips
    the flag via `monkeypatch.setattr` between `create_app()` and
    `with TestClient(app)` is honored on the resulting lifespan.

    Refuses to seed outside the local/dev environment as defense in
    depth — even if a deploy lands with `ENABLED` left at its True
    default, fake state-machine data won't reach a non-dev environment.
    Mirrors `_require_safe_prod_config`'s posture in `app.main`.
    """
    if not ENABLED:
        return
    if not is_development_env():
        return
    log.warning("DEMO SEED ENABLED — pre-populating state machine; not production-safe")
    apply_seeded_sessions()
