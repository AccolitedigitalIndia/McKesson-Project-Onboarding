"""SLA clocks: when one starts or stops, and the two events it schedules.

Design: ``designdocs/wf/SLA_Timers_Proposal.html``. Pure: ``now`` is passed in, nothing is saved.

Time enters the engine only as an event. A running clock does not wait and nothing fires when it
runs out: when a clock starts, the engine plans two ``schedule_event`` actions (see actions.py), one
for the warning at ``warn_after`` and one for the breach at the target, both counted on the
target's calendar from the moment the clock started. When a scheduled event arrives it is an
ordinary event, and the controller responds to it the way it responds to any other: through the
``on_event`` actions of the steps that watch for it. An event for a clock that has stopped finds
nothing to do.

The same applies to the reminders and expiries of a step (an invitation reminder after 48 hours, an
expiry 72 hours after that): they are ``schedule_event`` actions of the step, in the configuration.

An SLA clock is started or stopped by the step events in the snapshot (``clock_events``). A
``pause`` is recorded as an event but does not stop the clock yet: when it should pause is an open
question to McKesson.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from workflow_engine.actions import PlannedAction
from workflow_engine.clock import IntervalError, due_at, find_calendar
from workflow_engine.decision.models import ClockChange, StepChange
from workflow_engine.snapshot.models import Snapshot
from workflow_engine.state.models import ClockState, OnboardingState

OPEN = ("started", "needs_attention")


def sla_event(clock: str, kind: str) -> str:
    """The type of the event an SLA clock schedules (``kind``: warning or breach). One type per
    clock, so a step can watch for the clock it cares about; each is registered in
    config.event_definition."""
    return f"workflow.sla.{clock}.{kind}"


@dataclass(frozen=True)
class ClockPlan:
    clock_changes: tuple[ClockChange, ...]
    actions: tuple[PlannedAction, ...]
    not_scheduled: tuple[str, ...] = ()  # clocks whose events could not be planned (bad calendar)


def _clock_changes(
    snapshot: Snapshot, changes: Sequence[StepChange], now: datetime
) -> list[ClockChange]:
    out: list[ClockChange] = []
    for ch in changes:
        events = []
        if ch.status == "started" or (ch.status == "done" and ch.previous not in OPEN):
            events.append("on_start")
        if ch.status == "done":
            events.append("on_done")
        step = snapshot.step(ch.code)
        for when in events:
            for ce in step.clock_events:
                if ce.fires_when == when:
                    key = f"clock:{ch.code}:{ch.run_no}:{when}:{ce.milestone}"
                    out.append(ClockChange(ch.code, ce.milestone, ce.clock, ce.effect, now, key))
    return out


def _apply_clocks(
    clocks: dict[str, ClockState], changes: Iterable[ClockChange]
) -> list[ClockChange]:
    """Move the working copy of the clocks; return the changes that count (a start of a clock that
    runs, or a stop of one that does not, is ignored)."""
    counted: list[ClockChange] = []
    for cc in changes:
        current = clocks.get(cc.clock)
        if cc.effect == "start" and (current is None or current.stopped_at is not None):
            clocks[cc.clock] = ClockState(cc.occurred_at, None, cc.step_code)
        elif cc.effect == "stop" and current is not None and current.stopped_at is None:
            clocks[cc.clock] = ClockState(current.started_at, cc.occurred_at, current.step_code)
        elif cc.effect != "pause":
            continue
        counted.append(cc)
    return counted


def _schedule(
    clock: str, started: datetime, kind: str, event: str, due: datetime, step_code: str
) -> PlannedAction:
    # The key holds the moment the clock started, so a clock that runs again is scheduled again.
    key = f"clock:{clock}:{started.isoformat()}:{kind}"
    payload = {
        "event_type": event,
        "after": None,
        "calendar": None,
        "due_at": due.isoformat(),
        "source_kind": "sla_clock",
        "source_name": clock,
    }
    return PlannedAction(step_code, 0, "on_clock", "schedule_event", event, payload, (), key)


def plan(
    snapshot: Snapshot, state: OnboardingState, now: datetime, changes: Sequence[StepChange]
) -> ClockPlan:
    """The clock events this evaluation writes and, for every clock that starts now, the two events
    it schedules. They are planned once, at the start: they are saved in the same transaction as the
    clock event, so there is nothing to look for later."""
    clocks = dict(state.clocks)
    clock_changes = _apply_clocks(clocks, _clock_changes(snapshot, changes, now))
    actions: list[PlannedAction] = []
    not_scheduled: list[str] = []
    for cc in clock_changes:
        if cc.effect != "start":
            continue
        target = next((t for t in snapshot.sla_targets if t.clock == cc.clock), None)
        if target is None:
            continue
        try:
            cal = find_calendar(
                snapshot.calendars, target.calendar if target.business_hours else None
            )
            warn_due = due_at(cc.occurred_at, target.warn_after, cal) if target.warn_after else None
            due = due_at(cc.occurred_at, target.target, cal)
        except (KeyError, IntervalError):
            # a calendar the snapshot lacks, or one with no working time: this clock schedules no
            # events (it still runs); one bad target does not abort the whole evaluation. The
            # caller is told (``not_scheduled``) and logs it: the engine itself does no I/O.
            not_scheduled.append(cc.clock)
            continue
        if warn_due is not None:
            warning = sla_event(cc.clock, "warning")
            actions.append(
                _schedule(cc.clock, cc.occurred_at, "warning", warning, warn_due, cc.step_code)
            )
        breach = sla_event(cc.clock, "breach")
        actions.append(_schedule(cc.clock, cc.occurred_at, "breach", breach, due, cc.step_code))
    return ClockPlan(tuple(clock_changes), tuple(actions), tuple(not_scheduled))
