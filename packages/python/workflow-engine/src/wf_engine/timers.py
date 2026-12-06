"""Timers: reminders and expiries, and the SLA clocks that use the same machinery.

Design: ``designdocs/wf/SLA_Timers_Proposal.html``. Pure: ``now`` is passed in, nothing is saved.
``plan`` returns what the worker saves in the same transaction as the rest of the decision.

**Where a timer comes from**

* an action of an open step that has ``timers`` (a reminder, an expiry): set once, the first
  time the action is planned while its step is open. Source ``step:<code>:<run>:<position>``;
* an SLA clock that runs: a reminder at ``warn_after`` and an expiry at the target, both counted
  on the target's calendar from the moment the clock started. Source ``clock:<clock key>``.

There is one saved row per source and kind, in every status, so a timer that has fired or been
cancelled is not made again.

**When it ends**: a timer is cancelled when what it watches is no longer open: the step is done
or has run again, the clock has stopped. It is checked when the timer comes due and at every
evaluation, so a step that finishes cancels its timers at once.

**Firing**: a due timer plans one ordinary action (a notice, a task, an escalation, an event)
with the key ``timer:<source>:<kind>:<n>``, so a retry or a second wake-up queues it once. A late
timer fires once, not once for each missed gap: a repeating reminder is next due ``repeat_gap``
after ``now``.

An SLA clock is started or stopped by the step events in the snapshot (``clock_events``). A
``pause`` is recorded as an event but does not stop the clock yet: when it should pause is an open
question to McKesson.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from wf_engine.actions import PlannedAction, _fill
from wf_engine.clock import due_at
from wf_engine.condition_eval import EvalContext
from wf_engine.decision.models import ClockChange, StepChange, StepResult, TimerChange
from wf_engine.snapshot.models import Calendar, Snapshot, Step, Timer
from wf_engine.state.models import ClockState, OnboardingState, TimerState

OPEN = ("started", "needs_attention")


@dataclass(frozen=True)
class TimerPlan:
    timer_changes: tuple[TimerChange, ...]
    clock_changes: tuple[ClockChange, ...]
    actions: tuple[PlannedAction, ...]
    next_wake_up: datetime | None


def _calendar(snapshot: Snapshot, name: str | None) -> Calendar | None:
    if name is None:
        return None
    for cal in snapshot.calendars:
        if cal.calendar == name:
            return cal
    raise KeyError(f"calendar {name!r} is not in the snapshot")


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


def _step_timers(step: Step, position: int, kind: str) -> Timer | None:
    for action in step.actions:
        if action.position == position:
            for t in action.timers:
                if t.kind == kind:
                    return t
    return None


def _source_parts(source: str) -> tuple[str, int, int] | None:
    """``step:S06:1:3`` -> (S06, 1, 3); None for a clock source."""
    parts = source.split(":")
    if parts[0] != "step" or len(parts) != 4:
        return None
    return parts[1], int(parts[2]), int(parts[3])


def _effect_action(
    timer: Timer,
    source: str,
    fired: int,
    step_code: str,
    position: int,
    ctx: EvalContext,
) -> PlannedAction:
    key = f"timer:{source}:{timer.kind}:{fired}"
    params = timer.params
    effect = timer.effect
    if effect in ("send_notice", "notify_assignee"):
        filled, missing = _fill(params.get("variables", {}), ctx)
        audience = "assignee" if effect == "notify_assignee" else params.get("audience")
        payload = {"template": params.get("template"), "audience": audience, "variables": filled}
        return PlannedAction(
            step_code, position, "on_timer", "send_notice",
            str(params.get("template")), payload, missing, key,
        )  # fmt: skip
    if effect == "create_review_task":
        filled, missing = _fill(params.get("context", {}), ctx)
        queue = str(params.get("queue"))
        payload = {
            "queue": queue,
            "title": params.get("title") or "Review an overdue item",
            "context": filled,
            "step": step_code,
        }
        return PlannedAction(
            step_code, position, "on_timer", "create_task", queue, payload, missing, key
        )
    if effect == "escalate_task":
        payload = {"step": step_code, "position": position, "raise_level_by": 1}
        return PlannedAction(
            step_code, position, "on_timer", "escalate_task", step_code, payload, (), key
        )
    payload = {"event": params.get("event"), "source": source}
    return PlannedAction(
        step_code, position, "on_timer", "raise_event", str(params.get("event")), payload, (), key
    )


def _clock_timer(kind: str, clock: str) -> Timer:
    event = "sla_warning" if kind == "reminder" else "sla_breach"
    return Timer(
        kind="reminder" if kind == "reminder" else "expiry",
        after="0 seconds",
        effect="raise_event",
        params={"event": event, "clock": clock},
    )


def plan(
    snapshot: Snapshot,
    state: OnboardingState,
    now: datetime,
    ctx: EvalContext,
    results: Sequence[StepResult],
    changes: Sequence[StepChange],
    planned: Sequence[PlannedAction],
) -> TimerPlan:
    """Clock events, timers to set, move, finish or cancel, the actions that fall due, and the next
    wake-up. ``planned`` is what the controller plans now (inputs present), ``results`` where each
    step stands after this evaluation."""
    open_runs: dict[str, int] = {}
    for r in results:
        if r.saved_status in OPEN:
            saved = state.step_instances.get(r.code)
            open_runs[r.code] = saved.run_no if saved else 1

    # ---- clocks
    clocks = dict(state.clocks)
    clock_changes = _apply_clocks(clocks, _clock_changes(snapshot, changes, now))

    # ---- the timers, as a working copy by (source, kind)
    rows: dict[tuple[str, str], TimerState] = {(t.source, t.kind): t for t in state.timers}
    out: dict[tuple[str, str], TimerChange] = {}

    def put(op: str, row: TimerState, due: datetime | None, fired: int) -> None:
        out[(row.source, row.kind)] = TimerChange(
            op,  # type: ignore[arg-type]
            row.source, row.kind, due or row.due_at, fired, row.step_code,
        )  # fmt: skip
        if op == "cancel":
            rows[(row.source, row.kind)] = TimerState(
                row.source, row.kind, row.due_at, row.fired, "cancelled", row.step_code
            )
        elif op == "done":
            rows[(row.source, row.kind)] = TimerState(
                row.source, row.kind, row.due_at, fired, "done", row.step_code
            )
        else:
            assert due is not None
            rows[(row.source, row.kind)] = TimerState(
                row.source, row.kind, due, fired, "pending", row.step_code
            )

    def new(source: str, kind: str, due: datetime, step_code: str | None) -> None:
        if (source, kind) not in rows:
            put("set", TimerState(source, kind, due, 0, "pending", step_code), due, 0)

    # timers of SLA clocks
    for clock, cs in clocks.items():
        target = next((t for t in snapshot.sla_targets if t.clock == clock), None)
        if target is None:
            continue
        cal = _calendar(snapshot, target.calendar if target.business_hours else None)
        if cs.stopped_at is None:
            if target.warn_after:
                new(
                    f"clock:{clock}",
                    "reminder",
                    due_at(cs.started_at, target.warn_after, cal),
                    cs.step_code,
                )
            new(f"clock:{clock}", "expiry", due_at(cs.started_at, target.target, cal), cs.step_code)

    # timers of actions of open steps
    steps = {s.code: s for s in snapshot.steps}
    for p in planned:
        if p.missing or p.step_code not in open_runs or p.fires_when == "on_done":
            continue
        step = steps[p.step_code]
        action = next((a for a in step.actions if a.position == p.position), None)
        if action is None:
            continue
        for t in action.timers:
            source = f"step:{p.step_code}:{open_runs[p.step_code]}:{p.position}"
            new(source, t.kind, due_at(now, t.after, _calendar(snapshot, t.calendar)), p.step_code)

    # cancel what no longer has anything to watch
    for row in list(rows.values()):
        if row.status != "pending":
            continue
        parts = _source_parts(row.source)
        if parts is not None:
            alive = open_runs.get(parts[0]) == parts[1]
        else:
            watched = clocks.get(row.source.split(":", 1)[1])
            alive = watched is not None and watched.stopped_at is None
        if not alive:
            put("cancel", row, None, row.fired)

    # fire what is due
    actions: list[PlannedAction] = []
    for row in sorted(rows.values(), key=lambda r: (r.due_at, r.source, r.kind)):
        if row.status != "pending" or row.due_at > now:
            continue
        fired = row.fired + 1
        parts = _source_parts(row.source)
        if parts is not None:
            code, _run, position = parts
            timer = _step_timers(steps[code], position, row.kind)
            if timer is None:
                put("cancel", row, None, row.fired)
                continue
            actions.append(_effect_action(timer, row.source, fired, code, position, ctx))
            gap = timer.repeat_gap if row.kind == "reminder" else None
            more = gap is not None and (timer.max_repeats is None or fired < timer.max_repeats)
            if more:
                assert gap is not None
                put("move", row, due_at(now, gap, _calendar(snapshot, timer.calendar)), fired)
            else:
                put("done", row, None, fired)
        else:
            clock = row.source.split(":", 1)[1]
            cs = clocks[clock]
            timer = _clock_timer(row.kind, clock)
            actions.append(_effect_action(timer, row.source, fired, cs.step_code or "", 0, ctx))
            put("done", row, None, fired)

    pending = [r.due_at for r in rows.values() if r.status == "pending"]
    return TimerPlan(
        tuple(out.values()), tuple(clock_changes), tuple(actions), min(pending) if pending else None
    )
