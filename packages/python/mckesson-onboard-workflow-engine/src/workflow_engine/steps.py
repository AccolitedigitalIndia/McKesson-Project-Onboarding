"""derive_steps: where each step stands, from the snapshot and the state.

This is the read side of the step state machine: for every step, is it **done** (every dependency
is true and its ``done_when`` is true: a step cannot finish before it could have started), **in
progress** (not done, and every dependency is true, so it can run, or it has already started), or
**waiting** (a dependency is not true)? A step that is not done lists what blocks it and which
needs sit behind that. ``step_done`` makes steps depend on each other, so the done set is found by
repeating until it stops growing; it only ever grows, so it stops.

It does not move a step: starting a step, recording its inputs and acting on it is the
controller's evaluation, which writes step instances. This answers "where does it stand now".
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from workflow_engine.condition_eval import EvalContext
from workflow_engine.expectations import Need, unmet
from workflow_engine.facts import evaluate_facts
from workflow_engine.rules import RuleEvaluator
from workflow_engine.snapshot.models import Snapshot
from workflow_engine.state.models import OnboardingState


class StepsDoNotSettle(ValueError):
    """``step_done`` under ``not`` made the set of done steps change on every pass."""


class StepState(StrEnum):
    DONE = "done"
    IN_PROGRESS = "in_progress"
    WAITING = "waiting"


@dataclass(frozen=True)
class Blocker:
    """What keeps a step from the next state: a dependency not true, or its done condition."""

    label: str
    kind: Literal["dependency", "done_when"]
    unmet_facts: tuple[str, ...]
    needs: tuple[Need, ...]


@dataclass(frozen=True)
class StepStatus:
    code: str
    step_key: str
    name: str
    scope: str
    who: tuple[str, ...]
    state: StepState
    blockers: tuple[Blocker, ...]


@dataclass(frozen=True)
class Evaluation:
    facts: dict[str, bool]
    steps: tuple[StepStatus, ...]
    ctx: EvalContext

    def step(self, code: str) -> StepStatus:
        return next(s for s in self.steps if s.code == code)


# A step that has started keeps going whatever its dependencies do afterwards: they are the
# conditions to START, and some can turn false because of what the step brings (a step that
# starts when no HIN is known finishes when one arrives).
BEGUN = ("started", "needs_attention", "done")


def derive_steps(snapshot: Snapshot, state: OnboardingState, rules: RuleEvaluator) -> Evaluation:
    begun = frozenset(c for c, i in state.step_instances.items() if i.status in BEGUN)
    done: frozenset[str] = frozenset()
    for _ in range(len(snapshot.steps) + 2):
        ctx = EvalContext(snapshot, state, rules, steps_done=done)
        now = frozenset(
            s.code
            for s in snapshot.steps
            if s.enabled
            and (s.code in begun or all(ctx.check(d.condition) for d in s.dependencies))
            and ctx.check(s.done_when)
        )
        if now == done:
            break
        done = now
    else:
        # Without a ``not`` over ``step_done`` the set only grows and settles within the bound; one
        # that keeps changing is such a condition flipping the set back and forth. Say so, rather
        # than answer with whatever the last pass happened to hold (publishing refuses these).
        raise StepsDoNotSettle(
            "the steps that are done do not settle: a condition negates step_done"
        )
    ctx = EvalContext(snapshot, state, rules, steps_done=done)
    facts = evaluate_facts(ctx)

    statuses: list[StepStatus] = []
    for step in snapshot.steps:
        blockers: list[Blocker] = []
        if step.code in done:
            current = StepState.DONE
        elif step.code in begun:
            current = StepState.IN_PROGRESS
            found = unmet(step.done_when, ctx)
            blockers.append(
                Blocker("Done when", "done_when", tuple(found.facts), tuple(found.needs))
            )
        else:
            for dep in step.dependencies:
                if not ctx.check(dep.condition):
                    found = unmet(dep.condition, ctx)
                    blockers.append(
                        Blocker(dep.label, "dependency", tuple(found.facts), tuple(found.needs))
                    )
            if blockers:
                current = StepState.WAITING
            else:
                current = StepState.IN_PROGRESS
                found = unmet(step.done_when, ctx)
                blockers.append(
                    Blocker("Done when", "done_when", tuple(found.facts), tuple(found.needs))
                )
        statuses.append(
            StepStatus(
                step.code,
                step.step_key,
                step.name,
                step.scope,
                tuple(step.who),
                current,
                tuple(blockers),
            )
        )
    return Evaluation(facts, tuple(statuses), ctx)
