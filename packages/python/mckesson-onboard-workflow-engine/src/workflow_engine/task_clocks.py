"""Task clocks: a deadline on one task, and what happens when it runs out.

An author puts a clock on a ``create_task`` action of a step in the Configurator
(``PUT /configurator/steps/{id}/task-clocks/{name}``). The Configurator turns it into ordinary
actions, as it does for SLA rules (``sla_rules.py``): the engine knows nothing of task clocks.

A clock says:

* which task it is on (``task_position``: the position of the ``create_task`` action in the step);
* ``after``: how long the task may stay open, on a ``calendar`` (working time) or the wall clock.
  It starts when the task is queued, the same moment the task is;
* ``escalation``: what the expiry does. A task for a role (default: the team lead), whose answers
  are configurable. Left out, the answers are one: cancel the case. An escalation may carry its
  own ``clock``, so a chain is configuration too: Sales, then the team lead, then a manager.

The clock stops when the task is completed (the pending event is cancelled), pauses while the case
is on hold and resumes with the time that was left, and ends with the case.

``expand`` gives the actions to add and the changes to make to the task: pure, no database, so the
Configurator and the tests share one definition. Event types:
``workflow.timer.<step code>_<clock name>.task_due``, one per level of the chain.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from workflow_engine.clock import IntervalError, parse_interval

NAME = r"^[a-z][a-z0-9_]{0,24}$"
DEFAULT_ROLE = "onboarding.team_lead"
DEFAULT_TITLE = "A task has run past its deadline: decide what to do"
CANCEL_EVENT = "command_center.onboarding.cancelled"
CANCEL_REASON = "terminated_by_person"
MAX_LEVELS = 5


def default_answers() -> list[dict[str, Any]]:
    """The answers an escalation has when none are given: cancel the case."""
    return [
        {
            "status": "cancel",
            "label": "Cancel the case",
            "event": CANCEL_EVENT,
            "reason": CANCEL_REASON,
            "requires_note": True,
        }
    ]


def lead_answers(function: str) -> list[dict[str, Any]]:
    """The answers of the team lead's task when a function fails (V2.1 Step 5), which an expiry
    offers too: terminate the case, restart the task with a reason, return to onboarding."""
    event = f"command_center.{function}.reported"
    return [
        {**default_answers()[0], "status": "terminate", "label": "Terminate the case"},
        {
            "status": "restart",
            "label": "Restart the task, with a reason",
            "event": event,
            "event_status": "restarted",
            "requires_note": True,
        },
        {
            "status": "return",
            "label": "Return to onboarding",
            "event": event,
            "event_status": "exception",
        },
    ]


def default_answers_for(task: dict[str, Any]) -> list[dict[str, Any]]:
    """The answers an escalation has when none are given. For the task of a Step 5 function (the
    task restarts through ``generation_of: <function>_function``) they are the lead's answers;
    for any other task, cancel the case."""
    kind = str(task["params"].get("generation_of") or "")
    if kind.endswith("_function"):
        return lead_answers(kind.removesuffix("_function"))
    return default_answers()


def _check_interval(after: str) -> str:
    try:
        parse_interval(after)
    except IntervalError as exc:
        raise ValueError(f"after: {exc}") from None
    return after


class Escalation(BaseModel):
    """The task raised when the clock runs out."""

    model_config = ConfigDict(extra="forbid")

    role: str = Field(default=DEFAULT_ROLE, pattern=r"^[a-z][a-z0-9_.]*$", max_length=60)
    user_type: str = Field(default="internal", pattern=r"^(internal|external)$")
    title: str = Field(default=DEFAULT_TITLE, min_length=1, max_length=200)
    priority: int | None = Field(default=None, ge=1)
    # what the person can choose (the shape of a task's ``answers``); left out: cancel the case
    answers: list[dict[str, Any]] | None = None
    # the escalation task has a deadline of its own: what happens when that runs out
    clock: Followup | None = None

    @model_validator(mode="after")
    def _answers(self) -> Escalation:
        if self.answers is not None and not self.answers:
            raise ValueError("answers: give at least one, or leave it out to cancel the case")
        return self


class Followup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    after: str
    calendar: str | None = Field(default=None, min_length=1, max_length=60)
    escalation: Escalation = Field(default_factory=Escalation)

    @model_validator(mode="after")
    def _interval(self) -> Followup:
        _check_interval(self.after)
        return self


class TaskClock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_position: int = Field(ge=1)
    after: str
    calendar: str | None = Field(default=None, min_length=1, max_length=60)
    escalation: Escalation = Field(default_factory=Escalation)

    @model_validator(mode="after")
    def _valid(self) -> TaskClock:
        _check_interval(self.after)
        if _depth(self.escalation) + 1 > MAX_LEVELS:
            raise ValueError(f"a clock has at most {MAX_LEVELS} levels")
        return self


def _depth(escalation: Escalation) -> int:
    return 1 + (_depth(escalation.clock.escalation) if escalation.clock else 0)


Escalation.model_rebuild()


def level_name(root: str, level: int) -> str:
    """The name of the clock at a level of the chain: the root's own, then ``<root>_l1``..."""
    return root if level == 0 else f"{root}_l{level}"


def event_type(step_code: str, root: str, level: int) -> str:
    return f"workflow.timer.{step_code.lower()}_{level_name(root, level)}.task_due"


def _schedule(
    event: str,
    after: str,
    calendar: str | None,
    name: str,
    root: str,
    trigger: dict[str, Any],
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "event": event,
        "after": after,
        "task_clock": name,
        "clock_root": root,
    }
    if calendar:
        params["calendar"] = calendar
    params.update(trigger)
    return {
        "fires_when": "on_event" if "when" in trigger else "on_start",
        "action_type": "schedule_event",
        "params": params,
        "template": None,
        "audience": None,
    }


def _escalation_task(
    esc: Escalation,
    event: str,
    root: str,
    own_clock: str | None,
    answers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "title": esc.title,
        "role": esc.role,
        "user_type": esc.user_type,
        "when": {"event_seen": event},
        "answers": esc.answers if esc.answers is not None else (answers or default_answers()),
        "context": {
            "Customer": {"case": "tenant_name"},
            "Opportunity": {"case": "opportunity_id"},
        },
        # a clock that fires while the case is held was paused, so this only guards the odd race
        "while_held": "skip",
        "clock_root": root,
    }
    if esc.priority is not None:
        params["priority"] = esc.priority
    if own_clock:
        params["clock"] = own_clock
    return {
        "fires_when": "on_event",
        "action_type": "create_task",
        "params": params,
        "template": None,
        "audience": None,
    }


def expand(step_code: str, root: str, clock: TaskClock, task: dict[str, Any]) -> dict[str, Any]:
    """What the clock adds to the step.

    ``task`` is the ``create_task`` action it sits on (``fires_when`` and ``params``). Returns
    ``{"task_params": {...}, "actions": [...]}``: the params to set on the task action (``clock``),
    and the actions to add after the step's others, in order."""
    start_trigger: dict[str, Any] = {}
    for key in ("when", "only_if"):
        if task["params"].get(key) is not None:
            start_trigger[key] = task["params"][key]
    if task["fires_when"] == "on_event" and "when" not in start_trigger:
        raise ValueError("the task is on_event but has no 'when'")
    actions: list[dict[str, Any]] = []
    after, calendar, escalation = clock.after, clock.calendar, clock.escalation
    trigger = start_trigger
    level = 0
    while True:
        name = level_name(root, level)
        event = event_type(step_code, root, level)
        sched = _schedule(event, after, calendar, name, root, trigger)
        if level == 0 and task["fires_when"] != "on_event":
            sched["fires_when"] = task["fires_when"]
        actions.append(sched)
        nxt = escalation.clock
        own = level_name(root, level + 1) if nxt else None
        actions.append(_escalation_task(escalation, event, root, own, default_answers_for(task)))
        if nxt is None:
            break
        level += 1
        after, calendar, escalation = nxt.after, nxt.calendar, nxt.escalation
        # the next deadline starts when this escalation task is queued, i.e. when this one's event
        # arrives
        trigger = {"when": {"event_seen": event}}
    return {"task_params": {"clock": root}, "actions": actions}


def events(step_code: str, root: str, clock: TaskClock) -> list[tuple[str, str]]:
    """The event types the clock needs registered, with a description of each."""
    found = []
    level = 0
    node: Escalation | None = clock.escalation
    while True:
        found.append(
            (
                event_type(step_code, root, level),
                f"The deadline of task clock {level_name(root, level)} on step {step_code} is "
                "due. Scheduled with the task; arrives like any other event.",
            )
        )
        if node is None or node.clock is None:
            return found
        node = node.clock.escalation
        level += 1


def read_back(actions: list[dict[str, Any]], task_position: int) -> dict[str, Any]:
    """The clock from its saved actions (each: action_type, params). The inverse of ``expand``."""
    sched = {a["params"]["task_clock"]: a for a in actions if a["action_type"] == "schedule_event"}
    tasks = [a for a in actions if a["action_type"] == "create_task"]
    by_event = {a["params"]["when"]["event_seen"]: a for a in tasks}
    root = next(iter(sched))  # the first one saved is the root's own

    def escalation(level: int) -> dict[str, Any]:
        name = level_name(root, level)
        s = sched[name]
        t = by_event[s["params"]["event"]]
        out: dict[str, Any] = {
            "role": t["params"]["role"],
            "user_type": t["params"]["user_type"],
            "title": t["params"]["title"],
            "answers": t["params"].get("answers"),
        }
        if t["params"].get("priority") is not None:
            out["priority"] = t["params"]["priority"]
        nxt = level_name(root, level + 1)
        if nxt in sched:
            follow: dict[str, Any] = {
                "after": sched[nxt]["params"]["after"],
                "escalation": escalation(level + 1),
            }
            if sched[nxt]["params"].get("calendar"):
                follow["calendar"] = sched[nxt]["params"]["calendar"]
            out["clock"] = follow
        return out

    first = sched[root]["params"]
    found: dict[str, Any] = {
        "task_position": task_position,
        "after": first["after"],
        "escalation": escalation(0),
    }
    if first.get("calendar"):
        found["calendar"] = first["calendar"]
    return found
