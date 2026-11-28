"""Response models of the test screen's read APIs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class WorkflowItem(BaseModel):
    onboarding_id: uuid.UUID
    opportunity_id: str
    label: str
    status: str
    started_at: datetime
    customer_type: str
    workflow: str
    version_no: int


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
    for_steps: list[str]
    for_needs: list[str]


class UnservableNeed(BaseModel):
    step: str
    need: str


class WorkflowDetail(BaseModel):
    onboarding_id: uuid.UUID
    opportunity_id: str
    status: str
    customer_type: str
    workflow: str
    version_no: int
    snapshot_sha256: str
    snapshot_ok: bool
    # Saved step instances. ``steps`` below is a calculation (what could run), not saved state.
    step_instances: list[StepInstanceOut]
    steps: list[StepOut]
    facts: dict[str, bool]
    values: list[ValueOut]
    decisions: list[DecisionOut]
    events_seen: list[str]
    expected_events: list[ExpectedEvent]
    unservable: list[UnservableNeed]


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


class InboxItem(BaseModel):
    inbox_uid: uuid.UUID
    event_type: str
    status: str
    attempts: int
    last_error: str | None
    received_at: datetime
    opportunity_id: str | None
