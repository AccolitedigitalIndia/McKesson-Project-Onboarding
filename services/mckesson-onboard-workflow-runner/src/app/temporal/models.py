"""What crosses the Temporal boundary: names, ids and small results. No customer data (ADR-0010).

This module is imported inside the workflow sandbox, so it holds only plain values.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# The activities and the signal, by name. The workflow refers to activities by name, so a worker
# (or a test) can register any function under that name.
EVALUATE_ACTIVITY = "evaluate_and_apply"
EXECUTE_ACTIVITY = "execute_action"
DELIVER_ACTIVITY = "deliver_scheduled_event"
RUN_JOB_ACTIVITY = "run_scheduled_job"
WAKE_SIGNAL = "wake"

# A scheduled job: the activity gives the job JOB_BUDGET_SECONDS and cancels it after that (which
# records the run as failed), and the workflow's own limit on the activity is JOB_TIMEOUT_SECONDS.
# The budget must be the smaller: a Python activity without a heartbeat is NOT stopped when the
# workflow's limit passes, so only the budget keeps a run from going on after the next tick starts.
# The job runner's STALE_AFTER (1 hour) is longer, and the job's statement timeout (6 minutes per
# statement, two statements: 12 minutes) fits inside the budget.
JOB_TIMEOUT_SECONDS = 15 * 60
JOB_BUDGET_SECONDS = 14 * 60

# How long the workflow gives one send (the activity's start-to-close timeout). A row's claim lasts
# twice the send timeout and a retry may start the moment a claim expires, so the claim must end
# well before the activity does: CLAIM_MARGIN_SECONDS of room, send timeout at most half the rest.
EXECUTE_TIMEOUT_SECONDS = 150
CLAIM_MARGIN_SECONDS = 30
MAX_SEND_TIMEOUT_SECONDS = (EXECUTE_TIMEOUT_SECONDS - CLAIM_MARGIN_SECONDS) // 2


def run_url(ui_url: str, namespace: str, case_uid: str) -> str | None:
    """The page of a case's workflow in the Temporal web UI, or None if no UI is configured."""
    if not ui_url:
        return None
    return f"{ui_url}/namespaces/{namespace}/workflows/{workflow_id(case_uid)}"


def workflow_id(case_uid: str) -> str:
    """One workflow per onboarding case: the id is how the event door finds a running one."""
    return f"case-{case_uid}"


@dataclass
class TimerSpec:
    """One event scheduled for later (a ``runtime.scheduled_event`` row): its id, its due time (a
    string, only to tell a moved timer from the old one) and the seconds left, by the database
    clock. The workflow sleeps that long, then asks for the event to be delivered."""

    id: str
    due_at: str
    seconds: float


# What the Temporal UI shows for a case's workflow (list columns and filters): the name and type of
# each search attribute. They must exist in the Temporal namespace: infra/devops/scripts/releases.sh
# registers them after the server is installed (a test keeps the two lists equal). ``CaseStatus``
# follows the case; the rest are set when the workflow starts. The customer's name is here on
# purpose (decided 18 December 2026, ADR-0010 section 7).
SEARCH_ATTRIBUTES: tuple[tuple[str, str], ...] = (
    ("CaseId", "Keyword"),
    ("CustomerName", "Text"),
    ("TenantCode", "Keyword"),
    ("OpportunityId", "Keyword"),
    ("CustomerType", "Keyword"),
    ("WorkflowVersion", "Int"),
    ("CaseStatus", "Keyword"),
)
CASE_STATUS_ATTRIBUTE = "CaseStatus"


@dataclass
class CaseLabels:
    """The words and ids that identify a case in the Temporal UI, read when its workflow starts."""

    case_id: str
    customer_name: str
    tenant_code: str
    opportunity_id: str
    customer_type: str
    workflow_version: int
    status: str


@dataclass
class EvaluationResult:
    """What ``evaluate_and_apply`` returns: the ids of the ``outbox_action`` rows to send, and
    whether the case is over. The Decision itself was written to PostgreSQL by the activity."""

    actions: list[str] = field(default_factory=list)
    closed: bool = False
    # the retry rule of this case's sends, read from config.config_parameter (outbox_max_attempts,
    # outbox_retry_base_seconds): the defaults are the ones the executor uses when none is set
    # the case's open scheduled events: the workflow keeps one timer for each
    timers: list[TimerSpec] = field(default_factory=list)
    max_attempts: int = 5
    retry_base_seconds: int = 1
    # the case's status after this look (active, on_hold, complete ...): shown as a search attribute
    status: str = ""
