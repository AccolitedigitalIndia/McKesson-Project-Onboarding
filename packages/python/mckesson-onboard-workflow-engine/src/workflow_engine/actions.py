"""Action payloads: what a step sends when it starts or finishes.

The snapshot gives each action of a step its type, its target (adapter operation or template)
and ``params``. ``params`` says how to fill the payload from the onboarding, as a mapping of
**sources**. A source is exactly one of:

``{"field": "legal_name"}``   the current value of that data field
``{"case": "tenant_name"}``   a fact about the onboarding itself (``CASE_ATTRIBUTES``)
``{"identifier": "npi"}``      the customer's identifier of this type (verified, else unverified)
``{"value": "text"}``         a fixed value
``{"optional": "f"}``       a field's value, or nothing (a task's context; never holds)
``{"missing": ["f", ...]}``  the listed fields with no value, as text, or nothing (a task)

A ``create_task`` may also describe its task as one object, ``task`` (``title``, ``role``,
``user_type``, ``raised_when``, ``context_shown`` and more: see ``snapshot/task_shape.py``); it is
read as the loose keys below when the snapshot is loaded.

========================  ===========================================  ==========================
action type               params                                       payload
========================  ===========================================  ==========================
``call_adapter``          ``inputs``: name -> source                   ``operation``, ``inputs``
                         ``fields`` (S07 only: the values it checks,
                         see values.py)
``create_task``           ``role`` (a role key) and ``user_type``      ``title``, ``context``,
                          (``internal`` or ``external``): who the      ``step``, ``role``,
                          task is for, both required; ``title``        ``user_type``,
                          (text), ``context``: label -> src,           ``priority``,
                          ``priority`` (a number, 1 or more: higher    ``on_complete``
                          is more urgent, default 1), ``on_complete``
                          ({"event": type, and optionally "status"
                          and "data"}), ``assign_round_robin`` (a
                          role key: the task is given to the person of
                          that role who was given a task least
                          recently; ``role`` is who it is for when
                          nobody holds that role), ``auto_assign_owner``
                          (a role key: the task asks a person to pick the
                          case owner; the person of that role who owns
                          the fewest open cases is made the owner
                          instead, and the task is made only if nobody
                          holds the role)
``send_notice``           ``variables``: name -> source                ``template``, ``audience``,
                                                                       ``variables``
``invite_user``           (none)                                       ``what``, ``goes_to``
``create_credit_application``  (none)                                  ``what``, ``goes_to``
``send_credit_package``   (none)                                       ``what``, ``goes_to``
``schedule_event``        ``event`` (an event type), ``after`` (an     ``event_type``, ``after``,
                          interval), optional ``calendar``, ``data``   ``calendar``, ``due_at``,
                                                                       ``data``
========================  ===========================================  ==========================

``schedule_event`` is how time enters the engine (designdocs/wf/SLA_Timers_Proposal.html): it does
not wait or fire anything. It asks for an event of type ``event`` to arrive ``after`` the moment the
action is planned, counted on the ``calendar`` (working time) or on the wall clock. When the event
arrives it is an ordinary event: the controller reads it and responds through the ``on_event``
actions that watch for it. ``due_at`` is in the payload but not in the key, so the action is queued
once, with the due time of the first evaluation that planned it.

``create_task`` may carry ``clock`` (the name of the task clock it runs) and ``schedule_event`` may
carry ``task_clock`` (the name of the clock whose deadline this event is); ``clock_root``
(on either)
names the Configurator task clock that made the action. All three are set by the Configurator's task
clocks (``app/task_clocks.py``) and say only which pending event belongs to which task.

Any of ``create_task``, ``send_notice`` and ``schedule_event`` may carry ``rule`` and ``part``
(text): they say the action belongs to an SLA rule of the configurator (``app/sla_rules.py``) and
which part of it. The controller ignores them.

An ``on_event`` action fires once its ``when`` condition (the format of a dependency) is true while
its step runs; no other action takes ``when``.

An ``on_event`` action may say what to do while the onboarding is on hold, with ``while_held``:
``"run"`` (still respond: an expiry), ``"skip"`` (drop it: a reminder that came due during the hold
is not sent late, after the resume). Left out, the action waits and is planned at the first
evaluation after the resume. See ``evaluate_held`` in controller.py.

Any action may also have ``only_if``: a condition over facts. The action is planned only if it is
true. For an adapter operation that has a ``param_schema`` in the snapshot, ``inputs`` must name
every required property and, if the schema forbids others, nothing else.

``params_problems`` checks the shape (the snapshot parser runs it, so a mistake is found when the
snapshot is read, not when the action runs). ``plan_actions`` builds the payloads: pure, no I/O. An
input whose source has no value yet is listed in ``missing`` and left out of the payload; whether to
send it anyway is the caller's decision. Each action is keyed by the step, the run, the position and
a hash of its payload, so a repeat is harmless.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from workflow_engine.clock import IntervalError, due_at, find_calendar, parse_interval
from workflow_engine.condition_eval import EvalContext
from workflow_engine.snapshot.conditions import shape_problems
from workflow_engine.snapshot.models import Action, Calendar, Step
from workflow_engine.snapshot.task_shape import task_problems

CASE_ATTRIBUTES = ("onboarding_id", "opportunity_id", "tenant_name", "customer_type")
_MAPPING_KEY = {"call_adapter": "inputs", "create_task": "context", "send_notice": "variables"}
WHILE_HELD = ("run", "skip")
# Sources that are left out when they have no value, instead of holding the action: a task shows
# what it has (a lookup result that never came, the fields that are missing).
OPTIONAL_SOURCES = ("optional", "missing")
# Who a task is for: the kinds of user, and the shape of a role key (like an auth group name).
USER_TYPES = ("internal", "external")
_ROLE_KEY = re.compile(r"^[a-z][a-z0-9_.]*$")
# Role keys renamed since a published workflow version named them: the old key, then the current
# one. A published version cannot change, so a task it makes for an old key is made for the current
# one instead (migration ROLE_0004 renamed the role and the rows that already named it).
RENAMED_ROLES: Mapping[str, str] = {"sales.account_manager": "bd.sales_ae"}


def current_role(role: str) -> str:
    """The key a role has now: ``role`` itself unless it was renamed (``RENAMED_ROLES``)."""
    return RENAMED_ROLES.get(role, role)


_ALLOWED = {
    "call_adapter": {"inputs", "only_if", "when", "fields", "generation_of", "once"},
    "create_task": {
        "task",
        "title",
        "context",
        "on_complete",
        "role",
        "user_type",
        "priority",
        "answers",
        "open_question",
        "assign_round_robin",
        "auto_assign_owner",
        "only_if",
        "when",
        "rule",
        "part",
        "clock",
        "clock_root",
        "generation_of",
    },
    "send_notice": {"variables", "only_if", "when", "rule", "part"},
    "invite_user": {"only_if", "when"},
    "create_credit_application": {"only_if", "when"},
    "send_credit_package": {"only_if", "when"},
    "schedule_event": {
        "event",
        "after",
        "calendar",
        "data",
        "only_if",
        "when",
        "rule",
        "part",
        "task_clock",
        "clock_root",
    },
}
_ALLOWED = {kind: {*params, "while_held"} for kind, params in _ALLOWED.items()}


def _source_problems(src: Any, field_keys: set[str]) -> list[str]:
    if not isinstance(src, dict) or len(src) != 1:
        return [
            "a source is an object with exactly one of "
            "field, case, identifier, missing, optional, value"
        ]
    ((kind, arg),) = src.items()
    if kind in ("field", "optional"):
        return [] if arg in field_keys else [f"no data field {arg!r}"]
    if kind == "case":
        return [] if arg in CASE_ATTRIBUTES else [f"no case attribute {arg!r}"]
    if kind == "identifier":
        return [] if isinstance(arg, str) and arg else ["an identifier source names a type"]
    if kind == "missing":
        if not isinstance(arg, list) or not arg or not all(isinstance(f, str) for f in arg):
            return ["a missing source is a list of data fields"]
        return [f"no data field {f!r}" for f in arg if f not in field_keys]
    if kind == "value":
        return []
    return [f"unknown source {kind!r}"]


def _schedule_problems(params: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    event = params.get("event")
    if not isinstance(event, str) or not event:
        problems.append("schedule_event needs 'event', the type of the event to arrive")
    after = params.get("after")
    if not isinstance(after, str):
        problems.append("schedule_event needs 'after', an interval such as '48 hours'")
    else:
        try:
            parse_interval(after)
        except IntervalError as e:
            problems.append(f"after: {e}")
    calendar = params.get("calendar")
    if calendar is not None and not isinstance(calendar, str):
        problems.append("calendar is the name of a calendar")
    if not isinstance(params.get("data", {}), dict):
        problems.append("data must be an object")
    return problems


def _task_audience_problems(params: Mapping[str, Any]) -> list[str]:
    """``role`` and ``user_type`` say who a task is for, and a task needs both: a role name alone
    does not say whether it is staff or a customer's user. There is no stored queue: the list a
    person sees is the tasks addressed to them or to their roles."""
    role, user_type = params.get("role"), params.get("user_type")
    problems: list[str] = []
    if role is None or user_type is None:
        problems.append("a task needs both 'role' and 'user_type' (who it is for)")
    if role is not None and not (isinstance(role, str) and _ROLE_KEY.match(role)):
        problems.append("role is a role key such as 'onboarding_specialist'")
    if user_type is not None and user_type not in USER_TYPES:
        problems.append(f"user_type is one of {', '.join(USER_TYPES)}")
    return problems


def params_problems(action: Action, field_keys: set[str]) -> list[str]:
    """What is wrong with an action's params, as messages (empty if nothing)."""
    allowed = _ALLOWED.get(action.action_type)
    if allowed is None:
        return [] if not action.params else [f"{action.action_type} takes no params here"]
    problems = [f"unknown param {k!r}" for k in sorted(set(action.params) - allowed)]
    when = action.params.get("when")
    if action.fires_when == "on_event" and when is None:
        problems.append("an on_event action needs a 'when' condition")
    elif action.fires_when != "on_event" and when is not None:
        problems.append("'when' belongs to an on_event action")
    elif when is not None:
        problems += [f"when: {p}" for p in shape_problems(when)]
    only_if = action.params.get("only_if")
    if only_if is not None:
        problems += [f"only_if: {p}" for p in shape_problems(only_if)]
    while_held = action.params.get("while_held")
    if while_held is not None and (while_held not in WHILE_HELD or action.fires_when != "on_event"):
        problems.append(f"while_held is one of {', '.join(WHILE_HELD)}, on an on_event action")
    on_complete = action.params.get("on_complete")
    if on_complete is not None and not (
        action.action_type == "create_task"
        and isinstance(on_complete, dict)
        and {"event"} <= set(on_complete) <= {"event", "status", "data"}
        and isinstance(on_complete["event"], str)
        and on_complete["event"]
        and isinstance(on_complete.get("status", ""), str)
        and isinstance(on_complete.get("data", {}), dict)
    ):
        problems.append(
            'on_complete is {"event": an event type, optional "status": text, "data": object}, '
            "for a task"
        )
    if action.action_type == "create_task":
        problems += task_problems(action.params)
        problems += _task_audience_problems(action.params)
        priority = action.params.get("priority")
        if priority is not None and (
            not isinstance(priority, int) or isinstance(priority, bool) or priority < 1
        ):
            problems.append("priority is a whole number, 1 or more")
        problems += _answers_problems(action.params.get("answers"))
        question = action.params.get("open_question")
        if question is not None and (not isinstance(question, str) or not question.strip()):
            problems.append("open_question is text: what is not decided about this task")
        pool = action.params.get("assign_round_robin")
        if pool is not None and not (isinstance(pool, str) and _ROLE_KEY.match(pool)):
            problems.append(
                "assign_round_robin is a role key such as 'onboarding.specialist': the person of "
                "that role who was given a task least recently gets this one"
            )
        owner_pool = action.params.get("auto_assign_owner")
        if owner_pool is not None and not (
            isinstance(owner_pool, str) and _ROLE_KEY.match(owner_pool)
        ):
            problems.append(
                "auto_assign_owner is a role key such as 'onboarding.specialist': the person of "
                "that role who owns the fewest open cases becomes the owner, and the task is only "
                "needed when nobody holds the role"
            )
    for marker in ("rule", "part"):
        if marker in action.params and not isinstance(action.params[marker], str):
            problems.append(f"{marker} must be text")
    if "once" in action.params and not (
        isinstance(action.params["once"], bool) and action.fires_when == "on_event"
    ):
        problems.append("once is true or false, on an on_event action")
    if action.action_type == "schedule_event":
        problems += _schedule_problems(action.params)
    fields = action.params.get("fields")
    if fields is not None:
        listed = isinstance(fields, list) and fields and all(isinstance(f, str) for f in fields)
        if action.action_type != "call_adapter" or not listed:
            problems.append("fields is a list of data fields, for a call_adapter")
        else:
            problems += [f"fields: no data field {f!r}" for f in fields if f not in field_keys]
    title = action.params.get("title")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        problems.append("title must be text")
    key = _MAPPING_KEY.get(action.action_type, "inputs")
    mapping = action.params.get(key, {})
    if not isinstance(mapping, dict):
        return [*problems, f"{key} must map a name to a source"]
    for name, src in sorted(mapping.items()):
        problems += [f"{key}.{name}: {p}" for p in _source_problems(src, field_keys)]
        if key == "inputs" and isinstance(src, dict) and set(src) & set(OPTIONAL_SOURCES):
            problems.append(
                f"{key}.{name}: optional and missing are only for what a task or notice shows"
            )
    schema = action.param_schema
    if action.action_type == "call_adapter" and schema is not None:
        required = set(schema.get("required", []))
        problems += [
            f"input {n!r} is required by the operation" for n in sorted(required - set(mapping))
        ]
        if schema.get("additionalProperties") is False:
            known = set(schema.get("properties", {}))
            problems += [
                f"input {n!r} is not one the operation takes" for n in sorted(set(mapping) - known)
            ]
    return problems


@dataclass(frozen=True)
class PlannedAction:
    step_code: str
    position: int
    fires_when: str
    action_type: str
    target: str  # the task's role, the adapter operation, or the template
    payload: dict[str, Any]
    missing: tuple[str, ...]  # inputs whose source has no value yet
    idempotency_key: str
    while_held: str | None = None  # run, skip, or None (wait for the resume): see WHILE_HELD


def _plain(value: Any) -> Any:
    """A value as JSON holds it."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def _resolve(src: Mapping[str, Any], ctx: EvalContext) -> Any:
    ((kind, arg),) = src.items()
    if kind in ("field", "optional"):
        return ctx.state.values.get(arg)
    if kind == "case":
        return ctx.state.attributes.get(arg)
    if kind == "missing":
        # the fields of the list with no value, as text; none missing is no value (left out)
        return ", ".join(f for f in arg if ctx.state.values.get(f) is None) or None
    if kind == "identifier":
        found = ctx.state.identifiers.get(arg) or ctx.state.unverified_identifiers.get(arg)
        return found[0] if found else None
    return arg


def _fill(mapping: Mapping[str, Any], ctx: EvalContext) -> tuple[dict[str, Any], tuple[str, ...]]:
    filled: dict[str, Any] = {}
    missing: list[str] = []
    for name, src in mapping.items():
        value = _resolve(src, ctx)
        if value is None:
            # an ``optional`` or ``missing`` source with nothing to show is left out: it is not an
            # input the action waits for (a held action would never reach the person)
            if next(iter(src)) not in OPTIONAL_SOURCES:
                missing.append(name)
        else:
            filled[name] = _plain(value)
    return filled, tuple(missing)


def _key(
    step: Step, action: Action, run_no: int, payload: dict[str, Any], generation: int | None = None
) -> str:
    # ``once``: one send for the whole case, not one for each run of the step. A restart (a new run)
    # does not send it again: a call that must not be repeated (a signing packet sent to the
    # customer) is asked once, even when the step restarts to check a signature again.
    # An ``on_event`` action is one send for the event that triggers it: the key is the step, the
    # run, the position and the triggering condition, NOT the payload. Hashing the payload meant a
    # corrected input queued a second send. (What was sent first stands; a correction is a new run.)
    if action.fires_when == "on_event":
        hashed: Any = action.params.get("when")
    else:
        # ``due_at`` is when the event is due, worked out from ``now``: it is not part of what the
        # action is, so it stays out of the key
        hashed = {k: v for k, v in payload.items() if k != "due_at"}
    digest = hashlib.sha256(
        json.dumps(hashed, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]
    run = "once" if action.params.get("once") is True else run_no
    key = f"{step.code}:{run}:{action.fires_when}:{action.position}:{digest}"
    # a task that may be asked again (a restart): one send for each version of the decision
    return key if generation is None else f"{key}:g{generation}"


def _generation(action: Action, ctx: EvalContext) -> int | None:
    """``generation_of``: a decision kind. The action is sent once for each version of that
    decision, so a restart (a new version) raises a task that was raised before, again."""
    kind = action.params.get("generation_of")
    if not kind:
        return None
    return int(ctx.state.decision_versions.get(str(kind), 0))


def _answers_problems(answers: Any) -> list[str]:
    """``answers`` of a task: the choices a person completes it with. Each is
    ``{"status": key, "label": text}``, and may name the ``event`` it raises (with an optional
    ``event_status``) and the ``values`` it records. A choice with no event only closes the task.
    A choice that ends the case names its ``reason`` (a reason code of the event) and may need a
    ``requires_note``: the person must give a text. ``ask_values`` lists the data fields the person
    types in with the answer. ``ask_owner`` says the person names the user who owns the case, and
    ``owner_role`` is the role that user must hold (also the list the person picks from)."""
    if answers is None:
        return []
    if not isinstance(answers, list) or not answers:
        return ["answers is a list of choices"]
    problems: list[str] = []
    for a in answers:
        if (
            not isinstance(a, dict)
            or not isinstance(a.get("status"), str)
            or not isinstance(a.get("label"), str)
            or not isinstance(a.get("event", ""), str)
            or not isinstance(a.get("event_status", ""), str)
            or not isinstance(a.get("values", {}), dict)
            or not isinstance(a.get("reason", ""), str)
            or not isinstance(a.get("requires_note", False), bool)
            or not isinstance(a.get("ask_owner", False), bool)
            or not isinstance(a.get("owner_role", ""), str)
            or not isinstance(a.get("ask_values", []), list)
            or not all(isinstance(f, str) for f in a.get("ask_values", []))
            or set(a)
            - {
                "status",
                "label",
                "event",
                "event_status",
                "values",
                "reason",
                "requires_note",
                "ask_owner",
                "owner_role",
                "ask_values",
            }
        ):
            problems.append(
                'each answer is {"status": text, "label": text, optional "event", '
                '"event_status", "values": object, "reason": text, "requires_note": true, '
                '"ask_owner": true, "owner_role": role code, "ask_values": [data field keys]}'
            )
            break
    return problems


def plan_actions(
    step: Step,
    ctx: EvalContext,
    run_no: int,
    fires_when: str,
    now: datetime | None = None,
    calendars: Sequence[Calendar] = (),
) -> list[PlannedAction]:
    """The actions of the step that fire now, with their payloads. ``now`` and ``calendars`` are
    needed only by a ``schedule_event`` action, to work out when its event is due."""
    planned: list[PlannedAction] = []
    for action in step.actions:
        if action.fires_when != fires_when:
            continue
        only_if = action.params.get("only_if")
        if only_if is not None and not ctx.check(only_if):
            continue
        # ``on_event``: fires as soon as its condition (``params.when``, the same format as a
        # dependency, e.g. ``{"event_seen": "onboard.tenant.created"}``) is true while the step
        # runs. Planned again on every evaluation: the key is the same, so it is queued once. An
        # ``on_event`` action with no condition never fires (publishing refuses it).
        if fires_when == "on_event":
            when = action.params.get("when")
            if when is None or not ctx.check(when):
                continue
        mapping = action.params.get(_MAPPING_KEY.get(action.action_type, ""), {})
        filled, missing = _fill(mapping, ctx)
        payload: dict[str, Any]
        if action.action_type == "call_adapter":
            target = str(action.adapter_operation)
            payload = {"operation": action.adapter_operation, "inputs": filled}
        elif action.action_type == "create_task":
            target = current_role(str(action.params["role"]))  # validated: with its user_type
            payload = {
                "title": action.params.get("title") or step.name,
                "context": filled,
                "step": step.code,
                "role": target,
                "user_type": action.params["user_type"],
            }
            if action.params.get("priority") is not None:
                payload["priority"] = action.params["priority"]
            if action.params.get("on_complete"):
                payload["on_complete"] = action.params["on_complete"]
            if action.params.get("answers"):
                payload["answers"] = action.params["answers"]
            if action.params.get("open_question"):
                payload["open_question"] = action.params["open_question"]
            if action.params.get("assign_round_robin"):
                payload["assign_round_robin"] = current_role(
                    str(action.params["assign_round_robin"])
                )
            if action.params.get("auto_assign_owner"):
                payload["auto_assign_owner"] = current_role(str(action.params["auto_assign_owner"]))
            if action.params.get("clock"):
                # the task runs a task clock of this name (app/task_clocks.py): completing the
                # task stops the clock
                payload["clock"] = action.params["clock"]
        elif action.action_type == "invite_user":
            # the person is the onboarding's primary contact: the sender finds them, so the
            # payload holds no email
            target = "primary_contact"
            payload = {"what": "Invite the primary contact", "goes_to": "primary contact"}
        elif action.action_type == "create_credit_application":
            # made in Salesforce from what the onboarding holds: the sender reads it, so the
            # payload names the action only
            target = "salesforce"
            payload = {"what": "Create the credit application", "goes_to": "Salesforce"}
        elif action.action_type == "schedule_event":
            if now is None:
                raise ValueError("planning a schedule_event action needs now")
            event_type = str(action.params["event"])
            calendar = action.params.get("calendar")
            target = event_type
            payload = {
                "event_type": event_type,
                "after": action.params["after"],
                "calendar": calendar,
            }
            try:
                payload["due_at"] = due_at(
                    now, action.params["after"], find_calendar(calendars, calendar)
                ).isoformat()
            except (KeyError, IntervalError):
                # a calendar this snapshot does not have (or one with no working time): this one
                # action is held and named, not the whole evaluation aborted
                missing = (*missing, f"calendar {calendar}")
                payload["due_at"] = None
            if action.params.get("data"):
                payload["data"] = action.params["data"]
            # who asked: an SLA rule of the Configurator, or a schedule_event written by hand
            rule = action.params.get("rule")
            if action.params.get("task_clock"):
                # the deadline of one task: the name is the clock the task runs (its ``clock``)
                payload["source_kind"] = "task_clock"
                payload["source_name"] = str(action.params["task_clock"])
            else:
                payload["source_kind"] = "sla_rule" if rule else "step_action"
            if not action.params.get("task_clock"):
                payload["source_name"] = rule
        elif action.action_type == "send_credit_package":
            target = "credit_team"
            payload = {"what": "Build and send the credit package", "goes_to": "credit team"}
        else:  # send_notice
            target = str(action.template)
            payload = {
                "template": action.template,
                "audience": action.audience,
                "variables": filled,
            }
        planned.append(
            PlannedAction(
                step.code,
                action.position,
                action.fires_when,
                action.action_type,
                target,
                payload,
                missing,
                _key(step, action, run_no, payload, _generation(action, ctx)),
                action.params.get("while_held"),
            )
        )
    return planned
