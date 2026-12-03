-- S01 creates the onboarding's entities, one action each, driven by events, and ends with the validation of what it created. Safe to run again.
-- Runs BEFORE 072_child_workflow.sql, so the child workflow (a copy of this draft) has them too.
--
-- The tenant and the onboarding itself are created before S01, by the start event's prerequisite actions (056_events.sql): a step
-- needs an onboarding, and an onboarding needs a tenant. Everything else is an action of S01 (fires_when on_event: it fires once
-- its "when" condition is true while the step runs, and is queued once):
--
--   1 onboard.create_user          when the onboarding exists                the contact, the tenant's primary user
--   2 onboard.create_account       when the onboarding exists                the parent account and the child sites
--   3 onboard.record_start_values         when the onboarding exists                the start event's values, as version 1
--   4 onboard.record_start_identifiers    when the onboarding exists                the numbers the event gives (the NPI)
--   5 onboard.add_external_ref     when the accounts exist                   the opportunity id and the sites' Salesforce ids
--   6 onboard.init_wf              when 1 to 5 are all created                  what the framework needs (the parent account)
--   7 onboard.start_wf             when the workflow is initialised          marks the workflow as started
--   8 onboard.validate_records     when the workflow has started             the LAST action: checks the records 1 to 7 created
--
-- Each action raises its own event (onboard.*, below). S01 is done, and S02 starts, when the records have been validated.
-- The operations are real, not simulated: they write the records in the worker's database (adapters/onboarding.py).
-- TODO(service): each is to call its own microservice later; the operations, events and facts stay as they are.
--
-- If the validation finds something wrong it fails for good with the codes of the problems, and staff get a task "The onboarding
-- details need correcting". Completing the task raises onboard.setup.restarted, which runs S01 again (the prerequisite action
-- restart_step: a new run, and the onboard.* events of the earlier run stop counting), from the latest start request. That is the
-- chance to correct the details: send the corrected request for the opportunity, then complete the task.
--
-- Transitional: while the start event still creates the records itself (056_events.sql), these actions find them created and only
-- raise their events. Removing those prerequisite rows is the next step.

INSERT INTO config.adapter (created_by, updated_by, adapter_key, name, owner_system)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard', 'Onboarding records', 'OnBoard')
ON CONFLICT (adapter_key) DO UPDATE SET
  name = EXCLUDED.name,
  owner_system = EXCLUDED.owner_system,
  updated_by = EXCLUDED.updated_by;

-- An entity operation takes two optional inputs: the event it is created from (default: the start event) and the parameters of the
-- prerequisite action it runs. The validation takes the values and numbers it insists on. idempotent: the same event again finds
-- what it created.
INSERT INTO config.adapter_operation
  (created_by, updated_by, adapter_uid, operation_key, param_schema, idempotent, default_timeout)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', a.uid, o.operation_key, o.param_schema::jsonb, true, '30 seconds'::interval
FROM (VALUES
  ('create_user', '{"type": "object", "properties": {"event_type": {"type": "string"}, "params": {"type": "object"}}, "additionalProperties": false}'),
  ('create_account', '{"type": "object", "properties": {"event_type": {"type": "string"}, "params": {"type": "object"}}, "additionalProperties": false}'),
  ('record_start_values', '{"type": "object", "properties": {"event_type": {"type": "string"}, "params": {"type": "object"}}, "additionalProperties": false}'),
  ('record_start_identifiers', '{"type": "object", "properties": {"event_type": {"type": "string"}, "params": {"type": "object"}}, "additionalProperties": false}'),
  ('add_external_ref', '{"type": "object", "properties": {"event_type": {"type": "string"}, "params": {"type": "object"}}, "additionalProperties": false}'),
  ('init_wf', '{"type": "object", "properties": {}, "additionalProperties": false}'),
  ('start_wf', '{"type": "object", "properties": {}, "additionalProperties": false}'),
  ('validate_records', '{"type": "object", "properties": {"required_values": {"type": "array", "items": {"type": "string"}}, "required_identifiers": {"type": "array", "items": {"type": "string"}}}, "additionalProperties": false}')
) AS o(operation_key, param_schema)
JOIN config.adapter a ON a.adapter_key = 'onboard'
ON CONFLICT (adapter_uid, operation_key) DO UPDATE SET
  param_schema = EXCLUDED.param_schema,
  idempotent = EXCLUDED.idempotent,
  default_timeout = EXCLUDED.default_timeout,
  updated_by = EXCLUDED.updated_by;

-- The events the operations raise. Each has one status ("created", or "passed" for the validation). Raised by the worker itself, so the
-- source is "onboard". onboard.setup.restarted is raised by completing the staff task a failed validation created: no status.
INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard.user.created', 'onboard', NULL, '$.onboarding_id', '$.result', ARRAY['created']::text[],
   'The contact was created the primary user of the customer''s tenant (S01 onboard.create_user).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard.account.created', 'onboard', NULL, '$.onboarding_id', '$.result', ARRAY['created']::text[],
   'The parent account and the child sites were created (S01 onboard.create_account).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard.values.recorded', 'onboard', NULL, '$.onboarding_id', '$.result', ARRAY['created']::text[],
   'The start event''s values were recorded as version 1 (S01 onboard.record_start_values).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard.identifiers.recorded', 'onboard', NULL, '$.onboarding_id', '$.result', ARRAY['created']::text[],
   'The numbers the start event gave were recorded for the customer (S01 onboard.record_start_identifiers).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard.external_ref.added', 'onboard', NULL, '$.onboarding_id', '$.result', ARRAY['created']::text[],
   'The opportunity id and the sites'' Salesforce ids were kept against the onboarding (S01 onboard.add_external_ref).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard.workflow.initialised', 'onboard', NULL, '$.onboarding_id', '$.result', ARRAY['created']::text[],
   'What the workflow framework needs was created, once every entity existed (S01 onboard.init_wf).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard.workflow.started', 'onboard', NULL, '$.onboarding_id', '$.result', ARRAY['created']::text[],
   'The workflow was marked as started (S01 onboard.start_wf).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard.records.validated', 'onboard', NULL, '$.onboarding_id', '$.result', ARRAY['passed']::text[],
   'The records S01 created were checked and nothing is wrong with them (S01 onboard.validate_records, its last action). Raised only when they pass. S01 is done.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard.setup.restarted', 'onboard', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Staff corrected the details and completed the task a failed validation created: S01 starts again (restart_step).')
ON CONFLICT (event_type) DO UPDATE SET
  source_system = EXCLUDED.source_system,
  topic = EXCLUDED.topic,
  correlation_path = EXCLUDED.correlation_path,
  status_path = EXCLUDED.status_path,
  statuses = EXCLUDED.statuses,
  description = EXCLUDED.description,
  updated_by = EXCLUDED.updated_by;

-- Completing the task restarts S01: a new run of the step, so its actions run again.
INSERT INTO config.event_prerequisite_action
  (created_by, updated_by, event_definition_uid, position, action_type, params, enabled, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, 1, 'restart_step', '{"step": "S01"}'::jsonb, true, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.event_definition d
WHERE d.event_type = 'onboard.setup.restarted'
ON CONFLICT (event_definition_uid, position) DO UPDATE SET
  action_type = EXCLUDED.action_type,
  params = EXCLUDED.params,
  updated_by = EXCLUDED.updated_by;

-- The facts the actions wait for, and the one S01 is done on.
WITH v AS (
  SELECT wv.uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, f.fact_key, f.label, 'onboarding', f.expression::jsonb, NULL, f.description
FROM v
CROSS JOIN (VALUES
  ('onboarding_user_created', 'The contact was created a user', '{"event_seen": "onboard.user.created"}', 'S01 created the contact the primary user.'),
  ('onboarding_accounts_created', 'The accounts were created', '{"event_seen": "onboard.account.created"}', 'S01 created the parent account and the child sites.'),
  ('onboarding_values_recorded', 'The values were recorded', '{"event_seen": "onboard.values.recorded"}', 'S01 recorded the start event''s values.'),
  ('onboarding_identifiers_recorded', 'The numbers were recorded', '{"event_seen": "onboard.identifiers.recorded"}', 'S01 recorded the numbers the start event gave.'),
  ('onboarding_external_ref_added', 'The outside ids were kept', '{"event_seen": "onboard.external_ref.added"}', 'S01 kept the opportunity id and the sites'' Salesforce ids.'),
  ('onboarding_entities_made', 'Every entity of the onboarding exists',
   '{"all": [{"fact": "onboarding_user_created"}, {"fact": "onboarding_accounts_created"}, {"fact": "onboarding_values_recorded"}, {"fact": "onboarding_identifiers_recorded"}, {"fact": "onboarding_external_ref_added"}]}',
   'The user, the accounts, the values, the numbers and the outside ids have all been created.'),
  ('workflow_initialised', 'The workflow is initialised', '{"event_seen": "onboard.workflow.initialised"}', 'S01 created what the framework needs.'),
  ('workflow_started', 'The workflow has started', '{"event_seen": "onboard.workflow.started"}', 'S01 marked the workflow as started.'),
  ('records_validated', 'The onboarding records are valid', '{"event_seen": "onboard.records.validated"}', 'S01 checked the records it created and found nothing wrong: S01 is done.')
) AS f(fact_key, label, expression, description)
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label,
  scope = EXCLUDED.scope,
  expression = EXCLUDED.expression,
  rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description,
  updated_by = EXCLUDED.updated_by;

-- S01 is done when its records have been validated, no longer when the onboarding record exists (it exists from the start event).
UPDATE config.workflow_step s
SET done_when = '{"fact": "records_validated"}'::jsonb,
    updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM config.workflow_version wv, config.workflow w
WHERE s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_solutions' AND wv.version_no = 1 AND s.code = 'S01';

-- The eight actions of S01. Found by step and position: removed and created again, so editing a row here changes the draft.
DELETE FROM config.workflow_step_action a
USING config.workflow_step s, config.workflow_version wv, config.workflow w
WHERE a.workflow_step_uid = s.uid AND s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_solutions' AND wv.version_no = 1 AND s.code = 'S01';

INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, adapter_operation_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.position, 'on_event', 'call_adapter', o.uid, x.params::jsonb
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN (VALUES
  (1, 'create_user', '{"when": {"fact": "onboarding_exists"}, "inputs": {}}'),
  (2, 'create_account', '{"when": {"fact": "onboarding_exists"}, "inputs": {}}'),
  (3, 'record_start_values', '{"when": {"fact": "onboarding_exists"}, "inputs": {}}'),
  (4, 'record_start_identifiers', '{"when": {"fact": "onboarding_exists"}, "inputs": {}}'),
  (5, 'add_external_ref', '{"when": {"fact": "onboarding_accounts_created"}, "inputs": {}}'),
  (6, 'init_wf', '{"when": {"fact": "onboarding_entities_made"}, "inputs": {}}'),
  (7, 'start_wf', '{"when": {"fact": "workflow_initialised"}, "inputs": {}}'),
  (8, 'validate_records', '{"when": {"fact": "workflow_started"}, "inputs": {}}')
) AS x(position, operation_key, params) ON true
JOIN config.adapter ad ON ad.adapter_key = 'onboard'
JOIN config.adapter_operation o ON o.adapter_uid = ad.uid AND o.operation_key = x.operation_key
WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1 AND s.code = 'S01';

-- S02 starts when S01 is done: its records created AND validated. It no longer starts when the onboarding record exists (it exists from
-- the start event, so S02 used to start beside S01). If anything fails, nothing after S01 starts: the action is retried, then
-- dead-lettered (executor.call.failed) with a task for staff, and S01 stays started (see the worker README, "when S01 fails").
-- 062_dependencies.sql creates S02's old dependency ("The onboarding exists") and runs first, so it is replaced here.
DELETE FROM config.dependency_fact df
USING config.dependency d, config.workflow_step s, config.workflow_version wv, config.workflow w
WHERE df.dependency_uid = d.uid AND d.workflow_step_uid = s.uid AND s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_solutions' AND wv.version_no = 1 AND s.step_key = 'external_data_augmentation';

DELETE FROM config.dependency d
USING config.workflow_step s, config.workflow_version wv, config.workflow w
WHERE d.workflow_step_uid = s.uid AND s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_solutions' AND wv.version_no = 1 AND s.step_key = 'external_data_augmentation';

INSERT INTO config.dependency (created_by, updated_by, workflow_step_uid, label, condition, is_material, position)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, 'The onboarding records are created and valid (S01)', '{"fact": "records_validated"}'::jsonb, false, 1
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1 AND s.step_key = 'external_data_augmentation';

INSERT INTO config.dependency_fact (created_by, updated_by, dependency_uid, fact_definition_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, fd.uid
FROM config.dependency d
JOIN config.workflow_step s ON s.uid = d.workflow_step_uid
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN config.fact_definition fd ON fd.workflow_version_uid = wv.uid AND fd.fact_key = 'records_validated'
WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1 AND s.step_key = 'external_data_augmentation'
  AND d.label = 'The onboarding records are created and valid (S01)'
ON CONFLICT (dependency_uid, fact_definition_uid) DO NOTHING;
