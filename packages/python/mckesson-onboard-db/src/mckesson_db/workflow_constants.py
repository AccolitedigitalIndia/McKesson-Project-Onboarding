# ruff: noqa: E501
"""Values of the workflow-engine schema (migration WFE_0001): the ``config`` and ``runtime`` schemas.

The enums are Python code, not database types. A column that takes one of these values is text with
a CHECK, named ``<table>_<column>_ck``, that allows exactly these values (the same pattern as
``constants.py`` and the ``onboard`` schema). ``ENUM_COLUMNS`` lists every such column, and a test
checks each CHECK against its enum, so the two cannot drift apart.

Adding a value: add it here and write a migration that replaces the CHECK. A migration never imports
this module (it keeps its own copy of the values, as a frozen snapshot).
"""

from __future__ import annotations

from enum import StrEnum

CONFIG_SCHEMA = "config"
RUNTIME_SCHEMA = "runtime"


class ConfigScope(StrEnum):
    """Used by workflow.config_scope, workflow_for_customer_type.config_scope, config_parameter.config_scope, sla_target.config_scope."""

    FOUNDATION = "foundation"
    PROVIDER = "provider"
    SCS = "scs"


class VersionStatus(StrEnum):
    """Used by workflow_version.status, workflow_for_customer_type.status, event_prerequisite_action.status, rule_version.status."""

    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    PUBLISHED = "published"
    RETIRED = "retired"


class EventActionType(StrEnum):
    """Used by event_prerequisite_action.action_type: what the worker does before it passes an event on."""

    CHECK_START_EVENT = (
        "check_start_event"  # the start event's shape, and the existing-customer gate
    )
    CREATE_TENANT = "create_tenant"
    CREATE_ONBOARDING = "create_onboarding"
    CREATE_USER = "create_user"
    CREATE_ACCOUNT = "create_account"
    RECORD_VALUES = "record_values"
    RECORD_DECISION = "record_decision"
    RECORD_DOCUMENT = "record_document"
    ADD_EXTERNAL_REF = "add_external_ref"
    RECORD_IDENTIFIER = "record_identifier"
    RECORD_VALUE_CHECK = "record_value_check"
    RESTART_STEP = "restart_step"  # a new run of a step, so its actions run again
    ASSIGN_OWNER = "assign_owner"  # the person who owns the case (a team lead assigns a specialist)
    COMPLETE_TASKS = (
        "complete_tasks"  # closes a step's open tasks once their documents are in order
    )


class TenantIdType(StrEnum):
    """Used by tenant_id.id_type: a number the customer is known by in the outside world."""

    HIN = "hin"  # Health Industry Number, issued by HIBCC
    NPI = "npi"  # National Provider Identifier of the organization, issued by NPPES
    SALESFORCE_ACCOUNT = (
        "salesforce_account"  # the id of the customer's (parent) Account in Salesforce
    )


class TenantIdStatus(StrEnum):
    """Used by tenant_id.status: whether the number has been confirmed by the party that issues it."""

    UNVERIFIED = "unverified"
    VERIFIED = "verified"


class Severity(StrEnum):
    """Used by exception_type.default_severity, exception_instance.severity."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RuleKind(StrEnum):
    """Used by rule.kind."""

    DECISION = "decision"
    CONDITION = "condition"
    CALCULATION = "calculation"


class AudienceKind(StrEnum):
    """Used by notification_audience.audience_kind."""

    ROLE = "role"
    CUSTOMER_CONTACT = "customer_contact"
    TASK_OWNER = "task_owner"
    TEAM_LEAD_OF_ASSIGNEE = "team_lead_of_assignee"


class ReasonScope(StrEnum):
    """Used by reason_code.scope."""

    CANCEL = "cancel"
    HOLD = "hold"


class ScopeKind(StrEnum):
    """Used by workflow_step.scope, fact_definition.scope, workflow_step_instance.scope."""

    ONBOARDING = "onboarding"
    ACCOUNT = "account"
    DOCUMENT = "document"
    VALUE = "value"
    FORM = "form"


class WhenSatisfied(StrEnum):
    """Used by workflow_step.when_satisfied: what a step does when its done condition is already true
    the first time it could start. ``skip`` marks it done without running its actions (the work was
    already done, for example by the parent of a child onboarding); ``run`` runs it as usual."""

    SKIP = "skip"
    RUN = "run"


class ChangeAction(StrEnum):
    """Used by change_response.response_automated, change_response.response_with_person, change_response.response_committed."""

    RERUN = "rerun"
    FLAG_PERSON = "flag_person"
    RAISE_CHANGE = "raise_change"


class ExpiryAction(StrEnum):
    """Used by expiry_rule.on_expiry."""

    RESIGN = "resign"
    FLAG_PERSON = "flag_person"


class ActionTrigger(StrEnum):
    """Used by workflow_step_action.fires_when."""

    ON_START = "on_start"
    ON_DONE = "on_done"
    # fires once its condition (params.when) is true while the step runs, e.g. a parent entity's
    # created event has been seen
    ON_EVENT = "on_event"


class ClockTrigger(StrEnum):
    """Used by workflow_step_clock_event.fires_when."""

    ON_START = "on_start"
    ON_DONE = "on_done"
    ON_STALE = "on_stale"


class ClockEffect(StrEnum):
    """Used by workflow_step_clock_event.effect, sla_clock_event.effect."""

    START = "start"
    PAUSE = "pause"
    STOP = "stop"


class ActionType(StrEnum):
    """Used by workflow_step_action.action_type, outbox_action.action_type."""

    CREATE_TASK = "create_task"
    CALL_ADAPTER = "call_adapter"
    SEND_NOTICE = "send_notice"
    INVITE_USER = "invite_user"
    CREATE_CREDIT_APPLICATION = "create_credit_application"
    SEND_CREDIT_PACKAGE = "send_credit_package"
    FLAG_CHANGE = "flag_change"
    # an event that is to arrive later (a reminder, an expiry): see runtime.scheduled_event
    SCHEDULE_EVENT = "schedule_event"


class ScheduledSource(StrEnum):
    """Used by runtime.scheduled_event.source_kind: who asked for the event."""

    STEP_ACTION = "step_action"  # a schedule_event action written by hand on a step
    SLA_RULE = "sla_rule"  # an SLA rule of the Configurator (source_name: the rule)
    SLA_CLOCK = "sla_clock"  # an SLA clock that started (source_name: the clock)
    TASK_CLOCK = "task_clock"  # the deadline of one task (source_name: the clock)


class ScheduledStatus(StrEnum):
    """Used by runtime.scheduled_event.status."""

    SCHEDULED = "scheduled"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"  # a restarted step cancelled it before it was due
    FAILED = "failed"  # it could not be raised: set aside so the ones after it are delivered
    PAUSED = "paused"  # the case is on hold: a task clock stopped, with the time left kept


class OnboardingStatus(StrEnum):
    """Used by onboarding_case.status, onboarding_status_history.from_status, onboarding_status_history.to_status."""

    ACTIVE = "active"
    ON_HOLD = "on_hold"
    POSTPONED = "postponed"
    CANCELLED = "cancelled"
    COMPLETE = "complete"


class ValidationStatus(StrEnum):
    """Used by onboarding_case_value.validation_status, onboarding_case_document.validation_status."""

    PENDING = "pending"
    PASSED = "passed"
    DISCREPANCY = "discrepancy"
    RESOLVED = "resolved"
    REJECTED = "rejected"


class ScanStatus(StrEnum):
    """Used by onboarding_case_document.scan_status."""

    PENDING = "pending"
    CLEAN = "clean"
    INFECTED = "infected"


class InputKind(StrEnum):
    """Used by workflow_step_input_record.input_kind, change_request.input_kind."""

    VALUE = "value"
    DOCUMENT = "document"
    DECISION = "decision"


class StepStatus(StrEnum):
    """Used by workflow_step_instance.status."""

    NOT_STARTED = "not_started"
    STARTED = "started"
    WAITING = "waiting"
    DONE = "done"
    NEEDS_ATTENTION = "needs_attention"


class InboxStatus(StrEnum):
    """Used by event_inbox.status."""

    NEW = "new"
    PROCESSED = "processed"
    IGNORED = "ignored"
    FAILED = "failed"


class TaskStatus(StrEnum):
    """Used by task.status."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


class OutboxStatus(StrEnum):
    """Used by outbox_action.status."""

    PENDING = "pending"
    PROCESSING = "processing"
    SENT = "sent"
    DONE = "done"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"
    CANCELLED = "cancelled"  # the case ended before it was sent


class ChangeStatus(StrEnum):
    """Used by change_request.status."""

    OPEN = "open"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class ChangeReason(StrEnum):
    """Used by change_request.reason."""

    FREEZE_POINT = "freeze_point"
    EXTERNAL_COMMITMENT = "external_commitment"
    EXPIRY = "expiry"


class FieldDataType(StrEnum):
    """Used by data_field.data_type."""

    TEXT = "text"
    NUMERIC = "numeric"
    DATE = "date"
    BOOLEAN = "boolean"
    CODE = "code"
    IDENTIFIER = "identifier"
    JSON = "json"


class SensitivityClass(StrEnum):
    """Used by data_field.sensitivity."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class ValueSource(StrEnum):
    """Used by onboarding_case_value.source."""

    CUSTOMER = "customer"
    SALES = "sales"
    SYSTEM = "system"
    EMPLOYEE = "employee"
    LOOKUP = "lookup"
    DOCUMENT_AI = "document_ai"


class ChannelType(StrEnum):
    """Used by notification_template.channel."""

    EMAIL = "email"
    IN_APP = "in_app"


class ChangeKind(StrEnum):
    """Used by config_change_log.action."""

    INSERT = "insert"
    UPDATE = "update"
    DELETE = "delete"
    APPROVE = "approve"
    PUBLISH = "publish"


class EvaluationTrigger(StrEnum):
    """Used by evaluation_log.trigger_kind."""

    EVENT = "event"
    TIMER = "timer"
    SWEEP = "sweep"


class ExceptionStatus(StrEnum):
    """Used by exception_instance.status."""

    OPEN = "open"
    RESOLVED = "resolved"


# (table, column, enum, name of the CHECK constraint)
ENUM_COLUMNS: tuple[tuple[str, str, type[StrEnum], str], ...] = (
    ("config.workflow", "config_scope", ConfigScope, "workflow_config_scope_ck"),
    ("config.workflow_version", "status", VersionStatus, "workflow_version_status_ck"),
    (
        "config.workflow_for_customer_type",
        "config_scope",
        ConfigScope,
        "workflow_for_customer_type_config_scope_ck",
    ),
    (
        "config.workflow_for_customer_type",
        "status",
        VersionStatus,
        "workflow_for_customer_type_status_ck",
    ),
    ("config.workflow_step", "scope", ScopeKind, "workflow_step_scope_ck"),
    ("config.workflow_step", "when_satisfied", WhenSatisfied, "workflow_step_when_satisfied_ck"),
    (
        "config.workflow_step_action",
        "fires_when",
        ActionTrigger,
        "workflow_step_action_fires_when_ck",
    ),
    (
        "config.workflow_step_action",
        "action_type",
        ActionType,
        "workflow_step_action_action_type_ck",
    ),
    ("config.fact_definition", "scope", ScopeKind, "fact_definition_scope_ck"),
    (
        "config.change_response",
        "response_automated",
        ChangeAction,
        "change_response_response_automated_ck",
    ),
    (
        "config.change_response",
        "response_with_person",
        ChangeAction,
        "change_response_response_with_person_ck",
    ),
    (
        "config.change_response",
        "response_committed",
        ChangeAction,
        "change_response_response_committed_ck",
    ),
    ("config.expiry_rule", "on_expiry", ExpiryAction, "expiry_rule_on_expiry_ck"),
    (
        "config.workflow_step_clock_event",
        "fires_when",
        ClockTrigger,
        "workflow_step_clock_event_fires_when_ck",
    ),
    (
        "config.workflow_step_clock_event",
        "effect",
        ClockEffect,
        "workflow_step_clock_event_effect_ck",
    ),
    (
        "config.event_prerequisite_action",
        "status",
        VersionStatus,
        "event_prerequisite_action_status_ck",
    ),
    (
        "config.event_prerequisite_action",
        "action_type",
        EventActionType,
        "event_prerequisite_action_action_type_ck",
    ),
    ("config.rule", "kind", RuleKind, "rule_kind_ck"),
    ("config.rule_version", "status", VersionStatus, "rule_version_status_ck"),
    ("config.notification_template", "channel", ChannelType, "notification_template_channel_ck"),
    (
        "config.notification_audience",
        "audience_kind",
        AudienceKind,
        "notification_audience_audience_kind_ck",
    ),
    ("config.exception_type", "default_severity", Severity, "exception_type_default_severity_ck"),
    ("config.reason_code", "scope", ReasonScope, "reason_code_scope_ck"),
    ("config.config_parameter", "config_scope", ConfigScope, "config_parameter_config_scope_ck"),
    ("config.data_field", "data_type", FieldDataType, "data_field_data_type_ck"),
    ("config.data_field", "sensitivity", SensitivityClass, "data_field_sensitivity_ck"),
    ("config.sla_target", "config_scope", ConfigScope, "sla_target_config_scope_ck"),
    ("config.config_change_log", "action", ChangeKind, "config_change_log_action_ck"),
    ("runtime.onboarding_case", "status", OnboardingStatus, "onboarding_case_status_ck"),
    ("runtime.onboarding_case_value", "source", ValueSource, "onboarding_case_value_source_ck"),
    (
        "runtime.onboarding_case_value",
        "validation_status",
        ValidationStatus,
        "onboarding_case_value_validation_status_ck",
    ),
    (
        "runtime.onboarding_case_document",
        "scan_status",
        ScanStatus,
        "onboarding_case_document_scan_status_ck",
    ),
    (
        "runtime.onboarding_case_document",
        "validation_status",
        ValidationStatus,
        "onboarding_case_document_validation_status_ck",
    ),
    ("runtime.workflow_step_instance", "scope", ScopeKind, "workflow_step_instance_scope_ck"),
    ("runtime.workflow_step_instance", "status", StepStatus, "workflow_step_instance_status_ck"),
    (
        "runtime.workflow_step_input_record",
        "input_kind",
        InputKind,
        "workflow_step_input_record_input_kind_ck",
    ),
    ("runtime.event_inbox", "status", InboxStatus, "event_inbox_status_ck"),
    ("runtime.outbox_action", "action_type", ActionType, "outbox_action_action_type_ck"),
    ("runtime.outbox_action", "status", OutboxStatus, "outbox_action_status_ck"),
    ("runtime.task", "status", TaskStatus, "task_status_ck"),
    ("runtime.tenant_id", "id_type", TenantIdType, "tenant_id_id_type_ck"),
    ("runtime.tenant_id", "status", TenantIdStatus, "tenant_id_status_ck"),
    ("runtime.sla_clock_event", "effect", ClockEffect, "sla_clock_event_effect_ck"),
    ("runtime.scheduled_event", "status", ScheduledStatus, "scheduled_event_status_ck"),
    ("runtime.scheduled_event", "source_kind", ScheduledSource, "scheduled_event_source_kind_ck"),
    ("runtime.change_request", "input_kind", InputKind, "change_request_input_kind_ck"),
    ("runtime.change_request", "reason", ChangeReason, "change_request_reason_ck"),
    ("runtime.change_request", "status", ChangeStatus, "change_request_status_ck"),
    ("runtime.evaluation_log", "trigger_kind", EvaluationTrigger, "evaluation_log_trigger_kind_ck"),
    ("runtime.exception_instance", "severity", Severity, "exception_instance_severity_ck"),
    ("runtime.exception_instance", "status", ExceptionStatus, "exception_instance_status_ck"),
    (
        "runtime.onboarding_status_history",
        "from_status",
        OnboardingStatus,
        "onboarding_status_history_from_status_ck",
    ),
    (
        "runtime.onboarding_status_history",
        "to_status",
        OnboardingStatus,
        "onboarding_status_history_to_status_ck",
    ),
)
