"""The Decision the controller returns: what should change, as plain data.

``evaluate`` does not write anything. It says which steps to start, finish or flag, and which
actions to queue; the worker saves it in one transaction. Given the same snapshot and state the
decision is the same, and once it is saved a second evaluation of the same state is empty.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from wf_engine.actions import PlannedAction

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
class TimerChange:
    """A timer to save, as an upsert of the whole row: ``set`` (new), ``move`` (a repeating
    reminder fired, due again), ``done`` (fired for the last time) or ``cancel`` (what it watched is
    no longer open). One change per timer: set and fired in one evaluation is one ``done``."""

    op: Literal["set", "move", "done", "cancel"]
    source: str
    kind: str
    due_at: datetime  # when it is (or was) due
    fired: int
    step_code: str | None = None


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
class Decision:
    evaluated_at: datetime
    facts: dict[str, bool]
    step_results: tuple[StepResult, ...]
    changes: tuple[StepChange, ...] = ()
    actions: tuple[PlannedAction, ...] = ()  # to queue now
    held: tuple[PlannedAction, ...] = field(default=())  # not queued: an input has no value yet
    timer_changes: tuple[TimerChange, ...] = ()
    clock_changes: tuple[ClockChange, ...] = ()
    # The earliest pending timer after this decision, to save as next_wake_up (None: nothing due)
    next_wake_up: datetime | None = None

    @property
    def is_empty(self) -> bool:
        return not (self.changes or self.actions or self.timer_changes or self.clock_changes)
