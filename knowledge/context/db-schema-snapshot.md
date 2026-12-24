# Database schema snapshot (dev)

Generated on 2026-12-22 from the dev database at Alembic revision `JOBS_0001` (queries in
`.claude/skills/sree_reviews/queries/`). Schema only: no row data. A `?` after a type means nullable. The branch under review may be
ahead of this revision: check its migrations. Read by the `sree_reviews` skill (checks C, E, F).

## Schema `audit` (1 tables)

### audit.audit_log

Columns: uid uuid, occurred_at timestamptz, action text, entity_type text, entity_uid text?, case_ref text?, tenant_uid uuid?, actor_uid uuid?, actor_service text?, idp_user_id text?, session_uid uuid?, old_values jsonb?, new_values jsonb?, changed_fields _text, rule_version text?, reason text?, request_id text?, route text?

- CHECK: `CHECK ((action = ANY (ARRAY['create'::text, 'update'::text, 'delete'::text, 'status_change'::text, 'override'::text, 'approve'::text, 'publish'::text])))`
- CHECK: `CHECK (((action <> 'override'::text) OR ((actor_uid IS NOT NULL) AND (length(btrim(COALESCE(reason, ''::text))) > 0))))`
- CHECK: `CHECK (((actor_uid IS NOT NULL) OR (actor_service IS NOT NULL)))`
- CHECK: `CHECK ((length(btrim(entity_type)) > 0))`
- PK: `PRIMARY KEY (uid)`
- index `audit_log_actor_uid_idx`: btree (actor_uid, occurred_at) WHERE (actor_uid IS NOT NULL)
- index `audit_log_case_ref_idx`: btree (case_ref, occurred_at, uid) WHERE (case_ref IS NOT NULL)
- index `audit_log_entity_idx`: btree (entity_type, entity_uid, occurred_at, uid)
- index `audit_log_pk`: btree (uid)
- index `audit_log_tenant_idx`: btree (tenant_uid, case_ref, occurred_at)

## Schema `config` (42 tables)

### config.adapter

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, adapter_key text, name text, owner_system text

- CHECK: `CHECK ((adapter_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (adapter_key)`
- index `adapter_adapter_key_uk`: btree (adapter_key)
- index `adapter_pk`: btree (uid)

### config.adapter_operation

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, adapter_uid uuid, operation_key text, param_schema jsonb, idempotent bool, default_timeout interval?, max_attempts int2, backoff_seconds int4

- CHECK: `CHECK ((backoff_seconds >= 0))`
- CHECK: `CHECK ((max_attempts > 0))`
- CHECK: `CHECK ((operation_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (adapter_uid) REFERENCES config.adapter(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (adapter_uid, operation_key)`
- index `adapter_operation_adapter_operation_key_uk`: btree (adapter_uid, operation_key)
- index `adapter_operation_pk`: btree (uid)

### config.calendar

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, calendar_key text, time_zone text

- CHECK: `CHECK ((calendar_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (calendar_key)`
- index `calendar_calendar_key_uk`: btree (calendar_key)
- index `calendar_pk`: btree (uid)

### config.calendar_holiday

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, calendar_uid uuid, holiday_date date, opens time?, closes time?, name text

- CHECK: `CHECK (((opens IS NULL) = (closes IS NULL)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (calendar_uid) REFERENCES config.calendar(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (calendar_uid, holiday_date)`
- index `calendar_holiday_calendar_holiday_date_uk`: btree (calendar_uid, holiday_date)
- index `calendar_holiday_pk`: btree (uid)

### config.calendar_working_period

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, calendar_uid uuid, weekday int2, opens time, closes time

- CHECK: `CHECK ((closes > opens))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK (((weekday >= 1) AND (weekday <= 7)))`
- FK: `FOREIGN KEY (calendar_uid) REFERENCES config.calendar(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (calendar_uid, weekday, opens)`
- index `calendar_working_period_calendar_weekday_opens_uk`: btree (calendar_uid, weekday, opens)
- index `calendar_working_period_pk`: btree (uid)

### config.case_view_field

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, template_uid uuid, data_field_uid uuid, position int4

- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (data_field_uid) REFERENCES config.data_field(uid)`
- FK: `FOREIGN KEY (template_uid) REFERENCES config.case_view_template(uid) ON DELETE CASCADE`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (template_uid, data_field_uid)`
- index `case_view_field_pair_uk`: btree (template_uid, data_field_uid)
- index `case_view_field_pk`: btree (uid)

### config.case_view_role

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, role text, template_code text

- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (role)`
- index `case_view_role_pk`: btree (uid)
- index `case_view_role_role_uk`: btree (role)

### config.case_view_template

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, code text, version_no int4, status text, name text, department text?, header_fields jsonb, published_at timestamptz?, published_by uuid?

- CHECK: `CHECK ((code ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK ((status = ANY (ARRAY['draft'::text, 'published'::text, 'superseded'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (published_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (code, version_no)`
- index `case_view_template_code_version_uk`: btree (code, version_no)
- index `case_view_template_one_draft`: btree (code) WHERE (status = 'draft'::text)
- index `case_view_template_one_published`: btree (code) WHERE (status = 'published'::text)
- index `case_view_template_pk`: btree (uid)

### config.change_response

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_step_uid uuid, response_automated text, response_with_person text, response_committed text, freezes_inputs bool, freeze_note text?

- CHECK: `CHECK ((response_automated = ANY (ARRAY['rerun'::text, 'flag_person'::text])))`
- CHECK: `CHECK ((response_automated = ANY (ARRAY['rerun'::text, 'flag_person'::text, 'raise_change'::text])))`
- CHECK: `CHECK ((response_committed = ANY (ARRAY['rerun'::text, 'flag_person'::text, 'raise_change'::text])))`
- CHECK: `CHECK ((response_committed = 'raise_change'::text))`
- CHECK: `CHECK ((response_with_person = ANY (ARRAY['rerun'::text, 'flag_person'::text, 'raise_change'::text])))`
- CHECK: `CHECK ((response_with_person = 'flag_person'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (workflow_step_uid)`
- index `change_response_pk`: btree (uid)
- index `change_response_workflow_step_uid_uk`: btree (workflow_step_uid)

### config.config_change_log

Columns: uid uuid, created_at timestamptz, created_by uuid, retention_days int4?, table_name text, row_uid uuid, action text, old_values jsonb?, new_values jsonb?, txn_id int8?, reason text?

- CHECK: `CHECK ((action = ANY (ARRAY['insert'::text, 'update'::text, 'delete'::text, 'approve'::text, 'publish'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- index `config_change_log_pk`: btree (uid)

### config.config_parameter

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, param_key text, config_scope text, value_text text, unit text?

- CHECK: `CHECK ((config_scope = ANY (ARRAY['foundation'::text, 'provider'::text, 'scs'::text])))`
- CHECK: `CHECK ((param_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (param_key, config_scope)`
- index `config_parameter_param_key_config_scope_uk`: btree (param_key, config_scope)
- index `config_parameter_pk`: btree (uid)

### config.customer_type

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, customer_type_key text, name text, description text?

- CHECK: `CHECK ((customer_type_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (customer_type_key)`
- index `customer_type_customer_type_key_uk`: btree (customer_type_key)
- index `customer_type_pk`: btree (uid)

### config.data_field

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, field_key text, label text, data_type text, writer_role text, sensitivity text, is_pii bool, lockable bool, inherit bool

- CHECK: `CHECK ((data_type = ANY (ARRAY['text'::text, 'numeric'::text, 'date'::text, 'boolean'::text, 'code'::text, 'identifier'::text, 'json'::text])))`
- CHECK: `CHECK ((field_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((sensitivity = ANY (ARRAY['public'::text, 'internal'::text, 'confidential'::text, 'restricted'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (field_key)`
- index `data_field_field_key_uk`: btree (field_key)
- index `data_field_pk`: btree (uid)

### config.dependency

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_step_uid uuid, label text, condition jsonb, expression_language int2, is_material bool, position int4

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step(uid)`
- PK: `PRIMARY KEY (uid)`
- index `dependency_pk`: btree (uid)

### config.dependency_fact

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, dependency_uid uuid, fact_definition_uid uuid

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (dependency_uid) REFERENCES config.dependency(uid)`
- FK: `FOREIGN KEY (fact_definition_uid) REFERENCES config.fact_definition(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (dependency_uid, fact_definition_uid)`
- index `dependency_fact_dependency_fact_definition_uk`: btree (dependency_uid, fact_definition_uid)
- index `dependency_fact_pk`: btree (uid)

### config.document_requirement

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, customer_type_uid uuid, document_type_uid uuid, required bool

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type(uid)`
- FK: `FOREIGN KEY (document_type_uid) REFERENCES config.document_type(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (customer_type_uid, document_type_uid)`
- index `document_requirement_customer_type_document_type_uk`: btree (customer_type_uid, document_type_uid)
- index `document_requirement_pk`: btree (uid)

### config.document_type

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, type_key text, name text, ai_fields _text?, owner_role text?

- CHECK: `CHECK (((owner_role IS NULL) OR (owner_role ~ '^[a-z][a-z0-9_.]*$'::text)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((type_key ~ '^[a-z0-9_]+$'::text))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (type_key)`
- index `document_type_pk`: btree (uid)
- index `document_type_type_key_uk`: btree (type_key)

### config.event_definition

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, event_type text, source_system text, topic text?, correlation_path text, status_path text?, statuses _text?, description text?

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (event_type)`
- index `event_definition_event_type_uk`: btree (event_type)
- index `event_definition_pk`: btree (uid)

### config.event_prerequisite_action

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, event_definition_uid uuid, position int4, action_type text, params jsonb, enabled bool, status text, approved_by uuid?, approved_at timestamptz?

- CHECK: `CHECK ((action_type = ANY (ARRAY['create_tenant'::text, 'create_onboarding'::text, 'create_user'::text, 'create_account'::text, 'record_values'::text, 'record_decision'::text, 'record_document'::text, 'add_external_ref'::text, 're`
- CHECK: `CHECK (((approved_by IS NULL) OR (approved_by <> created_by)))`
- CHECK: `CHECK ((jsonb_typeof(params) = 'object'::text))`
- CHECK: `CHECK (("position" >= 1))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK (((status <> ALL (ARRAY['approved'::text, 'published'::text])) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL))))`
- CHECK: `CHECK ((status = ANY (ARRAY['draft'::text, 'in_review'::text, 'approved'::text, 'published'::text, 'retired'::text])))`
- FK: `FOREIGN KEY (approved_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (event_definition_uid) REFERENCES config.event_definition(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (event_definition_uid, "position")`
- index `event_prerequisite_action_event_position_uk`: btree (event_definition_uid, "position")
- index `event_prerequisite_action_pk`: btree (uid)

### config.exception_type

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, type_key text, name text, default_severity text, requires_note bool, customer_message_template_uid uuid?

- CHECK: `CHECK ((default_severity = ANY (ARRAY['low'::text, 'medium'::text, 'high'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((type_key ~ '^[a-z0-9_]+$'::text))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (customer_message_template_uid) REFERENCES config.notification_template(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (type_key)`
- index `exception_type_pk`: btree (uid)
- index `exception_type_type_key_uk`: btree (type_key)

### config.expiry_rule

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, dependency_uid uuid, counts_from_field_uid uuid?, counts_from_document_type_uid uuid?, max_age interval, on_expiry text

- CHECK: `CHECK ((num_nonnulls(counts_from_field_uid, counts_from_document_type_uid) = 1))`
- CHECK: `CHECK ((on_expiry = ANY (ARRAY['resign'::text, 'flag_person'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (counts_from_document_type_uid) REFERENCES config.document_type(uid)`
- FK: `FOREIGN KEY (counts_from_field_uid) REFERENCES config.data_field(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (dependency_uid) REFERENCES config.dependency(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (dependency_uid)`
- index `expiry_rule_dependency_uid_uk`: btree (dependency_uid)
- index `expiry_rule_pk`: btree (uid)

### config.fact_definition

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_version_uid uuid, fact_key text, label text, scope text, expression jsonb, expression_language int2, rule_uid uuid?, description text?

- CHECK: `CHECK ((fact_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((scope = ANY (ARRAY['onboarding'::text, 'account'::text, 'document'::text, 'value'::text, 'form'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (rule_uid) REFERENCES config.rule(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (workflow_version_uid, fact_key)`
- index `fact_definition_pk`: btree (uid)
- index `fact_definition_workflow_version_fact_key_uk`: btree (workflow_version_uid, fact_key)

### config.milestone

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_version_uid uuid, function_key text, function_label text, function_position int2, position int2, milestone_key text, label text, fact_key text

- CHECK: `CHECK ((function_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK ((milestone_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK ((("position" >= 1) AND (function_position >= 1)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_version_uid, fact_key) REFERENCES config.fact_definition(workflow_version_uid, fact_key)`
- FK: `FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (workflow_version_uid, function_key, milestone_key)`
- UNIQUE: `UNIQUE (workflow_version_uid, function_key, "position")`
- index `milestone_function_key_uk`: btree (workflow_version_uid, function_key, milestone_key)
- index `milestone_function_position_uk`: btree (workflow_version_uid, function_key, "position")
- index `milestone_pk`: btree (uid)
- index `milestone_version`: btree (workflow_version_uid, function_position, "position")

### config.notification_audience

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, audience_key text, audience_kind text, role_key text?

- CHECK: `CHECK ((audience_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK ((audience_kind = ANY (ARRAY['role'::text, 'customer_contact'::text, 'task_owner'::text, 'team_lead_of_assignee'::text])))`
- CHECK: `CHECK (((audience_kind <> 'role'::text) OR (role_key IS NOT NULL)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((role_key ~ '^[a-z0-9_]+$'::text))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (audience_key)`
- index `notification_audience_audience_key_uk`: btree (audience_key)
- index `notification_audience_pk`: btree (uid)

### config.notification_template

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, template_key text, channel text, language text, subject text?, body text

- CHECK: `CHECK ((channel = ANY (ARRAY['email'::text, 'in_app'::text])))`
- CHECK: `CHECK ((language ~ '^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((template_key ~ '^[a-z0-9_]+$'::text))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (template_key, channel, language)`
- index `notification_template_pk`: btree (uid)
- index `notification_template_template_key_channel_language_uk`: btree (template_key, channel, language)

### config.queue

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, queue_key text, name text, calendar_uid uuid?, priority_weight int4, roles _text

- CHECK: `CHECK ((queue_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (calendar_uid) REFERENCES config.calendar(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (queue_key)`
- index `queue_pk`: btree (uid)
- index `queue_queue_key_uk`: btree (queue_key)

### config.reason_code

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, code_key text, scope text, name text

- CHECK: `CHECK ((code_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((scope = ANY (ARRAY['cancel'::text, 'hold'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (scope, code_key)`
- index `reason_code_pk`: btree (uid)
- index `reason_code_scope_code_key_uk`: btree (scope, code_key)

### config.rule

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, rule_key text, name text, kind text, owner_function text, description text?

- CHECK: `CHECK ((kind = ANY (ARRAY['decision'::text, 'condition'::text, 'calculation'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((rule_key ~ '^[a-z0-9_]+$'::text))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (rule_key)`
- index `rule_pk`: btree (uid)
- index `rule_rule_key_uk`: btree (rule_key)

### config.rule_version

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, rule_uid uuid, version_no int4, expression jsonb, expression_language int2, status text, approved_by uuid?, approved_at timestamptz?

- CHECK: `CHECK (((approved_by IS NULL) OR (approved_by <> created_by)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK (((status <> ALL (ARRAY['approved'::text, 'published'::text])) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL))))`
- CHECK: `CHECK ((status = ANY (ARRAY['draft'::text, 'in_review'::text, 'approved'::text, 'published'::text, 'retired'::text])))`
- FK: `FOREIGN KEY (approved_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (rule_uid) REFERENCES config.rule(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (rule_uid, version_no)`
- index `rule_version_pk`: btree (uid)
- index `rule_version_rule_version_no_uk`: btree (rule_uid, version_no)

### config.sla_clock

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, clock_key text, name text, description text?

- CHECK: `CHECK ((clock_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (clock_key)`
- index `sla_clock_clock_key_uk`: btree (clock_key)
- index `sla_clock_pk`: btree (uid)

### config.sla_milestone

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, milestone_key text, clock_uid uuid, name text

- CHECK: `CHECK ((milestone_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (clock_uid) REFERENCES config.sla_clock(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (milestone_key)`
- index `sla_milestone_milestone_key_uk`: btree (milestone_key)
- index `sla_milestone_pk`: btree (uid)

### config.sla_target

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, clock_uid uuid, config_scope text, customer_type_uid uuid?, target_duration interval, warn_after interval?, business_hours bool, calendar_uid uuid?

- CHECK: `CHECK ((business_hours = (calendar_uid IS NOT NULL)))`
- CHECK: `CHECK ((config_scope = ANY (ARRAY['foundation'::text, 'provider'::text, 'scs'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK (((warn_after IS NULL) OR (warn_after < target_duration)))`
- FK: `FOREIGN KEY (calendar_uid) REFERENCES config.calendar(uid)`
- FK: `FOREIGN KEY (clock_uid) REFERENCES config.sla_clock(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- index `sla_target_one`: btree (clock_uid, config_scope, COALESCE(customer_type_uid, '00000000-0000-0000-0000-000000000000'::uuid))
- index `sla_target_pk`: btree (uid)

### config.task_type

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, code text, name text, department text, match_title text?, assign_within_minutes int4, repeat_every_minutes int4, business_hours_only bool, enabled bool

- CHECK: `CHECK ((assign_within_minutes > 0))`
- CHECK: `CHECK ((code ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK ((department = ANY (ARRAY['credit'::text, 'mdm'::text, 'gpo'::text, 'technology'::text, 'customer_success'::text])))`
- CHECK: `CHECK ((repeat_every_minutes > 0))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (code)`
- index `task_type_code_uk`: btree (code)
- index `task_type_pk`: btree (uid)

### config.workflow

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_key text, name text, config_scope text, description text?, child_only bool

- CHECK: `CHECK ((config_scope = ANY (ARRAY['foundation'::text, 'provider'::text, 'scs'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((workflow_key ~ '^[a-z0-9_]+$'::text))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (uid, child_only)`
- UNIQUE: `UNIQUE (workflow_key)`
- index `workflow_pk`: btree (uid)
- index `workflow_uid_child_only_uk`: btree (uid, child_only)
- index `workflow_workflow_key_uk`: btree (workflow_key)

### config.workflow_current_version

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_uid uuid, workflow_version_uid uuid

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_uid) REFERENCES config.workflow(uid)`
- FK: `FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (workflow_uid)`
- index `workflow_current_version_pk`: btree (uid)
- index `workflow_current_version_workflow_uid_uk`: btree (workflow_uid)

### config.workflow_for_customer_type

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, config_scope text, customer_type_uid uuid?, workflow_uid uuid, for_child bool, valid_from timestamptz, valid_to timestamptz?, status text, approved_by uuid?, approved_at timestamptz?

- CHECK: `CHECK (((approved_by IS NULL) OR (approved_by <> created_by)))`
- CHECK: `CHECK ((config_scope = ANY (ARRAY['foundation'::text, 'provider'::text, 'scs'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK (((status <> ALL (ARRAY['approved'::text, 'published'::text])) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL))))`
- CHECK: `CHECK ((status = ANY (ARRAY['draft'::text, 'in_review'::text, 'approved'::text, 'published'::text, 'retired'::text])))`
- FK: `FOREIGN KEY (approved_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_uid, for_child) REFERENCES config.workflow(uid, child_only)`
- FK: `FOREIGN KEY (workflow_uid) REFERENCES config.workflow(uid)`
- PK: `PRIMARY KEY (uid)`
- index `workflow_for_customer_type_no_overlap_xc`: gist (config_scope, COALESCE(customer_type_uid, '00000000-0000-0000-0000-000000000000'::uuid), for_child, tstzrange(valid_from, valid_to)) WHERE (status = ANY (
- index `workflow_for_customer_type_pk`: btree (uid)

### config.workflow_step

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_version_uid uuid, step_key text, code text, name text, scope text, who _text, done_when jsonb, expression_language int2, group_label text?, position int4, enabled bool, description text?, documents jsonb, when_satisfied text

- CHECK: `CHECK ((jsonb_typeof(documents) = 'array'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((scope = ANY (ARRAY['onboarding'::text, 'account'::text, 'document'::text, 'value'::text, 'form'::text])))`
- CHECK: `CHECK ((step_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK ((when_satisfied = ANY (ARRAY['skip'::text, 'run'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (workflow_version_uid, code)`
- UNIQUE: `UNIQUE (workflow_version_uid, step_key)`
- UNIQUE: `UNIQUE (workflow_version_uid, uid, scope)`
- index `workflow_step_pk`: btree (uid)
- index `workflow_step_workflow_version_code_uk`: btree (workflow_version_uid, code)
- index `workflow_step_workflow_version_step_key_uk`: btree (workflow_version_uid, step_key)
- index `workflow_step_workflow_version_uid_scope_uk`: btree (workflow_version_uid, uid, scope)

### config.workflow_step_action

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_step_uid uuid, position int4, fires_when text, action_type text, queue_uid uuid?, adapter_operation_uid uuid?, notification_template_uid uuid?, notification_audience_uid uuid?, params jsonb

- CHECK: `CHECK ((action_type = ANY (ARRAY['create_task'::text, 'call_adapter'::text, 'send_notice'::text, 'invite_user'::text, 'create_credit_application'::text, 'send_credit_package'::text, 'flag_change'::text, 'schedule_event'::text])))`
- CHECK: `CHECK (((action_type <> 'call_adapter'::text) OR (adapter_operation_uid IS NOT NULL)))`
- CHECK: `CHECK ((action_type <> 'flag_change'::text))`
- CHECK: `CHECK (((action_type <> 'send_notice'::text) OR (notification_template_uid IS NOT NULL)))`
- CHECK: `CHECK ((fires_when = ANY (ARRAY['on_start'::text, 'on_done'::text, 'on_event'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (adapter_operation_uid) REFERENCES config.adapter_operation(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (notification_audience_uid) REFERENCES config.notification_audience(uid)`
- FK: `FOREIGN KEY (notification_template_uid) REFERENCES config.notification_template(uid)`
- FK: `FOREIGN KEY (queue_uid) REFERENCES config.queue(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step(uid)`
- PK: `PRIMARY KEY (uid)`
- index `workflow_step_action_pk`: btree (uid)

### config.workflow_step_clock_event

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_step_uid uuid, fires_when text, sla_milestone_uid uuid, effect text

- CHECK: `CHECK ((effect = ANY (ARRAY['start'::text, 'pause'::text, 'stop'::text])))`
- CHECK: `CHECK ((fires_when = ANY (ARRAY['on_start'::text, 'on_done'::text, 'on_stale'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (sla_milestone_uid) REFERENCES config.sla_milestone(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (workflow_step_uid, fires_when, sla_milestone_uid)`
- index `workflow_step_clock_event_pk`: btree (uid)
- index `workflow_step_clock_event_step_when_milestone_uk`: btree (workflow_step_uid, fires_when, sla_milestone_uid)

### config.workflow_version

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_uid uuid, version_no int4, status text, approved_by uuid?, approved_at timestamptz?, published_at timestamptz?, definition_snapshot jsonb?, snapshot_sha256 bytea?

- CHECK: `CHECK (((approved_by IS NULL) OR (approved_by <> created_by)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK (((status <> ALL (ARRAY['approved'::text, 'published'::text])) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL))))`
- CHECK: `CHECK ((status = ANY (ARRAY['draft'::text, 'in_review'::text, 'approved'::text, 'published'::text, 'retired'::text])))`
- CHECK: `CHECK (((status <> 'published'::text) OR (definition_snapshot IS NOT NULL)))`
- CHECK: `CHECK (((status <> 'published'::text) OR (snapshot_sha256 IS NOT NULL)))`
- FK: `FOREIGN KEY (approved_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_uid) REFERENCES config.workflow(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (workflow_uid, version_no)`
- index `workflow_version_pk`: btree (uid)
- index `workflow_version_workflow_version_no_uk`: btree (workflow_uid, version_no)

### config.workflow_version_rule

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_version_uid uuid, rule_uid uuid, rule_version_uid uuid

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (rule_uid) REFERENCES config.rule(uid)`
- FK: `FOREIGN KEY (rule_version_uid) REFERENCES config.rule_version(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (workflow_version_uid, rule_uid)`
- index `workflow_version_rule_pk`: btree (uid)
- index `workflow_version_rule_workflow_version_rule_uk`: btree (workflow_version_uid, rule_uid)

### config.workflow_version_sla_target

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, workflow_version_uid uuid, sla_target_uid uuid

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (sla_target_uid) REFERENCES config.sla_target(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (workflow_version_uid, sla_target_uid)`
- index `workflow_version_sla_target_pk`: btree (uid)
- index `workflow_version_sla_target_workflow_version_sla_target_uk`: btree (workflow_version_uid, sla_target_uid)

## Schema `onboard` (13 tables)

### onboard.auth_group

Columns: uid uuid, group_name text, description text?, is_active bool, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?, role_type text, deactivated_at timestamptz?

- CHECK: `CHECK ((is_active = (deactivated_at IS NULL)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((role_type = ANY (ARRAY['internal'::text, 'external'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (group_name)`
- UNIQUE: `UNIQUE (uid, role_type)`
- index `auth_group_name_uk`: btree (group_name)
- index `auth_group_pk`: btree (uid)
- index `auth_group_uid_role_type_uk`: btree (uid, role_type)

### onboard.auth_group_permission

Columns: uid uuid, group_uid uuid, permission_uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?, is_active bool, deactivated_at timestamptz?

- CHECK: `CHECK ((is_active = (deactivated_at IS NULL)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (group_uid) REFERENCES onboard.auth_group(uid) ON DELETE CASCADE`
- FK: `FOREIGN KEY (permission_uid) REFERENCES onboard.auth_permission(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (group_uid, permission_uid)`
- index `auth_group_permission_pair_uk`: btree (group_uid, permission_uid)
- index `auth_group_permission_permission_idx`: btree (permission_uid)
- index `auth_group_permission_pk`: btree (uid)

### onboard.auth_permission

Columns: uid uuid, code text, description text?, is_active bool, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?, deactivated_at timestamptz?

- CHECK: `CHECK ((is_active = (deactivated_at IS NULL)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (code)`
- index `auth_permission_code_uk`: btree (code)
- index `auth_permission_pk`: btree (uid)

### onboard.inactive_user_report_item

Columns: uid uuid, job_run_uid uuid, user_uid uuid, user_status text, inactive_since timestamptz, days_inactive int4, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?

- CHECK: `CHECK ((days_inactive >= 0))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (job_run_uid) REFERENCES onboard.job_run(uid) ON DELETE CASCADE`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (user_uid) REFERENCES onboard."user"(uid) ON DELETE CASCADE`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (job_run_uid, user_uid)`
- index `inactive_user_report_item_pk`: btree (uid)
- index `inactive_user_report_item_run_user_uk`: btree (job_run_uid, user_uid)
- index `inactive_user_report_item_user_uid_idx`: btree (user_uid)

### onboard.job_run

Columns: uid uuid, job_name text, status text, started_at timestamptz, finished_at timestamptz?, error_type text?, result jsonb?, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?

- CHECK: `CHECK (((error_type IS NULL) OR (status = 'failed'::text)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((status = ANY (ARRAY['running'::text, 'succeeded'::text, 'failed'::text])))`
- CHECK: `CHECK (((status = 'running'::text) = (finished_at IS NULL)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- index `job_run_job_name_started_at_idx`: btree (job_name, started_at DESC)
- index `job_run_pk`: btree (uid)

### onboard.tenant

Columns: uid uuid, tenant_code varchar, tenant_type text, name text, status text, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((status = ANY (ARRAY['active'::text, 'disabled'::text])))`
- CHECK: `CHECK (((tenant_code)::text ~ '^[A-Z][A-Z0-9_]{1,24}$'::text))`
- CHECK: `CHECK ((tenant_type = ANY (ARRAY['internal'::text, 'external'::text])))`
- CHECK: `CHECK (((uid <> ALL (ARRAY['00000000-0000-0000-0000-000000010000'::uuid, '00000000-0000-0000-0000-000000020000'::uuid, '00000000-0000-0000-0000-000000030000'::uuid])) OR (status = 'active'::text)))`
- CHECK: `CHECK (((uid <> ALL (ARRAY['00000000-0000-0000-0000-000000010000'::uuid, '00000000-0000-0000-0000-000000020000'::uuid, '00000000-0000-0000-0000-000000030000'::uuid])) OR (tenant_type = 'internal'::text)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (tenant_code)`
- index `tenant_code_uk`: btree (tenant_code)
- index `tenant_pk`: btree (uid)

### onboard.user

Columns: uid uuid, user_type text, email text, display_name text, status text, last_login_at timestamptz?, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((user_type = ANY (ARRAY['internal'::text, 'external'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (uid, user_type)`
- index `user_email_idx`: btree (lower(email))
- index `user_external_email_idx`: btree (lower(email)) WHERE (user_type = 'external'::text)
- index `user_internal_email_idx`: btree (lower(email)) WHERE (user_type = 'internal'::text)
- index `user_pk`: btree (uid)
- index `user_uid_type_uk`: btree (uid, user_type)

### onboard.user_addon_info

Columns: uid uuid, user_uid uuid, user_type text, okta_login text, okta_status text?, okta_created_at timestamptz?, okta_activated_at timestamptz?, last_synced_at timestamptz?, sync_state text, sync_error text?, is_primary bool, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?, okta_user_id text?, invitation_bounced_at timestamptz?, invitation_bounce_event_id text?, invitation_bounce_cleared_at timestamptz?

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((sync_state = ANY (ARRAY['pending'::text, 'synced'::text, 'failed'::text])))`
- CHECK: `CHECK ((user_type = 'external'::text))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (user_uid, user_type) REFERENCES onboard."user"(uid, user_type) ON DELETE CASCADE`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (user_uid)`
- index `user_addon_info_okta_user_id_idx`: btree (okta_user_id) WHERE (okta_user_id IS NOT NULL)
- index `user_addon_info_pk`: btree (uid)
- index `user_addon_info_user_uk`: btree (user_uid)

### onboard.user_credential

Columns: uid uuid, user_uid uuid, password_hash text?, dob_hash text?, question_1 text?, answer_1_hash text?, question_2 text?, answer_2_hash text?, setup_failed_attempts int4, setup_locked_until timestamptz?, setup_last_failed_at timestamptz?, password_changed_at timestamptz, failed_attempts int4, locked_until timestamptz?, last_failed_at timestamptz?, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?

- CHECK: `CHECK ((failed_attempts >= 0))`
- CHECK: `CHECK (((password_hash IS NOT NULL) OR ((question_1 IS NOT NULL) AND (answer_1_hash IS NOT NULL) AND (question_2 IS NOT NULL) AND (answer_2_hash IS NOT NULL))))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((setup_failed_attempts >= 0))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (user_uid) REFERENCES onboard."user"(uid) ON DELETE CASCADE`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (user_uid)`
- index `user_credential_pk`: btree (uid)
- index `user_credential_user_uid_uk`: btree (user_uid)

### onboard.user_group

Columns: uid uuid, user_uid uuid, group_uid uuid, tenant_uid uuid, user_type text, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?, role_type text, is_active bool, deactivated_at timestamptz?

- CHECK: `CHECK ((is_active = (deactivated_at IS NULL)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((user_type = role_type))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (group_uid) REFERENCES onboard.auth_group(uid)`
- FK: `FOREIGN KEY (group_uid, role_type) REFERENCES onboard.auth_group(uid, role_type)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (user_uid, tenant_uid) REFERENCES onboard.user_tenant(user_uid, tenant_uid) ON DELETE CASCADE`
- FK: `FOREIGN KEY (user_uid, user_type) REFERENCES onboard."user"(uid, user_type) ON DELETE CASCADE`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (user_uid, group_uid, tenant_uid)`
- index `user_group_group_idx`: btree (group_uid)
- index `user_group_pk`: btree (uid)
- index `user_group_tenant_idx`: btree (tenant_uid)
- index `user_group_triple_uk`: btree (user_uid, group_uid, tenant_uid)

### onboard.user_okta_status_event

Columns: uid uuid, user_uid uuid, okta_event_id text, event_type text, okta_user_id text, occurred_at timestamptz, okta_status text?, status_before text, status_after text, outcome text, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?, factors_reset_at timestamptz?

- CHECK: `CHECK ((outcome = ANY (ARRAY['applied'::text, 'unchanged'::text, 'superseded'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((status_after = ANY (ARRAY['invited'::text, 'active'::text, 'disabled'::text])))`
- CHECK: `CHECK ((status_before = ANY (ARRAY['invited'::text, 'active'::text, 'disabled'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (user_uid) REFERENCES onboard."user"(uid) ON DELETE CASCADE`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (okta_event_id)`
- index `user_okta_status_event_okta_event_id_uk`: btree (okta_event_id)
- index `user_okta_status_event_okta_user_id_idx`: btree (okta_user_id)
- index `user_okta_status_event_pk`: btree (uid)
- index `user_okta_status_event_user_uid_occurred_at_idx`: btree (user_uid, occurred_at)

### onboard.user_session

Columns: uid uuid, user_uid uuid, token_hash bytea, idp_issuer text, idp_session_id text?, expires_at timestamptz, last_seen_at timestamptz, role_refreshed_at timestamptz, idp_refresh_token_enc bytea?, view_role text?, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?

- CHECK: `CHECK ((expires_at > created_at))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (user_uid) REFERENCES onboard."user"(uid) ON DELETE CASCADE`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (token_hash)`
- index `user_session_expires_at_idx`: btree (expires_at)
- index `user_session_pk`: btree (uid)
- index `user_session_token_hash_uk`: btree (token_hash)
- index `user_session_user_uid_idx`: btree (user_uid)

### onboard.user_tenant

Columns: uid uuid, user_uid uuid, tenant_uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid?, updated_by uuid?, retention_days int4?

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (user_uid) REFERENCES onboard."user"(uid) ON DELETE CASCADE`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (user_uid, tenant_uid)`
- index `user_tenant_pair_uk`: btree (user_uid, tenant_uid)
- index `user_tenant_pk`: btree (uid)
- index `user_tenant_tenant_idx`: btree (tenant_uid)

## Schema `public` (7 tables)

### public.alembic_version

Columns: version_num varchar

- PK: `PRIMARY KEY (version_num)`
- index `alembic_version_pkc`: btree (version_num)

### public.customer_addresses

Columns: id uuid, customer_id uuid, kind text, position int4, line_1 text, line_2 text?, city text, state text, zip text

- CHECK: `CHECK ((kind = ANY (ARRAY['legal'::text, 'ship_to'::text])))`
- FK: `FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE`
- PK: `PRIMARY KEY (id)`
- index `customer_addresses_pk`: btree (id)
- index `ix_customer_addresses_customer_id`: btree (customer_id)

### public.customer_contacts

Columns: id uuid, customer_id uuid, position int4, role text, first_name text, last_name text, title text?, phone text?, email text?

- FK: `FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE`
- PK: `PRIMARY KEY (id)`
- index `customer_contacts_pk`: btree (id)
- index `ix_customer_contacts_customer_id`: btree (customer_id)

### public.customer_insights

Columns: id uuid, insight_code text, customer_id uuid, position int4, type text, summary_bullets jsonb, field text?, confidence numeric, source text

- CHECK: `CHECK (((confidence >= (0)::numeric) AND (confidence <= (1)::numeric)))`
- CHECK: `CHECK ((type = ANY (ARRAY['suggestion'::text, 'warning'::text, 'info'::text])))`
- FK: `FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE`
- PK: `PRIMARY KEY (id)`
- UNIQUE: `UNIQUE (insight_code)`
- index `customer_insights_insight_code_uk`: btree (insight_code)
- index `customer_insights_pk`: btree (id)
- index `ix_customer_insights_customer_id`: btree (customer_id)

### public.customer_users

Columns: id uuid, customer_id uuid, okta_sub text?, invited_email text, role text, status text, created_at timestamptz, bound_at timestamptz?

- CHECK: `CHECK ((role = ANY (ARRAY['owner'::text, 'member'::text])))`
- CHECK: `CHECK ((status = ANY (ARRAY['invited'::text, 'active'::text, 'disabled'::text])))`
- FK: `FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE`
- PK: `PRIMARY KEY (id)`
- UNIQUE: `UNIQUE (okta_sub)`
- index `customer_users_okta_sub_uk`: btree (okta_sub)
- index `customer_users_pk`: btree (id)
- index `ix_customer_users_customer_id`: btree (customer_id)
- index `ix_customer_users_invited_email`: btree (lower(invited_email))
- index `uq_customer_users_customer_email`: btree (customer_id, lower(invited_email))

### public.customers

Columns: id uuid, customer_code text, archetype text, legal_name text, dba text?, specialty text?, tax_id text, npi text?, dea text?, gln text?, hin text?, state_license_number text?, state_license_expiry text?, website text?, estimated_annual_purchase_usd numeric?, created_at timestamptz, updated_at timestamptz

- PK: `PRIMARY KEY (id)`
- UNIQUE: `UNIQUE (customer_code)`
- index `customers_customer_code_uk`: btree (customer_code)
- index `customers_pk`: btree (id)

### public.regulatory_verifications

Columns: id uuid, verification_code text, customer_id uuid, position int4, type text, identifier text?, status text, source text?, issues jsonb, checked_at timestamptz?, details text?

- FK: `FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE`
- PK: `PRIMARY KEY (id)`
- UNIQUE: `UNIQUE (customer_id, type)`
- UNIQUE: `UNIQUE (verification_code)`
- index `regulatory_verifications_pk`: btree (id)
- index `regulatory_verifications_verification_code_uk`: btree (verification_code)
- index `uq_verifications_customer_type`: btree (customer_id, type)

## Schema `runtime` (18 tables)

### runtime.change_request

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, workflow_step_instance_uid uuid, dependency_uid uuid?, input_kind text, old_value_uid uuid?, old_document_uid uuid?, old_decision_uid uuid?, new_value_uid uuid?, new_document_uid uuid?, new_decision_uid uuid?, reason text, status text, due_at timestamptz?, decided_by text?, decided_at timestamptz?, corrective_action text?, resulting_outbox_action_uid uuid?, note text?

- CHECK: `CHECK ((input_kind = ANY (ARRAY['value'::text, 'document'::text, 'decision'::text])))`
- CHECK: `CHECK (((input_kind = 'decision'::text) = (new_decision_uid IS NOT NULL)))`
- CHECK: `CHECK (((input_kind = 'document'::text) = (new_document_uid IS NOT NULL)))`
- CHECK: `CHECK (((input_kind = 'value'::text) = (new_value_uid IS NOT NULL)))`
- CHECK: `CHECK ((num_nonnulls(old_value_uid, old_document_uid, old_decision_uid) <= 1))`
- CHECK: `CHECK (((old_decision_uid IS NULL) OR (input_kind = 'decision'::text)))`
- CHECK: `CHECK (((old_document_uid IS NULL) OR (input_kind = 'document'::text)))`
- CHECK: `CHECK (((old_value_uid IS NULL) OR (input_kind = 'value'::text)))`
- CHECK: `CHECK ((reason = ANY (ARRAY['freeze_point'::text, 'external_commitment'::text, 'expiry'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((status = ANY (ARRAY['open'::text, 'accepted'::text, 'rejected'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (dependency_uid) REFERENCES config.dependency(uid)`
- FK: `FOREIGN KEY (new_decision_uid) REFERENCES runtime.onboarding_case_decision(uid)`
- FK: `FOREIGN KEY (new_document_uid) REFERENCES runtime.onboarding_case_document(uid)`
- FK: `FOREIGN KEY (new_value_uid) REFERENCES runtime.onboarding_case_value(uid)`
- FK: `FOREIGN KEY (old_decision_uid) REFERENCES runtime.onboarding_case_decision(uid)`
- FK: `FOREIGN KEY (old_document_uid) REFERENCES runtime.onboarding_case_document(uid)`
- FK: `FOREIGN KEY (old_value_uid) REFERENCES runtime.onboarding_case_value(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (resulting_outbox_action_uid) REFERENCES runtime.outbox_action(uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid)`
- PK: `PRIMARY KEY (uid)`
- index `change_request_case`: btree (onboarding_case_uid)
- index `change_request_pk`: btree (uid)
- index `change_request_tenant`: btree (tenant_uid)

### runtime.evaluation_log

Columns: uid uuid, created_at timestamptz, created_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, event_inbox_uid uuid?, trigger_kind text, workflow_version_uid uuid, evaluated_at timestamptz, facts jsonb, step_results jsonb, actions jsonb, next_wake_up timestamptz?, duration_ms int4?

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((trigger_kind = ANY (ARRAY['event'::text, 'timer'::text, 'sweep'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (event_inbox_uid) REFERENCES runtime.event_inbox(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid)`
- PK: `PRIMARY KEY (uid)`
- index `evaluation_log_onboarding`: btree (onboarding_case_uid, evaluated_at DESC)
- index `evaluation_log_pk`: btree (uid)
- index `evaluation_log_tenant`: btree (tenant_uid)

### runtime.event_inbox

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid?, dedupe_key text, event_type text, event_definition_uid uuid?, source text, external_system text?, external_id text?, onboarding_case_uid uuid?, received_at timestamptz, status text, attempts int4, last_error text?, processed_at timestamptz?, payload jsonb?, description text?

- CHECK: `CHECK (((onboarding_case_uid IS NULL) = (tenant_uid IS NULL)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((status = ANY (ARRAY['new'::text, 'processed'::text, 'ignored'::text, 'failed'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (event_definition_uid) REFERENCES config.event_definition(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (dedupe_key)`
- index `event_inbox_case`: btree (onboarding_case_uid)
- index `event_inbox_dedupe_key_uk`: btree (dedupe_key)
- index `event_inbox_new`: btree (received_at) WHERE (status = 'new'::text)
- index `event_inbox_pk`: btree (uid)
- index `event_inbox_tenant`: btree (tenant_uid)

### runtime.exception_instance

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, workflow_step_instance_uid uuid?, exception_type_uid uuid, severity text, status text, raised_at timestamptz, resolved_at timestamptz?, resolved_by text?, note text?

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((severity = ANY (ARRAY['low'::text, 'medium'::text, 'high'::text])))`
- CHECK: `CHECK ((status = ANY (ARRAY['open'::text, 'resolved'::text])))`
- CHECK: `CHECK (((status = 'resolved'::text) = (resolved_at IS NOT NULL)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (exception_type_uid) REFERENCES config.exception_type(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid)`
- PK: `PRIMARY KEY (uid)`
- index `exception_instance_case`: btree (onboarding_case_uid)
- index `exception_instance_open`: btree (raised_at) WHERE (status = 'open'::text)
- index `exception_instance_pk`: btree (uid)
- index `exception_instance_tenant`: btree (tenant_uid)

### runtime.external_ref

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, onboarding_case_account_uid uuid?, system text, external_id text

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (system, external_id)`
- index `external_ref_pk`: btree (uid)
- index `external_ref_system_external_id_uk`: btree (system, external_id)
- index `external_ref_tenant`: btree (tenant_uid)

### runtime.onboarding_case

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, opportunity_id text, customer_type_uid uuid, status text, reason_code_uid uuid?, workflow_version_uid uuid, next_wake_up timestamptz?, started_at timestamptz, completed_at timestamptz?, parent_onboarding_case_uid uuid?, site_account_uid uuid?, owning_tenant_uid uuid, owner_user_uid uuid?, trashed_at timestamptz?, primary_user_uid uuid?

- CHECK: `CHECK ((parent_onboarding_case_uid IS DISTINCT FROM uid))`
- CHECK: `CHECK (((parent_onboarding_case_uid IS NULL) = (site_account_uid IS NULL)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((status = ANY (ARRAY['active'::text, 'on_hold'::text, 'postponed'::text, 'cancelled'::text, 'complete'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type(uid)`
- FK: `FOREIGN KEY (owner_user_uid) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (owning_tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (parent_onboarding_case_uid, site_account_uid) REFERENCES runtime.onboarding_case_account(onboarding_case_uid, uid)`
- FK: `FOREIGN KEY (parent_onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (primary_user_uid) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (reason_code_uid) REFERENCES config.reason_code(uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (opportunity_id)`
- UNIQUE: `UNIQUE (uid, tenant_uid)`
- UNIQUE: `UNIQUE (uid, workflow_version_uid)`
- index `onboarding_case_created_at_idx`: btree (created_at, uid)
- index `onboarding_case_due`: btree (next_wake_up) WHERE (next_wake_up IS NOT NULL)
- index `onboarding_case_one_per_site`: btree (site_account_uid) WHERE (site_account_uid IS NOT NULL)
- index `onboarding_case_opportunity_id_uk`: btree (opportunity_id)
- index `onboarding_case_owner_user_uid_idx`: btree (owner_user_uid)
- index `onboarding_case_owning_tenant_uid_idx`: btree (owning_tenant_uid)
- index `onboarding_case_parent`: btree (parent_onboarding_case_uid) WHERE (parent_onboarding_case_uid IS NOT NULL)
- index `onboarding_case_pk`: btree (uid)
- index `onboarding_case_primary_user_uid_idx`: btree (primary_user_uid)
- index `onboarding_case_tenant`: btree (tenant_uid)
- index `onboarding_case_uid_tenant_uid_uk`: btree (uid, tenant_uid)
- index `onboarding_case_uid_workflow_version_uk`: btree (uid, workflow_version_uid)

### runtime.onboarding_case_account

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, account_key text, name text, parent_account_uid uuid?, sap_account_number text?

- CHECK: `CHECK ((account_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK ((parent_account_uid <> uid))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, parent_account_uid) REFERENCES runtime.onboarding_case_account(onboarding_case_uid, uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (onboarding_case_uid, account_key)`
- UNIQUE: `UNIQUE (onboarding_case_uid, uid)`
- index `onboarding_case_account_onboarding_case_account_key_uk`: btree (onboarding_case_uid, account_key)
- index `onboarding_case_account_onboarding_case_uid_uk`: btree (onboarding_case_uid, uid)
- index `onboarding_case_account_one_parent_uk`: btree (onboarding_case_uid) WHERE (parent_account_uid IS NULL)
- index `onboarding_case_account_pk`: btree (uid)
- index `onboarding_case_account_tenant`: btree (tenant_uid)

### runtime.onboarding_case_decision

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, onboarding_case_account_uid uuid?, kind text, version_no int4, outcome text, details jsonb, decided_by text, decided_at timestamptz, is_current bool

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- index `onboarding_case_decision_current`: btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), kind) WHERE is_current
- index `onboarding_case_decision_pk`: btree (uid)
- index `onboarding_case_decision_tenant`: btree (tenant_uid)
- index `onboarding_case_decision_version`: btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), kind, version_no)

### runtime.onboarding_case_document

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, onboarding_case_account_uid uuid?, document_type_uid uuid, document_key text, version_no int4, file_ref text, file_size int8, content_type text, sha256 bytea, uploaded_by text, received_at timestamptz, signed_at timestamptz?, scan_status text, validation_status text, ai_result jsonb?, reviewed_by text?, reviewed_at timestamptz?, is_current bool

- CHECK: `CHECK ((document_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((scan_status = ANY (ARRAY['pending'::text, 'clean'::text, 'infected'::text])))`
- CHECK: `CHECK ((validation_status = ANY (ARRAY['pending'::text, 'passed'::text, 'discrepancy'::text, 'resolved'::text, 'rejected'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (document_type_uid) REFERENCES config.document_type(uid)`
- FK: `FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- index `onboarding_case_document_current`: btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), document_key) WHERE is_current
- index `onboarding_case_document_pk`: btree (uid)
- index `onboarding_case_document_tenant`: btree (tenant_uid)
- index `onboarding_case_document_version`: btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), document_key, version_no)

### runtime.onboarding_case_value

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, onboarding_case_account_uid uuid?, data_field_uid uuid, version_no int4, value_text text?, value_numeric numeric?, value_date date?, value_boolean bool?, value_json jsonb?, source text, source_system text?, confidence numeric?, evidence_document_uid uuid?, supersedes_uid uuid?, validation_status text, validated_at timestamptz?, validated_by text?, is_current bool

- CHECK: `CHECK (((confidence IS NULL) OR ((confidence >= (0)::numeric) AND (confidence <= (1)::numeric))))`
- CHECK: `CHECK ((num_nonnulls(value_text, value_numeric, value_date, value_boolean, value_json) = 1))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((source = ANY (ARRAY['customer'::text, 'sales'::text, 'system'::text, 'employee'::text, 'lookup'::text, 'document_ai'::text])))`
- CHECK: `CHECK ((validation_status = ANY (ARRAY['pending'::text, 'passed'::text, 'discrepancy'::text, 'resolved'::text, 'rejected'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (data_field_uid) REFERENCES config.data_field(uid)`
- FK: `FOREIGN KEY (evidence_document_uid) REFERENCES runtime.onboarding_case_document(uid)`
- FK: `FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (supersedes_uid) REFERENCES runtime.onboarding_case_value(uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- index `onboarding_case_value_current`: btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), data_field_uid) WHERE is_current
- index `onboarding_case_value_field`: btree (data_field_uid)
- index `onboarding_case_value_pk`: btree (uid)
- index `onboarding_case_value_tenant`: btree (tenant_uid)
- index `onboarding_case_value_version`: btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), data_field_uid, version_no)

### runtime.onboarding_status_history

Columns: uid uuid, created_at timestamptz, created_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, from_status text?, to_status text, reason_code_uid uuid?, changed_by text, changed_at timestamptz, note text?

- CHECK: `CHECK ((from_status = ANY (ARRAY['active'::text, 'on_hold'::text, 'postponed'::text, 'cancelled'::text, 'complete'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((to_status = ANY (ARRAY['active'::text, 'on_hold'::text, 'postponed'::text, 'cancelled'::text, 'complete'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (reason_code_uid) REFERENCES config.reason_code(uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- PK: `PRIMARY KEY (uid)`
- index `onboarding_status_history_case`: btree (onboarding_case_uid, changed_at)
- index `onboarding_status_history_pk`: btree (uid)
- index `onboarding_status_history_tenant`: btree (tenant_uid)

### runtime.outbox_action

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, workflow_step_instance_uid uuid?, action_type text, adapter_operation_uid uuid?, queue_uid uuid?, notification_template_uid uuid?, notification_audience_uid uuid?, payload jsonb, idempotency_key text, status text, retry_count int4, next_attempt_at timestamptz, claimed_at timestamptz?, claimed_by text?, last_error text?, sent_at timestamptz?

- CHECK: `CHECK ((action_type = ANY (ARRAY['create_task'::text, 'call_adapter'::text, 'send_notice'::text, 'invite_user'::text, 'create_credit_application'::text, 'send_credit_package'::text, 'flag_change'::text, 'schedule_event'::text])))`
- CHECK: `CHECK (((action_type <> 'call_adapter'::text) OR (adapter_operation_uid IS NOT NULL)))`
- CHECK: `CHECK (((action_type <> 'send_notice'::text) OR (notification_template_uid IS NOT NULL)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((status = ANY (ARRAY['pending'::text, 'processing'::text, 'sent'::text, 'done'::text, 'failed'::text, 'dead_letter'::text, 'cancelled'::text])))`
- FK: `FOREIGN KEY (adapter_operation_uid) REFERENCES config.adapter_operation(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (notification_audience_uid) REFERENCES config.notification_audience(uid)`
- FK: `FOREIGN KEY (notification_template_uid) REFERENCES config.notification_template(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (queue_uid) REFERENCES config.queue(uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (idempotency_key)`
- index `outbox_action_case`: btree (onboarding_case_uid)
- index `outbox_action_due`: btree (next_attempt_at) WHERE (status = ANY (ARRAY['pending'::text, 'failed'::text]))
- index `outbox_action_idempotency_key_uk`: btree (idempotency_key)
- index `outbox_action_pk`: btree (uid)
- index `outbox_action_tenant`: btree (tenant_uid)

### runtime.scheduled_event

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, event_type text, due_at timestamptz, dedupe_key text, data jsonb, workflow_step_instance_uid uuid?, source_kind text, source_name text?, status text, delivered_at timestamptz?, failure_reason text?, paused_remaining_seconds float8?

- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((source_kind = ANY (ARRAY['step_action'::text, 'sla_rule'::text, 'sla_clock'::text, 'task_clock'::text])))`
- CHECK: `CHECK (((source_kind = 'step_action'::text) OR (source_name IS NOT NULL)))`
- CHECK: `CHECK ((status = ANY (ARRAY['scheduled'::text, 'delivered'::text, 'cancelled'::text, 'failed'::text, 'paused'::text])))`
- CHECK: `CHECK (((status = 'delivered'::text) = (delivered_at IS NOT NULL)))`
- CHECK: `CHECK (((status = 'failed'::text) = (failure_reason IS NOT NULL)))`
- CHECK: `CHECK (((status = 'paused'::text) = (paused_remaining_seconds IS NOT NULL)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (dedupe_key)`
- index `scheduled_event_dedupe_key_uk`: btree (dedupe_key)
- index `scheduled_event_due`: btree (due_at) WHERE (status = 'scheduled'::text)
- index `scheduled_event_pk`: btree (uid)
- index `scheduled_event_tenant`: btree (tenant_uid)

### runtime.sla_clock_event

Columns: uid uuid, created_at timestamptz, created_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, sla_milestone_uid uuid, workflow_step_instance_uid uuid?, effect text, occurred_at timestamptz, idempotency_key text

- CHECK: `CHECK ((effect = ANY (ARRAY['start'::text, 'pause'::text, 'stop'::text])))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (sla_milestone_uid) REFERENCES config.sla_milestone(uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (idempotency_key)`
- index `sla_clock_event_case`: btree (onboarding_case_uid, sla_milestone_uid, occurred_at)
- index `sla_clock_event_idempotency_key_uk`: btree (idempotency_key)
- index `sla_clock_event_pk`: btree (uid)
- index `sla_clock_event_tenant`: btree (tenant_uid)

### runtime.task

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, workflow_step_instance_uid uuid?, outbox_action_uid uuid?, queue_uid uuid?, title text, context jsonb, completion_event_type text?, completion_event_status text?, completion_event_data jsonb, status text, priority int4, assigned_to uuid?, assigned_at timestamptz?, due_at timestamptz?, escalation_level int4, escalated_at timestamptz?, outcome text?, completed_by text?, completed_at timestamptz?, completion_note text?, cancelled_at timestamptz?, for_role text?, for_user_type text?, answers jsonb?, clock_name text?, for_user_uid uuid?, task_type text?, unassigned_alert_at timestamptz?, unassigned_alert_count int4, unassigned_since timestamptz?, lead_assigned bool

- CHECK: `CHECK (((assigned_at IS NULL) OR (assigned_to IS NOT NULL)))`
- CHECK: `CHECK (((completion_event_status IS NULL) OR (completion_event_status ~ '^[a-z0-9_]+$'::text)))`
- CHECK: `CHECK (((completion_event_type IS NULL) OR (completion_event_type ~ '^[a-z0-9_]+(\.[a-z0-9_]+){1,3}$'::text)))`
- CHECK: `CHECK ((escalation_level >= 0))`
- CHECK: `CHECK (((for_role IS NULL) = (for_user_type IS NULL)))`
- CHECK: `CHECK (((for_role IS NULL) OR (for_role ~ '^[a-z][a-z0-9_.]*$'::text)))`
- CHECK: `CHECK (((for_user_type IS NULL) OR (for_user_type = ANY (ARRAY['internal'::text, 'external'::text]))))`
- CHECK: `CHECK ((jsonb_typeof(completion_event_data) = 'object'::text))`
- CHECK: `CHECK ((length(btrim(title)) > 0))`
- CHECK: `CHECK (((outcome IS NULL) OR (outcome ~ '^[a-z0-9_]+$'::text)))`
- CHECK: `CHECK ((priority >= 1))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((status = ANY (ARRAY['open'::text, 'in_progress'::text, 'done'::text, 'cancelled'::text])))`
- CHECK: `CHECK (((status = 'cancelled'::text) = (cancelled_at IS NOT NULL)))`
- CHECK: `CHECK ((((status = 'done'::text) AND (completed_at IS NOT NULL) AND (completed_by IS NOT NULL) AND (outcome IS NOT NULL)) OR ((status <> 'done'::text) AND (completed_at IS NULL) AND (completed_by IS NULL) AND (outcome IS NULL))))`
- FK: `FOREIGN KEY (assigned_to) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (for_user_uid) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (outbox_action_uid) REFERENCES runtime.outbox_action(uid)`
- FK: `FOREIGN KEY (queue_uid) REFERENCES config.queue(uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid)`
- FK: `FOREIGN KEY (workflow_step_instance_uid, tenant_uid) REFERENCES runtime.workflow_step_instance(uid, tenant_uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (outbox_action_uid)`
- index `task_assigned`: btree (assigned_to) WHERE ((assigned_to IS NOT NULL) AND (status = ANY (ARRAY['open'::text, 'in_progress'::text])))
- index `task_case`: btree (onboarding_case_uid)
- index `task_for_role_open_idx`: btree (for_role) WHERE (status = ANY (ARRAY['open'::text, 'in_progress'::text]))
- index `task_for_user_uid_created_at_idx`: btree (for_user_uid, created_at DESC) WHERE (for_user_uid IS NOT NULL)
- index `task_open`: btree (for_role, priority DESC, due_at) WHERE (status = ANY (ARRAY['open'::text, 'in_progress'::text]))
- index `task_outbox_action_uid_uk`: btree (outbox_action_uid)
- index `task_pk`: btree (uid)
- index `task_tenant`: btree (tenant_uid)

### runtime.tenant_id

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, id_type text, id_value text, source text, status text, onboarding_case_uid uuid?, onboarding_case_account_uid uuid?

- CHECK: `CHECK ((id_type = ANY (ARRAY['hin'::text, 'npi'::text, 'salesforce_account'::text])))`
- CHECK: `CHECK ((length(btrim(id_value)) > 0))`
- CHECK: `CHECK (((onboarding_case_account_uid IS NULL) OR (onboarding_case_uid IS NOT NULL)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((source ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK ((status = ANY (ARRAY['unverified'::text, 'verified'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(onboarding_case_uid, uid) ON DELETE SET NULL (onboarding_case_account_uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid) ON DELETE SET NULL (onboarding_case_uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (tenant_uid, id_type, id_value)`
- index `tenant_id_account`: btree (onboarding_case_account_uid) WHERE (onboarding_case_account_uid IS NOT NULL)
- index `tenant_id_pk`: btree (uid)
- index `tenant_id_salesforce_account_uk`: btree (id_value) WHERE (id_type = 'salesforce_account'::text)
- index `tenant_id_value_uk`: btree (tenant_uid, id_type, id_value)

### runtime.workflow_step_input_record

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, workflow_step_instance_uid uuid, run_no int4, input_kind text, onboarding_case_value_uid uuid?, onboarding_case_document_uid uuid?, onboarding_case_decision_uid uuid?, is_material bool

- CHECK: `CHECK ((input_kind = ANY (ARRAY['value'::text, 'document'::text, 'decision'::text])))`
- CHECK: `CHECK (((input_kind = 'decision'::text) = (onboarding_case_decision_uid IS NOT NULL)))`
- CHECK: `CHECK (((input_kind = 'document'::text) = (onboarding_case_document_uid IS NOT NULL)))`
- CHECK: `CHECK (((input_kind = 'value'::text) = (onboarding_case_value_uid IS NOT NULL)))`
- CHECK: `CHECK ((num_nonnulls(onboarding_case_value_uid, onboarding_case_document_uid, onboarding_case_decision_uid) = 1))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (onboarding_case_decision_uid) REFERENCES runtime.onboarding_case_decision(uid)`
- FK: `FOREIGN KEY (onboarding_case_document_uid) REFERENCES runtime.onboarding_case_document(uid)`
- FK: `FOREIGN KEY (onboarding_case_value_uid) REFERENCES runtime.onboarding_case_value(uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid)`
- FK: `FOREIGN KEY (workflow_step_instance_uid, tenant_uid) REFERENCES runtime.workflow_step_instance(uid, tenant_uid)`
- PK: `PRIMARY KEY (uid)`
- index `workflow_step_input_record_instance`: btree (workflow_step_instance_uid)
- index `workflow_step_input_record_pk`: btree (uid)
- index `workflow_step_input_record_tenant`: btree (tenant_uid)

### runtime.workflow_step_instance

Columns: uid uuid, created_at timestamptz, updated_at timestamptz, created_by uuid, updated_by uuid, retention_days int4?, tenant_uid uuid, onboarding_case_uid uuid, workflow_version_uid uuid, workflow_step_uid uuid, scope text, onboarding_case_account_uid uuid?, scope_data_field_uid uuid?, scope_document_key text?, status text, run_no int4, waiting_on _text, started_at timestamptz?, done_at timestamptz?, task_ref text?, satisfied bool

- CHECK: `CHECK (((NOT satisfied) OR (status = 'done'::text)))`
- CHECK: `CHECK (((retention_days IS NULL) OR (retention_days > 0)))`
- CHECK: `CHECK ((scope = ANY (ARRAY['onboarding'::text, 'account'::text, 'document'::text, 'value'::text, 'form'::text])))`
- CHECK: `CHECK ((scope_document_key ~ '^[a-z0-9_]+$'::text))`
- CHECK: `CHECK ((((scope = 'onboarding'::text) AND (onboarding_case_account_uid IS NULL) AND (scope_data_field_uid IS NULL) AND (scope_document_key IS NULL)) OR ((scope = 'account'::text) AND (onboarding_case_account_uid IS NOT NULL) AND (`
- CHECK: `CHECK ((status = ANY (ARRAY['not_started'::text, 'started'::text, 'waiting'::text, 'done'::text, 'needs_attention'::text])))`
- FK: `FOREIGN KEY (created_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid)`
- FK: `FOREIGN KEY (onboarding_case_uid, workflow_version_uid) REFERENCES runtime.onboarding_case(uid, workflow_version_uid)`
- FK: `FOREIGN KEY (scope_data_field_uid) REFERENCES config.data_field(uid)`
- FK: `FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid)`
- FK: `FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid)`
- FK: `FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step(uid)`
- FK: `FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid)`
- FK: `FOREIGN KEY (workflow_version_uid, workflow_step_uid, scope) REFERENCES config.workflow_step(workflow_version_uid, uid, scope)`
- PK: `PRIMARY KEY (uid)`
- UNIQUE: `UNIQUE (uid, tenant_uid)`
- index `workflow_step_instance_pk`: btree (uid)
- index `workflow_step_instance_scope`: btree (onboarding_case_uid, workflow_step_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), COALESCE(scope_data_field_ui
- index `workflow_step_instance_status`: btree (onboarding_case_uid, status)
- index `workflow_step_instance_step`: btree (workflow_step_uid)
- index `workflow_step_instance_tenant`: btree (tenant_uid)
- index `workflow_step_instance_uid_tenant_uid_uk`: btree (uid, tenant_uid)

