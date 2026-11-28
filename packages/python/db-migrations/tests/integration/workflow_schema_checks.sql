-- Checks for the workflow-engine schema (migration 0010): constraints, triggers and guards.
-- Run by tests/integration/test_workflow_schema.py, statement by statement, inside one transaction that is rolled back.
-- t.ok(label, stmt) must succeed. t.bad(label, stmt, text) must be rejected, with `text` in the error. Results go to t.results.
DROP SCHEMA IF EXISTS t CASCADE;
CREATE SCHEMA t;
CREATE TABLE t.ids (name text PRIMARY KEY, uid uuid);
CREATE TABLE t.results (n serial, label text, ok boolean, detail text);

CREATE FUNCTION t.id(n text) RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT uid FROM t.ids WHERE name = n $$;
CREATE FUNCTION t.s() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT uid FROM t.ids WHERE name = 'sys' $$;
CREATE FUNCTION t.tn() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT uid FROM t.ids WHERE name = 'tn' $$;
CREATE FUNCTION t.tn2() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT uid FROM t.ids WHERE name = 'tn2' $$;

-- a statement that must succeed (stmt may RETURN a uid to remember under 'save')
CREATE FUNCTION t.ok(label text, stmt text, save text DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
DECLARE u uuid;
BEGIN
  IF save IS NULL THEN EXECUTE stmt; ELSE EXECUTE stmt INTO u; INSERT INTO t.ids VALUES (save, u); END IF;
  INSERT INTO t.results (label, ok, detail) VALUES (label, true, '');
EXCEPTION WHEN OTHERS THEN
  INSERT INTO t.results (label, ok, detail) VALUES (label, false, SQLERRM);
END $$;

-- a statement that must be rejected (optionally with a given text in the error)
CREATE FUNCTION t.bad(label text, stmt text, expect text DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  EXECUTE stmt;
  INSERT INTO t.results (label, ok, detail) VALUES (label, false, 'no error was raised');
EXCEPTION WHEN OTHERS THEN
  IF expect IS NULL OR SQLERRM ILIKE '%' || expect || '%' THEN
    INSERT INTO t.results (label, ok, detail) VALUES (label, true, left(SQLERRM, 110));
  ELSE
    INSERT INTO t.results (label, ok, detail) VALUES (label, false, 'wrong error: ' || left(SQLERRM, 150));
  END IF;
END $$;

-- users: the system user (seeded by migration 0003), an author and an approver
INSERT INTO t.ids VALUES ('sys', 'ffffffff-ffff-ffff-ffff-ffffffffffff');
WITH x AS (INSERT INTO onboard."user" (user_type, email, display_name) VALUES ('internal', 'alice@example.invalid', 'Alice') RETURNING uid) INSERT INTO t.ids SELECT 'alice', uid FROM x;
WITH x AS (INSERT INTO onboard."user" (user_type, email, display_name) VALUES ('internal', 'bob@example.invalid', 'Bob') RETURNING uid) INSERT INTO t.ids SELECT 'bob', uid FROM x;
-- two customer tenants: every runtime row carries the tenant of its onboarding
WITH x AS (INSERT INTO onboard.tenant (tenant_code, tenant_type, name) VALUES ('T_TENANT_A', 'external', 'Tenant A') RETURNING uid) INSERT INTO t.ids SELECT 'tn', uid FROM x;
WITH x AS (INSERT INTO onboard.tenant (tenant_code, tenant_type, name) VALUES ('T_TENANT_B', 'external', 'Tenant B') RETURNING uid) INSERT INTO t.ids SELECT 'tn2', uid FROM x;

-- ---------------------------------------------------------------- audit columns
SELECT t.bad('A01 created_by is required', $$ INSERT INTO config.workflow (updated_by, workflow_key, name, config_scope) VALUES (t.s(), 'x1', 'x', 'provider') $$, 'null value');
SELECT t.bad('A02 updated_by is required', $$ INSERT INTO config.workflow (created_by, workflow_key, name, config_scope) VALUES (t.s(), 'x1', 'x', 'provider') $$, 'null value');
SELECT t.bad('A03 created_by must be a real user', $$ INSERT INTO config.workflow (created_by, updated_by, workflow_key, name, config_scope) VALUES (gen_random_uuid(), t.s(), 'x1', 'x', 'provider') $$, 'foreign key');
SELECT t.bad('A04 key format is checked', $$ INSERT INTO config.workflow (created_by, updated_by, workflow_key, name, config_scope) VALUES (t.s(), t.s(), 'Bad Key', 'x', 'provider') $$, 'check');

-- ---------------------------------------------------------------- configuration seed (draft)
SELECT t.ok('B01 customer_type', $$ INSERT INTO config.customer_type (created_by, updated_by, customer_type_key, name) VALUES (t.s(), t.s(), 'infusion_services', 'Infusion services') RETURNING uid $$, 'ct');
SELECT t.ok('B02 calendar', $$ INSERT INTO config.calendar (created_by, updated_by, calendar_key, time_zone) VALUES (t.s(), t.s(), 'us_east', 'America/New_York') RETURNING uid $$, 'cal');
SELECT t.ok('B03 working period', $$ INSERT INTO config.calendar_working_period (created_by, updated_by, calendar_uid, weekday, opens, closes) VALUES (t.s(), t.s(), t.id('cal'), 1, '08:00', '17:00') RETURNING uid $$, 'wp');
SELECT t.bad('B04 closes must be after opens', $$ INSERT INTO config.calendar_working_period (created_by, updated_by, calendar_uid, weekday, opens, closes) VALUES (t.s(), t.s(), t.id('cal'), 2, '17:00', '08:00') $$, 'check');
SELECT t.bad('B05 weekday 1 to 7', $$ INSERT INTO config.calendar_working_period (created_by, updated_by, calendar_uid, weekday, opens, closes) VALUES (t.s(), t.s(), t.id('cal'), 8, '08:00', '17:00') $$, 'check');
SELECT t.ok('B06 half-day holiday', $$ INSERT INTO config.calendar_holiday (created_by, updated_by, calendar_uid, holiday_date, name, opens, closes) VALUES (t.s(), t.s(), t.id('cal'), '2026-12-24', 'Christmas Eve', '08:00', '12:00') RETURNING uid $$);
SELECT t.bad('B07 holiday opens without closes', $$ INSERT INTO config.calendar_holiday (created_by, updated_by, calendar_uid, holiday_date, name, opens) VALUES (t.s(), t.s(), t.id('cal'), '2026-12-25', 'Christmas', '08:00') $$, 'check');
SELECT t.ok('B08 sla_clock', $$ INSERT INTO config.sla_clock (created_by, updated_by, clock_key, name) VALUES (t.s(), t.s(), 'onboarding_time', 'Onboarding time') RETURNING uid $$, 'clk');
SELECT t.ok('B09 sla_milestone', $$ INSERT INTO config.sla_milestone (created_by, updated_by, milestone_key, clock_uid, name) VALUES (t.s(), t.s(), 'onboarding_started', t.id('clk'), 'Started') RETURNING uid $$, 'ms');
SELECT t.ok('B10 queue', $$ INSERT INTO config.queue (created_by, updated_by, queue_key, name, roles) VALUES (t.s(), t.s(), 'credit', 'Credit', '{credit}') RETURNING uid $$, 'q');
SELECT t.ok('B11 escalation level 1', $$ INSERT INTO config.escalation_mapping (created_by, updated_by, queue_uid, level, after_minutes, escalate_to_role) VALUES (t.s(), t.s(), t.id('q'), 1, 60, 'team_lead') RETURNING uid $$);
SELECT t.ok('B12 escalation level 2', $$ INSERT INTO config.escalation_mapping (created_by, updated_by, queue_uid, level, after_minutes, escalate_to_role) VALUES (t.s(), t.s(), t.id('q'), 2, 240, 'manager') RETURNING uid $$);
SELECT t.bad('B13 escalation level is unique per queue', $$ INSERT INTO config.escalation_mapping (created_by, updated_by, queue_uid, level, after_minutes, escalate_to_role) VALUES (t.s(), t.s(), t.id('q'), 2, 300, 'x') $$, 'unique');
SELECT t.ok('B14 data_field text', $$ INSERT INTO config.data_field (created_by, updated_by, field_key, label, data_type, writer_role) VALUES (t.s(), t.s(), 'legal_name', 'Legal name', 'text', 'integration') RETURNING uid $$, 'df_text');
SELECT t.ok('B15 data_field numeric, pii', $$ INSERT INTO config.data_field (created_by, updated_by, field_key, label, data_type, writer_role, sensitivity, is_pii) VALUES (t.s(), t.s(), 'site_count', 'Site count', 'numeric', 'integration', 'confidential', true) RETURNING uid $$, 'df_num');
SELECT t.ok('B16 data_field date', $$ INSERT INTO config.data_field (created_by, updated_by, field_key, label, data_type, writer_role) VALUES (t.s(), t.s(), 'signed_on', 'Signed on', 'date', 'integration') RETURNING uid $$, 'df_date');
SELECT t.bad('B17 data_type must be one of the listed values', $$ INSERT INTO config.data_field (created_by, updated_by, field_key, label, data_type, writer_role) VALUES (t.s(), t.s(), 'f2', 'F2', 'list', 'x') $$, 'check');
SELECT t.ok('B18 document_type', $$ INSERT INTO config.document_type (created_by, updated_by, type_key, name) VALUES (t.s(), t.s(), 'bank_letter', 'Bank letter') RETURNING uid $$, 'dt');
SELECT t.ok('B19 notification email', $$ INSERT INTO config.notification_template (created_by, updated_by, template_key, channel, body) VALUES (t.s(), t.s(), 'credit_team_notified', 'email', 'hello') RETURNING uid $$, 'nt');
SELECT t.ok('B20 same key on in_app', $$ INSERT INTO config.notification_template (created_by, updated_by, template_key, channel, body) VALUES (t.s(), t.s(), 'credit_team_notified', 'in_app', 'hello') RETURNING uid $$);
SELECT t.bad('B21 same key, channel and language', $$ INSERT INTO config.notification_template (created_by, updated_by, template_key, channel, body) VALUES (t.s(), t.s(), 'credit_team_notified', 'email', 'again') $$, 'unique');
SELECT t.bad('B22 language format', $$ INSERT INTO config.notification_template (created_by, updated_by, template_key, channel, language, body) VALUES (t.s(), t.s(), 'k3', 'email', 'EN_us', 'x') $$, 'check');
SELECT t.bad('B23 role audience needs a role', $$ INSERT INTO config.notification_audience (created_by, updated_by, audience_key, audience_kind) VALUES (t.s(), t.s(), 'a1', 'role') $$, 'check');
SELECT t.bad('B24 business hours need a calendar', $$ INSERT INTO config.sla_target (created_by, updated_by, clock_uid, config_scope, target_duration, business_hours) VALUES (t.s(), t.s(), t.id('clk'), 'provider', '10 days', true) $$, 'check');
SELECT t.bad('B25 warning before target', $$ INSERT INTO config.sla_target (created_by, updated_by, clock_uid, config_scope, target_duration, business_hours, calendar_uid, warn_after) VALUES (t.s(), t.s(), t.id('clk'), 'provider', '10 days', true, t.id('cal'), '11 days') $$, 'check');
SELECT t.ok('B26 sla_target', $$ INSERT INTO config.sla_target (created_by, updated_by, clock_uid, config_scope, customer_type_uid, target_duration, business_hours, calendar_uid, warn_after) VALUES (t.s(), t.s(), t.id('clk'), 'provider', t.id('ct'), '10 days', true, t.id('cal'), '8 days') RETURNING uid $$, 'slat');
SELECT t.ok('B27 sla_target not pinned', $$ INSERT INTO config.sla_target (created_by, updated_by, clock_uid, config_scope, target_duration, business_hours) VALUES (t.s(), t.s(), t.id('clk'), 'scs', '5 days', false) RETURNING uid $$, 'slat2');
SELECT t.ok('B28 rule', $$ INSERT INTO config.rule (created_by, updated_by, rule_key, name, kind, owner_function) VALUES (t.s(), t.s(), 'credit_requirements', 'Credit requirements', 'decision', 'credit') RETURNING uid $$, 'r1');
SELECT t.ok('B29 rule_version draft', $$ INSERT INTO config.rule_version (created_by, updated_by, rule_uid, version_no, expression) VALUES (t.s(), t.s(), t.id('r1'), 1, '{}') RETURNING uid $$, 'rv1');
SELECT t.ok('B30 rule_version 2 draft', $$ INSERT INTO config.rule_version (created_by, updated_by, rule_uid, version_no, expression) VALUES (t.s(), t.s(), t.id('r1'), 2, '{}') RETURNING uid $$, 'rv2');
SELECT t.bad('B31 rule_version approved needs approver and time', $$ UPDATE config.rule_version SET status = 'approved', updated_by = t.id('bob') WHERE uid = t.id('rv1') $$, 'check');
SELECT t.bad('B32 rule_version approver is not the author', $$ UPDATE config.rule_version SET status = 'approved', approved_by = created_by, approved_at = now() WHERE uid = t.id('rv1') $$, 'check');
SELECT t.ok('B33 rule_version approved by Bob', $$ UPDATE config.rule_version SET status = 'approved', approved_by = t.id('bob'), approved_at = now(), updated_by = t.id('bob') WHERE uid = t.id('rv1') $$);
SELECT t.bad('B34 approved rule_version cannot change', $$ UPDATE config.rule_version SET expression = '{"a":1}' WHERE uid = t.id('rv1') $$, 'approved');
SELECT t.ok('B35 draft rule_version can change', $$ UPDATE config.rule_version SET expression = '{"a":1}' WHERE uid = t.id('rv2') $$);
SELECT t.ok('B36 exception_type', $$ INSERT INTO config.exception_type (created_by, updated_by, type_key, name, default_severity) VALUES (t.s(), t.s(), 'outside_call_failed', 'Outside call failed', 'high') RETURNING uid $$, 'et');
SELECT t.ok('B37 reason_code', $$ INSERT INTO config.reason_code (created_by, updated_by, code_key, scope, name) VALUES (t.s(), t.s(), 'awaiting_hibcc', 'hold', 'Awaiting HIBCC') RETURNING uid $$, 'rc');

-- ---------------------------------------------------------------- workflow, version, steps (draft)
SELECT t.ok('C01 workflow', $$ INSERT INTO config.workflow (created_by, updated_by, workflow_key, name, config_scope) VALUES (t.s(), t.s(), 'provider_solutions', 'Provider Solutions', 'provider') RETURNING uid $$, 'wf');
SELECT t.ok('C02 version 1 (draft, by Alice)', $$ INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no) VALUES (t.id('alice'), t.id('alice'), t.id('wf'), 1) RETURNING uid $$, 'v1');
SELECT t.bad('C03 version number unique', $$ INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no) VALUES (t.s(), t.s(), t.id('wf'), 1) $$, 'unique');
SELECT t.ok('C04 step S01 onboarding', $$ INSERT INTO config.workflow_step (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when) VALUES (t.id('alice'), t.id('alice'), t.id('v1'), 'onboarding_started', 'S01', 'Onboarding started', 'onboarding', '{system}', '{}') RETURNING uid $$, 's1');
SELECT t.ok('C05 step S02 account', $$ INSERT INTO config.workflow_step (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when) VALUES (t.id('alice'), t.id('alice'), t.id('v1'), 'account_number_request', 'S02', 'Account number', 'account', '{system}', '{}') RETURNING uid $$, 's2');
SELECT t.ok('C06 step S03 document', $$ INSERT INTO config.workflow_step (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when) VALUES (t.id('alice'), t.id('alice'), t.id('v1'), 'document_validation', 'S03', 'Document validation', 'document', '{system}', '{}') RETURNING uid $$, 's3');
SELECT t.ok('C07 step S04 value', $$ INSERT INTO config.workflow_step (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when) VALUES (t.id('alice'), t.id('alice'), t.id('v1'), 'value_validation', 'S04', 'Value validation', 'value', '{system}', '{}') RETURNING uid $$, 's4');
SELECT t.bad('C08 step key format', $$ INSERT INTO config.workflow_step (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when) VALUES (t.s(), t.s(), t.id('v1'), 'Bad-Key', 'S09', 'x', 'onboarding', '{}', '{}') $$, 'check');
SELECT t.ok('C09 fact', $$ INSERT INTO config.fact_definition (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression) VALUES (t.id('alice'), t.id('alice'), t.id('v1'), 'onboarding_exists', 'Onboarding exists', 'onboarding', '{}') RETURNING uid $$, 'f1');
SELECT t.bad('C09b a fact needs a scope', $$ INSERT INTO config.fact_definition (created_by, updated_by, workflow_version_uid, fact_key, label, expression) VALUES (t.s(), t.s(), t.id('v1'), 'no_scope', 'No scope', '{}') $$, 'null value');
SELECT t.bad('C09c a fact scope must be one of the five', $$ INSERT INTO config.fact_definition (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression) VALUES (t.s(), t.s(), t.id('v1'), 'bad_scope', 'Bad scope', 'planet', '{}') $$, 'check');
SELECT t.ok('C10 dependency', $$ INSERT INTO config.dependency (created_by, updated_by, workflow_step_uid, label, condition) VALUES (t.id('alice'), t.id('alice'), t.id('s2'), 'Onboarding exists', '{}') RETURNING uid $$, 'd1');
SELECT t.ok('C11 dependency_fact', $$ INSERT INTO config.dependency_fact (created_by, updated_by, dependency_uid, fact_definition_uid) VALUES (t.id('alice'), t.id('alice'), t.id('d1'), t.id('f1')) RETURNING uid $$);
SELECT t.ok('C12 change_response', $$ INSERT INTO config.change_response (created_by, updated_by, workflow_step_uid, freezes_inputs) VALUES (t.id('alice'), t.id('alice'), t.id('s2'), true) RETURNING uid $$);
SELECT t.bad('C13 slot allows only its responses', $$ INSERT INTO config.change_response (created_by, updated_by, workflow_step_uid, response_with_person) VALUES (t.s(), t.s(), t.id('s3'), 'rerun') $$, 'check');
SELECT t.ok('C14 expiry from a value', $$ INSERT INTO config.expiry_rule (created_by, updated_by, dependency_uid, counts_from_field_uid, max_age) VALUES (t.id('alice'), t.id('alice'), t.id('d1'), t.id('df_date'), '30 days') RETURNING uid $$, 'ex1');
SELECT t.ok('C15 step action create_task', $$ INSERT INTO config.workflow_step_action (created_by, updated_by, workflow_step_uid, action_type, queue_uid) VALUES (t.id('alice'), t.id('alice'), t.id('s1'), 'create_task', t.id('q')) RETURNING uid $$);
SELECT t.ok('C16 clock event', $$ INSERT INTO config.workflow_step_clock_event (created_by, updated_by, workflow_step_uid, sla_milestone_uid, effect) VALUES (t.id('alice'), t.id('alice'), t.id('s1'), t.id('ms'), 'start') RETURNING uid $$);
SELECT t.ok('C17 version 2 draft', $$ INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no) VALUES (t.id('alice'), t.id('alice'), t.id('wf'), 2) RETURNING uid $$, 'v2');
SELECT t.ok('C18 version 3 draft', $$ INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no) VALUES (t.id('alice'), t.id('alice'), t.id('wf'), 3) RETURNING uid $$, 'v3');
SELECT t.bad('C19 approved needs approver and time', $$ UPDATE config.workflow_version SET status = 'approved' WHERE uid = t.id('v3') $$, 'check');
SELECT t.bad('C20 approver is not the author', $$ UPDATE config.workflow_version SET status = 'approved', approved_by = t.id('alice'), approved_at = now() WHERE uid = t.id('v3') $$, 'check');
SELECT t.bad('C21 published needs a hash', $$ UPDATE config.workflow_version SET status = 'published', approved_by = t.id('bob'), approved_at = now(), definition_snapshot = '{}' WHERE uid = t.id('v3') $$, 'check');

-- an expiry rule needs exactly one source
SELECT t.ok('C22 second dependency for expiry tests', $$ INSERT INTO config.dependency (created_by, updated_by, workflow_step_uid, label, condition) VALUES (t.id('alice'), t.id('alice'), t.id('s3'), 'Doc in', '{}') RETURNING uid $$, 'd2');
SELECT t.bad('C23 expiry with no source', $$ INSERT INTO config.expiry_rule (created_by, updated_by, dependency_uid, max_age) VALUES (t.s(), t.s(), t.id('d2'), '30 days') $$, 'check');
SELECT t.bad('C24 expiry with two sources', $$ INSERT INTO config.expiry_rule (created_by, updated_by, dependency_uid, counts_from_field_uid, counts_from_document_type_uid, max_age) VALUES (t.s(), t.s(), t.id('d2'), t.id('df_date'), t.id('dt'), '30 days') $$, 'check');
SELECT t.ok('C25 expiry from a document', $$ INSERT INTO config.expiry_rule (created_by, updated_by, dependency_uid, counts_from_document_type_uid, max_age) VALUES (t.id('alice'), t.id('alice'), t.id('d2'), t.id('dt'), '30 days') RETURNING uid $$);

-- ---------------------------------------------------------------- approve v1, then it is locked
SELECT t.ok('D01 v1 to in_review', $$ UPDATE config.workflow_version SET status = 'in_review', updated_by = t.id('alice') WHERE uid = t.id('v1') $$);
SELECT t.bad('D02 in review: a step cannot be added', $$ INSERT INTO config.workflow_step (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when) VALUES (t.s(), t.s(), t.id('v1'), 'late_step', 'S99', 'Late', 'onboarding', '{}', '{}') $$, 'cannot change');
SELECT t.ok('D03 v1 back to draft', $$ UPDATE config.workflow_version SET status = 'draft', updated_by = t.id('alice') WHERE uid = t.id('v1') $$);
SELECT t.ok('D04 draft: a step can be added', $$ INSERT INTO config.workflow_step (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when) VALUES (t.s(), t.s(), t.id('v1'), 'spare_step', 'S98', 'Spare', 'onboarding', '{}', '{}') RETURNING uid $$, 'spare');
SELECT t.ok('D05 draft: and deleted', $$ DELETE FROM config.workflow_step WHERE uid = t.id('spare') $$);
SELECT t.ok('D06 v1 approved by Bob', $$ UPDATE config.workflow_version SET status = 'approved', approved_by = t.id('bob'), approved_at = now(), updated_by = t.id('bob') WHERE uid = t.id('v1') $$);
SELECT t.bad('D07 approved: a step cannot change', $$ UPDATE config.workflow_step SET name = 'Renamed' WHERE uid = t.id('s1') $$, 'cannot change');
SELECT t.bad('D08 approved: a dependency cannot be added', $$ INSERT INTO config.dependency (created_by, updated_by, workflow_step_uid, label, condition) VALUES (t.s(), t.s(), t.id('s1'), 'x', '{}') $$, 'cannot change');
SELECT t.bad('D09 approved: a fact cannot change', $$ UPDATE config.fact_definition SET label = 'x' WHERE uid = t.id('f1') $$, 'cannot change');
SELECT t.bad('D10 approved: an expiry rule cannot be deleted', $$ DELETE FROM config.expiry_rule WHERE uid = t.id('ex1') $$, 'cannot change');
SELECT t.ok('D11 approved: rule pin allowed', $$ INSERT INTO config.workflow_version_rule (created_by, updated_by, workflow_version_uid, rule_uid, rule_version_uid) VALUES (t.s(), t.s(), t.id('v1'), t.id('r1'), t.id('rv1')) RETURNING uid $$);
SELECT t.ok('D12 approved: sla pin allowed', $$ INSERT INTO config.workflow_version_sla_target (created_by, updated_by, workflow_version_uid, sla_target_uid) VALUES (t.s(), t.s(), t.id('v1'), t.id('slat')) RETURNING uid $$);
SELECT t.bad('D13 a pinned sla_target cannot change', $$ UPDATE config.sla_target SET target_duration = '12 days' WHERE uid = t.id('slat') $$, 'pinned');
SELECT t.bad('D14 a pinned sla_target cannot be deleted', $$ DELETE FROM config.sla_target WHERE uid = t.id('slat') $$, 'pinned');
SELECT t.ok('D15 an unpinned sla_target can change', $$ UPDATE config.sla_target SET target_duration = '6 days' WHERE uid = t.id('slat2') $$);
SELECT t.bad('D16 only a draft version can be deleted', $$ DELETE FROM config.workflow_version WHERE uid = t.id('v1') $$, 'draft');
SELECT t.ok('D17 publish v1', $$ UPDATE config.workflow_version SET status = 'published', published_at = now(), definition_snapshot = '{"steps": 4}', snapshot_sha256 = decode(repeat('ab', 32), 'hex'), updated_by = t.id('bob') WHERE uid = t.id('v1') $$);
SELECT t.bad('D18 published: snapshot cannot change', $$ UPDATE config.workflow_version SET definition_snapshot = '{"steps": 5}' WHERE uid = t.id('v1') $$, 'cannot be changed');
SELECT t.bad('D19 published: hash cannot change', $$ UPDATE config.workflow_version SET snapshot_sha256 = decode(repeat('cd', 32), 'hex') WHERE uid = t.id('v1') $$, 'cannot be changed');
SELECT t.bad('D20 published cannot go back to approved', $$ UPDATE config.workflow_version SET status = 'approved' WHERE uid = t.id('v1') $$, 'retired');
SELECT t.bad('D21 published: a step cannot change', $$ UPDATE config.workflow_step SET name = 'Renamed' WHERE uid = t.id('s1') $$, 'cannot change');
SELECT t.bad('D22 published: no more pins', $$ INSERT INTO config.workflow_version_rule (created_by, updated_by, workflow_version_uid, rule_uid, rule_version_uid) VALUES (t.s(), t.s(), t.id('v1'), t.id('r1'), t.id('rv2')) $$, 'cannot change');
SELECT t.ok('D23 current version pointer', $$ INSERT INTO config.workflow_current_version (created_by, updated_by, workflow_uid, workflow_version_uid) VALUES (t.s(), t.s(), t.id('wf'), t.id('v1')) RETURNING uid $$);

-- ---------------------------------------------------------------- which workflow a customer type gets
SELECT t.ok('E01 mapping, approved', $$ INSERT INTO config.workflow_for_customer_type (created_by, updated_by, config_scope, customer_type_uid, workflow_uid, valid_from, status, approved_by, approved_at) VALUES (t.id('alice'), t.id('alice'), 'provider', t.id('ct'), t.id('wf'), '2026-01-01', 'approved', t.id('bob'), now()) RETURNING uid $$);
SELECT t.bad('E02 an overlapping approved mapping', $$ INSERT INTO config.workflow_for_customer_type (created_by, updated_by, config_scope, customer_type_uid, workflow_uid, valid_from, status, approved_by, approved_at) VALUES (t.id('alice'), t.id('alice'), 'provider', t.id('ct'), t.id('wf'), '2026-06-01', 'approved', t.id('bob'), now()) $$, 'conflicting key');
SELECT t.ok('E03 a draft may overlap', $$ INSERT INTO config.workflow_for_customer_type (created_by, updated_by, config_scope, customer_type_uid, workflow_uid, valid_from) VALUES (t.s(), t.s(), 'provider', t.id('ct'), t.id('wf'), '2026-06-01') RETURNING uid $$);
SELECT t.ok('E04 any customer type, same scope', $$ INSERT INTO config.workflow_for_customer_type (created_by, updated_by, config_scope, workflow_uid, valid_from, status, approved_by, approved_at) VALUES (t.id('alice'), t.id('alice'), 'provider', t.id('wf'), '2026-01-01', 'approved', t.id('bob'), now()) RETURNING uid $$);
SELECT t.ok('E05 earlier period does not overlap', $$ INSERT INTO config.workflow_for_customer_type (created_by, updated_by, config_scope, customer_type_uid, workflow_uid, valid_from, valid_to, status, approved_by, approved_at) VALUES (t.id('alice'), t.id('alice'), 'provider', t.id('ct'), t.id('wf'), '2025-01-01', '2025-12-31', 'approved', t.id('bob'), now()) RETURNING uid $$);
SELECT t.bad('E06 approved mapping needs an approver', $$ INSERT INTO config.workflow_for_customer_type (created_by, updated_by, config_scope, workflow_uid, valid_from, status) VALUES (t.s(), t.s(), 'scs', t.id('wf'), '2026-01-01', 'approved') $$, 'check');

-- ---------------------------------------------------------------- runtime: case, accounts
SELECT t.ok('F01 onboarding case', $$ INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid) VALUES (t.s(), t.s(), t.tn(), '006-4411', t.id('ct'), t.id('v1')) RETURNING uid $$, 'c1');
SELECT t.ok('F02 second case', $$ INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid) VALUES (t.s(), t.s(), t.tn(), '006-9999', t.id('ct'), t.id('v1')) RETURNING uid $$, 'c2');
SELECT t.bad('F03 one onboarding per opportunity', $$ INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid) VALUES (t.s(), t.s(), t.tn(), '006-4411', t.id('ct'), t.id('v1')) $$, 'unique');
SELECT t.bad('F04 the pinned version cannot change', $$ UPDATE runtime.onboarding_case SET workflow_version_uid = t.id('v2') WHERE uid = t.id('c1') $$, 'pinned');
SELECT t.ok('F05 postponed status', $$ UPDATE runtime.onboarding_case SET status = 'postponed', updated_by = t.s() WHERE uid = t.id('c2') $$);
SELECT t.ok('F06 status history row', $$ INSERT INTO runtime.onboarding_status_history (created_by, tenant_uid, onboarding_case_uid, from_status, to_status, reason_code_uid, changed_by) VALUES (t.s(), t.tn(), t.id('c2'), 'active', 'postponed', t.id('rc'), 'bob') RETURNING uid $$, 'sh1');
SELECT t.bad('F07 status history is append-only', $$ UPDATE runtime.onboarding_status_history SET note = 'x' WHERE uid = t.id('sh1') $$, 'append-only');
SELECT t.ok('F08 account site_1', $$ INSERT INTO runtime.onboarding_case_account (created_by, updated_by, tenant_uid, onboarding_case_uid, account_key, name) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'site_1', 'Site 1') RETURNING uid $$, 'a1');
SELECT t.ok('F09 account site_2', $$ INSERT INTO runtime.onboarding_case_account (created_by, updated_by, tenant_uid, onboarding_case_uid, account_key, name) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'site_2', 'Site 2') RETURNING uid $$, 'a2');
SELECT t.ok('F10 account in the other case', $$ INSERT INTO runtime.onboarding_case_account (created_by, updated_by, tenant_uid, onboarding_case_uid, account_key, name) VALUES (t.s(), t.s(), t.tn(), t.id('c2'), 'site_x', 'Site X') RETURNING uid $$, 'ax');
SELECT t.ok('F11 child with a parent in the same case', $$ INSERT INTO runtime.onboarding_case_account (created_by, updated_by, tenant_uid, onboarding_case_uid, account_key, name, parent_account_uid) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'child', 'Child', t.id('a1')) RETURNING uid $$);
SELECT t.bad('F12 parent in another case', $$ INSERT INTO runtime.onboarding_case_account (created_by, updated_by, tenant_uid, onboarding_case_uid, account_key, name, parent_account_uid) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'orphan', 'Orphan', t.id('ax')) $$, 'foreign key');
SELECT t.bad('F13 an account is not its own parent', $$ UPDATE runtime.onboarding_case_account SET parent_account_uid = uid WHERE uid = t.id('a2') $$, 'check');
SELECT t.ok('F14 external_ref', $$ INSERT INTO runtime.external_ref (created_by, updated_by, tenant_uid, onboarding_case_uid, system, external_id) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'docusign', 'env-8812') RETURNING uid $$);
SELECT t.bad('F15 an outside id belongs to one onboarding', $$ INSERT INTO runtime.external_ref (created_by, updated_by, tenant_uid, onboarding_case_uid, system, external_id) VALUES (t.s(), t.s(), t.tn(), t.id('c2'), 'docusign', 'env-8812') $$, 'unique');

-- ---------------------------------------------------------------- runtime: step instances
SELECT t.ok('G01 instance S01 onboarding', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('v1'), t.id('s1'), 'onboarding') RETURNING uid $$, 'i1');
SELECT t.bad('G02 one instance per scope', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('v1'), t.id('s1'), 'onboarding') $$, 'unique');
SELECT t.ok('G03 instance S02 for site_1', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope, onboarding_case_account_uid) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('v1'), t.id('s2'), 'account', t.id('a1')) RETURNING uid $$, 'i2');
SELECT t.ok('G04 instance S02 for site_2', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope, onboarding_case_account_uid) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('v1'), t.id('s2'), 'account', t.id('a2')) RETURNING uid $$);
SELECT t.bad('G05 account step needs an account', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope) VALUES (t.s(), t.s(), t.tn(), t.id('c2'), t.id('v1'), t.id('s2'), 'account') $$, 'check');
SELECT t.bad('G06 scope must equal the step scope', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope) VALUES (t.s(), t.s(), t.tn(), t.id('c2'), t.id('v1'), t.id('s2'), 'onboarding') $$, 'foreign key');
SELECT t.bad('G07 version must be the onboarding version', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope) VALUES (t.s(), t.s(), t.tn(), t.id('c2'), t.id('v2'), t.id('s1'), 'onboarding') $$, 'foreign key');
SELECT t.ok('G08 document step with a key', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope, scope_document_key) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('v1'), t.id('s3'), 'document', 'bank_letter') RETURNING uid $$);
SELECT t.bad('G09 document step needs a key', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope) VALUES (t.s(), t.s(), t.tn(), t.id('c2'), t.id('v1'), t.id('s3'), 'document') $$, 'check');
SELECT t.ok('G10 value step with a field', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope, scope_data_field_uid) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('v1'), t.id('s4'), 'value', t.id('df_text')) RETURNING uid $$);
SELECT t.bad('G11 value step cannot carry a document key', $$ INSERT INTO runtime.workflow_step_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, scope, scope_data_field_uid, scope_document_key) VALUES (t.s(), t.s(), t.tn(), t.id('c2'), t.id('v1'), t.id('s4'), 'value', t.id('df_text'), 'x') $$, 'check');
SELECT t.ok('G12 a restart is a counter', $$ UPDATE runtime.workflow_step_instance SET run_no = run_no + 1, updated_by = t.s() WHERE uid = t.id('i1') $$);

-- ---------------------------------------------------------------- runtime: values
SELECT t.ok('H01 text value', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, source, value_text) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('df_text'), 1, 'customer', 'Patel Ophthalmology') RETURNING uid $$, 'val1');
SELECT t.bad('H02 only one current version', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, source, value_text) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('df_text'), 2, 'lookup', 'Patel Ophth.') $$, 'unique');
SELECT t.ok('H03 a lookup version, not current', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, source, source_system, confidence, validation_status, is_current, supersedes_uid, value_text) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('df_text'), 2, 'lookup', 'lexisnexis', 0.912, 'discrepancy', false, t.id('val1'), 'Patel Ophth.') RETURNING uid $$);
SELECT t.bad('H04 two typed values in one row', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, source, value_text, value_numeric) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('df_num'), 1, 'customer', 'x', 3) $$, 'check');
SELECT t.bad('H05 no value at all', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, source) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('df_num'), 1, 'customer') $$);
SELECT t.bad('H06 a text value in a numeric field', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, source, value_text) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('df_num'), 1, 'customer', 'three') $$, 'data type');
SELECT t.ok('H07 numeric value', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, source, value_numeric) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('df_num'), 1, 'customer', 3) RETURNING uid $$, 'val2');
SELECT t.ok('H08 date value', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, source, value_date) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('df_date'), 1, 'system', '2026-11-20') RETURNING uid $$);
SELECT t.bad('H09 confidence from 0 to 1', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, source, confidence, value_date, is_current) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('df_date'), 2, 'document_ai', 1.5, '2026-11-21', false) $$, 'check');
SELECT t.bad('H10 source must be one of the listed values', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, source, value_date, is_current) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('df_date'), 3, 'a friend', '2026-11-21', false) $$, 'check');

-- ---------------------------------------------------------------- runtime: documents and decisions
SELECT t.ok('J01 document, no account', $$ INSERT INTO runtime.onboarding_case_document (created_by, updated_by, tenant_uid, onboarding_case_uid, document_type_uid, document_key, version_no, file_ref, file_size, content_type, sha256, uploaded_by) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('dt'), 'bank_letter', 1, 'blob://1', 1024, 'application/pdf', decode(repeat('ab', 32), 'hex'), 'customer') RETURNING uid $$, 'doc1');
SELECT t.ok('J02 same key for an account', $$ INSERT INTO runtime.onboarding_case_document (created_by, updated_by, tenant_uid, onboarding_case_uid, onboarding_case_account_uid, document_type_uid, document_key, version_no, file_ref, file_size, content_type, sha256, uploaded_by, signed_at) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('a1'), t.id('dt'), 'bank_letter', 1, 'blob://2', 2048, 'application/pdf', decode(repeat('cd', 32), 'hex'), 'customer', now()) RETURNING uid $$, 'doc2');
SELECT t.bad('J03 one current document per account and key', $$ INSERT INTO runtime.onboarding_case_document (created_by, updated_by, tenant_uid, onboarding_case_uid, onboarding_case_account_uid, document_type_uid, document_key, version_no, file_ref, file_size, content_type, sha256, uploaded_by) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('a1'), t.id('dt'), 'bank_letter', 2, 'blob://3', 10, 'application/pdf', decode(repeat('ef', 32), 'hex'), 'customer') $$, 'unique');
SELECT t.bad('J04 version number unique per account', $$ INSERT INTO runtime.onboarding_case_document (created_by, updated_by, tenant_uid, onboarding_case_uid, onboarding_case_account_uid, document_type_uid, document_key, version_no, file_ref, file_size, content_type, sha256, uploaded_by, is_current) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('a1'), t.id('dt'), 'bank_letter', 1, 'blob://4', 10, 'application/pdf', decode(repeat('ef', 32), 'hex'), 'customer', false) $$, 'unique');
SELECT t.ok('J05 decision for site_1', $$ INSERT INTO runtime.onboarding_case_decision (created_by, updated_by, tenant_uid, onboarding_case_uid, onboarding_case_account_uid, kind, version_no, outcome, decided_by) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('a1'), 'gpo_enrollment', 1, 'approved', 'bob') RETURNING uid $$, 'dec1');
SELECT t.ok('J06 same decision for site_2', $$ INSERT INTO runtime.onboarding_case_decision (created_by, updated_by, tenant_uid, onboarding_case_uid, onboarding_case_account_uid, kind, version_no, outcome, decided_by) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('a2'), 'gpo_enrollment', 1, 'approved', 'bob') RETURNING uid $$);
SELECT t.bad('J07 one current decision per account and kind', $$ INSERT INTO runtime.onboarding_case_decision (created_by, updated_by, tenant_uid, onboarding_case_uid, onboarding_case_account_uid, kind, version_no, outcome, decided_by) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('a1'), 'gpo_enrollment', 2, 'denied', 'bob') $$, 'unique');
SELECT t.ok('J08 case-wide decision', $$ INSERT INTO runtime.onboarding_case_decision (created_by, updated_by, tenant_uid, onboarding_case_uid, kind, version_no, outcome, decided_by) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'credit_decision', 1, 'approved', 'bob') RETURNING uid $$);
SELECT t.bad('J09 one current case-wide decision', $$ INSERT INTO runtime.onboarding_case_decision (created_by, updated_by, tenant_uid, onboarding_case_uid, kind, version_no, outcome, decided_by) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'credit_decision', 2, 'denied', 'bob') $$, 'unique');

-- ---------------------------------------------------------------- runtime: the tenant of every row
SELECT t.bad('T01 a case needs a tenant', $$ INSERT INTO runtime.onboarding_case (created_by, updated_by, opportunity_id, customer_type_uid, workflow_version_uid) VALUES (t.s(), t.s(), '006-T01', t.id('ct'), t.id('v1')) $$, 'null value');
SELECT t.bad('T02 the tenant must exist', $$ INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid) VALUES (t.s(), t.s(), gen_random_uuid(), '006-T02', t.id('ct'), t.id('v1')) $$, 'foreign key');
SELECT t.ok('T03 a case of another tenant', $$ INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid) VALUES (t.s(), t.s(), t.tn2(), '006-T03', t.id('ct'), t.id('v1')) RETURNING uid $$, 'c3');
SELECT t.ok('T04 a child with the tenant of its case', $$ INSERT INTO runtime.onboarding_case_account (created_by, updated_by, tenant_uid, onboarding_case_uid, account_key, name) VALUES (t.s(), t.s(), t.tn2(), t.id('c3'), 'site_1', 'Site 1') RETURNING uid $$);
SELECT t.bad('T05 a child cannot carry another tenant than its case', $$ INSERT INTO runtime.onboarding_case_account (created_by, updated_by, tenant_uid, onboarding_case_uid, account_key, name) VALUES (t.s(), t.s(), t.tn2(), t.id('c1'), 'site_t5', 'Site T5') $$, 'foreign key');
SELECT t.bad('T06 a value cannot carry another tenant than its case', $$ INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, onboarding_case_uid, data_field_uid, version_no, value_text, source, is_current) VALUES (t.s(), t.s(), t.tn2(), t.id('c1'), t.id('df_text'), 9, 'x', 'customer', false) $$, 'foreign key');
SELECT t.bad('T07 an outbox action cannot carry another tenant than its case', $$ INSERT INTO runtime.outbox_action (created_by, updated_by, tenant_uid, onboarding_case_uid, action_type, queue_uid, idempotency_key) VALUES (t.s(), t.s(), t.tn2(), t.id('c1'), 'create_task', t.id('q'), 'T07') $$, 'foreign key');
SELECT t.bad('T08 an input record cannot carry another tenant than its step instance', $$ INSERT INTO runtime.workflow_step_input_record (created_by, updated_by, tenant_uid, workflow_step_instance_uid, input_kind, onboarding_case_value_uid, is_material) VALUES (t.s(), t.s(), t.tn2(), t.id('i1'), 'value', t.id('val1'), true) $$, 'foreign key');
SELECT t.bad('T09 the tenant of a case with rows cannot change', $$ UPDATE runtime.onboarding_case SET tenant_uid = t.tn2() WHERE uid = t.id('c1') $$, 'foreign key');
SELECT t.ok('T10 an inbox event not matched to an onboarding has no tenant', $$ INSERT INTO runtime.event_inbox (created_by, updated_by, dedupe_key, event_type, source) VALUES (t.s(), t.s(), 'unmatched:T10', 'portal.value.changed', 'portal') RETURNING uid $$);
SELECT t.ok('T11 an inbox event matched to an onboarding has its tenant', $$ INSERT INTO runtime.event_inbox (created_by, updated_by, tenant_uid, onboarding_case_uid, dedupe_key, event_type, source) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'matched:T11', 'portal.value.changed', 'portal') RETURNING uid $$);
SELECT t.bad('T12 a matched inbox event needs its tenant', $$ INSERT INTO runtime.event_inbox (created_by, updated_by, onboarding_case_uid, dedupe_key, event_type, source) VALUES (t.s(), t.s(), t.id('c1'), 'matched:T12', 'portal.value.changed', 'portal') $$, 'check');
SELECT t.bad('T13 an inbox event with a tenant needs its onboarding', $$ INSERT INTO runtime.event_inbox (created_by, updated_by, tenant_uid, dedupe_key, event_type, source) VALUES (t.s(), t.s(), t.tn(), 'tenant-only:T13', 'portal.value.changed', 'portal') $$, 'check');
SELECT t.bad('T14 a matched inbox event cannot carry another tenant than its case', $$ INSERT INTO runtime.event_inbox (created_by, updated_by, tenant_uid, onboarding_case_uid, dedupe_key, event_type, source) VALUES (t.s(), t.s(), t.tn2(), t.id('c1'), 'matched:T14', 'portal.value.changed', 'portal') $$, 'foreign key');

-- ---------------------------------------------------------------- runtime: input records, inbox, outbox, change request
SELECT t.ok('K01 input record from a value', $$ INSERT INTO runtime.workflow_step_input_record (created_by, updated_by, tenant_uid, workflow_step_instance_uid, input_kind, onboarding_case_value_uid, is_material) VALUES (t.s(), t.s(), t.tn(), t.id('i1'), 'value', t.id('val1'), true) RETURNING uid $$);
SELECT t.ok('K02 input record for the next run', $$ INSERT INTO runtime.workflow_step_input_record (created_by, updated_by, tenant_uid, workflow_step_instance_uid, run_no, input_kind, onboarding_case_document_uid, is_material) VALUES (t.s(), t.s(), t.tn(), t.id('i1'), 2, 'document', t.id('doc1'), false) RETURNING uid $$);
SELECT t.bad('K03 input kind must match the column', $$ INSERT INTO runtime.workflow_step_input_record (created_by, updated_by, tenant_uid, workflow_step_instance_uid, input_kind, onboarding_case_document_uid, is_material) VALUES (t.s(), t.s(), t.tn(), t.id('i1'), 'value', t.id('doc1'), true) $$, 'check');
SELECT t.ok('K04 inbox event', $$ INSERT INTO runtime.event_inbox (created_by, updated_by, dedupe_key, event_type, source) VALUES (t.s(), t.s(), 'docusign:env-8812:completed', 'docusign.envelope', 'docusign') RETURNING uid $$, 'ib1');
SELECT t.bad('K05 a repeat event is rejected', $$ INSERT INTO runtime.event_inbox (created_by, updated_by, dedupe_key, event_type, source) VALUES (t.s(), t.s(), 'docusign:env-8812:completed', 'docusign.envelope', 'docusign') $$, 'unique');
SELECT t.ok('K06 inbox failed after attempts', $$ UPDATE runtime.event_inbox SET status = 'failed', attempts = 5, last_error = 'adapter timeout', updated_by = t.s() WHERE uid = t.id('ib1') $$);
SELECT t.ok('K07 outbox create_task', $$ INSERT INTO runtime.outbox_action (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, action_type, queue_uid, idempotency_key) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('i1'), 'create_task', t.id('q'), 'S01:v1') RETURNING uid $$, 'ob1');
SELECT t.bad('K08 create_task needs a queue', $$ INSERT INTO runtime.outbox_action (created_by, updated_by, tenant_uid, onboarding_case_uid, action_type, idempotency_key) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'create_task', 'S01:v2') $$, 'check');
SELECT t.bad('K09 send_notice needs a template', $$ INSERT INTO runtime.outbox_action (created_by, updated_by, tenant_uid, onboarding_case_uid, action_type, idempotency_key) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'send_notice', 'S01:v3') $$, 'check');
SELECT t.bad('K10 call_adapter needs an operation', $$ INSERT INTO runtime.outbox_action (created_by, updated_by, tenant_uid, onboarding_case_uid, action_type, idempotency_key) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'call_adapter', 'S01:v4') $$, 'check');
SELECT t.ok('K11 outbox send_notice', $$ INSERT INTO runtime.outbox_action (created_by, updated_by, tenant_uid, onboarding_case_uid, action_type, notification_template_uid, idempotency_key) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'send_notice', t.id('nt'), 'reminder:14d') RETURNING uid $$);
SELECT t.bad('K12 the same action is not queued twice', $$ INSERT INTO runtime.outbox_action (created_by, updated_by, tenant_uid, onboarding_case_uid, action_type, queue_uid, idempotency_key) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'create_task', t.id('q'), 'S01:v1') $$, 'unique');
SELECT t.ok('K13 an executor takes a row', $$ UPDATE runtime.outbox_action SET status = 'processing', claimed_at = now(), claimed_by = 'executor-1', updated_by = t.s() WHERE uid = t.id('ob1') $$);
SELECT t.ok('K14 change request for a value', $$ INSERT INTO runtime.change_request (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, input_kind, old_value_uid, new_value_uid, reason, assigned_queue_uid, due_at, resulting_outbox_action_uid) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('i1'), 'value', t.id('val1'), t.id('val2'), 'freeze_point', t.id('q'), now() + interval '2 days', t.id('ob1')) RETURNING uid $$);
SELECT t.bad('K15 new row must match the kind', $$ INSERT INTO runtime.change_request (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, input_kind, new_value_uid, reason) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('i1'), 'document', t.id('val1'), 'freeze_point') $$, 'check');
SELECT t.bad('K16 old row must match the kind', $$ INSERT INTO runtime.change_request (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, input_kind, old_document_uid, new_value_uid, reason) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('i1'), 'value', t.id('doc1'), t.id('val1'), 'freeze_point') $$, 'check');
-- tasks (runtime.task): a work item in a queue, completed by a person
SELECT t.ok('P01 a task for a queue', $$ INSERT INTO runtime.task (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, outbox_action_uid, queue_uid, title, context, completion_event_type) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('i1'), t.id('ob1'), t.id('q'), 'Approve the primary contact', '{"Tenant": "x"}', 'command_center.contact.decided') RETURNING uid $$, 'tk1');
SELECT t.bad('P02 an outbox action makes one task', $$ INSERT INTO runtime.task (created_by, updated_by, tenant_uid, onboarding_case_uid, outbox_action_uid, queue_uid, title) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('ob1'), t.id('q'), 'Again') $$, 'unique');
SELECT t.bad('P03 a task cannot carry another tenant than its case', $$ INSERT INTO runtime.task (created_by, updated_by, tenant_uid, onboarding_case_uid, queue_uid, title) VALUES (t.s(), t.s(), t.tn2(), t.id('c1'), t.id('q'), 'Wrong tenant') $$, 'foreign key');
SELECT t.bad('P04 a task cannot carry another tenant than its step instance', $$ INSERT INTO runtime.task (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, queue_uid, title) VALUES (t.s(), t.s(), t.tn2(), t.id('c1'), t.id('i1'), t.id('q'), 'x') $$, 'foreign key');
SELECT t.bad('P05 a task needs a queue', $$ INSERT INTO runtime.task (created_by, updated_by, tenant_uid, onboarding_case_uid, title) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), 'No queue') $$, 'null');
SELECT t.bad('P06 a task needs a title', $$ INSERT INTO runtime.task (created_by, updated_by, tenant_uid, onboarding_case_uid, queue_uid, title) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('q'), '  ') $$, 'check');
SELECT t.bad('P07 a status that is not one of the four', $$ UPDATE runtime.task SET status = 'finished', updated_by = t.s() WHERE uid = t.id('tk1') $$, 'check');
SELECT t.bad('P08 a done task needs who, when and the outcome', $$ UPDATE runtime.task SET status = 'done', updated_by = t.s() WHERE uid = t.id('tk1') $$, 'check');
SELECT t.bad('P09 an outcome without a done task', $$ UPDATE runtime.task SET outcome = 'approved', updated_by = t.s() WHERE uid = t.id('tk1') $$, 'check');
SELECT t.ok('P10 a person takes the task', $$ UPDATE runtime.task SET status = 'in_progress', assigned_to = t.id('alice'), assigned_at = now(), updated_by = t.s() WHERE uid = t.id('tk1') $$);
SELECT t.bad('P11 assigned_at needs an assignee', $$ UPDATE runtime.task SET assigned_to = NULL, updated_by = t.s() WHERE uid = t.id('tk1') $$, 'check');
SELECT t.ok('P12 the task is done with an outcome', $$ UPDATE runtime.task SET status = 'done', outcome = 'approved', completed_by = 'a.shah', completed_at = now(), updated_by = t.s() WHERE uid = t.id('tk1') $$);
SELECT t.bad('P13 a cancelled task needs its time', $$ INSERT INTO runtime.task (created_by, updated_by, tenant_uid, onboarding_case_uid, queue_uid, title, status) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('q'), 'x', 'cancelled') $$, 'check');
SELECT t.bad('P14 an outcome is a key', $$ INSERT INTO runtime.task (created_by, updated_by, tenant_uid, onboarding_case_uid, queue_uid, title, status, outcome, completed_by, completed_at) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('q'), 'x', 'done', 'Approved!', 'a', now()) $$, 'check');
SELECT t.bad('P15 a completion event is an event type', $$ INSERT INTO runtime.task (created_by, updated_by, tenant_uid, onboarding_case_uid, queue_uid, title, completion_event_type) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('q'), 'x', 'Not An Event') $$, 'check');
-- tenant identifiers (runtime.tenant_id): a number the customer is known by, with a type and a value
SELECT t.ok('Q01 a tenant has a HIN', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source, onboarding_case_uid) VALUES (t.s(), t.s(), t.tn(), 'hin', 'HIN0001', 'hibcc', t.id('c1')) RETURNING uid $$, 'tid1');
SELECT t.bad('Q02 the same identifier is not recorded twice', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source) VALUES (t.s(), t.s(), t.tn(), 'hin', 'HIN0001', 'hibcc') $$, 'unique');
SELECT t.ok('Q03 a tenant may have more than one of a type', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source) VALUES (t.s(), t.s(), t.tn(), 'hin', 'HIN0002', 'hibcc') RETURNING uid $$);
SELECT t.bad('Q04 a type that is not in the list', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source) VALUES (t.s(), t.s(), t.tn(), 'duns', '123', 'hibcc') $$, 'check');
SELECT t.bad('Q05 a value cannot be empty', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source) VALUES (t.s(), t.s(), t.tn(), 'hin', '  ', 'hibcc') $$, 'check');
SELECT t.bad('Q06 a source is a key', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source) VALUES (t.s(), t.s(), t.tn(), 'hin', 'HIN0003', 'The Source') $$, 'check');
SELECT t.bad('Q07 the onboarding that learned it belongs to the same tenant', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source, onboarding_case_uid) VALUES (t.s(), t.s(), t.tn2(), 'hin', 'HIN0004', 'hibcc', t.id('c1')) $$, 'foreign key');
SELECT t.ok('Q08 an identifier needs no onboarding', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source) VALUES (t.s(), t.s(), t.tn2(), 'hin', 'HIN0001', 'customer') RETURNING uid $$);
SELECT t.ok('Q09 a throwaway onboarding learns a HIN', $$ INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid) VALUES (t.s(), t.s(), t.tn(), '006-throwaway-q09', t.id('ct'), t.id('v1')) RETURNING uid $$, 'c9');
SELECT t.ok('Q10 the identifier it learned', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source, onboarding_case_uid) VALUES (t.s(), t.s(), t.tn(), 'hin', 'HIN0009', 'hibcc', t.id('c9')) RETURNING uid $$, 'tid9');
SELECT t.ok('Q11 the onboarding is deleted', $$ DELETE FROM runtime.onboarding_case WHERE uid = t.id('c9') $$);
SELECT t.ok('Q12 the customer keeps its identifier, and only the link is cleared', $$ SELECT 1 / (CASE WHEN (SELECT count(*) FROM runtime.tenant_id WHERE uid = t.id('tid9') AND onboarding_case_uid IS NULL AND tenant_uid = t.tn()) = 1 THEN 1 ELSE 0 END) $$);
SELECT t.ok('Q13 an identifier is unverified until someone confirms it', $$ SELECT 1 / (CASE WHEN (SELECT status FROM runtime.tenant_id WHERE uid = t.id('tid1')) = 'unverified' THEN 1 ELSE 0 END) $$);
SELECT t.ok('Q14 it is verified', $$ UPDATE runtime.tenant_id SET status = 'verified', updated_by = t.s() WHERE uid = t.id('tid1') $$);
SELECT t.bad('Q15 a status that is not one of the two', $$ UPDATE runtime.tenant_id SET status = 'trusted', updated_by = t.s() WHERE uid = t.id('tid1') $$, 'check');
SELECT t.ok('Q16 an identifier can be recorded already verified', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source, status) VALUES (t.s(), t.s(), t.tn(), 'hin', 'HIN0010', 'hibcc', 'verified') RETURNING uid $$);
SELECT t.ok('Q17 the NPI of the organization is an identifier too', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source) VALUES (t.s(), t.s(), t.tn(), 'npi', '1234567893', 'sales') RETURNING uid $$);
SELECT t.bad('Q18 the same NPI is not recorded twice for a tenant', $$ INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, id_type, id_value, source) VALUES (t.s(), t.s(), t.tn(), 'npi', '1234567893', 'sales') $$, 'unique');
SELECT t.bad('K17 a change needs a real row', $$ INSERT INTO runtime.change_request (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, input_kind, new_value_uid, reason) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('i1'), 'value', gen_random_uuid(), 'freeze_point') $$, 'foreign key');

-- ---------------------------------------------------------------- runtime: exceptions, logs
SELECT t.ok('L01 exception raised', $$ INSERT INTO runtime.exception_instance (created_by, updated_by, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, exception_type_uid, severity, assigned_queue_uid) VALUES (t.s(), t.s(), t.tn(), t.id('c1'), t.id('i1'), t.id('et'), 'high', t.id('q')) RETURNING uid $$, 'exc1');
SELECT t.bad('L02 resolved needs a time', $$ UPDATE runtime.exception_instance SET status = 'resolved' WHERE uid = t.id('exc1') $$, 'check');
SELECT t.ok('L03 resolved with a time', $$ UPDATE runtime.exception_instance SET status = 'resolved', resolved_at = now(), resolved_by = 'bob', updated_by = t.id('bob') WHERE uid = t.id('exc1') $$);
SELECT t.ok('L04 evaluation log row', $$ INSERT INTO runtime.evaluation_log (created_by, tenant_uid, onboarding_case_uid, trigger_kind, workflow_version_uid, facts, step_results) VALUES (t.s(), t.tn(), t.id('c1'), 'timer', t.id('v1'), '{}', '{}') RETURNING uid $$, 'el1');
SELECT t.bad('L05 evaluation log is append-only', $$ UPDATE runtime.evaluation_log SET duration_ms = 5 WHERE uid = t.id('el1') $$, 'append-only');
SELECT t.bad('L06 trigger kind must be one of the listed values', $$ INSERT INTO runtime.evaluation_log (created_by, tenant_uid, onboarding_case_uid, trigger_kind, workflow_version_uid, facts, step_results) VALUES (t.s(), t.tn(), t.id('c1'), 'whim', t.id('v1'), '{}', '{}') $$, 'check');
SELECT t.ok('L07 a retention job can delete', $$ DELETE FROM runtime.evaluation_log WHERE uid = t.id('el1') $$);
SELECT t.ok('L08 sla clock event', $$ INSERT INTO runtime.sla_clock_event (created_by, tenant_uid, onboarding_case_uid, sla_milestone_uid, effect, idempotency_key) VALUES (t.s(), t.tn(), t.id('c1'), t.id('ms'), 'start', 'S01:on_done:onboarding_started') RETURNING uid $$, 'sce1');
SELECT t.bad('L09 sla clock event is append-only', $$ UPDATE runtime.sla_clock_event SET effect = 'stop' WHERE uid = t.id('sce1') $$, 'append-only');
SELECT t.ok('L10 config change log', $$ INSERT INTO config.config_change_log (created_by, table_name, row_uid, action) VALUES (t.s(), 'config.queue', t.id('q'), 'publish') RETURNING uid $$, 'ccl1');
SELECT t.bad('L11 config change log is append-only', $$ UPDATE config.config_change_log SET reason = 'x' WHERE uid = t.id('ccl1') $$, 'append-only');
SELECT t.bad('L12 change kind must be one of the listed values', $$ INSERT INTO config.config_change_log (created_by, table_name, row_uid, action) VALUES (t.s(), 'config.queue', t.id('q'), 'rename') $$, 'check');

-- ---------------------------------------------------------------- retire, then updated_at
SELECT t.ok('M01 a published version can be retired', $$ UPDATE config.workflow_version SET status = 'retired', updated_by = t.s() WHERE uid = t.id('v1') $$);
SELECT t.bad('M02 a retired version stays retired', $$ UPDATE config.workflow_version SET status = 'published' WHERE uid = t.id('v1') $$, 'retired');
SELECT t.bad('M03 a published version cannot be deleted', $$ DELETE FROM config.workflow_version WHERE uid = t.id('v1') $$, 'draft');

SELECT t.bad('N03 retention_days must be positive', $$ UPDATE config.customer_type SET retention_days = 0, updated_by = t.s() WHERE uid = t.id('ct') $$, 'check');
SELECT t.ok('N04 retention_days may be set', $$ UPDATE config.customer_type SET retention_days = 365, updated_by = t.s() WHERE uid = t.id('ct') $$);

-- the trigger sets updated_at on every update, even when the statement tries to set another value
SELECT t.ok('N05 touch a row with an old updated_at', $$ UPDATE config.workflow SET updated_at = '2000-01-01', updated_by = t.s() WHERE uid = t.id('wf') $$);
SELECT t.ok('N06 updated_at is set by the trigger', $$ SELECT 1 / (CASE WHEN (SELECT updated_at FROM config.workflow WHERE uid = t.id('wf')) > '2020-01-01' THEN 1 ELSE 0 END) $$);
