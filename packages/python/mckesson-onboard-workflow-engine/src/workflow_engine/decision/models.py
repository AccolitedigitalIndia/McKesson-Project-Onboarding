"""The Decision the controller returns: what should change, as plain data.

``evaluate`` does not write anything. It says which steps to start, finish or flag, and which
actions to queue; the worker saves it in one transaction. Given the same snapshot and state the
decision is the same, and once it is saved a second evaluation of the same state is empty.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from workflow_engine.actions import PlannedAction

StepStatusName = Literal["started", "done", "needs_attention"]


@dataclass(frozen=True)
class StepChange:
    """A step instance to create (``previous`` is None) or to move to a new status."""

    code: str
    step_key: str
    run_no: int
    status: StepStatusName
    previous: str | None
    # For needs_attention: the action inputs that have no value yet.
    waiting_on: tuple[str, ...] = ()


@dataclass(frozen=True)
class StepResult:
    """Where a step stands after this evaluation, for the evaluation log."""

    code: str
    state: str  # done | in_progress | waiting
    saved_status: str | None  # the step instance status after the changes (None: no instance)


@dataclass(frozen=True)
class ClockChange:
    """An SLA clock event to write: a clock starts, pauses or stops because a step moved."""

    step_code: str
    milestone: str
    clock: str
    effect: str  # start | pause | stop
    occurred_at: datetime
    idempotency_key: str


@dataclass(frozen=True)
class StatusChange:
    """The onboarding moves to a new status (hold, resume, cancel)."""

    previous: str
    status: str


@dataclass(frozen=True)
class Decision:
    evaluated_at: datetime
    facts: dict[str, bool]
    step_results: tuple[StepResult, ...]
    changes: tuple[StepChange, ...] = ()
    actions: tuple[PlannedAction, ...] = ()  # to queue now
    held: tuple[PlannedAction, ...] = field(default=())  # not queued: an input has no value yet
    # Came due while on hold and are dropped, not queued late (while_held "skip").
    # The worker records them as skipped so that the resume does not plan them again.
    skipped: tuple[PlannedAction, ...] = field(default=())
    clock_changes: tuple[ClockChange, ...] = ()
    # SLA clocks that started but whose warning and breach events could not be planned (a calendar
    # the snapshot lacks, a target with no working time): the caller logs them.
    clocks_not_scheduled: tuple[str, ...] = ()
    status_change: StatusChange | None = None
    # A requested status the controller did not apply, with the reason (for the log).
    status_ignored: str | None = None

    @property
    def is_empty(self) -> bool:
        return not (
            self.changes or self.actions or self.skipped or self.clock_changes or self.status_change
        )
