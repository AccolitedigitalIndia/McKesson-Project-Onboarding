"""Response models of the Workflow Test Console's read APIs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class WorkflowItem(BaseModel):
    onboarding_id: uuid.UUID
    opportunity_id: str
    label: str
    # The customer's name (the user-service's), for the search box; None when it could not be read.
    customer_name: str | None = None
    status: str
    started_at: datetime
    customer_type: str
    workflow: str
    version_no: int
    # in the trash (a cancelled case someone hid): only listed when the list asks for the trash too
    trashed: bool = False


class NeedOut(BaseModel):
    kind: str
    key: str
    outcomes: list[str]


class BlockerOut(BaseModel):
    label: str
    kind: str
    unmet_facts: list[str]
    needs: list[NeedOut]


class StepOut(BaseModel):
    code: str
    name: str
    scope: str
    who: list[str]
    state: str
    blockers: list[BlockerOut]


class StepInstanceOut(BaseModel):
    """A step the controller has started (a saved row)."""

    code: str
    name: str
    status: str
    run_no: int
    waiting_on: list[str]
    started_at: datetime | None
    done_at: datetime | None
    # What in the step's configured actions involves a mock: "<what>: <why>". Empty: none.
    mocks: list[str] = Field(default_factory=list)


class ActionQueuedOut(BaseModel):
    """An action the controller has queued for sending (a saved outbox row)."""

    action_id: uuid.UUID
    description: str = ""
    error: str | None = None
    step: str | None
    action_type: str
    what: str | None  # the task's title, the adapter operation, the notice template
    goes_to: str | None  # the role, the adapter, the audience
    status: str  # the delivery: pending, processing, done, failed, dead_letter
    # What has happened, in words: waiting to be sent, task open, task done, system called ...
    progress: str = ""
    # Why the action involves a mock (simulated, or a stand-in task), or None if it is real.
    mock: str | None = None
    created_at: datetime


class IdentifierOut(BaseModel):
    """A number the customer is known by (a HIN), kept for the tenant."""

    id_type: str
    id_value: str
    source: str
    status: str
    applies_to: str = "the customer"  # or the account key of a child site


class AccountOut(BaseModel):
    """An account of the onboarding: the parent (the customer) or one of its child sites."""

    account_key: str
    name: str
    parent_key: str | None
    salesforce_id: str | None
    # What the site brings itself (license state and type). Address and DEA number are hidden.
    attributes: dict[str, Any] = Field(default_factory=dict)


class ValueOut(BaseModel):
    field_key: str
    label: str
    value: Any
    version_no: int
    source: str
    validation_status: str
    hidden: bool


class DecisionOut(BaseModel):
    kind: str
    outcome: str
    version_no: int
    decided_by: str


class ExpectedEvent(BaseModel):
    """An event that would move the onboarding on, ready to be sent to POST /events."""

    event_type: str
    status: str | None
    description: str | None
    sends_values: bool
    sends_identifiers: bool
    for_steps: list[str]
    for_needs: list[str]
    # What to send, filled with a sample for each field or identifier the event has to carry.
    values_template: dict[str, Any]
    identifiers_template: dict[str, str]


class UnservableNeed(BaseModel):
    step: str
    need: str


class CustomerNameCheck(BaseModel):
    """Whether a customer name is already used: for the start panel's duplicate check."""

    name: str  # the name as it is compared (trimmed)
    taken: bool


class SalesforceIdCheck(BaseModel):
    """Who already holds a Salesforce Account id: for the start panel's duplicate check."""

    id: str
    # customer: the id of a customer (another onboarding of it would be started);
    # account: the id of a site (or parent account) of an onboarding (a start would be refused);
    # new: nobody has it.
    kind: str
    name: str | None = None
    opportunity_id: str | None = None
    onboardings: int = 0


class TenantCodePreview(BaseModel):
    """The tenant code an opportunity id gets, and what the simulated HIBCC would say about it."""

    opportunity_id: str
    tenant_code: str
    simulated_hibcc_finds_a_hin: bool


class RequiredDocumentOut(BaseModel):
    key: str
    name: str
    status: str  # missing, scanning, infected, checking, failed or verified
    needed_by: list[str] = Field(default_factory=list)


class WorkflowDetail(BaseModel):
    onboarding_id: uuid.UUID
    # the case's run in the Temporal web UI (only when the runner is driven by Temporal)
    temporal_url: str | None = None
    opportunity_id: str
    tenant_code: str
    status: str
    # The case state panel: the case status and the internal tenant that owns (works) the case.
    owning_tenant: str
    started_at: datetime
    completed_at: datetime | None = None
    # when the case was moved to the trash (empty: it is not there)
    trashed_at: datetime | None = None
    customer_type: str
    workflow: str
    version_no: int
    snapshot_sha256: str
    snapshot_ok: bool
    # Saved step instances. ``steps`` below is a calculation (what could run), not saved state.
    step_instances: list[StepInstanceOut]
    actions_queued: list[ActionQueuedOut]
    steps: list[StepOut]
    facts: dict[str, bool]
    values: list[ValueOut]
    identifiers: list[IdentifierOut]
    accounts: list[AccountOut] = Field(default_factory=list)
    decisions: list[DecisionOut]
    events_seen: list[str]
    expected_events: list[ExpectedEvent]
    unservable: list[UnservableNeed]
    required_documents: list[RequiredDocumentOut] = Field(default_factory=list)
    scheduled_events: list[ScheduledEventOut] = Field(default_factory=list)


class RuleStatementOut(BaseModel):
    statement: int
    text: str


class RuleResultOut(BaseModel):
    """What the engine decided for one rule: the outcome and the statement that decided it."""

    rule_id: str
    name: str
    version: int | None = None
    status: str  # decided, decided_without_all_facts, needs_facts, no_statement_applied, cannot_run
    outputs: dict[str, object] = Field(default_factory=dict)
    decided_by: list[RuleStatementOut] = Field(default_factory=list)
    facts_not_given: list[str] = Field(default_factory=list)
    reason: str | None = None


class WorkflowRuleOut(BaseModel):
    """A rule the workflow's own facts name, who answers it, and whether it is satisfied now."""

    rule_key: str
    answered_by: str  # engine, mock or none
    satisfied: bool


class RuleSimulationIn(BaseModel):
    """Facts to try instead of the case's own. A blank value clears that fact."""

    customer_type: str | None = None
    values: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class DocumentWhyOut(BaseModel):
    """A document the rules ask for, and which rule statement asked for it."""

    type_key: str | None  # None: the rule names a document that has no type yet
    label: str
    rule: str
    statement: int | None = None
    why: str = ""


class RuleSimulation(BaseModel):
    facts: dict[str, object] = Field(default_factory=dict)
    facts_dropped: list[str] = Field(default_factory=list)
    rules: list[RuleResultOut] = Field(default_factory=list)
    documents: list[DocumentWhyOut] = Field(default_factory=list)


class RuleTrace(BaseModel):
    """The rule engine's view of one onboarding (the Workflow Runner's "Rule engine" card)."""

    mode: str  # engine, or what WORKER_RULES is when the engine is not on
    pinned_rules: int  # rule versions the pinned snapshot carries (the plan's Phase 4 fills these)
    facts: dict[str, object] = Field(default_factory=dict)
    facts_dropped: list[str] = Field(default_factory=list)
    rules: list[RuleResultOut] = Field(default_factory=list)
    workflow_rules: list[WorkflowRuleOut] = Field(default_factory=list)


class ScheduledEventOut(BaseModel):
    """An event that is to arrive later (a reminder, an expiry, an SLA warning), and if it has."""

    event_type: str
    due_at: datetime
    status: str  # scheduled | delivered | cancelled | failed | paused (a task clock on hold)
    delivered_at: datetime | None = None
    # the step whose action asked for it, and why: an SLA clock it started or an SLA rule
    scheduled_by: str | None = None


class MoveTime(BaseModel):
    days: int = Field(ge=1, le=90)


class EventType(BaseModel):
    event_type: str
    source_system: str
    description: str | None
    statuses: list[str] | None
    actions: list[str]


class StartOptions(BaseModel):
    """What it takes to start an onboarding from the page."""

    event_type: str | None
    customer_types: list[str]


class OutboxItem(BaseModel):
    action_id: uuid.UUID
    description: str
    opportunity_id: str
    step: str | None
    action_type: str
    what: str | None
    goes_to: str | None
    status: str
    attempts: int
    error: str | None
    mock: str | None = None
    created_at: datetime
    sent_at: datetime | None


class InboxItem(BaseModel):
    inbox_uid: uuid.UUID
    event_type: str
    status: str
    attempts: int
    last_error: str | None
    received_at: datetime
    opportunity_id: str | None
    description: str | None = None
    # what the worker does with the event, in words (for a tooltip) and as the action codes
    actions: list[str] = Field(default_factory=list)
    action_codes: list[str] = Field(default_factory=list)
    # the steps whose actions the controller decided on because of the event
    steps: list[str] = Field(default_factory=list)
