-- The onboarding workflow ("onboarding_v2"), built one step at a time. Safe to run again while it is a draft. It is the only
-- workflow: the 21-step Provider Solutions workflow was removed, and every customer archetype (healthcare_network, gpo,
-- independent_pharmacy, ltc_facility, other) starts on it. Run it after the scripts in the folder above, and publish it with
-- 190_publish_v2.sql.
--
-- Defined so far (from the requirement, "Step 1 (ON SVOC)"):
--
--   S01  ON SVOC
--     1. Create the required entities (the onboard.* operations of the 21-step workflow's S01, without its final validation).
--     2. Data augmentation, system triggered, once the entities exist: NPI, HIBCC and LexisNexis, in parallel.
--     3. HIN: HIBCC's answer carries one -> it is persisted (the answer's identifier). It does not -> a task for the onboarding
--        specialist to request one from HIBCC. Reminder task after 10 days, expiry task after 20 days (both only while there is
--        still no HIN). The score WAITS for the HIN.
--     4. The augmentation score, computed once all the data is in (the three lookups and the HIN):
--          satisfied     -> Step 2 starts at once.
--          not satisfied -> a manual review task for an internal role; Step 2 starts when it is completed. A customer task for
--                           additional details is raised with it: Step 2 does NOT wait for the customer.
--   S02  Step 2: a placeholder, to be defined. It starts when S01 is done and is never done.
--
-- Placeholders (marked in the text as TODO):
--   * TODO(score): the score's logic is not defined. The simulation says satisfied; in manual mode a person answers.
--   * TODO(hin-expiry): what the 20-day expiry should do is not said. It makes a task for the same role to decide.
--   * TODO(roles): every task says who it is for (role and user_type, set on the action). The staff tasks are for the role
--     onboarding_specialist (internal) and the customer's for primary (external): placeholders until the roles are fixed. The queues
--     (onboarding_specialist, customer_tasks) stay as the work lists.
--   * TODO(customer-details): capturing what the customer enters is not built; completing the task only raises its event.
--   * No SLA on the user tasks (the manual review, the customer task) for now; only the HIN task has timers.

-- ---------------------------------------------------------------- the workflow and its draft version
INSERT INTO config.workflow (created_by, updated_by, workflow_key, name, config_scope, description)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboarding_v2', 'Onboarding v2 (preview)', 'provider',
        'The onboarding, built one step at a time. Every customer archetype starts on it.')
ON CONFLICT (workflow_key) DO NOTHING;

INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no, status)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', w.uid, 1, 'draft'
FROM config.workflow w WHERE w.workflow_key = 'onboarding_v2'
ON CONFLICT (workflow_uid, version_no) DO NOTHING;

-- ---------------------------------------------------------------- queues, data field, adapters
INSERT INTO config.queue (created_by, updated_by, queue_key, name, roles, calendar_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'customer_tasks', 'Customer tasks', ARRAY['customer'], c.uid
FROM config.calendar c WHERE c.calendar_key = 'mckesson_business'
ON CONFLICT (queue_key) DO UPDATE SET name = EXCLUDED.name, roles = EXCLUDED.roles, calendar_uid = EXCLUDED.calendar_uid, updated_by = EXCLUDED.updated_by;

INSERT INTO config.adapter (created_by, updated_by, adapter_key, name, owner_system)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'augmentation', 'Augmentation score', 'OnBoard')
ON CONFLICT (adapter_key) DO UPDATE SET name = EXCLUDED.name, owner_system = EXCLUDED.owner_system, updated_by = EXCLUDED.updated_by;

INSERT INTO config.adapter_operation (created_by, updated_by, adapter_uid, operation_key, param_schema, idempotent, default_timeout)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', a.uid, o.operation_key, o.param_schema::jsonb, true, '30 seconds'::interval
FROM (VALUES
  ('augmentation', 'score', '{"type": "object", "properties": {}, "additionalProperties": false}')
) AS o(adapter_key, operation_key, param_schema)
JOIN config.adapter a ON a.adapter_key = o.adapter_key
ON CONFLICT (adapter_uid, operation_key) DO UPDATE SET param_schema = EXCLUDED.param_schema, idempotent = EXCLUDED.idempotent,
  default_timeout = EXCLUDED.default_timeout, updated_by = EXCLUDED.updated_by;

-- ---------------------------------------------------------------- events
INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboard.augmentation.scored', 'onboard', NULL, '$.onboarding_id', '$.result', ARRAY['satisfied', 'not_satisfied', 'error']::text[],
   'The augmentation score was computed once all the data was in (S01 augmentation.score). Its status is the outcome.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.augmentation.reviewed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Staff completed the manual review of an augmentation that was not satisfied: Step 2 can start.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.additional_details.provided', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The customer gave the additional details asked for after an augmentation that was not satisfied.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.timer.s01_hin.reminder_due', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The reminder of the HIN request on step S01 is due (10 days). Scheduled by the step; arrives like any other event.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.timer.s01_hin.expiry_due', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The expiry of the HIN request on step S01 is due (20 days). Scheduled by the step; arrives like any other event.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.intake_complete.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Customer intake complete" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.credit_documents_received.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Credit documents received" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.ready_for_credit_review.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Ready for credit review" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.credit_review_in_progress.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Credit review in progress" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.credit_decision_complete.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Credit decision complete" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.gpo_form_signed.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "GPO enrollment form signed" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.manufacturer_declarations_signed.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Manufacturer declarations signed" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.gpo_enrollment_complete.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "GPO enrollment complete" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.manufacturer_responses_received.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Manufacturer responses received" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.pricing_complete.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Pricing complete" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.shell_account_requested.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Shell account requested" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.shell_account_created.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Shell account created" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.ordering_block_removed.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Ordering block removed" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).')
ON CONFLICT (event_type) DO UPDATE SET
  source_system = EXCLUDED.source_system, topic = EXCLUDED.topic, correlation_path = EXCLUDED.correlation_path,
  status_path = EXCLUDED.status_path, statuses = EXCLUDED.statuses, description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- The score is recorded as a decision (kind augmentation), as the contact's approval is.
INSERT INTO config.event_prerequisite_action
  (created_by, updated_by, event_definition_uid, position, action_type, params, enabled, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, 1, 'record_decision',
       '{"kind": "augmentation", "outcome_from": "status"}'::jsonb, true, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.event_definition d WHERE d.event_type = 'onboard.augmentation.scored'
ON CONFLICT (event_definition_uid, position) DO UPDATE SET action_type = EXCLUDED.action_type, params = EXCLUDED.params, updated_by = EXCLUDED.updated_by;

-- The lookups' answers are recorded by the one list of fields this event may record.
UPDATE config.event_prerequisite_action p
SET params = '{"source": "lookup", "fields": ["lexisnexis_result", "hibcc_result", "npi_result", "lexisnexis_failed", "hibcc_failed", "npi_failed"]}'::jsonb,
    updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM config.event_definition d
WHERE p.event_definition_uid = d.uid AND d.event_type = 'adapters.lookup.responded' AND p.position = 1 AND p.action_type = 'record_values';

-- A team lead answers the task of an unexpected error with Retry (onboard.setup.restarted starts S01 again) or Ignore and continue.
-- It sets the failure markers back to "no" and clears the augmentation decision, so an old failure does not raise a second task.
UPDATE config.event_prerequisite_action p
SET params = '{"step": "S01", "reset_values": ["lexisnexis_failed", "hibcc_failed", "npi_failed"]}'::jsonb,
    updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM config.event_definition d
WHERE p.event_definition_uid = d.uid AND d.event_type = 'onboard.setup.restarted' AND p.position = 1;

INSERT INTO config.event_prerequisite_action
  (created_by, updated_by, event_definition_uid, position, action_type, params, enabled, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, 2, 'record_decision',
       '{"kind": "augmentation", "outcome": "pending"}'::jsonb, true, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.event_definition d WHERE d.event_type = 'onboard.setup.restarted'
ON CONFLICT (event_definition_uid, position) DO UPDATE SET action_type = EXCLUDED.action_type, params = EXCLUDED.params, updated_by = EXCLUDED.updated_by;

-- ---------------------------------------------------------------- facts
WITH v AS (
  SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 1
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, f.fact_key, f.label, 'onboarding', f.expression::jsonb, NULL, f.description
FROM v
CROSS JOIN (VALUES
  ('onboarding_exists', 'The onboarding exists', '{"case_exists": true}', 'An onboarding_case row exists.'),
  ('onboarding_user_created', 'The contact was created a user', '{"event_seen": "onboard.user.created"}', 'S01 created the contact the primary user.'),
  ('onboarding_accounts_created', 'The accounts were created', '{"event_seen": "onboard.account.created"}', 'S01 created the parent account and the child sites.'),
  ('onboarding_values_recorded', 'The values were recorded', '{"event_seen": "onboard.values.recorded"}', 'S01 recorded the start event''s values.'),
  ('onboarding_identifiers_recorded', 'The numbers were recorded', '{"event_seen": "onboard.identifiers.recorded"}', 'S01 recorded the numbers the start event gave.'),
  ('onboarding_external_ref_added', 'The outside ids were kept', '{"event_seen": "onboard.external_ref.added"}', 'S01 kept the opportunity id and the sites'' Salesforce ids.'),
  ('onboarding_entities_made', 'Every entity of the onboarding exists',
   '{"all": [{"fact": "onboarding_user_created"}, {"fact": "onboarding_accounts_created"}, {"fact": "onboarding_values_recorded"}, {"fact": "onboarding_identifiers_recorded"}, {"fact": "onboarding_external_ref_added"}]}',
   'The user, the accounts, the values, the numbers and the outside ids have all been created.'),
  ('workflow_initialised', 'The workflow is initialised', '{"event_seen": "onboard.workflow.initialised"}', 'S01 created what the framework needs.'),
  ('workflow_started', 'The workflow has started', '{"event_seen": "onboard.workflow.started"}', 'S01 marked the workflow as started: the entities are in place and the lookups can run.'),
  ('lexisnexis_failed', 'LexisNexis failed unexpectedly', '{"value_equals": {"field": "lexisnexis_failed", "value": true}}', 'LexisNexis answered with an unexpected error: the team lead is told.'),
  ('hibcc_failed', 'HIBCC failed unexpectedly', '{"value_equals": {"field": "hibcc_failed", "value": true}}', 'HIBCC answered with an unexpected error: the team lead is told.'),
  ('npi_failed', 'The NPI registry failed unexpectedly', '{"value_equals": {"field": "npi_failed", "value": true}}', 'The NPI registry answered with an unexpected error: the team lead is told.'),
  ('augmentation_errored', 'The augmentation score failed unexpectedly', '{"decision_is": {"kind": "augmentation", "outcomes": ["error"]}}', 'The score ended in an unexpected error: the team lead is told.'),
  ('lexisnexis_looked_up', 'LexisNexis has answered', '{"value_present": "lexisnexis_result"}', 'The LexisNexis answer (found or not found) is recorded.'),
  ('hibcc_looked_up', 'HIBCC has answered', '{"value_present": "hibcc_result"}', 'The HIBCC answer (found or not found) is recorded.'),
  ('npi_looked_up', 'The NPI registry has answered', '{"value_present": "npi_result"}', 'The NPI registry''s answer (found or not found) is recorded.'),
  ('hin_present', 'The customer has a HIN', '{"identifier_present": "hin"}', 'A HIN is recorded for the customer: HIBCC''s answer gave one, or HIBCC issued the one requested.'),
  ('hin_needed', 'A HIN has to be requested', '{"all": [{"fact": "hibcc_looked_up"}, {"not": {"fact": "hin_present"}}]}',
   'HIBCC answered and the customer has no HIN: it has to be requested.'),
  ('augmentation_data_available', 'All the data for the score is in',
   '{"all": [{"any": [{"fact": "lexisnexis_looked_up"}, {"fact": "lexisnexis_failed"}]}, {"fact": "hibcc_looked_up"}, {"any": [{"fact": "npi_looked_up"}, {"fact": "npi_failed"}]}, {"fact": "hin_present"}]}',
   'The three lookups have answered and the HIN is there. The score is computed from now.'),
  ('augmentation_satisfied', 'The augmentation score is satisfied', '{"decision_is": {"kind": "augmentation", "outcomes": ["satisfied"]}}', 'The score said satisfied.'),
  ('augmentation_not_satisfied', 'The augmentation score is not satisfied', '{"decision_is": {"kind": "augmentation", "outcomes": ["not_satisfied"]}}', 'The score said not satisfied: staff review it.'),
  ('augmentation_reviewed', 'Staff reviewed the augmentation', '{"event_seen": "command_center.augmentation.reviewed"}', 'The manual review task was completed.'),
  ('step1_complete', 'Step 1 is complete', '{"any": [{"fact": "augmentation_satisfied"}, {"fact": "augmentation_reviewed"}]}',
   'The score is satisfied, or staff completed the review of one that was not.'),
  ('step2_placeholder_done', 'Step 2 is done (placeholder)', '{"not": {"case_exists": true}}', 'Placeholder: never true until Step 2 is defined.'),
  ('milestone_intake_complete', 'Customer intake complete', '{"event_seen": "milestone.intake_complete.reached"}', 'Handoff readiness milestone: reached when the event milestone.intake_complete.reached has been seen.'),
  ('milestone_credit_documents_received', 'Credit documents received', '{"event_seen": "milestone.credit_documents_received.reached"}', 'Handoff readiness milestone: reached when the event milestone.credit_documents_received.reached has been seen.'),
  ('milestone_ready_for_credit_review', 'Ready for credit review', '{"event_seen": "milestone.ready_for_credit_review.reached"}', 'Handoff readiness milestone: reached when the event milestone.ready_for_credit_review.reached has been seen.'),
  ('milestone_credit_review_in_progress', 'Credit review in progress', '{"event_seen": "milestone.credit_review_in_progress.reached"}', 'Handoff readiness milestone: reached when the event milestone.credit_review_in_progress.reached has been seen.'),
  ('milestone_credit_decision_complete', 'Credit decision complete', '{"event_seen": "milestone.credit_decision_complete.reached"}', 'Handoff readiness milestone: reached when the event milestone.credit_decision_complete.reached has been seen.'),
  ('milestone_gpo_form_signed', 'GPO enrollment form signed', '{"event_seen": "milestone.gpo_form_signed.reached"}', 'Handoff readiness milestone: reached when the event milestone.gpo_form_signed.reached has been seen.'),
  ('milestone_manufacturer_declarations_signed', 'Manufacturer declarations signed', '{"event_seen": "milestone.manufacturer_declarations_signed.reached"}', 'Handoff readiness milestone: reached when the event milestone.manufacturer_declarations_signed.reached has been seen.'),
  ('milestone_gpo_enrollment_complete', 'GPO enrollment complete', '{"event_seen": "milestone.gpo_enrollment_complete.reached"}', 'Handoff readiness milestone: reached when the event milestone.gpo_enrollment_complete.reached has been seen.'),
  ('milestone_manufacturer_responses_received', 'Manufacturer responses received', '{"event_seen": "milestone.manufacturer_responses_received.reached"}', 'Handoff readiness milestone: reached when the event milestone.manufacturer_responses_received.reached has been seen.'),
  ('milestone_pricing_complete', 'Pricing complete', '{"event_seen": "milestone.pricing_complete.reached"}', 'Handoff readiness milestone: reached when the event milestone.pricing_complete.reached has been seen.'),
  ('milestone_shell_account_requested', 'Shell account requested', '{"event_seen": "milestone.shell_account_requested.reached"}', 'Handoff readiness milestone: reached when the event milestone.shell_account_requested.reached has been seen.'),
  ('milestone_shell_account_created', 'Shell account created', '{"event_seen": "milestone.shell_account_created.reached"}', 'Handoff readiness milestone: reached when the event milestone.shell_account_created.reached has been seen.'),
  ('milestone_ordering_block_removed', 'Ordering block removed', '{"event_seen": "milestone.ordering_block_removed.reached"}', 'Handoff readiness milestone: reached when the event milestone.ordering_block_removed.reached has been seen.')
) AS f(fact_key, label, expression, description)
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label, scope = EXCLUDED.scope, expression = EXCLUDED.expression, rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- ---------------------------------------------------------------- handoff readiness
-- The milestones each function needs, in order. Done when its fact is true; the next one is the first not done.
-- The functions are listed for Provider Solutions (phase 1 has one internal tenant); product may vary them by customer type later.
INSERT INTO config.milestone
  (created_by, updated_by, workflow_version_uid, function_key, function_label, function_position, position, milestone_key, label, fact_key)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, m.function_key, m.function_label, m.function_position, m.position, m.milestone_key, m.label, m.fact_key
FROM (SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
      WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 1) v
CROSS JOIN (VALUES
  ('credit', 'Credit', 1, 1, 'intake_complete', 'Customer intake complete', 'milestone_intake_complete'),
  ('credit', 'Credit', 1, 2, 'credit_documents_received', 'Credit documents received', 'milestone_credit_documents_received'),
  ('credit', 'Credit', 1, 3, 'ready_for_credit_review', 'Ready for credit review', 'milestone_ready_for_credit_review'),
  ('credit', 'Credit', 1, 4, 'credit_review_in_progress', 'Credit review in progress', 'milestone_credit_review_in_progress'),
  ('credit', 'Credit', 1, 5, 'credit_decision_complete', 'Credit decision complete', 'milestone_credit_decision_complete'),
  ('gpo_enrollment', 'GPO enrollment', 2, 1, 'intake_complete', 'Customer intake complete', 'milestone_intake_complete'),
  ('gpo_enrollment', 'GPO enrollment', 2, 2, 'gpo_form_signed', 'GPO enrollment form signed', 'milestone_gpo_form_signed'),
  ('gpo_enrollment', 'GPO enrollment', 2, 3, 'manufacturer_declarations_signed', 'Manufacturer declarations signed', 'milestone_manufacturer_declarations_signed'),
  ('gpo_enrollment', 'GPO enrollment', 2, 4, 'gpo_enrollment_complete', 'GPO enrollment complete', 'milestone_gpo_enrollment_complete'),
  ('gpo_enrollment', 'GPO enrollment', 2, 5, 'manufacturer_responses_received', 'Manufacturer responses received', 'milestone_manufacturer_responses_received'),
  ('mdm_account_setup', 'MDM account setup', 3, 1, 'shell_account_requested', 'Shell account requested', 'milestone_shell_account_requested'),
  ('mdm_account_setup', 'MDM account setup', 3, 2, 'shell_account_created', 'Shell account created', 'milestone_shell_account_created'),
  ('mdm_account_setup', 'MDM account setup', 3, 3, 'credit_decision_complete', 'Credit complete', 'milestone_credit_decision_complete'),
  ('mdm_account_setup', 'MDM account setup', 3, 4, 'pricing_complete', 'Pricing complete', 'milestone_pricing_complete'),
  ('mdm_account_setup', 'MDM account setup', 3, 5, 'ordering_block_removed', 'Ordering block removed', 'milestone_ordering_block_removed')
) AS m(function_key, function_label, function_position, position, milestone_key, label, fact_key)
ON CONFLICT (workflow_version_uid, function_key, milestone_key) DO UPDATE SET
  function_label = EXCLUDED.function_label, function_position = EXCLUDED.function_position, position = EXCLUDED.position,
  label = EXCLUDED.label, fact_key = EXCLUDED.fact_key, updated_by = EXCLUDED.updated_by;

-- ---------------------------------------------------------------- steps (emptied first, so a re-run rebuilds them)
DELETE FROM config.dependency_fact WHERE dependency_uid IN (
  SELECT d.uid FROM config.dependency d JOIN config.workflow_step s ON s.uid = d.workflow_step_uid
  JOIN config.workflow_version v ON v.uid = s.workflow_version_uid JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND v.version_no = 1);
DELETE FROM config.dependency WHERE workflow_step_uid IN (
  SELECT s.uid FROM config.workflow_step s JOIN config.workflow_version v ON v.uid = s.workflow_version_uid
  JOIN config.workflow w ON w.uid = v.workflow_uid WHERE w.workflow_key = 'onboarding_v2' AND v.version_no = 1);
DELETE FROM config.workflow_step_action WHERE workflow_step_uid IN (
  SELECT s.uid FROM config.workflow_step s JOIN config.workflow_version v ON v.uid = s.workflow_version_uid
  JOIN config.workflow w ON w.uid = v.workflow_uid WHERE w.workflow_key = 'onboarding_v2' AND v.version_no = 1);

WITH v AS (
  SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 1
)
INSERT INTO config.workflow_step
  (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when, group_label, position, description, documents)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, s.step_key, s.code, s.name, 'onboarding', s.who::text[], s.done_when::jsonb, s.group_label, s.position, s.description, '[]'::jsonb
FROM v
CROSS JOIN (VALUES
  ('on_svoc', 'S01', 'ON SVOC', '{system,onboarding_specialist}', '{"fact": "step1_complete"}', 'Step 1', 1,
   'Starts when: the onboarding exists (Sales moved the opportunity to Secure VOC). Done when: the augmentation score is satisfied, or staff completed the review of one that was not. The step creates the onboarding''s entities, then asks NPI, HIBCC and LexisNexis (at the same time). A HIN HIBCC does not have is requested by a task for the onboarding specialist (reminder after 10 days, expiry after 20), and the score waits for it. A score that is not satisfied gives staff a manual review task and the customer a task for additional details; Step 2 does not wait for the customer. Material inputs: legal name, address, NPI. If an input changes: not defined yet.'),
  ('step_2', 'S02', 'Step 2 (placeholder)', '{system}', '{"fact": "step2_placeholder_done"}', 'Step 2', 2,
   'Starts when: Step 1 is complete. Done when: not defined yet (a placeholder, never done). Material inputs: not defined yet. If an input changes: not defined yet.')
) AS s(step_key, code, name, who, done_when, group_label, position, description)
ON CONFLICT (workflow_version_uid, step_key) DO UPDATE SET
  code = EXCLUDED.code, name = EXCLUDED.name, who = EXCLUDED.who, done_when = EXCLUDED.done_when, group_label = EXCLUDED.group_label,
  position = EXCLUDED.position, description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- when each step starts
WITH d AS (
  INSERT INTO config.dependency (created_by, updated_by, workflow_step_uid, label, condition, is_material, position)
  SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.label, x.condition::jsonb, false, 1
  FROM config.workflow_step s
  JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  JOIN (VALUES
    ('on_svoc', 'The onboarding exists', '{"fact": "onboarding_exists"}', 'onboarding_exists'),
    ('step_2', 'Step 1 is complete', '{"fact": "step1_complete"}', 'step1_complete')
  ) AS x(step_key, label, condition, fact_key) ON x.step_key = s.step_key
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 1
  RETURNING uid, workflow_step_uid, label
)
INSERT INTO config.dependency_fact (created_by, updated_by, dependency_uid, fact_definition_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, fd.uid
FROM d
JOIN config.workflow_step s ON s.uid = d.workflow_step_uid
JOIN config.fact_definition fd ON fd.workflow_version_uid = s.workflow_version_uid
 AND fd.fact_key = CASE d.label WHEN 'The onboarding exists' THEN 'onboarding_exists' ELSE 'step1_complete' END
ON CONFLICT (dependency_uid, fact_definition_uid) DO NOTHING;

-- ---------------------------------------------------------------- the actions of S01
-- All fire on an event: once their "when" is true while the step runs, queued once (see wf_engine/actions.py).
INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, queue_uid, adapter_operation_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.position, 'on_event', x.action_type, q.uid, o.uid, x.params::jsonb
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN (VALUES
  -- 1. the entities (the same operations as the 21-step workflow's S01, up to the start of the workflow)
  (1, 'call_adapter', 'onboard.create_user', NULL, '{"when": {"fact": "onboarding_exists"}, "inputs": {}}'),
  (2, 'call_adapter', 'onboard.create_account', NULL, '{"when": {"fact": "onboarding_exists"}, "inputs": {}}'),
  (3, 'call_adapter', 'onboard.record_start_values', NULL, '{"when": {"fact": "onboarding_exists"}, "inputs": {}}'),
  (4, 'call_adapter', 'onboard.record_start_identifiers', NULL, '{"when": {"fact": "onboarding_exists"}, "inputs": {}}'),
  (5, 'call_adapter', 'onboard.add_external_ref', NULL, '{"when": {"fact": "onboarding_accounts_created"}, "inputs": {}}'),
  (6, 'call_adapter', 'onboard.init_wf', NULL, '{"when": {"fact": "onboarding_entities_made"}, "inputs": {}}'),
  (7, 'call_adapter', 'onboard.start_wf', NULL, '{"when": {"fact": "workflow_initialised"}, "inputs": {}}'),
  -- 2. the three lookups, at the same time, once the workflow has started
  (8, 'call_adapter', 'lexisnexis.lookup', NULL,
   '{"when": {"fact": "workflow_started"}, "inputs": {"legal_name": {"field": "legal_name"}, "address": {"field": "address"}}}'),
  (9, 'call_adapter', 'hibcc.lookup', NULL,
   '{"when": {"fact": "workflow_started"}, "inputs": {"legal_name": {"field": "legal_name"}, "address": {"field": "address"}}}'),
  (10, 'call_adapter', 'npi.lookup', NULL,
   '{"when": {"fact": "workflow_started"}, "inputs": {"npi": {"identifier": "npi"}}}'),
  -- 3. no HIN: a task to request one from HIBCC (completing it records the HIN), a reminder after 10 days, an expiry after 20
  (12, 'create_task', NULL, 'onboarding_specialist',
   '{"title": "Request a HIN from HIBCC and record it", "when": {"fact": "hin_needed"}, "on_complete": {"event": "hibcc.hin.issued"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding_specialist", "user_type": "internal"}'),
  (13, 'schedule_event', NULL, NULL,
   '{"event": "workflow.timer.s01_hin.reminder_due", "after": "10 days", "when": {"fact": "hin_needed"}}'),
  (14, 'create_task', NULL, 'onboarding_specialist',
   '{"title": "Reminder: the HIN has not been issued (requested 10 days ago)", "when": {"all": [{"event_seen": "workflow.timer.s01_hin.reminder_due"}, {"not": {"fact": "hin_present"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "while_held": "skip", "role": "onboarding_specialist", "user_type": "internal"}'),
  (15, 'schedule_event', NULL, NULL,
   '{"event": "workflow.timer.s01_hin.expiry_due", "after": "20 days", "when": {"fact": "hin_needed"}}'),
  (16, 'create_task', NULL, 'onboarding_specialist',
   '{"title": "The HIN request has expired (20 days): decide what to do", "when": {"all": [{"event_seen": "workflow.timer.s01_hin.expiry_due"}, {"not": {"fact": "hin_present"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "while_held": "run", "role": "onboarding_specialist", "user_type": "internal"}'),
  -- an unexpected error from an outside system always goes to the team lead (the case is not stopped by it)
  (20, 'create_task', NULL, NULL,
   '{"title": "LexisNexis lookup failed unexpectedly: check it, then choose what to do", "when": {"fact": "lexisnexis_failed"}, "answers": [{"status": "retry", "label": "Retry", "event": "onboard.setup.restarted"}, {"status": "ignore", "label": "Ignore and continue", "event": "adapters.lookup.responded", "event_status": "ignored", "values": {"lexisnexis_result": {"ignored": true}, "lexisnexis_failed": false}}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  (21, 'create_task', NULL, NULL,
   '{"title": "HIBCC lookup failed unexpectedly: check it, then choose what to do", "when": {"fact": "hibcc_failed"}, "answers": [{"status": "retry", "label": "Retry", "event": "onboard.setup.restarted"}, {"status": "ignore", "label": "Ignore and continue", "event": "adapters.lookup.responded", "event_status": "ignored", "values": {"hibcc_result": {"ignored": true}, "hibcc_failed": false}}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  (22, 'create_task', NULL, NULL,
   '{"title": "NPI registry lookup failed unexpectedly: check it, then choose what to do", "when": {"fact": "npi_failed"}, "answers": [{"status": "retry", "label": "Retry", "event": "onboard.setup.restarted"}, {"status": "ignore", "label": "Ignore and continue", "event": "adapters.lookup.responded", "event_status": "ignored", "values": {"npi_result": {"ignored": true}, "npi_failed": false}}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  (23, 'create_task', NULL, NULL,
   '{"title": "The augmentation score failed unexpectedly: check it, then choose what to do", "when": {"fact": "augmentation_errored"}, "answers": [{"status": "retry", "label": "Retry", "event": "onboard.setup.restarted"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  -- 4. the score, once all the data (the HIN included) is in
  (17, 'call_adapter', 'augmentation.score', NULL, '{"when": {"fact": "augmentation_data_available"}, "inputs": {}}'),
  -- not satisfied: a manual review for staff, and a task for the customer. Step 2 waits for the review, not for the customer.
  (18, 'create_task', NULL, 'onboarding_specialist',
   '{"title": "Review the augmentation: the score is not satisfied", "when": {"fact": "augmentation_not_satisfied"}, "on_complete": {"event": "command_center.augmentation.reviewed"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding_specialist", "user_type": "internal"}'),
  (19, 'create_task', NULL, 'customer_tasks',
   '{"title": "Give us additional details about your organization", "when": {"fact": "augmentation_not_satisfied"}, "on_complete": {"event": "portal.additional_details.provided"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "primary", "user_type": "external"}')
) AS x(position, action_type, operation, queue_key, params) ON true
LEFT JOIN config.adapter_operation o ON o.uid = (
  SELECT ao.uid FROM config.adapter_operation ao JOIN config.adapter ad ON ad.uid = ao.adapter_uid
  WHERE ad.adapter_key || '.' || ao.operation_key = x.operation)
LEFT JOIN config.queue q ON q.queue_key = x.queue_key
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 1 AND s.code = 'S01';

-- ---------------------------------------------------------------- which customer types start on it (all five archetypes)
INSERT INTO config.workflow_for_customer_type
  (created_by, updated_by, config_scope, customer_type_uid, workflow_uid, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'provider', ct.uid, w.uid, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.workflow w, config.customer_type ct
WHERE w.workflow_key = 'onboarding_v2'
  AND ct.customer_type_key IN ('healthcare_network', 'gpo', 'independent_pharmacy', 'ltc_facility', 'other')
  AND NOT EXISTS (SELECT 1 FROM config.workflow_for_customer_type x WHERE x.workflow_uid = w.uid AND x.customer_type_uid = ct.uid);
