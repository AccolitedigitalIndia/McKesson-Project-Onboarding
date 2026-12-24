"""plan_status: the status of the onboarding, moved by a request.

Hold, resume, cancel and close arrive as events that record a decision of kind ``case_status`` whose
outcome is the status wanted (``on_hold``, ``active``, ``cancelled`` or ``complete``). The event
door only records the request, a fact about the world. Whether it is applied is decided here,
because the controller is the one writer of the status.

The moves allowed:

=========  ==========  =========
from       to          event
=========  ==========  =========
active     on_hold     hold
on_hold    active      resume
active     cancelled   cancel
on_hold    cancelled   cancel
active     complete    close
on_hold    complete    close
=========  ==========  =========

Anything else is ignored and reported (``Decision.status_ignored``), not refused: a repeated or a
late event is harmless. ``cancelled`` and ``complete`` are final. ``postponed`` has no event yet.
"""

from __future__ import annotations

from workflow_engine.decision.models import StatusChange
from workflow_engine.state.models import OnboardingState

KIND = "case_status"

ALLOWED: frozenset[tuple[str, str]] = frozenset(
    {
        ("active", "on_hold"),
        ("on_hold", "active"),
        ("active", "cancelled"),
        ("on_hold", "cancelled"),
        ("active", "complete"),
        ("on_hold", "complete"),
    }
)


def plan_status(state: OnboardingState) -> tuple[StatusChange | None, str | None]:
    """The status change to write, and the reason a request was not applied (or None)."""
    wanted = state.decisions.get(KIND)
    if wanted is None or wanted == state.case_status:
        return None, None
    if (state.case_status, wanted) in ALLOWED:
        return StatusChange(state.case_status, wanted), None
    return None, f"{state.case_status} to {wanted} is not an allowed move"
