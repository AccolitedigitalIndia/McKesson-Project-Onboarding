"""SLA rules: a reminder and/or an expiry on a step, authored as one object.

An author defines the rule in the Configurator (``PUT /configurator/steps/{id}/sla-rules/{name}``)
and the Configurator turns it into ordinary actions of the step. The engine knows nothing of SLA
rules: it sees ``schedule_event`` actions and the ``on_event`` actions that respond to the events
they ask for (``workflow_engine/actions.py``). So a reminder or an expiry on any step needs no code
change.

A rule says:

* where it starts counting: when the step starts (``start_event`` left out), or when an event of a
  given type has arrived (the completion event of a task or action is how a rule hangs on one
  action);
* a **reminder**: after how long, on which calendar (left out: wall-clock time), and what responds
  (a task for a role, or a notice);
* an **expiry**: the same, and whether it counts from the start or from the reminder event arriving
  (``counts_from``): "an expiry task 72 hours after the reminder task was made".

At least one of the two. ``expand`` gives the actions, in order; every one carries ``rule`` (the
rule's name) and ``part`` in its params, so the rule can be read back, replaced and removed as a
unit. Nothing here reads a database: pure, so the seed scripts and the Configurator share one
definition (a test checks the seeded rows against ``expand``).

Event types: ``workflow.timer.<step code>_<name>.reminder_due`` and ``.expiry_due``. The
Configurator
registers them in ``config.event_definition``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from workflow_engine.clock import IntervalError, parse_interval

NAME = r"^[a-z][a-z0-9_]{0,30}$"
PARTS = ("reminder_schedule", "reminder_response", "expiry_schedule", "expiry_response")


class Response(BaseModel):
    """What happens when the reminder or the expiry arrives: a task, or a notice."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["task", "notice"]
    # a task: who it is for (a role and a kind of user), how urgent, and the title
    role: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_.]*$", max_length=60)
    user_type: Literal["internal", "external"] | None = None
    priority: int | None = Field(default=None, ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    # a notice: the template and the audience
    template: str | None = Field(default=None, min_length=1, max_length=60)
    audience: str | None = Field(default=None, min_length=1, max_length=60)

    @model_validator(mode="after")
    def _complete(self) -> Response:
        if self.kind == "task":
            if not self.role or not self.user_type or not self.title:
                raise ValueError("a task response needs a role, a user type and a title")
            if self.template or self.audience:
                raise ValueError("a task response takes no template or audience")
        else:
            if not self.template or not self.audience:
                raise ValueError("a notice response needs a template and an audience")
            if self.role or self.user_type or self.priority or self.title:
                raise ValueError("a notice response takes no role, user type, priority or title")
        return self


class Stage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    after: str  # an interval: "48 hours", "3 days"
    calendar: str | None = Field(default=None, min_length=1, max_length=60)
    respond: Response

    @model_validator(mode="after")
    def _interval(self) -> Stage:
        try:
            length = parse_interval(self.after)
        except IntervalError as exc:
            raise ValueError(f"after: {exc}") from None
        if length.total_seconds() <= 0:
            raise ValueError("after: must be a length of time greater than zero")
        return self


class Expiry(Stage):
    counts_from: Literal["start", "reminder"] = "start"


class SlaRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # left out: the rule starts counting when the step starts
    start_event: str | None = Field(
        default=None, pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+){1,3}$", max_length=120
    )
    reminder: Stage | None = None
    expiry: Expiry | None = None

    @model_validator(mode="after")
    def _something(self) -> SlaRule:
        if self.reminder is None and self.expiry is None:
            raise ValueError("a rule needs a reminder, an expiry, or both")
        if self.expiry is not None and self.expiry.counts_from == "reminder" and not self.reminder:
            raise ValueError("an expiry that counts from the reminder needs a reminder")
        return self


def event_type(step_code: str, name: str, kind: Literal["reminder", "expiry"]) -> str:
    """The type of the event the reminder or the expiry of this rule schedules."""
    return f"workflow.timer.{step_code.lower()}_{name}.{kind}_due"


def _respond(
    resp: Response, when_type: str, name: str, part: str
) -> tuple[str, dict[str, Any], dict[str, str | None]]:
    """(action type, params, the keys the row refers to)."""
    when = {"event_seen": when_type}
    # while the onboarding is on hold: an expiry still gets its response, a reminder is dropped
    held = "run" if part == "expiry_response" else "skip"
    if resp.kind == "task":
        params: dict[str, Any] = {
            "title": resp.title,
            "role": resp.role,
            "user_type": resp.user_type,
            "when": when,
            "context": {
                "Customer": {"case": "tenant_name"},
                "Opportunity": {"case": "opportunity_id"},
            },
            "rule": name,
            "part": part,
            "while_held": held,
        }
        if resp.priority is not None:
            params["priority"] = resp.priority
        return "create_task", params, {"template": None, "audience": None}
    params = {"variables": {}, "when": when, "rule": name, "part": part, "while_held": held}
    return "send_notice", params, {"template": resp.template, "audience": resp.audience}


def _schedule(
    event: str, stage: Stage, start_when: dict[str, Any] | None, name: str, part: str
) -> dict[str, Any]:
    params: dict[str, Any] = {"event": event, "after": stage.after}
    if stage.calendar:
        params["calendar"] = stage.calendar
    if start_when is not None:
        params["when"] = start_when
    params["rule"] = name
    params["part"] = part
    return {
        "fires_when": "on_start" if start_when is None else "on_event",
        "action_type": "schedule_event",
        "params": params,
        "template": None,
        "audience": None,
    }


def expand(step_code: str, name: str, rule: SlaRule) -> list[dict[str, Any]]:
    """The actions of the rule, in order: fires_when, action_type, params, and the template and
    audience keys (None where the action has none)."""
    start_when = {"event_seen": rule.start_event} if rule.start_event else None
    out: list[dict[str, Any]] = []
    reminder_event = event_type(step_code, name, "reminder")
    expiry_event = event_type(step_code, name, "expiry")
    if rule.reminder is not None:
        out.append(_schedule(reminder_event, rule.reminder, start_when, name, "reminder_schedule"))
        kind, params, keys = _respond(
            rule.reminder.respond, reminder_event, name, "reminder_response"
        )
        out.append({"fires_when": "on_event", "action_type": kind, "params": params, **keys})
    if rule.expiry is not None:
        after_reminder = rule.expiry.counts_from == "reminder"
        trigger = {"event_seen": reminder_event} if after_reminder else start_when
        out.append(_schedule(expiry_event, rule.expiry, trigger, name, "expiry_schedule"))
        kind, params, keys = _respond(rule.expiry.respond, expiry_event, name, "expiry_response")
        out.append({"fires_when": "on_event", "action_type": kind, "params": params, **keys})
    return out


def events(step_code: str, name: str, rule: SlaRule) -> list[tuple[str, str]]:
    """The event types the rule needs registered, with a description of each."""
    found: list[tuple[str, str]] = []
    if rule.reminder is not None:
        found.append(
            (
                event_type(step_code, name, "reminder"),
                f"The reminder of SLA rule {name} on step {step_code} is due. Scheduled by the "
                "step; arrives like any other event.",
            )
        )
    if rule.expiry is not None:
        found.append(
            (
                event_type(step_code, name, "expiry"),
                f"The expiry of SLA rule {name} on step {step_code} is due. Scheduled by the "
                "step; arrives like any other event.",
            )
        )
    return found


def read_back(actions: list[dict[str, Any]]) -> dict[str, Any]:
    """The rule from its saved actions (each: action_type, params, template, audience, as the
    Configurator reads them). The inverse of ``expand`` for a rule made by it."""
    by_part = {a["params"].get("part"): a for a in actions}

    def response(a: dict[str, Any]) -> dict[str, Any]:
        if a["action_type"] == "create_task":
            task = {
                "kind": "task",
                "role": a["params"].get("role"),
                "user_type": a["params"].get("user_type"),
                "title": a["params"].get("title"),
            }
            if a["params"].get("priority") is not None:
                task["priority"] = a["params"]["priority"]
            return task
        return {"kind": "notice", "template": a["template"], "audience": a["audience"]}

    def stage(prefix: str) -> dict[str, Any] | None:
        sched = by_part.get(f"{prefix}_schedule")
        resp = by_part.get(f"{prefix}_response")
        if sched is None or resp is None:
            return None
        found: dict[str, Any] = {"after": sched["params"]["after"], "respond": response(resp)}
        if sched["params"].get("calendar"):
            found["calendar"] = sched["params"]["calendar"]
        return found

    rule: dict[str, Any] = {}
    reminder = stage("reminder")
    expiry = stage("expiry")
    first = by_part.get("reminder_schedule") or by_part.get("expiry_schedule")
    reminder_event = (by_part.get("reminder_schedule") or {}).get("params", {}).get("event")
    if reminder:
        rule["reminder"] = reminder
    if expiry:
        trigger = by_part["expiry_schedule"]["params"].get("when", {}).get("event_seen")
        expiry["counts_from"] = "reminder" if trigger and trigger == reminder_event else "start"
        rule["expiry"] = expiry
    if first is not None:
        start = first["params"].get("when", {}).get("event_seen")
        if start and start != reminder_event:
            rule["start_event"] = start
    return rule
