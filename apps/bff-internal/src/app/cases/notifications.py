"""Command Center notifications: what changed on the caller's cases that they should act on.

Derived from the role's queue with the prototype's rules (v5 "seedNotifs"), at most one per case
and the newest first. There is no event feed yet, so a notification's time is worked out from
the case (how long it has been waiting, how long it has been overdue). Which ones the user has
read is kept in memory per signed-in user until an event store exists.
"""

from __future__ import annotations

import threading
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.cases.records import CaseRecord, Enrollment, Handoff, StaffRecord
from app.cases.rules import (
    credit_stage,
    first_tab_cases,
    handoff,
    has_overdue_issue,
    is_stalled,
    next_action,
    queue_context,
)
from shared_api import CaseHealth, CaseStatus, StaffNotification, StaffRole

MAX_NOTIFICATIONS = 8


@dataclass(frozen=True)
class _Draft:
    id: str
    case_id: str
    text: str
    hours_ago: float
    action_label: str


def _action_label(role: StaffRole, c: CaseRecord, label: str) -> str:
    if role is StaffRole.sales_account_manager and c.status is CaseStatus.ready_for_review:
        return "Start onboarding"
    if label.startswith("Waiting on") or label == "No action needed":
        return "View details"
    return label


def build_notifications(
    *,
    role: StaffRole,
    me: StaffRecord,
    staff: Sequence[StaffRecord],
    cases: Sequence[CaseRecord],
    permissions: Collection[str],
    read_ids: Iterable[str] = (),
    now: datetime | None = None,
) -> list[StaffNotification]:
    now = now or datetime.now(UTC)
    ctx = queue_context(role, me, staff, permissions)
    if role is StaffRole.sales_account_manager:
        queue = [c for c in cases if c.archived is None and c.sales_rep_id == me.id]
    else:
        queue = first_tab_cases(role, cases, me, permissions)

    drafts: dict[str, _Draft] = {}

    def add(c: CaseRecord, kind: str, text: str, hours_ago: float) -> None:
        if c.id in drafts:
            return  # one per case: the first rule that matches wins
        label = _action_label(role, c, next_action(c, ctx).label)
        drafts[c.id] = _Draft(f"{role.value}:{c.id}:{kind}", c.id, text, hours_ago, label)

    if role is StaffRole.onboarding_team_lead:
        for c in queue:
            if c.owner_id is None and c.reassigned:
                add(
                    c,
                    "reassigned",
                    f"{c.practice} was reassigned to you because its owner left the group.",
                    3,
                )
            elif c.owner_id is None:
                add(c, "owner", f"{c.practice} has no owner yet.", c.days_in_queue * 24)
    if role is StaffRole.sales_account_manager:
        for c in queue:
            if c.status is CaseStatus.declined:
                hours = (c.credit.decided_days_ago or 0) * 24 + 1
                text = f"Credit declined {c.practice}. Reach out to let them know."
                add(c, "declined", text, hours)
        for c in queue:
            if c.status is CaseStatus.ready_for_review:
                text = f"{c.practice} is ready to review and release."
                add(c, "review", text, c.days_in_queue * 24 + 2)
    if role is StaffRole.credit_specialist:
        for c in queue:
            # A case waiting on Onboarding for more information is not ready for a decision.
            if credit_stage(c) != "follow_up":
                text = f"{c.practice} is ready for a credit decision."
                add(c, "ready", text, c.days_in_queue * 24 + 2)
    if role is StaffRole.gpo_specialist:
        for c in queue:
            # Only enrollment still to submit: not one waiting on Onboarding or already submitted.
            if c.status is not CaseStatus.returned and c.gpo.enrollment in (
                Enrollment.not_started,
                Enrollment.in_progress,
            ):
                text = f"{c.practice} is ready for GPO enrollment."
                add(c, "ready", text, c.days_in_queue * 24 + 2)
    if role is StaffRole.mdm_specialist:
        for c in queue:
            if handoff(c) is Handoff.in_progress:
                text = f"{c.practice} was assigned to you for account setup."
                add(c, "handoff", text, c.days_in_queue * 24 + 1)

    today = now.date()
    for c in queue:
        if c.health is CaseHealth.overdue:
            days_late = max(1, (today - c.go_live).days)
            add(c, "overdue", f"{c.practice} is past its go-live date.", days_late * 24)
    for c in queue:
        if has_overdue_issue(c):
            opened = max(i.opened_days for i in c.issues if i.overdue)
            text = f"An issue on {c.practice} has been open longer than expected."
            add(c, "issue", text, opened * 24)
    for c in queue:
        if is_stalled(c):
            text = f"{c.practice} is blocked and needs someone to unblock it."
            add(c, "stalled", text, c.stalled_hours)

    read = set(read_ids)
    newest = sorted(drafts.values(), key=lambda d: d.hours_ago)[:MAX_NOTIFICATIONS]
    return [
        StaffNotification(
            id=d.id,
            case_id=d.case_id,
            text=d.text,
            created_at=now - timedelta(hours=d.hours_ago),
            read=d.id in read,
            action_label=d.action_label,
        )
        for d in newest
    ]


class NotificationReadStore:
    """Read notification ids per signed-in user (`sub`), in memory, bounded: the oldest reads
    (and the least recently active users) are forgotten first."""

    MAX_PER_USER = 500
    MAX_USERS = 5000

    def __init__(self) -> None:
        # Insertion-ordered: dict keys keep the order ids were read and users were last active.
        self._read: dict[str, dict[str, None]] = {}
        self._lock = threading.Lock()

    def read_ids(self, user: str) -> set[str]:
        with self._lock:
            return set(self._read.get(user, {}))

    def mark_read(self, user: str, ids: Iterable[str]) -> None:
        with self._lock:
            held = self._read.pop(user, {})
            for i in ids:
                held.pop(i, None)
                held[i] = None
            while len(held) > self.MAX_PER_USER:
                del held[next(iter(held))]
            self._read[user] = held  # now the most recently active user
            while len(self._read) > self.MAX_USERS:
                del self._read[next(iter(self._read))]
