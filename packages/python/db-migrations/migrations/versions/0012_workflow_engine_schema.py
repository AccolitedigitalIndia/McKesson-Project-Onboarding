# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

The workflow-engine schema: the ``config`` schema (what authors configure) and the ``runtime``
schema (what happens to each onboarding).

Designed on the Schema design tab of designdocs/wf/Event_Driven_Workflow_Model.html and checked
with the review in WF_Schema_Review.docx. 39 tables in ``config``, 18 in ``runtime``, and the guard
triggers.

Conventions, as in ``onboard``: every table has uid, created_at, updated_at, created_by, updated_by
and retention_days. Two differences, both decided on purpose:

* ``created_by`` and ``updated_by`` are NOT NULL here (they may be null in ``onboard``). The
  columns point at ``onboard."user"``, and so does ``approved_by``. Work the system does itself
  (the workflow controller, timers, the executor, the integration layer) is recorded against a
  system user, a row of ``onboard."user"`` that migration 0003 seeds next to the internal tenant.
* the four append-only tables (``runtime.evaluation_log``, ``runtime.sla_clock_event``,
  ``runtime.onboarding_status_history``, ``config.config_change_log``) have no updated_at or
  updated_by, and a trigger rejects an UPDATE. Rows leave them only through the retention job.

What the database enforces, beyond keys and checks:

* an approved or published workflow version, and its steps, actions, facts, dependencies, change
  responses, expiry rules and clock events, cannot change; a published version can only be retired;
  a pinned SLA target and an approved rule version cannot change
* an onboarding keeps the workflow version it started on; a step instance must belong to that
  version and its scope columns must fit the step scope
* a value is stored in exactly one typed column, and it matches the type of its data field
* approved mappings of customer type to workflow cannot overlap in time (needs ``btree_gist``,
  installed into ``public``; some managed PostgreSQL services must allow-list it first)

There are no PostgreSQL enum types. The enums are Python code (``workflow_constants.py`` in the
db-migrations package, one ``StrEnum`` each); a column that takes one of them is text with a CHECK
named ``<table>_<column>_ck``, as in ``onboard``. A test fails if the two disagree. Adding a value
is a Python change plus a migration that replaces the CHECK.

Not here: SQLAlchemy models (``alembic check`` compares only the ``onboard`` schema, see
``alembic_options.py`` in the db-migrations package), and the system user. The downgrade drops both schemas and
everything in them; it leaves the ``btree_gist`` extension, which other objects may use.

Revision ID: 0012
Revises: 0011
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

_UPGRADE = [
    r"""
CREATE SCHEMA config
""",
    r"""
CREATE SCHEMA runtime
""",
    r"""
CREATE EXTENSION IF NOT EXISTS btree_gist SCHEMA public
""",
    r"""
CREATE TABLE config.workflow (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_key                   text NOT NULL,
  name                           text NOT NULL,
  config_scope                   text NOT NULL,
  description                    text,
  child_only                     boolean NOT NULL DEFAULT false,
  CONSTRAINT workflow_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_workflow_key_uk UNIQUE (workflow_key),
  CONSTRAINT workflow_uid_child_only_uk UNIQUE (uid, child_only),
  CONSTRAINT workflow_config_scope_ck CHECK (config_scope IN ('foundation', 'provider', 'scs')),
  CONSTRAINT workflow_workflow_key_ck CHECK (workflow_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT workflow_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.workflow_version (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_uid                   uuid NOT NULL,
  version_no                     integer NOT NULL,
  status                         text NOT NULL DEFAULT 'draft',
  approved_by                    uuid,
  approved_at                    timestamptz,
  published_at                   timestamptz,
  definition_snapshot            jsonb,
  snapshot_sha256                bytea,
  CONSTRAINT workflow_version_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_version_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_version_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_version_workflow_uid_fk FOREIGN KEY (workflow_uid) REFERENCES config.workflow (uid),
  CONSTRAINT workflow_version_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_version_status_ck CHECK (status IN ('draft', 'in_review', 'approved', 'published', 'retired')),
  CONSTRAINT workflow_version_workflow_version_no_uk UNIQUE (workflow_uid, version_no),
  CONSTRAINT workflow_version_approved_by_ck CHECK (approved_by IS NULL OR approved_by <> created_by),
  CONSTRAINT workflow_version_status_ck2 CHECK (status <> 'published' OR definition_snapshot IS NOT NULL),
  CONSTRAINT workflow_version_status_ck3 CHECK (status <> 'published' OR snapshot_sha256 IS NOT NULL),
  CONSTRAINT workflow_version_status_ck4 CHECK (status NOT IN ('approved', 'published') OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
  CONSTRAINT workflow_version_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.workflow_current_version (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_uid                   uuid NOT NULL,
  workflow_version_uid           uuid NOT NULL,
  CONSTRAINT workflow_current_version_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_current_version_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_current_version_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_current_version_workflow_uid_uk UNIQUE (workflow_uid),
  CONSTRAINT workflow_current_version_workflow_uid_fk FOREIGN KEY (workflow_uid) REFERENCES config.workflow (uid),
  CONSTRAINT workflow_current_version_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version (uid),
  CONSTRAINT workflow_current_version_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.workflow_step (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_version_uid           uuid NOT NULL,
  step_key                       text NOT NULL,
  code                           text NOT NULL,
  name                           text NOT NULL,
  scope                          text NOT NULL,
  who                            text[] NOT NULL,
  done_when                      jsonb NOT NULL,
  expression_language            smallint NOT NULL DEFAULT 1,
  group_label                    text,
  position                       integer NOT NULL DEFAULT 1,
  enabled                        boolean NOT NULL DEFAULT true,
  description                    text,
  documents                      jsonb NOT NULL DEFAULT '[]',
  when_satisfied                 text NOT NULL DEFAULT 'run',
  CONSTRAINT workflow_step_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_step_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_step_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_step_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version (uid),
  CONSTRAINT workflow_step_scope_ck CHECK (scope IN ('onboarding', 'account', 'document', 'value', 'form')),
  CONSTRAINT workflow_step_when_satisfied_ck CHECK (when_satisfied IN ('skip', 'run')),
  CONSTRAINT workflow_step_workflow_version_step_key_uk UNIQUE (workflow_version_uid, step_key),
  CONSTRAINT workflow_step_workflow_version_code_uk UNIQUE (workflow_version_uid, code),
  CONSTRAINT workflow_step_workflow_version_uid_scope_uk UNIQUE (workflow_version_uid, uid, scope),
  CONSTRAINT workflow_step_step_key_ck CHECK (step_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT workflow_step_documents_ck CHECK (jsonb_typeof(documents) = 'array'),
  CONSTRAINT workflow_step_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.dependency (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_step_uid              uuid NOT NULL,
  label                          text NOT NULL,
  condition                      jsonb NOT NULL,
  expression_language            smallint NOT NULL DEFAULT 1,
  is_material                    boolean NOT NULL DEFAULT false,
  position                       integer NOT NULL DEFAULT 1,
  CONSTRAINT dependency_pk PRIMARY KEY (uid),
  CONSTRAINT dependency_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT dependency_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT dependency_workflow_step_uid_fk FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step (uid),
  CONSTRAINT dependency_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.change_response (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_step_uid              uuid NOT NULL,
  response_automated             text NOT NULL DEFAULT 'rerun',
  response_with_person           text NOT NULL DEFAULT 'flag_person',
  response_committed             text NOT NULL DEFAULT 'raise_change',
  freezes_inputs                 boolean NOT NULL DEFAULT false,
  freeze_note                    text,
  CONSTRAINT change_response_pk PRIMARY KEY (uid),
  CONSTRAINT change_response_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT change_response_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT change_response_workflow_step_uid_uk UNIQUE (workflow_step_uid),
  CONSTRAINT change_response_workflow_step_uid_fk FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step (uid),
  CONSTRAINT change_response_response_automated_ck CHECK (response_automated IN ('rerun', 'flag_person', 'raise_change')),
  CONSTRAINT change_response_response_with_person_ck CHECK (response_with_person IN ('rerun', 'flag_person', 'raise_change')),
  CONSTRAINT change_response_response_committed_ck CHECK (response_committed IN ('rerun', 'flag_person', 'raise_change')),
  CONSTRAINT change_response_response_automated_ck2 CHECK (response_automated IN ('rerun', 'flag_person')),
  CONSTRAINT change_response_response_with_person_ck2 CHECK (response_with_person = 'flag_person'),
  CONSTRAINT change_response_response_committed_ck2 CHECK (response_committed = 'raise_change'),
  CONSTRAINT change_response_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.event_definition (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  event_type                     text NOT NULL,
  source_system                  text NOT NULL,
  topic                          text,
  correlation_path               text NOT NULL,
  status_path                    text,
  statuses                       text[],
  description                    text,
  CONSTRAINT event_definition_pk PRIMARY KEY (uid),
  CONSTRAINT event_definition_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT event_definition_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT event_definition_event_type_uk UNIQUE (event_type),
  CONSTRAINT event_definition_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.event_prerequisite_action (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  event_definition_uid           uuid NOT NULL,
  position                       integer NOT NULL DEFAULT 1,
  action_type                    text NOT NULL,
  params                         jsonb NOT NULL DEFAULT '{}',
  enabled                        boolean NOT NULL DEFAULT true,
  status                         text NOT NULL DEFAULT 'draft',
  approved_by                    uuid,
  approved_at                    timestamptz,
  CONSTRAINT event_prerequisite_action_pk PRIMARY KEY (uid),
  CONSTRAINT event_prerequisite_action_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT event_prerequisite_action_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT event_prerequisite_action_event_definition_uid_fk FOREIGN KEY (event_definition_uid) REFERENCES config.event_definition (uid),
  CONSTRAINT event_prerequisite_action_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user" (uid),
  CONSTRAINT event_prerequisite_action_event_position_uk UNIQUE (event_definition_uid, position),
  CONSTRAINT event_prerequisite_action_position_ck CHECK (position >= 1),
  CONSTRAINT event_prerequisite_action_action_type_ck CHECK (action_type IN ('create_tenant', 'create_onboarding', 'create_user', 'create_account', 'record_values', 'record_decision', 'record_document', 'add_external_ref', 'record_identifier', 'record_value_check', 'restart_step')),
  CONSTRAINT event_prerequisite_action_params_ck CHECK (jsonb_typeof(params) = 'object'),
  CONSTRAINT event_prerequisite_action_status_ck CHECK (status IN ('draft', 'in_review', 'approved', 'published', 'retired')),
  CONSTRAINT event_prerequisite_action_approved_by_ck CHECK (approved_by IS NULL OR approved_by <> created_by),
  CONSTRAINT event_prerequisite_action_status_ck2 CHECK (status NOT IN ('approved', 'published') OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
  CONSTRAINT event_prerequisite_action_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.rule (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  rule_key                       text NOT NULL,
  name                           text NOT NULL,
  kind                           text NOT NULL,
  owner_function                 text NOT NULL,
  description                    text,
  CONSTRAINT rule_pk PRIMARY KEY (uid),
  CONSTRAINT rule_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT rule_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT rule_rule_key_uk UNIQUE (rule_key),
  CONSTRAINT rule_kind_ck CHECK (kind IN ('decision', 'condition', 'calculation')),
  CONSTRAINT rule_rule_key_ck CHECK (rule_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT rule_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.rule_version (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  rule_uid                       uuid NOT NULL,
  version_no                     integer NOT NULL,
  expression                     jsonb NOT NULL,
  expression_language            smallint NOT NULL DEFAULT 1,
  status                         text NOT NULL DEFAULT 'draft',
  approved_by                    uuid,
  approved_at                    timestamptz,
  CONSTRAINT rule_version_pk PRIMARY KEY (uid),
  CONSTRAINT rule_version_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT rule_version_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT rule_version_rule_uid_fk FOREIGN KEY (rule_uid) REFERENCES config.rule (uid),
  CONSTRAINT rule_version_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user" (uid),
  CONSTRAINT rule_version_status_ck CHECK (status IN ('draft', 'in_review', 'approved', 'published', 'retired')),
  CONSTRAINT rule_version_rule_version_no_uk UNIQUE (rule_uid, version_no),
  CONSTRAINT rule_version_approved_by_ck CHECK (approved_by IS NULL OR approved_by <> created_by),
  CONSTRAINT rule_version_status_ck2 CHECK (status NOT IN ('approved', 'published') OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
  CONSTRAINT rule_version_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.calendar (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  calendar_key                   text NOT NULL,
  time_zone                      text NOT NULL,
  CONSTRAINT calendar_pk PRIMARY KEY (uid),
  CONSTRAINT calendar_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT calendar_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT calendar_calendar_key_uk UNIQUE (calendar_key),
  CONSTRAINT calendar_calendar_key_ck CHECK (calendar_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT calendar_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.calendar_holiday (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  calendar_uid                   uuid NOT NULL,
  holiday_date                   date NOT NULL,
  opens                          time,
  closes                         time,
  name                           text NOT NULL,
  CONSTRAINT calendar_holiday_pk PRIMARY KEY (uid),
  CONSTRAINT calendar_holiday_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT calendar_holiday_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT calendar_holiday_calendar_uid_fk FOREIGN KEY (calendar_uid) REFERENCES config.calendar (uid),
  CONSTRAINT calendar_holiday_calendar_holiday_date_uk UNIQUE (calendar_uid, holiday_date),
  CONSTRAINT calendar_holiday_opens_ck CHECK ((opens IS NULL) = (closes IS NULL)),
  CONSTRAINT calendar_holiday_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.queue (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  queue_key                      text NOT NULL,
  name                           text NOT NULL,
  calendar_uid                   uuid,
  priority_weight                integer NOT NULL DEFAULT 1,
  roles                          text[] NOT NULL,
  CONSTRAINT queue_pk PRIMARY KEY (uid),
  CONSTRAINT queue_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT queue_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT queue_queue_key_uk UNIQUE (queue_key),
  CONSTRAINT queue_calendar_uid_fk FOREIGN KEY (calendar_uid) REFERENCES config.calendar (uid),
  CONSTRAINT queue_queue_key_ck CHECK (queue_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT queue_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.escalation_mapping (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  queue_uid                      uuid NOT NULL,
  level                          smallint NOT NULL DEFAULT 1,
  after_minutes                  integer NOT NULL DEFAULT 0,
  escalate_to_role               text NOT NULL,
  CONSTRAINT escalation_mapping_pk PRIMARY KEY (uid),
  CONSTRAINT escalation_mapping_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT escalation_mapping_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT escalation_mapping_queue_uid_fk FOREIGN KEY (queue_uid) REFERENCES config.queue (uid),
  CONSTRAINT escalation_mapping_queue_level_uk UNIQUE (queue_uid, level),
  CONSTRAINT escalation_mapping_after_minutes_ck CHECK (after_minutes >= 0),
  CONSTRAINT escalation_mapping_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.notification_template (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  template_key                   text NOT NULL,
  channel                        text NOT NULL,
  language                       text NOT NULL DEFAULT 'en',
  subject                        text,
  body                           text NOT NULL,
  CONSTRAINT notification_template_pk PRIMARY KEY (uid),
  CONSTRAINT notification_template_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT notification_template_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT notification_template_channel_ck CHECK (channel IN ('email', 'in_app')),
  CONSTRAINT notification_template_template_key_channel_language_uk UNIQUE (template_key, channel, language),
  CONSTRAINT notification_template_language_ck CHECK (language ~ '^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$'),
  CONSTRAINT notification_template_template_key_ck CHECK (template_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT notification_template_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.notification_audience (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  audience_key                   text NOT NULL,
  audience_kind                  text NOT NULL,
  role_key                       text,
  CONSTRAINT notification_audience_pk PRIMARY KEY (uid),
  CONSTRAINT notification_audience_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT notification_audience_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT notification_audience_audience_key_uk UNIQUE (audience_key),
  CONSTRAINT notification_audience_audience_kind_ck CHECK (audience_kind IN ('role', 'customer_contact', 'task_owner', 'team_lead_of_assignee')),
  CONSTRAINT notification_audience_audience_kind_ck2 CHECK (audience_kind <> 'role' OR role_key IS NOT NULL),
  CONSTRAINT notification_audience_audience_key_ck CHECK (audience_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT notification_audience_role_key_ck CHECK (role_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT notification_audience_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.exception_type (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  type_key                       text NOT NULL,
  name                           text NOT NULL,
  default_severity               text NOT NULL,
  requires_note                  boolean NOT NULL DEFAULT true,
  customer_message_template_uid  uuid,
  CONSTRAINT exception_type_pk PRIMARY KEY (uid),
  CONSTRAINT exception_type_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT exception_type_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT exception_type_type_key_uk UNIQUE (type_key),
  CONSTRAINT exception_type_customer_message_template_uid_fk FOREIGN KEY (customer_message_template_uid) REFERENCES config.notification_template (uid),
  CONSTRAINT exception_type_default_severity_ck CHECK (default_severity IN ('low', 'medium', 'high')),
  CONSTRAINT exception_type_type_key_ck CHECK (type_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT exception_type_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.reason_code (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  code_key                       text NOT NULL,
  scope                          text NOT NULL,
  name                           text NOT NULL,
  CONSTRAINT reason_code_pk PRIMARY KEY (uid),
  CONSTRAINT reason_code_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT reason_code_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT reason_code_scope_ck CHECK (scope IN ('cancel', 'hold')),
  CONSTRAINT reason_code_scope_code_key_uk UNIQUE (scope, code_key),
  CONSTRAINT reason_code_code_key_ck CHECK (code_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT reason_code_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.config_parameter (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  param_key                      text NOT NULL,
  config_scope                   text NOT NULL,
  value_text                     text NOT NULL,
  unit                           text,
  CONSTRAINT config_parameter_pk PRIMARY KEY (uid),
  CONSTRAINT config_parameter_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT config_parameter_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT config_parameter_config_scope_ck CHECK (config_scope IN ('foundation', 'provider', 'scs')),
  CONSTRAINT config_parameter_param_key_config_scope_uk UNIQUE (param_key, config_scope),
  CONSTRAINT config_parameter_param_key_ck CHECK (param_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT config_parameter_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.data_field (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  field_key                      text NOT NULL,
  label                          text NOT NULL,
  data_type                      text NOT NULL,
  writer_role                    text NOT NULL,
  sensitivity                    text NOT NULL DEFAULT 'internal',
  is_pii                         boolean NOT NULL DEFAULT false,
  lockable                       boolean NOT NULL DEFAULT false,
  inherit                        boolean NOT NULL DEFAULT true,
  CONSTRAINT data_field_pk PRIMARY KEY (uid),
  CONSTRAINT data_field_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT data_field_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT data_field_field_key_uk UNIQUE (field_key),
  CONSTRAINT data_field_data_type_ck CHECK (data_type IN ('text', 'numeric', 'date', 'boolean', 'code', 'identifier', 'json')),
  CONSTRAINT data_field_sensitivity_ck CHECK (sensitivity IN ('public', 'internal', 'confidential', 'restricted')),
  CONSTRAINT data_field_field_key_ck CHECK (field_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT data_field_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.document_type (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  type_key                       text NOT NULL,
  name                           text NOT NULL,
  ai_fields                      text[],
  CONSTRAINT document_type_pk PRIMARY KEY (uid),
  CONSTRAINT document_type_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT document_type_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT document_type_type_key_uk UNIQUE (type_key),
  CONSTRAINT document_type_type_key_ck CHECK (type_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT document_type_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.adapter (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  adapter_key                    text NOT NULL,
  name                           text NOT NULL,
  owner_system                   text NOT NULL,
  CONSTRAINT adapter_pk PRIMARY KEY (uid),
  CONSTRAINT adapter_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT adapter_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT adapter_adapter_key_uk UNIQUE (adapter_key),
  CONSTRAINT adapter_adapter_key_ck CHECK (adapter_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT adapter_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.adapter_operation (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  adapter_uid                    uuid NOT NULL,
  operation_key                  text NOT NULL,
  param_schema                   jsonb NOT NULL,
  idempotent                     boolean NOT NULL DEFAULT false,
  default_timeout                interval,
  max_attempts                   smallint NOT NULL DEFAULT 5,
  backoff_seconds                integer NOT NULL DEFAULT 30,
  CONSTRAINT adapter_operation_pk PRIMARY KEY (uid),
  CONSTRAINT adapter_operation_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT adapter_operation_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT adapter_operation_adapter_uid_fk FOREIGN KEY (adapter_uid) REFERENCES config.adapter (uid),
  CONSTRAINT adapter_operation_adapter_operation_key_uk UNIQUE (adapter_uid, operation_key),
  CONSTRAINT adapter_operation_max_attempts_ck CHECK (max_attempts > 0),
  CONSTRAINT adapter_operation_backoff_seconds_ck CHECK (backoff_seconds >= 0),
  CONSTRAINT adapter_operation_operation_key_ck CHECK (operation_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT adapter_operation_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.sla_clock (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  clock_key                      text NOT NULL,
  name                           text NOT NULL,
  description                    text,
  CONSTRAINT sla_clock_pk PRIMARY KEY (uid),
  CONSTRAINT sla_clock_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT sla_clock_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT sla_clock_clock_key_uk UNIQUE (clock_key),
  CONSTRAINT sla_clock_clock_key_ck CHECK (clock_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT sla_clock_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.sla_milestone (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  milestone_key                  text NOT NULL,
  clock_uid                      uuid NOT NULL,
  name                           text NOT NULL,
  CONSTRAINT sla_milestone_pk PRIMARY KEY (uid),
  CONSTRAINT sla_milestone_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT sla_milestone_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT sla_milestone_milestone_key_uk UNIQUE (milestone_key),
  CONSTRAINT sla_milestone_clock_uid_fk FOREIGN KEY (clock_uid) REFERENCES config.sla_clock (uid),
  CONSTRAINT sla_milestone_milestone_key_ck CHECK (milestone_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT sla_milestone_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.config_change_log (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  retention_days                 integer,
  table_name                     text NOT NULL,
  row_uid                        uuid NOT NULL,
  action                         text NOT NULL,
  old_values                     jsonb,
  new_values                     jsonb,
  txn_id                         bigint,
  reason                         text,
  CONSTRAINT config_change_log_pk PRIMARY KEY (uid),
  CONSTRAINT config_change_log_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT config_change_log_action_ck CHECK (action IN ('insert', 'update', 'delete', 'approve', 'publish')),
  CONSTRAINT config_change_log_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.customer_type (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  customer_type_key              text NOT NULL,
  name                           text NOT NULL,
  description                    text,
  CONSTRAINT customer_type_pk PRIMARY KEY (uid),
  CONSTRAINT customer_type_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT customer_type_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT customer_type_customer_type_key_uk UNIQUE (customer_type_key),
  CONSTRAINT customer_type_customer_type_key_ck CHECK (customer_type_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT customer_type_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.calendar_working_period (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  calendar_uid                   uuid NOT NULL,
  weekday                        smallint NOT NULL,
  opens                          time NOT NULL,
  closes                         time NOT NULL,
  CONSTRAINT calendar_working_period_pk PRIMARY KEY (uid),
  CONSTRAINT calendar_working_period_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT calendar_working_period_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT calendar_working_period_calendar_uid_fk FOREIGN KEY (calendar_uid) REFERENCES config.calendar (uid),
  CONSTRAINT calendar_working_period_weekday_ck CHECK (weekday BETWEEN 1 AND 7),
  CONSTRAINT calendar_working_period_closes_ck CHECK (closes > opens),
  CONSTRAINT calendar_working_period_calendar_weekday_opens_uk UNIQUE (calendar_uid, weekday, opens),
  CONSTRAINT calendar_working_period_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.workflow_for_customer_type (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  config_scope                   text NOT NULL,
  customer_type_uid              uuid,
  workflow_uid                   uuid NOT NULL,
  for_child                      boolean NOT NULL DEFAULT false,
  valid_from                     timestamptz NOT NULL DEFAULT now(),
  valid_to                       timestamptz,
  status                         text NOT NULL DEFAULT 'draft',
  approved_by                    uuid,
  approved_at                    timestamptz,
  CONSTRAINT workflow_for_customer_type_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_for_customer_type_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_for_customer_type_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_for_customer_type_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type (uid),
  CONSTRAINT workflow_for_customer_type_workflow_uid_fk FOREIGN KEY (workflow_uid) REFERENCES config.workflow (uid),
  CONSTRAINT workflow_for_customer_type_kind_fk FOREIGN KEY (workflow_uid, for_child) REFERENCES config.workflow (uid, child_only),
  CONSTRAINT workflow_for_customer_type_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_for_customer_type_config_scope_ck CHECK (config_scope IN ('foundation', 'provider', 'scs')),
  CONSTRAINT workflow_for_customer_type_status_ck CHECK (status IN ('draft', 'in_review', 'approved', 'published', 'retired')),
  CONSTRAINT workflow_for_customer_type_approved_by_ck CHECK (approved_by IS NULL OR approved_by <> created_by),
  CONSTRAINT workflow_for_customer_type_status_ck2 CHECK (status NOT IN ('approved', 'published') OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
  CONSTRAINT workflow_for_customer_type_no_overlap_xc EXCLUDE USING gist (config_scope WITH =, COALESCE(customer_type_uid, '00000000-0000-0000-0000-000000000000'::uuid) WITH =, for_child WITH =, tstzrange(valid_from, valid_to) WITH &&) WHERE (status IN ('approved', 'published')),
  CONSTRAINT workflow_for_customer_type_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.workflow_version_rule (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_version_uid           uuid NOT NULL,
  rule_uid                       uuid NOT NULL,
  rule_version_uid               uuid NOT NULL,
  CONSTRAINT workflow_version_rule_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_version_rule_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_version_rule_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_version_rule_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version (uid),
  CONSTRAINT workflow_version_rule_rule_uid_fk FOREIGN KEY (rule_uid) REFERENCES config.rule (uid),
  CONSTRAINT workflow_version_rule_rule_version_uid_fk FOREIGN KEY (rule_version_uid) REFERENCES config.rule_version (uid),
  CONSTRAINT workflow_version_rule_workflow_version_rule_uk UNIQUE (workflow_version_uid, rule_uid),
  CONSTRAINT workflow_version_rule_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.workflow_step_action (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_step_uid              uuid NOT NULL,
  position                       integer NOT NULL DEFAULT 1,
  fires_when                     text NOT NULL DEFAULT 'on_start',
  action_type                    text NOT NULL,
  queue_uid                      uuid,
  adapter_operation_uid          uuid,
  notification_template_uid      uuid,
  notification_audience_uid      uuid,
  params                         jsonb NOT NULL DEFAULT '{}',
  CONSTRAINT workflow_step_action_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_step_action_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_step_action_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_step_action_workflow_step_uid_fk FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step (uid),
  CONSTRAINT workflow_step_action_queue_uid_fk FOREIGN KEY (queue_uid) REFERENCES config.queue (uid),
  CONSTRAINT workflow_step_action_adapter_operation_uid_fk FOREIGN KEY (adapter_operation_uid) REFERENCES config.adapter_operation (uid),
  CONSTRAINT workflow_step_action_notification_template_uid_fk FOREIGN KEY (notification_template_uid) REFERENCES config.notification_template (uid),
  CONSTRAINT workflow_step_action_notification_audience_uid_fk FOREIGN KEY (notification_audience_uid) REFERENCES config.notification_audience (uid),
  CONSTRAINT workflow_step_action_fires_when_ck CHECK (fires_when IN ('on_start', 'on_done', 'on_event')),
  CONSTRAINT workflow_step_action_action_type_ck CHECK (action_type IN ('create_task', 'call_adapter', 'send_notice', 'invite_user', 'create_credit_application', 'send_credit_package', 'flag_change', 'escalate_task', 'raise_event')),
  CONSTRAINT workflow_step_action_action_type_ck2 CHECK (action_type NOT IN ('flag_change', 'escalate_task', 'raise_event')),
  CONSTRAINT workflow_step_action_action_type_ck3 CHECK (action_type <> 'create_task' OR queue_uid IS NOT NULL),
  CONSTRAINT workflow_step_action_action_type_ck4 CHECK (action_type <> 'call_adapter' OR adapter_operation_uid IS NOT NULL),
  CONSTRAINT workflow_step_action_action_type_ck5 CHECK (action_type <> 'send_notice' OR notification_template_uid IS NOT NULL),
  CONSTRAINT workflow_step_action_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.fact_definition (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_version_uid           uuid NOT NULL,
  fact_key                       text NOT NULL,
  label                          text NOT NULL,
  scope                          text NOT NULL,
  expression                     jsonb NOT NULL,
  expression_language            smallint NOT NULL DEFAULT 1,
  rule_uid                       uuid,
  description                    text,
  CONSTRAINT fact_definition_pk PRIMARY KEY (uid),
  CONSTRAINT fact_definition_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT fact_definition_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT fact_definition_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version (uid),
  CONSTRAINT fact_definition_rule_uid_fk FOREIGN KEY (rule_uid) REFERENCES config.rule (uid),
  CONSTRAINT fact_definition_scope_ck CHECK (scope IN ('onboarding', 'account', 'document', 'value', 'form')),
  CONSTRAINT fact_definition_workflow_version_fact_key_uk UNIQUE (workflow_version_uid, fact_key),
  CONSTRAINT fact_definition_fact_key_ck CHECK (fact_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT fact_definition_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.dependency_fact (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  dependency_uid                 uuid NOT NULL,
  fact_definition_uid            uuid NOT NULL,
  CONSTRAINT dependency_fact_pk PRIMARY KEY (uid),
  CONSTRAINT dependency_fact_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT dependency_fact_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT dependency_fact_dependency_uid_fk FOREIGN KEY (dependency_uid) REFERENCES config.dependency (uid),
  CONSTRAINT dependency_fact_fact_definition_uid_fk FOREIGN KEY (fact_definition_uid) REFERENCES config.fact_definition (uid),
  CONSTRAINT dependency_fact_dependency_fact_definition_uk UNIQUE (dependency_uid, fact_definition_uid),
  CONSTRAINT dependency_fact_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.expiry_rule (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  dependency_uid                 uuid NOT NULL,
  counts_from_field_uid          uuid,
  counts_from_document_type_uid  uuid,
  max_age                        interval NOT NULL,
  on_expiry                      text NOT NULL DEFAULT 'resign',
  CONSTRAINT expiry_rule_pk PRIMARY KEY (uid),
  CONSTRAINT expiry_rule_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT expiry_rule_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT expiry_rule_dependency_uid_uk UNIQUE (dependency_uid),
  CONSTRAINT expiry_rule_dependency_uid_fk FOREIGN KEY (dependency_uid) REFERENCES config.dependency (uid),
  CONSTRAINT expiry_rule_counts_from_field_uid_fk FOREIGN KEY (counts_from_field_uid) REFERENCES config.data_field (uid),
  CONSTRAINT expiry_rule_counts_from_document_type_uid_fk FOREIGN KEY (counts_from_document_type_uid) REFERENCES config.document_type (uid),
  CONSTRAINT expiry_rule_on_expiry_ck CHECK (on_expiry IN ('resign', 'flag_person')),
  CONSTRAINT expiry_rule_counts_from_field_uid_ck CHECK (num_nonnulls(counts_from_field_uid, counts_from_document_type_uid) = 1),
  CONSTRAINT expiry_rule_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.workflow_step_clock_event (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_step_uid              uuid NOT NULL,
  fires_when                     text NOT NULL DEFAULT 'on_done',
  sla_milestone_uid              uuid NOT NULL,
  effect                         text NOT NULL,
  CONSTRAINT workflow_step_clock_event_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_step_clock_event_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_step_clock_event_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_step_clock_event_workflow_step_uid_fk FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step (uid),
  CONSTRAINT workflow_step_clock_event_sla_milestone_uid_fk FOREIGN KEY (sla_milestone_uid) REFERENCES config.sla_milestone (uid),
  CONSTRAINT workflow_step_clock_event_fires_when_ck CHECK (fires_when IN ('on_start', 'on_done', 'on_stale')),
  CONSTRAINT workflow_step_clock_event_effect_ck CHECK (effect IN ('start', 'pause', 'stop')),
  CONSTRAINT workflow_step_clock_event_step_when_milestone_uk UNIQUE (workflow_step_uid, fires_when, sla_milestone_uid),
  CONSTRAINT workflow_step_clock_event_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
-- a reminder or an expiry on an action (designdocs/wf/SLA_Timers_Proposal.html). An action with no row has no SLA.
CREATE TABLE config.action_timer (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_step_action_uid       uuid NOT NULL,
  kind                           text NOT NULL,
  after_interval                 interval NOT NULL,
  calendar_uid                   uuid,
  repeat_gap                     interval,
  max_repeats                    integer,
  effect                         text NOT NULL,
  params                         jsonb NOT NULL DEFAULT '{}',
  CONSTRAINT action_timer_pk PRIMARY KEY (uid),
  CONSTRAINT action_timer_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT action_timer_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT action_timer_workflow_step_action_uid_fk FOREIGN KEY (workflow_step_action_uid) REFERENCES config.workflow_step_action (uid),
  CONSTRAINT action_timer_calendar_uid_fk FOREIGN KEY (calendar_uid) REFERENCES config.calendar (uid),
  CONSTRAINT action_timer_action_kind_uk UNIQUE (workflow_step_action_uid, kind),
  CONSTRAINT action_timer_kind_ck CHECK (kind IN ('reminder', 'expiry')),
  CONSTRAINT action_timer_effect_ck CHECK (effect IN ('send_notice', 'notify_assignee', 'escalate_task', 'create_review_task', 'raise_event')),
  CONSTRAINT action_timer_effect_ck2 CHECK ((kind = 'reminder' AND effect IN ('send_notice', 'notify_assignee')) OR (kind = 'expiry' AND effect IN ('escalate_task', 'create_review_task', 'raise_event'))),
  CONSTRAINT action_timer_after_interval_ck CHECK (after_interval >= interval '0'),
  CONSTRAINT action_timer_repeat_ck CHECK (kind = 'reminder' OR (repeat_gap IS NULL AND max_repeats IS NULL)),
  CONSTRAINT action_timer_repeat_ck2 CHECK (repeat_gap IS NULL OR repeat_gap > interval '0'),
  CONSTRAINT action_timer_max_repeats_ck CHECK (max_repeats IS NULL OR (max_repeats > 0 AND (max_repeats = 1 OR repeat_gap IS NOT NULL))),
  CONSTRAINT action_timer_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.document_requirement (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  customer_type_uid              uuid NOT NULL,
  document_type_uid              uuid NOT NULL,
  required                       boolean NOT NULL DEFAULT true,
  CONSTRAINT document_requirement_pk PRIMARY KEY (uid),
  CONSTRAINT document_requirement_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT document_requirement_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT document_requirement_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type (uid),
  CONSTRAINT document_requirement_document_type_uid_fk FOREIGN KEY (document_type_uid) REFERENCES config.document_type (uid),
  CONSTRAINT document_requirement_customer_type_document_type_uk UNIQUE (customer_type_uid, document_type_uid),
  CONSTRAINT document_requirement_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.sla_target (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  clock_uid                      uuid NOT NULL,
  config_scope                   text NOT NULL,
  customer_type_uid              uuid,
  target_duration                interval NOT NULL,
  warn_after                     interval,
  business_hours                 boolean NOT NULL DEFAULT true,
  calendar_uid                   uuid,
  CONSTRAINT sla_target_pk PRIMARY KEY (uid),
  CONSTRAINT sla_target_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT sla_target_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT sla_target_clock_uid_fk FOREIGN KEY (clock_uid) REFERENCES config.sla_clock (uid),
  CONSTRAINT sla_target_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type (uid),
  CONSTRAINT sla_target_calendar_uid_fk FOREIGN KEY (calendar_uid) REFERENCES config.calendar (uid),
  CONSTRAINT sla_target_config_scope_ck CHECK (config_scope IN ('foundation', 'provider', 'scs')),
  CONSTRAINT sla_target_business_hours_ck CHECK (business_hours = (calendar_uid IS NOT NULL)),
  CONSTRAINT sla_target_warn_after_ck CHECK (warn_after IS NULL OR warn_after < target_duration),
  CONSTRAINT sla_target_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE config.workflow_version_sla_target (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_version_uid           uuid NOT NULL,
  sla_target_uid                 uuid NOT NULL,
  CONSTRAINT workflow_version_sla_target_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_version_sla_target_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_version_sla_target_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_version_sla_target_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version (uid),
  CONSTRAINT workflow_version_sla_target_sla_target_uid_fk FOREIGN KEY (sla_target_uid) REFERENCES config.sla_target (uid),
  CONSTRAINT workflow_version_sla_target_workflow_version_sla_target_uk UNIQUE (workflow_version_uid, sla_target_uid),
  CONSTRAINT workflow_version_sla_target_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE runtime.onboarding_case (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  opportunity_id                 text NOT NULL,
  customer_type_uid              uuid NOT NULL,
  status                         text NOT NULL DEFAULT 'active',
  reason_code_uid                uuid,
  workflow_version_uid           uuid NOT NULL,
  next_wake_up                   timestamptz,
  started_at                     timestamptz NOT NULL DEFAULT now(),
  completed_at                   timestamptz,
  parent_onboarding_case_uid     uuid,
  site_account_uid               uuid,
  CONSTRAINT onboarding_case_pk PRIMARY KEY (uid),
  CONSTRAINT onboarding_case_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_case_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_case_opportunity_id_uk UNIQUE (opportunity_id),
  CONSTRAINT onboarding_case_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type (uid),
  CONSTRAINT onboarding_case_reason_code_uid_fk FOREIGN KEY (reason_code_uid) REFERENCES config.reason_code (uid),
  CONSTRAINT onboarding_case_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version (uid),
  CONSTRAINT onboarding_case_status_ck CHECK (status IN ('active', 'on_hold', 'postponed', 'cancelled', 'complete')),
  CONSTRAINT onboarding_case_uid_workflow_version_uk UNIQUE (uid, workflow_version_uid),
  CONSTRAINT onboarding_case_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT onboarding_case_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT onboarding_case_uid_tenant_uid_uk UNIQUE (uid, tenant_uid),
  CONSTRAINT onboarding_case_parent_fk FOREIGN KEY (parent_onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid),
  CONSTRAINT onboarding_case_not_own_parent_ck CHECK (parent_onboarding_case_uid IS DISTINCT FROM uid),
  CONSTRAINT onboarding_case_site_ck CHECK ((parent_onboarding_case_uid IS NULL) = (site_account_uid IS NULL))
)
""",
    r"""
CREATE TABLE runtime.onboarding_case_account (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  account_key                    text NOT NULL,
  name                           text NOT NULL,
  parent_account_uid             uuid,
  sap_account_number             text,
  CONSTRAINT onboarding_case_account_pk PRIMARY KEY (uid),
  CONSTRAINT onboarding_case_account_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_case_account_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_case_account_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT onboarding_case_account_onboarding_case_account_key_uk UNIQUE (onboarding_case_uid, account_key),
  CONSTRAINT onboarding_case_account_onboarding_case_uid_uk UNIQUE (onboarding_case_uid, uid),
  CONSTRAINT onboarding_case_account_parent_account_uid_ck CHECK (parent_account_uid <> uid),
  CONSTRAINT onboarding_case_account_onboarding_case_parent_account_fk FOREIGN KEY (onboarding_case_uid, parent_account_uid) REFERENCES runtime.onboarding_case_account (onboarding_case_uid, uid),
  CONSTRAINT onboarding_case_account_account_key_ck CHECK (account_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT onboarding_case_account_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT onboarding_case_account_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT onboarding_case_account_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.external_ref (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  onboarding_case_account_uid    uuid,
  system                         text NOT NULL,
  external_id                    text NOT NULL,
  CONSTRAINT external_ref_pk PRIMARY KEY (uid),
  CONSTRAINT external_ref_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT external_ref_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT external_ref_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT external_ref_onboarding_case_account_uid_fk FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account (uid),
  CONSTRAINT external_ref_system_external_id_uk UNIQUE (system, external_id),
  CONSTRAINT external_ref_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT external_ref_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT external_ref_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.onboarding_case_document (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  onboarding_case_account_uid    uuid,
  document_type_uid              uuid NOT NULL,
  document_key                   text NOT NULL,
  version_no                     integer NOT NULL,
  file_ref                       text NOT NULL,
  file_size                      bigint NOT NULL,
  content_type                   text NOT NULL,
  sha256                         bytea NOT NULL,
  uploaded_by                    text NOT NULL,
  received_at                    timestamptz NOT NULL DEFAULT now(),
  signed_at                      timestamptz,
  scan_status                    text NOT NULL DEFAULT 'pending',
  validation_status              text NOT NULL DEFAULT 'pending',
  ai_result                      jsonb,
  reviewed_by                    text,
  reviewed_at                    timestamptz,
  is_current                     boolean NOT NULL DEFAULT true,
  CONSTRAINT onboarding_case_document_pk PRIMARY KEY (uid),
  CONSTRAINT onboarding_case_document_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_case_document_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_case_document_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT onboarding_case_document_onboarding_case_account_uid_fk FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account (uid),
  CONSTRAINT onboarding_case_document_document_type_uid_fk FOREIGN KEY (document_type_uid) REFERENCES config.document_type (uid),
  CONSTRAINT onboarding_case_document_scan_status_ck CHECK (scan_status IN ('pending', 'clean', 'infected')),
  CONSTRAINT onboarding_case_document_validation_status_ck CHECK (validation_status IN ('pending', 'passed', 'discrepancy', 'resolved')),
  CONSTRAINT onboarding_case_document_document_key_ck CHECK (document_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT onboarding_case_document_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT onboarding_case_document_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT onboarding_case_document_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.onboarding_case_decision (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  onboarding_case_account_uid    uuid,
  kind                           text NOT NULL,
  version_no                     integer NOT NULL,
  outcome                        text NOT NULL,
  details                        jsonb NOT NULL DEFAULT '{}',
  decided_by                     text NOT NULL,
  decided_at                     timestamptz NOT NULL DEFAULT now(),
  is_current                     boolean NOT NULL DEFAULT true,
  CONSTRAINT onboarding_case_decision_pk PRIMARY KEY (uid),
  CONSTRAINT onboarding_case_decision_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_case_decision_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_case_decision_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT onboarding_case_decision_onboarding_case_account_uid_fk FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account (uid),
  CONSTRAINT onboarding_case_decision_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT onboarding_case_decision_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT onboarding_case_decision_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.workflow_step_instance (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  workflow_version_uid           uuid NOT NULL,
  workflow_step_uid              uuid NOT NULL,
  scope                          text NOT NULL,
  onboarding_case_account_uid    uuid,
  scope_data_field_uid           uuid,
  scope_document_key             text,
  status                         text NOT NULL DEFAULT 'not_started',
  run_no                         integer NOT NULL DEFAULT 1,
  waiting_on                     text[] NOT NULL DEFAULT '{}',
  started_at                     timestamptz,
  done_at                        timestamptz,
  task_ref                       text,
  satisfied                      boolean NOT NULL DEFAULT false,
  CONSTRAINT workflow_step_instance_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_step_instance_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_step_instance_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_step_instance_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT workflow_step_instance_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version (uid),
  CONSTRAINT workflow_step_instance_workflow_step_uid_fk FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step (uid),
  CONSTRAINT workflow_step_instance_onboarding_case_account_uid_fk FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account (uid),
  CONSTRAINT workflow_step_instance_scope_data_field_uid_fk FOREIGN KEY (scope_data_field_uid) REFERENCES config.data_field (uid),
  CONSTRAINT workflow_step_instance_scope_ck CHECK (scope IN ('onboarding', 'account', 'document', 'value', 'form')),
  CONSTRAINT workflow_step_instance_status_ck CHECK (status IN ('not_started', 'started', 'waiting', 'done', 'needs_attention')),
  CONSTRAINT workflow_step_instance_satisfied_ck CHECK (NOT satisfied OR status = 'done'),
  CONSTRAINT workflow_step_instance_workflow_version_workflow_step_scope_fk FOREIGN KEY (workflow_version_uid, workflow_step_uid, scope) REFERENCES config.workflow_step (workflow_version_uid, uid, scope),
  CONSTRAINT workflow_step_instance_onboarding_case_workflow_version_fk FOREIGN KEY (onboarding_case_uid, workflow_version_uid) REFERENCES runtime.onboarding_case (uid, workflow_version_uid),
  CONSTRAINT workflow_step_instance_scope_ck2 CHECK ((scope = 'onboarding' AND onboarding_case_account_uid IS NULL AND scope_data_field_uid IS NULL AND scope_document_key IS NULL) OR (scope = 'account' AND onboarding_case_account_uid IS NOT NULL AND scope_data_field_uid IS NULL AND scope_document_key IS NULL) OR (scope = 'value' AND scope_data_field_uid IS NOT NULL AND scope_document_key IS NULL) OR (scope IN ('document', 'form') AND scope_document_key IS NOT NULL AND scope_data_field_uid IS NULL)),
  CONSTRAINT workflow_step_instance_scope_document_key_ck CHECK (scope_document_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT workflow_step_instance_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT workflow_step_instance_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT workflow_step_instance_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid),
  CONSTRAINT workflow_step_instance_uid_tenant_uid_uk UNIQUE (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.event_inbox (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid,
  dedupe_key                     text NOT NULL,
  event_type                     text NOT NULL,
  event_definition_uid           uuid,
  source                         text NOT NULL,
  external_system                text,
  external_id                    text,
  onboarding_case_uid            uuid,
  received_at                    timestamptz NOT NULL DEFAULT now(),
  status                         text NOT NULL DEFAULT 'new',
  attempts                       integer NOT NULL DEFAULT 0,
  last_error                     text,
  processed_at                   timestamptz,
  payload                        jsonb,
  description                    text,
  CONSTRAINT event_inbox_pk PRIMARY KEY (uid),
  CONSTRAINT event_inbox_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT event_inbox_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT event_inbox_dedupe_key_uk UNIQUE (dedupe_key),
  CONSTRAINT event_inbox_event_definition_uid_fk FOREIGN KEY (event_definition_uid) REFERENCES config.event_definition (uid),
  CONSTRAINT event_inbox_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT event_inbox_status_ck CHECK (status IN ('new', 'processed', 'ignored', 'failed')),
  CONSTRAINT event_inbox_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT event_inbox_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT event_inbox_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid),
  CONSTRAINT event_inbox_case_tenant_ck CHECK ((onboarding_case_uid IS NULL) = (tenant_uid IS NULL))
)
""",
    r"""
CREATE TABLE runtime.outbox_action (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  workflow_step_instance_uid     uuid,
  action_type                    text NOT NULL,
  adapter_operation_uid          uuid,
  queue_uid                      uuid,
  notification_template_uid      uuid,
  notification_audience_uid      uuid,
  payload                        jsonb NOT NULL DEFAULT '{}',
  idempotency_key                text NOT NULL,
  status                         text NOT NULL DEFAULT 'pending',
  retry_count                    integer NOT NULL DEFAULT 0,
  next_attempt_at                timestamptz NOT NULL DEFAULT now(),
  claimed_at                     timestamptz,
  claimed_by                     text,
  last_error                     text,
  sent_at                        timestamptz,
  CONSTRAINT outbox_action_pk PRIMARY KEY (uid),
  CONSTRAINT outbox_action_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT outbox_action_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT outbox_action_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT outbox_action_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance (uid),
  CONSTRAINT outbox_action_adapter_operation_uid_fk FOREIGN KEY (adapter_operation_uid) REFERENCES config.adapter_operation (uid),
  CONSTRAINT outbox_action_queue_uid_fk FOREIGN KEY (queue_uid) REFERENCES config.queue (uid),
  CONSTRAINT outbox_action_notification_template_uid_fk FOREIGN KEY (notification_template_uid) REFERENCES config.notification_template (uid),
  CONSTRAINT outbox_action_notification_audience_uid_fk FOREIGN KEY (notification_audience_uid) REFERENCES config.notification_audience (uid),
  CONSTRAINT outbox_action_idempotency_key_uk UNIQUE (idempotency_key),
  CONSTRAINT outbox_action_action_type_ck CHECK (action_type IN ('create_task', 'call_adapter', 'send_notice', 'invite_user', 'create_credit_application', 'send_credit_package', 'flag_change', 'escalate_task', 'raise_event')),
  CONSTRAINT outbox_action_status_ck CHECK (status IN ('pending', 'processing', 'sent', 'done', 'failed', 'dead_letter')),
  CONSTRAINT outbox_action_action_type_ck2 CHECK (action_type <> 'call_adapter' OR adapter_operation_uid IS NOT NULL),
  CONSTRAINT outbox_action_action_type_ck3 CHECK (action_type <> 'create_task' OR queue_uid IS NOT NULL),
  CONSTRAINT outbox_action_action_type_ck4 CHECK (action_type <> 'send_notice' OR notification_template_uid IS NOT NULL),
  CONSTRAINT outbox_action_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT outbox_action_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT outbox_action_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.task (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  workflow_step_instance_uid     uuid,
  outbox_action_uid              uuid,
  queue_uid                      uuid NOT NULL,
  title                          text NOT NULL,
  context                        jsonb NOT NULL DEFAULT '{}',
  completion_event_type          text,
  completion_event_status        text,
  completion_event_data          jsonb NOT NULL DEFAULT '{}',
  status                         text NOT NULL DEFAULT 'open',
  priority                       integer NOT NULL DEFAULT 1,
  assigned_to                    uuid,
  assigned_at                    timestamptz,
  due_at                         timestamptz,
  escalation_level               integer NOT NULL DEFAULT 0,
  escalated_at                   timestamptz,
  outcome                        text,
  completed_by                   text,
  completed_at                   timestamptz,
  completion_note                text,
  cancelled_at                   timestamptz,
  CONSTRAINT task_pk PRIMARY KEY (uid),
  CONSTRAINT task_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT task_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT task_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT task_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance (uid),
  CONSTRAINT task_outbox_action_uid_fk FOREIGN KEY (outbox_action_uid) REFERENCES runtime.outbox_action (uid),
  CONSTRAINT task_queue_uid_fk FOREIGN KEY (queue_uid) REFERENCES config.queue (uid),
  CONSTRAINT task_assigned_to_fk FOREIGN KEY (assigned_to) REFERENCES onboard."user" (uid),
  CONSTRAINT task_outbox_action_uid_uk UNIQUE (outbox_action_uid),
  CONSTRAINT task_status_ck CHECK (status IN ('open', 'in_progress', 'done', 'cancelled')),
  CONSTRAINT task_title_ck CHECK (length(btrim(title)) > 0),
  CONSTRAINT task_priority_ck CHECK (priority >= 1),
  CONSTRAINT task_escalation_level_ck CHECK (escalation_level >= 0),
  CONSTRAINT task_outcome_ck CHECK (outcome IS NULL OR outcome ~ '^[a-z0-9_]+$'),
  CONSTRAINT task_completion_event_status_ck CHECK (completion_event_status IS NULL OR completion_event_status ~ '^[a-z0-9_]+$'),
  CONSTRAINT task_completion_event_data_ck CHECK (jsonb_typeof(completion_event_data) = 'object'),
  CONSTRAINT task_completion_event_type_ck CHECK (completion_event_type IS NULL OR completion_event_type ~ '^[a-z0-9_]+(\.[a-z0-9_]+){1,3}$'),
  CONSTRAINT task_done_ck CHECK ((status = 'done' AND completed_at IS NOT NULL AND completed_by IS NOT NULL AND outcome IS NOT NULL) OR (status <> 'done' AND completed_at IS NULL AND completed_by IS NULL AND outcome IS NULL)),
  CONSTRAINT task_cancelled_ck CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)),
  CONSTRAINT task_assigned_ck CHECK (assigned_at IS NULL OR assigned_to IS NOT NULL),
  CONSTRAINT task_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT task_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT task_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid),
  CONSTRAINT task_step_instance_tenant_fk FOREIGN KEY (workflow_step_instance_uid, tenant_uid) REFERENCES runtime.workflow_step_instance (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.tenant_id (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  id_type                        text NOT NULL,
  id_value                       text NOT NULL,
  source                         text NOT NULL,
  status                         text NOT NULL DEFAULT 'unverified',
  onboarding_case_uid            uuid,
  onboarding_case_account_uid    uuid,
  CONSTRAINT tenant_id_pk PRIMARY KEY (uid),
  CONSTRAINT tenant_id_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT tenant_id_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT tenant_id_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  -- the customer keeps its identifier when the onboarding that learned it is deleted: only the link is cleared
  CONSTRAINT tenant_id_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid) ON DELETE SET NULL (onboarding_case_uid),
  -- an identifier of one child site (a HIN each site may have). Without it the identifier is the customer's.
  -- Deleting the account clears only the link, like the onboarding link above.
  CONSTRAINT tenant_id_case_account_fk FOREIGN KEY (onboarding_case_uid, onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account (onboarding_case_uid, uid) ON DELETE SET NULL (onboarding_case_account_uid),
  CONSTRAINT tenant_id_account_case_ck CHECK (onboarding_case_account_uid IS NULL OR onboarding_case_uid IS NOT NULL),
  CONSTRAINT tenant_id_value_uk UNIQUE (tenant_uid, id_type, id_value),
  CONSTRAINT tenant_id_id_type_ck CHECK (id_type IN ('hin', 'npi', 'salesforce_account')),
  CONSTRAINT tenant_id_id_value_ck CHECK (length(btrim(id_value)) > 0),
  CONSTRAINT tenant_id_source_ck CHECK (source ~ '^[a-z0-9_]+$'),
  CONSTRAINT tenant_id_status_ck CHECK (status IN ('unverified', 'verified')),
  CONSTRAINT tenant_id_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE runtime.sla_clock_event (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  sla_milestone_uid              uuid NOT NULL,
  workflow_step_instance_uid     uuid,
  effect                         text NOT NULL,
  occurred_at                    timestamptz NOT NULL DEFAULT now(),
  idempotency_key                text NOT NULL,
  CONSTRAINT sla_clock_event_pk PRIMARY KEY (uid),
  CONSTRAINT sla_clock_event_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT sla_clock_event_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT sla_clock_event_sla_milestone_uid_fk FOREIGN KEY (sla_milestone_uid) REFERENCES config.sla_milestone (uid),
  CONSTRAINT sla_clock_event_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance (uid),
  CONSTRAINT sla_clock_event_idempotency_key_uk UNIQUE (idempotency_key),
  CONSTRAINT sla_clock_event_effect_ck CHECK (effect IN ('start', 'pause', 'stop')),
  CONSTRAINT sla_clock_event_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT sla_clock_event_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT sla_clock_event_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
-- one row per live timer of an onboarding (designdocs/wf/SLA_Timers_Proposal.html). source says what it watches:
-- 'step:<code>:<run>:<position>' for an action of a step, 'clock:<clock key>' for an SLA clock. A repeating reminder keeps its
-- row: due_at moves and fire_count goes up. A done or cancelled row stays, so the timer is not made again.
CREATE TABLE runtime.action_timer (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  source                         text NOT NULL,
  kind                           text NOT NULL,
  due_at                         timestamptz NOT NULL,
  fire_count                     integer NOT NULL DEFAULT 0,
  status                         text NOT NULL DEFAULT 'pending',
  CONSTRAINT action_timer_pk PRIMARY KEY (uid),
  CONSTRAINT action_timer_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT action_timer_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT action_timer_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT action_timer_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT action_timer_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid),
  CONSTRAINT action_timer_case_source_kind_uk UNIQUE (onboarding_case_uid, source, kind),
  CONSTRAINT action_timer_kind_ck CHECK (kind IN ('reminder', 'expiry')),
  CONSTRAINT action_timer_status_ck CHECK (status IN ('pending', 'done', 'cancelled')),
  CONSTRAINT action_timer_fire_count_ck CHECK (fire_count >= 0),
  CONSTRAINT action_timer_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    r"""
CREATE TABLE runtime.evaluation_log (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  event_inbox_uid                uuid,
  trigger_kind                   text NOT NULL,
  workflow_version_uid           uuid NOT NULL,
  evaluated_at                   timestamptz NOT NULL DEFAULT now(),
  facts                          jsonb NOT NULL,
  step_results                   jsonb NOT NULL,
  actions                        jsonb NOT NULL DEFAULT '[]',
  next_wake_up                   timestamptz,
  duration_ms                    integer,
  CONSTRAINT evaluation_log_pk PRIMARY KEY (uid),
  CONSTRAINT evaluation_log_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT evaluation_log_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT evaluation_log_event_inbox_uid_fk FOREIGN KEY (event_inbox_uid) REFERENCES runtime.event_inbox (uid),
  CONSTRAINT evaluation_log_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version (uid),
  CONSTRAINT evaluation_log_trigger_kind_ck CHECK (trigger_kind IN ('event', 'timer', 'sweep')),
  CONSTRAINT evaluation_log_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT evaluation_log_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT evaluation_log_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.exception_instance (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  workflow_step_instance_uid     uuid,
  exception_type_uid             uuid NOT NULL,
  severity                       text NOT NULL,
  status                         text NOT NULL DEFAULT 'open',
  raised_at                      timestamptz NOT NULL DEFAULT now(),
  resolved_at                    timestamptz,
  resolved_by                    text,
  assigned_queue_uid             uuid,
  note                           text,
  CONSTRAINT exception_instance_pk PRIMARY KEY (uid),
  CONSTRAINT exception_instance_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT exception_instance_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT exception_instance_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT exception_instance_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance (uid),
  CONSTRAINT exception_instance_exception_type_uid_fk FOREIGN KEY (exception_type_uid) REFERENCES config.exception_type (uid),
  CONSTRAINT exception_instance_assigned_queue_uid_fk FOREIGN KEY (assigned_queue_uid) REFERENCES config.queue (uid),
  CONSTRAINT exception_instance_severity_ck CHECK (severity IN ('low', 'medium', 'high')),
  CONSTRAINT exception_instance_status_ck CHECK (status IN ('open', 'resolved')),
  CONSTRAINT exception_instance_status_ck2 CHECK ((status = 'resolved') = (resolved_at IS NOT NULL)),
  CONSTRAINT exception_instance_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT exception_instance_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT exception_instance_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.onboarding_status_history (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  from_status                    text,
  to_status                      text NOT NULL,
  reason_code_uid                uuid,
  changed_by                     text NOT NULL,
  changed_at                     timestamptz NOT NULL DEFAULT now(),
  note                           text,
  CONSTRAINT onboarding_status_history_pk PRIMARY KEY (uid),
  CONSTRAINT onboarding_status_history_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_status_history_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT onboarding_status_history_reason_code_uid_fk FOREIGN KEY (reason_code_uid) REFERENCES config.reason_code (uid),
  CONSTRAINT onboarding_status_history_from_status_ck CHECK (from_status IN ('active', 'on_hold', 'postponed', 'cancelled', 'complete')),
  CONSTRAINT onboarding_status_history_to_status_ck CHECK (to_status IN ('active', 'on_hold', 'postponed', 'cancelled', 'complete')),
  CONSTRAINT onboarding_status_history_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT onboarding_status_history_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT onboarding_status_history_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.onboarding_case_value (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  onboarding_case_account_uid    uuid,
  data_field_uid                 uuid NOT NULL,
  version_no                     integer NOT NULL,
  value_text                     text,
  value_numeric                  numeric,
  value_date                     date,
  value_boolean                  boolean,
  value_json                     jsonb,
  source                         text NOT NULL,
  source_system                  text,
  confidence                     numeric(4,3),
  evidence_document_uid          uuid,
  supersedes_uid                 uuid,
  validation_status              text NOT NULL DEFAULT 'pending',
  validated_at                   timestamptz,
  validated_by                   text,
  is_current                     boolean NOT NULL DEFAULT true,
  CONSTRAINT onboarding_case_value_pk PRIMARY KEY (uid),
  CONSTRAINT onboarding_case_value_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_case_value_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT onboarding_case_value_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT onboarding_case_value_onboarding_case_account_uid_fk FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account (uid),
  CONSTRAINT onboarding_case_value_data_field_uid_fk FOREIGN KEY (data_field_uid) REFERENCES config.data_field (uid),
  CONSTRAINT onboarding_case_value_evidence_document_uid_fk FOREIGN KEY (evidence_document_uid) REFERENCES runtime.onboarding_case_document (uid),
  CONSTRAINT onboarding_case_value_supersedes_uid_fk FOREIGN KEY (supersedes_uid) REFERENCES runtime.onboarding_case_value (uid),
  CONSTRAINT onboarding_case_value_source_ck CHECK (source IN ('customer', 'sales', 'system', 'employee', 'lookup', 'document_ai')),
  CONSTRAINT onboarding_case_value_validation_status_ck CHECK (validation_status IN ('pending', 'passed', 'discrepancy', 'resolved')),
  CONSTRAINT onboarding_case_value_value_text_ck CHECK (num_nonnulls(value_text, value_numeric, value_date, value_boolean, value_json) = 1),
  CONSTRAINT onboarding_case_value_confidence_ck CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
  CONSTRAINT onboarding_case_value_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT onboarding_case_value_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT onboarding_case_value_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.workflow_step_input_record (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  workflow_step_instance_uid     uuid NOT NULL,
  run_no                         integer NOT NULL DEFAULT 1,
  input_kind                     text NOT NULL,
  onboarding_case_value_uid      uuid,
  onboarding_case_document_uid   uuid,
  onboarding_case_decision_uid   uuid,
  is_material                    boolean NOT NULL,
  CONSTRAINT workflow_step_input_record_pk PRIMARY KEY (uid),
  CONSTRAINT workflow_step_input_record_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_step_input_record_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT workflow_step_input_record_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance (uid),
  CONSTRAINT workflow_step_input_record_onboarding_case_value_uid_fk FOREIGN KEY (onboarding_case_value_uid) REFERENCES runtime.onboarding_case_value (uid),
  CONSTRAINT workflow_step_input_record_onboarding_case_document_uid_fk FOREIGN KEY (onboarding_case_document_uid) REFERENCES runtime.onboarding_case_document (uid),
  CONSTRAINT workflow_step_input_record_onboarding_case_decision_uid_fk FOREIGN KEY (onboarding_case_decision_uid) REFERENCES runtime.onboarding_case_decision (uid),
  CONSTRAINT workflow_step_input_record_input_kind_ck CHECK (input_kind IN ('value', 'document', 'decision')),
  CONSTRAINT workflow_step_input_record_onboarding_case_value_uid_ck CHECK (num_nonnulls(onboarding_case_value_uid, onboarding_case_document_uid, onboarding_case_decision_uid) = 1),
  CONSTRAINT workflow_step_input_record_input_kind_ck2 CHECK ((input_kind = 'value') = (onboarding_case_value_uid IS NOT NULL)),
  CONSTRAINT workflow_step_input_record_input_kind_ck3 CHECK ((input_kind = 'document') = (onboarding_case_document_uid IS NOT NULL)),
  CONSTRAINT workflow_step_input_record_input_kind_ck4 CHECK ((input_kind = 'decision') = (onboarding_case_decision_uid IS NOT NULL)),
  CONSTRAINT workflow_step_input_record_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT workflow_step_input_record_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT workflow_step_input_record_instance_tenant_fk FOREIGN KEY (workflow_step_instance_uid, tenant_uid) REFERENCES runtime.workflow_step_instance (uid, tenant_uid)
)
""",
    r"""
CREATE TABLE runtime.change_request (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  tenant_uid                     uuid NOT NULL,
  onboarding_case_uid            uuid NOT NULL,
  workflow_step_instance_uid     uuid NOT NULL,
  dependency_uid                 uuid,
  input_kind                     text NOT NULL,
  old_value_uid                  uuid,
  old_document_uid               uuid,
  old_decision_uid               uuid,
  new_value_uid                  uuid,
  new_document_uid               uuid,
  new_decision_uid               uuid,
  reason                         text NOT NULL,
  status                         text NOT NULL DEFAULT 'open',
  assigned_queue_uid             uuid,
  due_at                         timestamptz,
  decided_by                     text,
  decided_at                     timestamptz,
  corrective_action              text,
  resulting_outbox_action_uid    uuid,
  note                           text,
  CONSTRAINT change_request_pk PRIMARY KEY (uid),
  CONSTRAINT change_request_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT change_request_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT change_request_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case (uid),
  CONSTRAINT change_request_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance (uid),
  CONSTRAINT change_request_dependency_uid_fk FOREIGN KEY (dependency_uid) REFERENCES config.dependency (uid),
  CONSTRAINT change_request_old_value_uid_fk FOREIGN KEY (old_value_uid) REFERENCES runtime.onboarding_case_value (uid),
  CONSTRAINT change_request_old_document_uid_fk FOREIGN KEY (old_document_uid) REFERENCES runtime.onboarding_case_document (uid),
  CONSTRAINT change_request_old_decision_uid_fk FOREIGN KEY (old_decision_uid) REFERENCES runtime.onboarding_case_decision (uid),
  CONSTRAINT change_request_new_value_uid_fk FOREIGN KEY (new_value_uid) REFERENCES runtime.onboarding_case_value (uid),
  CONSTRAINT change_request_new_document_uid_fk FOREIGN KEY (new_document_uid) REFERENCES runtime.onboarding_case_document (uid),
  CONSTRAINT change_request_new_decision_uid_fk FOREIGN KEY (new_decision_uid) REFERENCES runtime.onboarding_case_decision (uid),
  CONSTRAINT change_request_assigned_queue_uid_fk FOREIGN KEY (assigned_queue_uid) REFERENCES config.queue (uid),
  CONSTRAINT change_request_resulting_outbox_action_uid_fk FOREIGN KEY (resulting_outbox_action_uid) REFERENCES runtime.outbox_action (uid),
  CONSTRAINT change_request_input_kind_ck CHECK (input_kind IN ('value', 'document', 'decision')),
  CONSTRAINT change_request_reason_ck CHECK (reason IN ('freeze_point', 'external_commitment', 'expiry')),
  CONSTRAINT change_request_status_ck CHECK (status IN ('open', 'accepted', 'rejected')),
  CONSTRAINT change_request_input_kind_ck2 CHECK ((input_kind = 'value') = (new_value_uid IS NOT NULL)),
  CONSTRAINT change_request_input_kind_ck3 CHECK ((input_kind = 'document') = (new_document_uid IS NOT NULL)),
  CONSTRAINT change_request_input_kind_ck4 CHECK ((input_kind = 'decision') = (new_decision_uid IS NOT NULL)),
  CONSTRAINT change_request_old_value_uid_ck CHECK (num_nonnulls(old_value_uid, old_document_uid, old_decision_uid) <= 1),
  CONSTRAINT change_request_old_value_uid_ck2 CHECK (old_value_uid IS NULL OR input_kind = 'value'),
  CONSTRAINT change_request_old_document_uid_ck CHECK (old_document_uid IS NULL OR input_kind = 'document'),
  CONSTRAINT change_request_old_decision_uid_ck CHECK (old_decision_uid IS NULL OR input_kind = 'decision'),
  CONSTRAINT change_request_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT change_request_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant (uid),
  CONSTRAINT change_request_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case (uid, tenant_uid)
)
""",
    r"""
CREATE UNIQUE INDEX sla_target_one ON config.sla_target (clock_uid, config_scope, COALESCE(customer_type_uid, '00000000-0000-0000-0000-000000000000'::uuid))
""",
    r"""
CREATE INDEX onboarding_case_due ON runtime.onboarding_case (next_wake_up) WHERE next_wake_up IS NOT NULL
""",
    r"""
CREATE UNIQUE INDEX onboarding_case_document_version ON runtime.onboarding_case_document (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), document_key, version_no)
""",
    r"""
CREATE UNIQUE INDEX onboarding_case_document_current ON runtime.onboarding_case_document (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), document_key) WHERE is_current
""",
    r"""
CREATE UNIQUE INDEX onboarding_case_decision_version ON runtime.onboarding_case_decision (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), kind, version_no)
""",
    r"""
CREATE UNIQUE INDEX onboarding_case_decision_current ON runtime.onboarding_case_decision (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), kind) WHERE is_current
""",
    r"""
CREATE UNIQUE INDEX workflow_step_instance_scope ON runtime.workflow_step_instance (onboarding_case_uid, workflow_step_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), COALESCE(scope_data_field_uid, '00000000-0000-0000-0000-000000000000'::uuid), COALESCE(scope_document_key, ''))
""",
    r"""
CREATE INDEX workflow_step_instance_status ON runtime.workflow_step_instance (onboarding_case_uid, status)
""",
    r"""
CREATE INDEX workflow_step_instance_step ON runtime.workflow_step_instance (workflow_step_uid)
""",
    r"""
CREATE INDEX event_inbox_new ON runtime.event_inbox (received_at) WHERE status = 'new'
""",
    r"""
CREATE INDEX event_inbox_case ON runtime.event_inbox (onboarding_case_uid)
""",
    r"""
CREATE INDEX outbox_action_due ON runtime.outbox_action (next_attempt_at) WHERE status IN ('pending', 'failed')
""",
    r"""
CREATE INDEX outbox_action_case ON runtime.outbox_action (onboarding_case_uid)
""",
    r"""
CREATE INDEX sla_clock_event_case ON runtime.sla_clock_event (onboarding_case_uid, sla_milestone_uid, occurred_at)
""",
    r"""
CREATE INDEX action_timer_pending ON runtime.action_timer (onboarding_case_uid) WHERE status = 'pending'
""",
    r"""
CREATE INDEX evaluation_log_onboarding ON runtime.evaluation_log (onboarding_case_uid, evaluated_at DESC)
""",
    r"""
CREATE INDEX exception_instance_case ON runtime.exception_instance (onboarding_case_uid)
""",
    r"""
CREATE INDEX exception_instance_open ON runtime.exception_instance (raised_at) WHERE status = 'open'
""",
    r"""
CREATE INDEX onboarding_status_history_case ON runtime.onboarding_status_history (onboarding_case_uid, changed_at)
""",
    r"""
CREATE UNIQUE INDEX onboarding_case_value_version ON runtime.onboarding_case_value (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), data_field_uid, version_no)
""",
    r"""
CREATE UNIQUE INDEX onboarding_case_value_current ON runtime.onboarding_case_value (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), data_field_uid) WHERE is_current
""",
    r"""
CREATE INDEX onboarding_case_value_field ON runtime.onboarding_case_value (data_field_uid)
""",
    r"""
CREATE INDEX onboarding_case_tenant ON runtime.onboarding_case (tenant_uid)
""",
    r"""
CREATE INDEX onboarding_case_account_tenant ON runtime.onboarding_case_account (tenant_uid)
""",
    r"""
CREATE INDEX external_ref_tenant ON runtime.external_ref (tenant_uid)
""",
    r"""
CREATE INDEX onboarding_case_document_tenant ON runtime.onboarding_case_document (tenant_uid)
""",
    r"""
CREATE INDEX onboarding_case_decision_tenant ON runtime.onboarding_case_decision (tenant_uid)
""",
    r"""
CREATE INDEX workflow_step_instance_tenant ON runtime.workflow_step_instance (tenant_uid)
""",
    r"""
CREATE INDEX event_inbox_tenant ON runtime.event_inbox (tenant_uid)
""",
    r"""
CREATE INDEX outbox_action_tenant ON runtime.outbox_action (tenant_uid)
""",
    r"""
CREATE INDEX task_tenant ON runtime.task (tenant_uid)
""",
    r"""
CREATE INDEX task_case ON runtime.task (onboarding_case_uid)
""",
    r"""
CREATE INDEX task_queue_open ON runtime.task (queue_uid, priority DESC, due_at) WHERE status IN ('open', 'in_progress')
""",
    r"""
CREATE INDEX task_assigned ON runtime.task (assigned_to) WHERE assigned_to IS NOT NULL AND status IN ('open', 'in_progress')
""",
    r"""
CREATE INDEX tenant_id_account ON runtime.tenant_id (onboarding_case_account_uid) WHERE onboarding_case_account_uid IS NOT NULL
""",
    r"""
-- one Salesforce Account is one customer: no two tenants share its id
CREATE UNIQUE INDEX tenant_id_salesforce_account_uk ON runtime.tenant_id (id_value) WHERE id_type = 'salesforce_account'
""",
    r"""
-- an onboarding has one parent account (Salesforce enforces it with a trigger); the others are its child sites
CREATE UNIQUE INDEX onboarding_case_account_one_parent_uk ON runtime.onboarding_case_account (onboarding_case_uid) WHERE parent_account_uid IS NULL
""",
    r"""
-- a child onboarding is for a site: an account of its parent
ALTER TABLE runtime.onboarding_case ADD CONSTRAINT onboarding_case_site_fk FOREIGN KEY (parent_onboarding_case_uid, site_account_uid) REFERENCES runtime.onboarding_case_account (onboarding_case_uid, uid)
""",
    r"""
CREATE INDEX onboarding_case_parent ON runtime.onboarding_case (parent_onboarding_case_uid) WHERE parent_onboarding_case_uid IS NOT NULL
""",
    r"""
-- a site gets one child onboarding
CREATE UNIQUE INDEX onboarding_case_one_per_site ON runtime.onboarding_case (site_account_uid) WHERE site_account_uid IS NOT NULL
""",
    r"""
CREATE INDEX sla_clock_event_tenant ON runtime.sla_clock_event (tenant_uid)
""",
    r"""
CREATE INDEX action_timer_tenant ON runtime.action_timer (tenant_uid)
""",
    r"""
CREATE INDEX evaluation_log_tenant ON runtime.evaluation_log (tenant_uid)
""",
    r"""
CREATE INDEX exception_instance_tenant ON runtime.exception_instance (tenant_uid)
""",
    r"""
CREATE INDEX onboarding_status_history_tenant ON runtime.onboarding_status_history (tenant_uid)
""",
    r"""
CREATE INDEX onboarding_case_value_tenant ON runtime.onboarding_case_value (tenant_uid)
""",
    r"""
CREATE INDEX workflow_step_input_record_tenant ON runtime.workflow_step_input_record (tenant_uid)
""",
    r"""
CREATE INDEX change_request_tenant ON runtime.change_request (tenant_uid)
""",
    r"""
CREATE INDEX workflow_step_input_record_instance ON runtime.workflow_step_input_record (workflow_step_instance_uid)
""",
    r"""
CREATE INDEX change_request_case ON runtime.change_request (onboarding_case_uid)
""",
    r"""
CREATE FUNCTION config.reject_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: add a row instead of changing one', TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
END $$;

-- the content of a workflow version can only change while the version allows it (draft, or until publish for derived rows)
""",
    r"""
CREATE FUNCTION config.guard_version_content() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r  jsonb := to_jsonb(CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END);
    v  uuid;
    st text;
BEGIN
    IF TG_ARGV[0] = 'version' THEN
        v := (r ->> 'workflow_version_uid')::uuid;
    ELSIF TG_ARGV[0] = 'step' THEN
        SELECT s.workflow_version_uid INTO v FROM config.workflow_step s WHERE s.uid = (r ->> 'workflow_step_uid')::uuid;
    ELSIF TG_ARGV[0] = 'action' THEN
        SELECT s.workflow_version_uid INTO v FROM config.workflow_step_action a JOIN config.workflow_step s ON s.uid = a.workflow_step_uid
         WHERE a.uid = (r ->> 'workflow_step_action_uid')::uuid;
    ELSE
        SELECT s.workflow_version_uid INTO v FROM config.dependency d JOIN config.workflow_step s ON s.uid = d.workflow_step_uid
         WHERE d.uid = (r ->> 'dependency_uid')::uuid;
    END IF;
    SELECT status::text INTO st FROM config.workflow_version WHERE uid = v;
    IF st IS NOT NULL AND NOT (st = ANY (string_to_array(TG_ARGV[1], ','))) THEN
        RAISE EXCEPTION 'workflow version % is %: % cannot change', v, st, TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
""",
    r"""
CREATE FUNCTION config.guard_workflow_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION 'only a draft workflow version can be deleted' USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.status IN ('published', 'retired') AND (
           NEW.workflow_uid <> OLD.workflow_uid OR NEW.version_no <> OLD.version_no
        OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
        OR NEW.definition_snapshot IS DISTINCT FROM OLD.definition_snapshot
        OR NEW.snapshot_sha256 IS DISTINCT FROM OLD.snapshot_sha256) THEN
        RAISE EXCEPTION 'a published workflow version cannot be changed, only retired' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF OLD.status = 'published' AND NEW.status NOT IN ('published', 'retired') THEN
        RAISE EXCEPTION 'a published workflow version can only move to retired' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF OLD.status = 'retired' AND NEW.status <> 'retired' THEN
        RAISE EXCEPTION 'a retired workflow version stays retired' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
""",
    r"""
CREATE FUNCTION config.guard_pinned_sla_target() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM config.workflow_version_sla_target p WHERE p.sla_target_uid = OLD.uid) THEN
        RAISE EXCEPTION 'sla_target % is pinned by a workflow version: add a new row instead', OLD.uid USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
""",
    r"""
CREATE FUNCTION config.guard_approved_rule_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status IN ('approved', 'published') THEN
        IF TG_OP = 'DELETE' OR NEW.expression IS DISTINCT FROM OLD.expression OR NEW.rule_uid <> OLD.rule_uid OR NEW.version_no <> OLD.version_no THEN
            RAISE EXCEPTION 'rule_version % is approved: add a new version instead', OLD.uid USING ERRCODE = 'integrity_constraint_violation';
        END IF;
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
""",
    r"""
-- a workflow that has a published (or retired) version keeps its kind: a child-only workflow never becomes a stand-alone one
CREATE FUNCTION config.guard_workflow_kind() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.child_only <> OLD.child_only AND EXISTS (
        SELECT 1 FROM config.workflow_version v WHERE v.workflow_uid = OLD.uid AND v.status IN ('published', 'retired')) THEN
        RAISE EXCEPTION 'workflow % has a published version: its child_only flag cannot change', OLD.uid USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
""",
    r"""
-- a child-only workflow can never run an onboarding that has no parent (stand-alone or parent), and a child's parent is not itself a child
CREATE FUNCTION runtime.check_child_onboarding() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.parent_onboarding_case_uid IS NULL AND EXISTS (
        SELECT 1 FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid
         WHERE v.uid = NEW.workflow_version_uid AND w.child_only) THEN
        RAISE EXCEPTION 'workflow version % belongs to a child-only workflow: the onboarding needs a parent', NEW.workflow_version_uid USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NEW.parent_onboarding_case_uid IS NOT NULL AND EXISTS (
        SELECT 1 FROM runtime.onboarding_case p WHERE p.uid = NEW.parent_onboarding_case_uid AND p.parent_onboarding_case_uid IS NOT NULL) THEN
        RAISE EXCEPTION 'onboarding % is already a child: a child cannot have children', NEW.parent_onboarding_case_uid USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
""",
    r"""
CREATE FUNCTION runtime.keep_workflow_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.workflow_version_uid <> OLD.workflow_version_uid THEN
        RAISE EXCEPTION 'the workflow version of an onboarding is pinned at start and never changed' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;

-- exactly the typed value column that matches the type of the data field
""",
    r"""
CREATE FUNCTION runtime.check_value_type() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    t text;
    ok boolean;
BEGIN
    SELECT data_type INTO t FROM config.data_field WHERE uid = NEW.data_field_uid;
    ok := CASE t
              WHEN 'numeric' THEN NEW.value_numeric IS NOT NULL
              WHEN 'date'    THEN NEW.value_date IS NOT NULL
              WHEN 'boolean' THEN NEW.value_boolean IS NOT NULL
              WHEN 'json'    THEN NEW.value_json IS NOT NULL
              ELSE NEW.value_text IS NOT NULL
          END;
    IF NOT ok THEN
        RAISE EXCEPTION 'the value does not match the data type % of its data field', t USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
""",
    r"""
CREATE TRIGGER workflow_set_updated_at BEFORE UPDATE ON config.workflow FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER workflow_version_set_updated_at BEFORE UPDATE ON config.workflow_version FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER workflow_current_version_set_updated_at BEFORE UPDATE ON config.workflow_current_version FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER workflow_for_customer_type_set_updated_at BEFORE UPDATE ON config.workflow_for_customer_type FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER workflow_version_rule_set_updated_at BEFORE UPDATE ON config.workflow_version_rule FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER workflow_version_sla_target_set_updated_at BEFORE UPDATE ON config.workflow_version_sla_target FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER workflow_step_set_updated_at BEFORE UPDATE ON config.workflow_step FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER workflow_step_action_set_updated_at BEFORE UPDATE ON config.workflow_step_action FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER fact_definition_set_updated_at BEFORE UPDATE ON config.fact_definition FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER dependency_set_updated_at BEFORE UPDATE ON config.dependency FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER dependency_fact_set_updated_at BEFORE UPDATE ON config.dependency_fact FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER change_response_set_updated_at BEFORE UPDATE ON config.change_response FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER expiry_rule_set_updated_at BEFORE UPDATE ON config.expiry_rule FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER action_timer_config_set_updated_at BEFORE UPDATE ON config.action_timer FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER workflow_step_clock_event_set_updated_at BEFORE UPDATE ON config.workflow_step_clock_event FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER event_definition_set_updated_at BEFORE UPDATE ON config.event_definition FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER event_prerequisite_action_set_updated_at BEFORE UPDATE ON config.event_prerequisite_action FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER rule_set_updated_at BEFORE UPDATE ON config.rule FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER rule_version_set_updated_at BEFORE UPDATE ON config.rule_version FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER calendar_set_updated_at BEFORE UPDATE ON config.calendar FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER calendar_holiday_set_updated_at BEFORE UPDATE ON config.calendar_holiday FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER queue_set_updated_at BEFORE UPDATE ON config.queue FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER escalation_mapping_set_updated_at BEFORE UPDATE ON config.escalation_mapping FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER notification_template_set_updated_at BEFORE UPDATE ON config.notification_template FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER notification_audience_set_updated_at BEFORE UPDATE ON config.notification_audience FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER exception_type_set_updated_at BEFORE UPDATE ON config.exception_type FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER reason_code_set_updated_at BEFORE UPDATE ON config.reason_code FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER config_parameter_set_updated_at BEFORE UPDATE ON config.config_parameter FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER data_field_set_updated_at BEFORE UPDATE ON config.data_field FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER document_type_set_updated_at BEFORE UPDATE ON config.document_type FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER document_requirement_set_updated_at BEFORE UPDATE ON config.document_requirement FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER adapter_set_updated_at BEFORE UPDATE ON config.adapter FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER adapter_operation_set_updated_at BEFORE UPDATE ON config.adapter_operation FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER sla_clock_set_updated_at BEFORE UPDATE ON config.sla_clock FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER sla_milestone_set_updated_at BEFORE UPDATE ON config.sla_milestone FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER sla_target_set_updated_at BEFORE UPDATE ON config.sla_target FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER config_change_log_no_update BEFORE UPDATE ON config.config_change_log FOR EACH ROW EXECUTE FUNCTION config.reject_update()
""",
    r"""
CREATE TRIGGER onboarding_case_set_updated_at BEFORE UPDATE ON runtime.onboarding_case FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER onboarding_case_account_set_updated_at BEFORE UPDATE ON runtime.onboarding_case_account FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER external_ref_set_updated_at BEFORE UPDATE ON runtime.external_ref FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER onboarding_case_value_set_updated_at BEFORE UPDATE ON runtime.onboarding_case_value FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER onboarding_case_document_set_updated_at BEFORE UPDATE ON runtime.onboarding_case_document FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER onboarding_case_decision_set_updated_at BEFORE UPDATE ON runtime.onboarding_case_decision FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER workflow_step_instance_set_updated_at BEFORE UPDATE ON runtime.workflow_step_instance FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER workflow_step_input_record_set_updated_at BEFORE UPDATE ON runtime.workflow_step_input_record FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER event_inbox_set_updated_at BEFORE UPDATE ON runtime.event_inbox FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER action_timer_runtime_set_updated_at BEFORE UPDATE ON runtime.action_timer FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER outbox_action_set_updated_at BEFORE UPDATE ON runtime.outbox_action FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER task_set_updated_at BEFORE UPDATE ON runtime.task FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER tenant_id_set_updated_at BEFORE UPDATE ON runtime.tenant_id FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER sla_clock_event_no_update BEFORE UPDATE ON runtime.sla_clock_event FOR EACH ROW EXECUTE FUNCTION config.reject_update()
""",
    r"""
CREATE TRIGGER change_request_set_updated_at BEFORE UPDATE ON runtime.change_request FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER evaluation_log_no_update BEFORE UPDATE ON runtime.evaluation_log FOR EACH ROW EXECUTE FUNCTION config.reject_update()
""",
    r"""
CREATE TRIGGER customer_type_set_updated_at BEFORE UPDATE ON config.customer_type FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER calendar_working_period_set_updated_at BEFORE UPDATE ON config.calendar_working_period FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER exception_instance_set_updated_at BEFORE UPDATE ON runtime.exception_instance FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()
""",
    r"""
CREATE TRIGGER onboarding_status_history_no_update BEFORE UPDATE ON runtime.onboarding_status_history FOR EACH ROW EXECUTE FUNCTION config.reject_update()
""",
    r"""
CREATE TRIGGER workflow_step_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.workflow_step FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('version', 'draft')
""",
    r"""
CREATE TRIGGER fact_definition_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.fact_definition FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('version', 'draft')
""",
    r"""
CREATE TRIGGER workflow_step_action_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.workflow_step_action FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('step', 'draft')
""",
    r"""
CREATE TRIGGER dependency_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.dependency FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('step', 'draft')
""",
    r"""
CREATE TRIGGER change_response_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.change_response FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('step', 'draft')
""",
    r"""
CREATE TRIGGER workflow_step_clock_event_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.workflow_step_clock_event FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('step', 'draft')
""",
    r"""
CREATE TRIGGER action_timer_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.action_timer FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('action', 'draft')
""",
    r"""
CREATE TRIGGER expiry_rule_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.expiry_rule FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('dependency', 'draft')
""",
    r"""
CREATE TRIGGER dependency_fact_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.dependency_fact FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('dependency', 'draft,in_review,approved')
""",
    r"""
CREATE TRIGGER workflow_version_rule_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.workflow_version_rule FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('version', 'draft,in_review,approved')
""",
    r"""
CREATE TRIGGER workflow_version_sla_target_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.workflow_version_sla_target FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('version', 'draft,in_review,approved')
""",
    r"""
CREATE TRIGGER workflow_version_guard BEFORE UPDATE OR DELETE ON config.workflow_version FOR EACH ROW EXECUTE FUNCTION config.guard_workflow_version()
""",
    r"""
CREATE TRIGGER sla_target_guard_pinned BEFORE UPDATE OR DELETE ON config.sla_target FOR EACH ROW EXECUTE FUNCTION config.guard_pinned_sla_target()
""",
    r"""
CREATE TRIGGER rule_version_guard_approved BEFORE UPDATE OR DELETE ON config.rule_version FOR EACH ROW EXECUTE FUNCTION config.guard_approved_rule_version()
""",
    r"""
CREATE TRIGGER onboarding_case_keep_version BEFORE UPDATE ON runtime.onboarding_case FOR EACH ROW EXECUTE FUNCTION runtime.keep_workflow_version()
""",
    r"""
CREATE TRIGGER onboarding_case_check_child BEFORE INSERT OR UPDATE OF workflow_version_uid, parent_onboarding_case_uid ON runtime.onboarding_case FOR EACH ROW EXECUTE FUNCTION runtime.check_child_onboarding()
""",
    r"""
CREATE TRIGGER workflow_guard_kind BEFORE UPDATE OF child_only ON config.workflow FOR EACH ROW EXECUTE FUNCTION config.guard_workflow_kind()
""",
    r"""
CREATE TRIGGER onboarding_case_value_check_type BEFORE INSERT OR UPDATE ON runtime.onboarding_case_value FOR EACH ROW EXECUTE FUNCTION runtime.check_value_type()
""",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    # The schemas take their tables, types, functions and triggers with them. btree_gist stays.
    op.execute("DROP SCHEMA runtime CASCADE")
    op.execute("DROP SCHEMA config CASCADE")
