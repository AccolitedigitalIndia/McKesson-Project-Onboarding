"""The Step 2 (invitation) settings and the rules a value must meet. Pure: no database.

Three values and one label belong to the invitation of Step 2:

* the **reach-out** time and the **lock-out** time: two ``schedule_event`` actions of step S02 that
  start counting when the invitation is sent. They are part of the workflow version, so a change
  goes through a draft, an approval and a publish; an onboarding keeps the times of the version it
  started on and a new onboarding gets the new ones.
* the **link lifetime**: how long the activation link stays valid, in hours
  (``config.config_parameter`` ``invitation_link_lifetime``). Okta owns the link, so this is the
  value the reach-out time is checked against; the Okta organisation's own activation-email
  lifetime has to be set to the same value (the app cannot set it per invitation).
* the **sender**: what the invitation email shows as its sender
  (``invitation_sender``). Okta sends the email; this is the documented value, read back as set.

``problems`` is the one place that decides whether a set of values is allowed, so the Configurator
routes, the validation of a draft and the tests all give the same reasons.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from workflow_engine.clock import IntervalError, parse_interval

WORKFLOW_KEY = "onboarding_v2"
STEP_CODE = "S02"
# The two timers, by the event each schedules (``schedule_event`` params ``event``).
REACH_OUT_EVENT = "workflow.timer.s02_reminder.due"
LOCK_OUT_EVENT = "workflow.timer.s02_lockout.due"
TIMER_EVENTS = {"reach_out": REACH_OUT_EVENT, "lock_out": LOCK_OUT_EVENT}

LINK_LIFETIME_KEY = "invitation_link_lifetime"
SENDER_KEY = "invitation_sender"
PARAMETER_SCOPE = "provider"
# Used until someone saves a value. The design is a link that is valid 72 hours, and the lock-out
# of Step 2 comes at 72 hours (the invitation client and the workflow description say the same), so
# the default is 72: a default above the lock-out would say the link is still good after the
# system has locked it out. The Okta organisation's activation-email lifetime has to be set to the
# same value (the app cannot set it per invitation). The sender is not an address, it says who
# sends: confirm it with the product owner.
DEFAULT_LINK_LIFETIME_HOURS = 72
DEFAULT_SENDER = "Okta (the organisation's default sender)"
MAX_SENDER_LENGTH = 200
# More than a year is a typing mistake, not a setting.
MAX_HOURS = 24 * 365


class TimerProblem(ValueError):
    """A value that is refused; the message is the reason shown to the person."""


def seconds(after: str, label: str) -> int:
    """The length of an interval in seconds. It must be a length of time greater than zero."""
    try:
        total = int(parse_interval(after).total_seconds())
    except IntervalError as exc:
        raise TimerProblem(f"{label}: {exc}") from None
    if total <= 0:
        raise TimerProblem(f"{label} must be a length of time greater than zero")
    return total


def hours_of(seconds_: int) -> str:
    """An interval as text the timers accept ('48 hours')."""
    return f"{seconds_ // 3600} hours"


@dataclass(frozen=True)
class Values:
    """A set of Step 2 values, in seconds."""

    reach_out: int
    lock_out: int
    link_lifetime: int


def problems(values: Values) -> list[str]:
    """Why the set is not allowed (empty: it is). The order is the order a person fixes them in."""
    found: list[str] = []
    if values.reach_out >= values.lock_out:
        found.append("The reach-out time must be earlier than the lock-out time")
    if values.reach_out >= values.link_lifetime:
        found.append(
            "The reach-out time must be earlier than the link lifetime "
            "(the link would already have expired)"
        )
    return found


def check(reach_out: str, lock_out: str, link_lifetime_hours: int) -> None:
    """Raise ``TimerProblem`` with the first reason a set of values is refused."""
    values = Values(
        seconds(reach_out, "The reach-out time"),
        seconds(lock_out, "The lock-out time"),
        link_lifetime_hours * 3600,
    )
    found = problems(values)
    if found:
        raise TimerProblem(found[0])


def check_one_timer(action_params: dict[str, Any]) -> None:
    """A ``schedule_event`` param set: its ``after`` must be a length of time above zero."""
    if "after" in action_params:
        seconds(str(action_params["after"]), "The time")


def link_lifetime_hours(value: str) -> int:
    """The link lifetime as the whole number of hours it is saved as."""
    try:
        hours = int(value.strip())
    except ValueError:
        raise TimerProblem("The link lifetime must be a whole number of hours") from None
    if hours <= 0:
        raise TimerProblem("The link lifetime must be a length of time greater than zero")
    if hours > MAX_HOURS:
        raise TimerProblem(f"The link lifetime must be at most {MAX_HOURS} hours")
    return hours


def sender(value: str) -> str:
    """The sender label, trimmed; it must say something and be short."""
    text = value.strip()
    if not text:
        raise TimerProblem("The sender must not be empty")
    if len(text) > MAX_SENDER_LENGTH:
        raise TimerProblem(f"The sender must be at most {MAX_SENDER_LENGTH} characters")
    return text


def snapshot_problems(snapshot: dict[str, Any], link_lifetime_hours_: int) -> list[str]:
    """What is wrong with the Step 2 timers of a version's snapshot (empty: nothing, or the
    version has no such timers). Used when a draft is validated, approved and published, so a
    value changed through the generic action editor cannot get around the rules."""
    timers: dict[str, str] = {}
    for step in snapshot.get("steps", []):
        if step.get("code") != STEP_CODE:
            continue
        for action in step.get("actions", []):
            if action.get("action_type") != "schedule_event":
                continue
            params = action.get("params") or {}
            for name, event in TIMER_EVENTS.items():
                if params.get("event") == event:
                    timers[name] = str(params.get("after", ""))
    if set(timers) != set(TIMER_EVENTS):
        return []
    try:
        check(timers["reach_out"], timers["lock_out"], link_lifetime_hours_)
    except TimerProblem as exc:
        return [f"Step 2 settings: {exc}"]
    return []


class TimersBody(BaseModel):
    """The two Step 2 timers, as intervals ('48 hours', '3 days')."""

    model_config = ConfigDict(extra="forbid")

    reach_out_after: str = Field(min_length=1, max_length=60)
    lock_out_after: str = Field(min_length=1, max_length=60)


class ValueBody(BaseModel):
    """One saved setting: the new value as text, and why it is changed."""

    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1, max_length=400)
    reason: str | None = Field(default=None, max_length=400)
