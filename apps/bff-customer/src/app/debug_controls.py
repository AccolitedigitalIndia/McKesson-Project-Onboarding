"""Module-level state backing /debug/controls (B1.7).

Single global facilitator switchboard, shared across all authed users.
Module-level dict pattern mirrors `routes/documents.py:_UPLOAD_STORE` and
`workflow/state_machine.py:_SESSION_STORE` — tests reset state via an
autouse fixture in `conftest.py`.

Read helpers are the integration point for downstream consumers
(documents, brokers, intake, onboarding/status). Each helper short-circuits
to "no override" (None / False) when DEMO_MODE is off, so a route that
forgets its own gate still degrades safely.

The route layer (devtools/debug.py) is responsible for the user-facing
gate (404 outside DEMO_MODE) and rate limiting; this module is HTTP-
agnostic.

Single-worker assumption: with `--workers N` (N > 1) each worker has
its own copy of `_DEBUG_CONTROLS_STATE`; a PUT on worker A is invisible
to worker B. The PoC runs single-worker; H1 must lift this to a shared
store before any horizontal-scaling step.

Each helper uses `cast()` on the Pydantic field access because the
project's mypy strict config does not load the pydantic-mypy plugin —
without it, BaseModel attribute access types as Any and trips
`warn_return_any`. The cast re-narrows to the field's declared type,
which is the runtime source of truth.
"""

from __future__ import annotations

from typing import cast

from app.auth import is_demo_mode
from shared_api.schemas import (
    AccreditationLookupStatusEnum,
    ActivationOverride,
    CreditLookupStatusEnum,
    DeaLookupStatusEnum,
    DebugControlsState,
)

__all__ = [
    "clear_state",
    "get_activation_override",
    "get_broker_override",
    "get_claude_timeout",
    "get_document_override",
    "get_state",
    "set_state",
]


# Default-construct = "no overrides set". Stored as a single
# DebugControlsState so a PUT replaces the whole object in one
# rebinding; per-flag toggle endpoints would expose partial-state
# windows during a multi-flag flip (await points between requests let
# a reader see flag A's new value with flag B still on the old one),
# which the facilitator would experience as a flaky toggle.
_DEBUG_CONTROLS_STATE: DebugControlsState = DebugControlsState()


def get_state() -> DebugControlsState:
    return _DEBUG_CONTROLS_STATE


def set_state(state: DebugControlsState) -> DebugControlsState:
    """Replace-style: missing fields on the inbound model reset to their
    schema defaults (None / False). PUT semantics, not PATCH.
    """
    global _DEBUG_CONTROLS_STATE  # noqa: PLW0603
    _DEBUG_CONTROLS_STATE = state
    return _DEBUG_CONTROLS_STATE


def clear_state() -> DebugControlsState:
    return set_state(DebugControlsState())


def get_document_override() -> bool | None:
    """Tri-state: True=force reject, False=force accept, None=default."""
    if not is_demo_mode():
        return None
    return cast(bool | None, _DEBUG_CONTROLS_STATE.document_rejection)


def get_broker_override(
    kind: str,
) -> DeaLookupStatusEnum | AccreditationLookupStatusEnum | CreditLookupStatusEnum | None:
    """Lookup the per-broker override by kind ("dea" / "accreditation" / "credit").

    Returning None for an unknown kind keeps the read site uniform — a
    typo in a route doesn't crash the request, it just falls through to
    natural behavior.
    """
    if not is_demo_mode():
        return None
    if kind == "dea":
        return cast(DeaLookupStatusEnum | None, _DEBUG_CONTROLS_STATE.dea_status)
    if kind == "accreditation":
        return cast(
            AccreditationLookupStatusEnum | None, _DEBUG_CONTROLS_STATE.accreditation_status
        )
    if kind == "credit":
        return cast(CreditLookupStatusEnum | None, _DEBUG_CONTROLS_STATE.credit_status)
    return None


def get_claude_timeout() -> bool:
    if not is_demo_mode():
        return False
    return cast(bool, _DEBUG_CONTROLS_STATE.claude_timeout)


def get_activation_override() -> ActivationOverride | None:
    if not is_demo_mode():
        return None
    return cast(ActivationOverride | None, _DEBUG_CONTROLS_STATE.activation_failure)
