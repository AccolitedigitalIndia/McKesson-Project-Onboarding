"""Frozen Pydantic models of the snapshot.

The snapshot is the one JSON value a published workflow version carries
(``config.workflow_version.definition_snapshot``): everything the controller needs to run an
onboarding without reading the live configuration. Workflow, fields, parameters, calendars,
rules, SLA targets, facts and steps.

The models are strict: an unknown field is an error, so a snapshot written by a newer builder is
refused instead of half understood. Conditions and fact expressions are kept as the JSON trees
they are (``dict``); ``conditions.py`` checks their shape.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Expiry(_Model):
    counts_from_document_type: str
    max_age: str
    on_expiry: str


class Dependency(_Model):
    label: str
    condition: dict[str, Any]
    is_material: bool
    expiry: Expiry | None = None


class Timer(_Model):
    """A reminder or an expiry on an action, set when it starts (see ``wf_engine.timers``)."""

    kind: Literal["reminder", "expiry"]
    after: str  # an interval, from when the action starts
    calendar: str | None = None  # None: wall-clock time
    repeat_gap: str | None = None  # a reminder only: how long between repeats
    max_repeats: int | None = None  # a reminder only: how many times at most (the first counts)
    effect: Literal[
        "send_notice", "notify_assignee", "escalate_task", "create_review_task", "raise_event"
    ]
    params: dict[str, Any] = Field(default_factory=dict)


class Action(_Model):
    position: int
    fires_when: str
    action_type: str
    queue: str | None = None
    adapter_operation: str | None = None
    template: str | None = None
    audience: str | None = None
    params: dict[str, Any]
    # The JSON schema of the adapter operation (call_adapter only): inputs are checked against it.
    param_schema: dict[str, Any] | None = None
    # The reminders and expiries of this action. No timer: no SLA on the action.
    timers: list[Timer] = Field(default_factory=list)


class ChangeResponse(_Model):
    response_automated: str
    response_with_person: str
    response_committed: str
    freezes_inputs: bool
    freeze_note: str | None = None


class ClockEvent(_Model):
    fires_when: str
    milestone: str
    clock: str
    effect: str


class DocumentRequirement(_Model):
    """A document a step needs before it is done: one type, or the types a rule says."""

    type: str | None = None
    from_rule: str | None = None


class Step(_Model):
    code: str
    step_key: str
    name: str
    scope: str
    who: list[str]
    enabled: bool
    done_when: dict[str, Any]
    dependencies: list[Dependency]
    actions: list[Action]
    change_response: ChangeResponse | None = None
    clock_events: list[ClockEvent]
    documents: list[DocumentRequirement] = Field(default_factory=list)
    # What the step does when its done condition is already true the first time it could start:
    # ``skip`` marks it done without running its actions, ``run`` runs it as usual. Not read by the
    # controller yet (child workflows, designdocs/wf/Child_Workflows_Design.html, section 5.1).
    when_satisfied: Literal["skip", "run"] = "run"


class Fact(_Model):
    fact_key: str
    label: str
    scope: str
    rule: str | None = None
    expression: dict[str, Any]


class RuleVersion(_Model):
    rule: str
    version: int
    kind: str
    expression: dict[str, Any]


class SlaTarget(_Model):
    clock: str
    scope: str
    target: str
    warn_after: str | None = None
    business_hours: bool
    calendar: str | None = None


class DataFieldDef(_Model):
    field_key: str
    data_type: str
    writer_role: str
    # False: a child onboarding does not read this field from its parent (a site-level field).
    inherit: bool = True


class WorkingPeriod(_Model):
    weekday: int
    opens: str
    closes: str


class Holiday(_Model):
    date: str
    opens: str | None = None
    closes: str | None = None
    name: str


class Calendar(_Model):
    calendar: str
    time_zone: str
    working_periods: list[WorkingPeriod]
    holidays: list[Holiday]


class Parameter(_Model):
    value: str
    unit: str | None = None


class Snapshot(_Model):
    workflow_key: str
    version_no: int
    rule_versions: list[RuleVersion]
    sla_targets: list[SlaTarget]
    facts: list[Fact]
    steps: list[Step]
    parameters: dict[str, Parameter]
    data_fields: list[DataFieldDef]
    document_types: list[str]
    document_names: dict[str, str] = Field(default_factory=dict)
    calendars: list[Calendar]

    def fact(self, key: str) -> Fact:
        for fact in self.facts:
            if fact.fact_key == key:
                return fact
        raise KeyError(key)

    def step(self, code: str) -> Step:
        for step in self.steps:
            if step.code == code:
                return step
        raise KeyError(code)

    def field_type(self, field_key: str) -> str | None:
        for field in self.data_fields:
            if field.field_key == field_key:
                return field.data_type
        return None
