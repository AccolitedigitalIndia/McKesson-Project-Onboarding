"""What crosses the Temporal boundary: names, ids and small results. No customer data (ADR-0010).

This module is imported inside the workflow sandbox, so it holds only plain values.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# The activities and the signal, by name. The workflow refers to activities by name, so a worker
# (or a test) can register any function under that name.
EVALUATE_ACTIVITY = "evaluate_and_apply"
EXECUTE_ACTIVITY = "execute_action"
WAKE_SIGNAL = "wake"


def workflow_id(case_uid: str) -> str:
    """One workflow per onboarding case: the id is how the event door finds a running one."""
    return f"case-{case_uid}"


@dataclass
class EvaluationResult:
    """What ``evaluate_and_apply`` returns: the ids of the ``outbox_action`` rows to send, and
    whether the case is over. The Decision itself was written to PostgreSQL by the activity."""

    actions: list[str] = field(default_factory=list)
    closed: bool = False
    # the retry rule of this case's sends, read from config.config_parameter (outbox_max_attempts,
    # outbox_retry_base_seconds): the defaults are the ones the executor uses when none is set
    max_attempts: int = 5
    retry_base_seconds: int = 1
