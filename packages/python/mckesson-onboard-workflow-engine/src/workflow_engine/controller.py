"""evaluate(snapshot, state, now, rules) -> Decision: the one entry point of the library.

For every enabled step of the onboarding scope, from where it stands (``derive_steps``) and what
is already saved (``state.step_instances``):

* **can run, no instance yet**: start it, and plan its ``on_start`` actions;
* **done, not yet saved as done**: finish it (starting it first if it never started), and plan its
  ``on_done`` actions;
* **an action input has no value** (an ``on_start`` action, or an ``on_done`` action of a step that
  is done): the step WAITS for it. The instance is ``needs_attention`` (never saved as done) and
  the actions that lack an input are held; when the value arrives, a later evaluation plans them
  and, if the step is done, finishes it (an action already queued has the same key and is not
  queued twice). Nothing is sent with an input missing and nothing is lost because the step
  finished first;
* **waiting**: nothing is written;
* **already done**: left alone.

Steps of the account scope run once for the onboarding (the parent account), and so do the steps
of the form scope. Steps of the document and value scopes have an instance per document or field;
they are not run as steps: S08's documents are planned in documents.py, S07's values in
values.py.
SLA clock events come last (timers.py): the clocks the steps start and stop, and the events a
running clock schedules. Time is never a trigger of its own: a ``schedule_event`` action asks for an
event to arrive later, and when it does the controller responds to it like any other event. Rules
that change, staleness and the onboarding status are not done: ``now`` is recorded and used to work
out when a scheduled event is due. Pure: no I/O, no clock.
"""

from __future__ import annotations

from datetime import datetime

from workflow_engine import documents, timers, values
from workflow_engine.actions import PlannedAction, plan_actions
from workflow_engine.case_status import plan_status
from workflow_engine.decision.models import (
    Decision,
    StatusChange,
    StepChange,
    StepResult,
    StepStatusName,
)
from workflow_engine.rules import RuleEvaluator
from workflow_engine.snapshot.models import Snapshot
from workflow_engine.state.models import OnboardingState
from workflow_engine.steps import StepsDoNotSettle, StepState, derive_steps

# The account scope runs once for the onboarding, which is the parent account: the onboarding
# has one process (a child site is data, not a process). The form scope (S13) runs once too,
# for the one set of manufacturer declarations. A run for each account or declaration is not
# built. The document (S08) and value (S07) scopes are not run here at all.
HANDLED_SCOPES = ("onboarding", "account", "form")

# A case in one of these never changes again (see case_status.py).
FINAL_STATUSES = ("cancelled", "complete")


def evaluate_held(
    snapshot: Snapshot, state: OnboardingState, now: datetime, rules: RuleEvaluator
) -> Decision:
    """An onboarding on hold: nothing starts, nothing finishes, no clock moves. Only the
    ``on_event`` actions of the steps that are running are looked at, and each says what to do
    (``while_held``): ``run`` is planned (an expiry still gets its response), ``skip`` is recorded
    as dropped (a reminder is not sent late after the resume), and the rest waits for the resume."""
    evaluation = derive_steps(snapshot, state, rules)
    ctx = evaluation.ctx
    run: list[PlannedAction] = []
    skipped: list[PlannedAction] = []
    for step in snapshot.steps:
        saved = state.step_instances.get(step.code)
        if not (
            step.scope in HANDLED_SCOPES
            and step.enabled
            and saved is not None
            and saved.status in ("started", "needs_attention")
        ):
            continue
        for planned in plan_actions(step, ctx, saved.run_no, "on_event", now, snapshot.calendars):
            if planned.missing:
                continue
            if planned.while_held == "run":
                run.append(planned)
            elif planned.while_held == "skip":
                skipped.append(planned)
    return Decision(
        evaluated_at=now,
        facts=evaluation.facts,
        step_results=tuple(
            StepResult(
                step.code,
                status.state.value,
                inst.status if (inst := state.step_instances.get(step.code)) else None,
            )
            for step, status in zip(snapshot.steps, evaluation.steps, strict=True)
        ),
        actions=tuple(run),
        skipped=tuple(skipped),
    )


def _final(
    snapshot: Snapshot, state: OnboardingState, now: datetime, rules: RuleEvaluator
) -> Decision:
    """The decision for a case that has ended: what it was, and nothing to do."""
    try:
        evaluation = derive_steps(snapshot, state, rules)
    except StepsDoNotSettle:
        return Decision(evaluated_at=now, facts={}, step_results=())
    return Decision(
        evaluated_at=now,
        facts=evaluation.facts,
        step_results=tuple(
            StepResult(
                step.code,
                status.state.value,
                inst.status if (inst := state.step_instances.get(step.code)) else None,
            )
            for step, status in zip(snapshot.steps, evaluation.steps, strict=True)
        ),
        status_ignored=plan_status(state)[1],
    )


def evaluate(
    snapshot: Snapshot, state: OnboardingState, now: datetime, rules: RuleEvaluator
) -> Decision:
    if state.case_status in FINAL_STATUSES:
        # ``cancelled`` and ``complete`` are final: nothing starts, finishes or is sent for them,
        # whatever state is passed in (a caller that forgot to check the status gets no actions,
        # not new ones). Checked first, so a snapshot that cannot settle never fails a case that
        # has ended.
        return _final(snapshot, state, now, rules)
    evaluation = derive_steps(snapshot, state, rules)
    ctx = evaluation.ctx

    # Hold and cancel: the status moves and nothing else is decided, as for any onboarding that is
    # not active (nothing new starts). The request is applied before anything is planned. A close
    # (``complete``, flow v2.4: the GPO specialist closes the case) still records the steps it
    # finishes (S06 done, its clocks stopped), but plans nothing new.
    status_change, status_ignored = plan_status(state)
    closing = status_change is not None and status_change.status == "complete"
    if status_change is not None and status_change.status != "active" and not closing:
        return Decision(
            evaluated_at=now,
            facts=evaluation.facts,
            step_results=tuple(
                StepResult(
                    step.code,
                    status.state.value,
                    inst.status if (inst := state.step_instances.get(step.code)) else None,
                )
                for step, status in zip(snapshot.steps, evaluation.steps, strict=True)
            ),
            status_change=status_change,
        )
    changes: list[StepChange] = []
    actions: list[PlannedAction] = []
    held: list[PlannedAction] = []
    results: list[StepResult] = []

    for step, status in zip(snapshot.steps, evaluation.steps, strict=True):
        saved = state.step_instances.get(step.code)
        saved_status = saved.status if saved else None
        result_status = saved_status
        if step.scope in HANDLED_SCOPES and step.enabled and saved_status != "done":
            run_no = saved.run_no if saved else 1
            if status.state is not StepState.WAITING:
                first_start = saved_status in (None, "not_started", "waiting")
                retry = saved_status == "needs_attention"
                start = (
                    plan_actions(step, ctx, run_no, "on_start", now, snapshot.calendars)
                    if first_start or retry
                    else []
                )
                done = status.state is StepState.DONE
                # a step that is done still waits for the inputs of its on_start and on_done
                # actions: they are sent complete, and a held action is never lost to ``done``
                finishing = (
                    plan_actions(step, ctx, run_no, "on_done", now, snapshot.calendars)
                    if done
                    else []
                )
                missing = sorted({m for p in start + finishing for m in p.missing})
                new: StepStatusName = (
                    "needs_attention" if missing else "done" if done else "started"
                )
                if new != saved_status:
                    changes.append(
                        StepChange(
                            step.code,
                            step.step_key,
                            run_no,
                            new,
                            saved_status,
                            tuple(missing) if new == "needs_attention" else (),
                        )
                    )
                    result_status = new
                # on_event actions: whenever their condition is true while the step runs (see
                # plan_actions); an input with no value holds the action, it is not an alarm
                ready = plan_actions(step, ctx, run_no, "on_event", now, snapshot.calendars)
                actions += [p for p in start + ready if not p.missing]
                held += [p for p in start + ready + finishing if p.missing]
                if done and not missing:
                    actions += finishing
        results.append(StepResult(step.code, status.state.value, result_status))

    # The documents the started steps need: ask once, check, review a failure (see documents.py).
    started = [r.code for r in results if r.saved_status in ("started", "needs_attention")]
    actions += documents.plan(snapshot, state, rules, started)
    # The values step S07 checks: planned per value, not run as a step (see values.py).
    actions += values.plan(snapshot, state)

    # SLA clocks, and the events a running clock schedules (planned like any other action).
    timed = timers.plan(snapshot, state, now, changes)
    actions += timed.actions
    if closing:
        # the case is closed: the step changes and clock stops are kept, nothing new is sent
        actions, held = [], []

    # Complete: every enabled step that runs as a step is done (S20 alone is not enough). Final.
    if status_change is None and state.case_status == "active":
        running = [
            r
            for r, s in zip(results, snapshot.steps, strict=True)
            if s.enabled and s.scope in HANDLED_SCOPES
        ]
        if running and all(r.saved_status == "done" for r in running):
            status_change = StatusChange("active", "complete")

    return Decision(
        evaluated_at=now,
        facts=evaluation.facts,
        step_results=tuple(results),
        changes=tuple(changes),
        actions=tuple(actions),
        held=tuple(held),
        clock_changes=timed.clock_changes,
        clocks_not_scheduled=timed.not_scheduled,
        status_change=status_change,
        status_ignored=status_ignored,
    )
