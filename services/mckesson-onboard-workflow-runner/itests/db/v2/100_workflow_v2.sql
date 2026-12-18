-- The onboarding workflow ("onboarding_v2"), built one step at a time. Safe to run again while it is a draft. It is the only
-- workflow: the 21-step Provider Solutions workflow was removed, and every customer archetype (healthcare_network, gpo,
-- independent_pharmacy, ltc_facility, other) starts on it. Run it after the scripts in the folder above, and publish it with
-- 190_publish_v2.sql.
--
-- Defined so far (Release 1, flow v2.1: designdocs/wf/WF_V2_Flow.html):
--
--   S01  ON SVOC (from Secure VOC to Sales releasing the case)
--     1. Create the required entities (the onboard.* operations).
--     2. Mandatory opportunity fields (the list is the fact mandatory_fields_present). One missing -> a task for Sales: correct them
--        (the lookups start) or override with a reason. The lookups wait for it.
--     3. Lookups at the same time: NPI, HIBCC and LexisNexis. No HIN at HIBCC -> the system asks HIBCC itself (no task, no timers).
--     4. Sales review, ALWAYS raised once the lookups are done (no score, no gate): Release / Run the lookups again (the step restarts,
--        the earlier answers no longer count) / Cancel the case (a reason and a note; every open task is cancelled).
--     5. Release (command_center.case.released) ends S01. The email check allows every address in release 1 (no action).
--   S02  Step 2: Invitation (starts at the release)
--     1. invite_user (the invitation service). It fails -> a task: Retry / Terminate. It succeeds (okta.invitation.sent) -> two clocks:
--        48 hours (a reminder email to the customer and a task for the Onboarding Specialist) and 72 hours (the link is locked out: a task,
--        Resend or Terminate). A bounce (okta.invitation.bounced) -> a task: correct the address, then Step 2 restarts.
--     2. The customer signs in (portal.customer.signed_in) -> S02 is done.
--     3. At the release, at the same time: a task for the team lead to assign the case to an Onboarding Specialist (command_center.case.assigned
--        sets the owner), and a task for MDM to create the shell account in SAP. The SAP account number then comes back as the event
--        salesforce.account.number_returned (E03), from the UI or an integration, and the engine records it.
--
-- Placeholders (marked in the text as TODO):
--   * TODO(salesforce-project): "Salesforce: Project and one Onboarding Account per site" has no mock yet.
--   * TODO(roles): every task says who it is for (role and user_type). Tasks for "the owner" go to onboarding_specialist until the
--     owner can address a task. The roles are placeholders until they are fixed.
--   * TODO(failed-call): the task of a failed invitation reads executor.call.failed, which does not say which call failed.
--   * No SLA on the user tasks for now; the only timers are the two of Step 2.

-- ---------------------------------------------------------------- the workflow and its draft version
INSERT INTO config.workflow (created_by, updated_by, workflow_key, name, config_scope, description)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboarding_v2', 'Onboarding v2 (preview)', 'provider',
        'The onboarding, built one step at a time. Every customer archetype starts on it.')
ON CONFLICT (workflow_key) DO NOTHING;

INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no, status)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', w.uid, 3, 'draft'
FROM config.workflow w WHERE w.workflow_key = 'onboarding_v2'
ON CONFLICT (workflow_uid, version_no) DO NOTHING;

-- ---------------------------------------------------------------- queues, data field, adapters
INSERT INTO config.queue (created_by, updated_by, queue_key, name, roles, calendar_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'customer_tasks', 'Customer tasks', ARRAY['customer'], c.uid
FROM config.calendar c WHERE c.calendar_key = 'mckesson_business'
ON CONFLICT (queue_key) DO UPDATE SET name = EXCLUDED.name, roles = EXCLUDED.roles, calendar_uid = EXCLUDED.calendar_uid, updated_by = EXCLUDED.updated_by;

-- ---------------------------------------------------------------- events
INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.customer_data.corrected', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Sales corrected the mandatory fields (the values travel with it) or asks for the lookups to run again: Step 1 restarts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.mandatory_fields.overridden', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Sales overrode the missing mandatory fields, with a reason (data.note): the lookups start.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.case.released', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Sales released the case to the customer (the launch): Step 1 is done and Step 2 starts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.shell_account.created', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'MDM created the shell account in SAP (stub values). The account number comes later, as salesforce.account.number_returned (E03).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'okta.invitation.sent', 'okta', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The invitation to the primary contact was sent (valid 72 hours).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.invitation.resend_requested', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Step 2 starts again: the invitation is sent again (a retry after a failure, a resend after the link locked out, or a bounce corrected).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.timer.s02_reminder.due', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The reminder of the invitation is due (48 hours after it was sent). Scheduled by Step 2; arrives like any other event.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.timer.s02_lockout.due', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The invitation link is locked out (72 hours after it was sent). Scheduled by Step 2; arrives like any other event.'),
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
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'milestone.ordering_block_removed.reached', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Handoff readiness: the milestone "Ordering block removed" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.intake.submitted', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user submitted the intake form. The answers (license state, number of owners, existing customer) are what the rules read to decide the required documents.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.secondary_users.invited', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user added secondary users (contacts) of the customer.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.secondary_users.approved', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Sales approved the contacts the customer added.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.documents.complete', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Step 4: every required document was uploaded and passed its validations (a placeholder until Step 4 is built; the Runner can send it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'adapters.intake.classified', 'adapters', NULL, '$.onboarding_id', '$.result', ARRAY['classified', 'error']::text[],
   'The intake form data classifier sorted the answers by data group (each team gets its part). Raised by the classifier (a mock for now).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.intake.closed', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user closed the intake task: the intake is complete from the customer side. Step 3 is done.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.steps_4_to_7.not_built', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Never sent. Stands in for the end of Steps 4 to 7, which are not built yet, so the case stays open instead of closing after Step 3.')
ON CONFLICT (event_type) DO UPDATE SET
  source_system = EXCLUDED.source_system, topic = EXCLUDED.topic, correlation_path = EXCLUDED.correlation_path,
  status_path = EXCLUDED.status_path, statuses = EXCLUDED.statuses, description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- The lookups' answers are recorded by the one list of fields this event may record.
UPDATE config.event_prerequisite_action p
SET params = '{"source": "lookup", "fields": ["lexisnexis_result", "hibcc_result", "npi_result", "lexisnexis_failed", "hibcc_failed", "npi_failed"]}'::jsonb,
    updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM config.event_definition d
WHERE p.event_definition_uid = d.uid AND d.event_type = 'adapters.lookup.responded' AND p.position = 1 AND p.action_type = 'record_values'
  AND p.updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'; -- a row someone edited since the seed is left alone

-- A team lead answers the task of an unexpected error with Retry (onboard.setup.restarted starts S01 again) or Ignore and continue.
-- It sets the failure markers back to "no", forgets the onboard.* events of the earlier run and clears the lookups' answers, so the three
-- lookups are asked again and an old failure does not raise a second task.
UPDATE config.event_prerequisite_action p
SET params = '{"step": "S01", "reset_values": ["lexisnexis_failed", "hibcc_failed", "npi_failed"], "forget_events": ["onboard.%"], "clear_values": ["lexisnexis_result", "hibcc_result", "npi_result"]}'::jsonb,
    updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM config.event_definition d
WHERE p.event_definition_uid = d.uid AND d.event_type = 'onboard.setup.restarted' AND p.position = 1
  AND p.updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'; -- a row someone edited since the seed is left alone

INSERT INTO config.event_prerequisite_action
  (created_by, updated_by, event_definition_uid, position, action_type, params, enabled, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, x.position, x.action_type, x.params::jsonb, true, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM (VALUES
  -- Sales corrected the data (or asks for a rerun): the values are recorded, then Step 1 starts again like a retry
  ('command_center.customer_data.corrected', 1, 'record_values', '{"source": "sales", "fields": ["legal_name", "address", "primary_contact_email", "specialty", "location_count"]}'),
  ('command_center.customer_data.corrected', 2, 'restart_step', '{"step": "S01", "reset_values": ["lexisnexis_failed", "hibcc_failed", "npi_failed"], "forget_events": ["onboard.%"], "clear_values": ["lexisnexis_result", "hibcc_result", "npi_result"]}'),
  ('adapters.intake.classified', 1, 'record_values', '{"source": "system", "fields": ["intake_classification"]}'),
  -- the intake form: which set of documents the answers lead to
  ('portal.intake.submitted', 1, 'record_values', '{"source": "customer", "fields": ["intake_document_set", "license_state", "number_of_owners", "existing_customer"]}'),
  -- the release is the launch decision
  ('command_center.case.released', 1, 'record_decision', '{"kind": "launch", "outcome": "confirmed"}'),
  -- Step 2 starts again: what the earlier run saw (the Okta events, the failure, its two clocks) no longer counts
  ('command_center.invitation.resend_requested', 1, 'restart_step', '{"step": "S02", "forget_events": ["okta.%", "executor.%", "workflow.timer.s02_%"]}')
) AS x(event_type, position, action_type, params)
JOIN config.event_definition d ON d.event_type = x.event_type
ON CONFLICT (event_definition_uid, position) DO UPDATE SET action_type = EXCLUDED.action_type, params = EXCLUDED.params, updated_by = EXCLUDED.updated_by;

-- A team lead names the Onboarding Specialist who owns the case: the completion event carries the user (data.owner_user_uid)
-- and assign_owner sets it on the case (runtime.onboarding_case.owner_user_uid).
INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.case.assigned', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'A team lead assigns the case to an Onboarding Specialist (the owner of the case).')
ON CONFLICT (event_type) DO NOTHING;

INSERT INTO config.event_prerequisite_action
  (created_by, updated_by, event_definition_uid, position, action_type, params, enabled, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, 1, 'assign_owner',
       '{}'::jsonb, true, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.event_definition d WHERE d.event_type = 'command_center.case.assigned'
ON CONFLICT (event_definition_uid, position) DO UPDATE SET action_type = EXCLUDED.action_type, params = EXCLUDED.params, updated_by = EXCLUDED.updated_by;

-- ---------------------------------------------------------------- facts
WITH v AS (
  SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3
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
  ('mandatory_fields_present', 'The mandatory opportunity fields are all present', '{"all": [{"value_present": "legal_name"}, {"value_present": "address"}, {"value_present": "primary_contact_email"}, {"value_present": "specialty"}, {"value_present": "location_count"}]}', 'The list of mandatory fields is this fact (configuration): legal name, address, contact email, specialty, number of locations.'),
  ('mandatory_fields_overridden', 'Sales overrode the missing fields', '{"event_seen": "command_center.mandatory_fields.overridden"}', 'Sales chose to go on without the missing fields, with a reason.'),
  ('mandatory_fields_missing', 'A mandatory field is missing', '{"all": [{"fact": "workflow_started"}, {"not": {"fact": "mandatory_fields_present"}}, {"not": {"fact": "mandatory_fields_overridden"}}]}', 'A mandatory field is missing and Sales has not overridden it: the lookups wait, Sales is asked.'),
  ('mandatory_fields_settled', 'The mandatory fields are settled', '{"all": [{"fact": "workflow_started"}, {"any": [{"fact": "mandatory_fields_present"}, {"fact": "mandatory_fields_overridden"}]}]}', 'The fields are present, or Sales overrode them: the lookups can start.'),
  ('lexisnexis_looked_up', 'LexisNexis has answered', '{"value_present": "lexisnexis_result"}', 'The LexisNexis answer (found or not found) is recorded.'),
  ('hibcc_looked_up', 'HIBCC has answered', '{"value_present": "hibcc_result"}', 'The HIBCC answer (found or not found) is recorded.'),
  ('npi_looked_up', 'The NPI registry has answered', '{"value_present": "npi_result"}', 'The NPI registry''s answer (found or not found) is recorded.'),
  ('hin_present', 'The customer has a HIN', '{"identifier_present": "hin"}', 'A HIN is recorded for the customer: HIBCC''s answer gave one, or HIBCC issued the one requested.'),
  ('hin_needed', 'A HIN has to be requested', '{"all": [{"fact": "hibcc_looked_up"}, {"not": {"fact": "hin_present"}}]}',
   'HIBCC answered and the customer has no HIN: it has to be requested.'),
  ('lookups_done', 'The lookups are done', '{"all": [{"any": [{"fact": "lexisnexis_looked_up"}, {"fact": "lexisnexis_failed"}]}, {"fact": "hibcc_looked_up"}, {"any": [{"fact": "npi_looked_up"}, {"fact": "npi_failed"}]}]}',
   'The three lookups have answered: the case is ready for Sales review. It always goes to Sales, whatever the lookups returned. The HIN does not hold it back.'),
  ('released', 'Sales released the case', '{"event_seen": "command_center.case.released"}', 'Sales released the case to the customer.'),
  ('sales_review_needed', 'The case waits for Sales review', '{"all": [{"fact": "lookups_done"}, {"not": {"fact": "released"}}]}', 'The lookups are done and Sales has not released the case yet.'),
  ('step1_complete', 'Step 1 is complete', '{"fact": "released"}', 'Sales released the case.'),
  ('owner_assigned', 'The case has an owner', '{"event_seen": "command_center.case.assigned"}', 'A team lead assigned an Onboarding Specialist.'),
  ('shell_account_created_in_sap', 'MDM created the shell account in SAP', '{"event_seen": "command_center.shell_account.created"}', 'The MDM task was completed. The account number comes later (E03).'),
  ('invitation_sent', 'The invitation was sent', '{"event_seen": "okta.invitation.sent"}', 'The invitation service sent it: the 48 and 72 hour clocks run from now.'),
  ('invitation_failed', 'The invitation call failed', '{"event_seen": "executor.call.failed"}', 'A call failed for good (a dead letter). TODO(failed-call): the event does not say which call.'),
  ('invitation_bounced', 'The invitation email bounced', '{"event_seen": "okta.invitation.bounced"}', 'Okta reports the invitation email did not arrive.'),
  ('customer_signed_in', 'The customer signed in', '{"event_seen": "portal.customer.signed_in"}', 'The primary contact signed in (E05): Step 2 is done.'),
  ('reminder_due', 'The 48 hour reminder is due', '{"event_seen": "workflow.timer.s02_reminder.due"}', 'Scheduled by Step 2.'),
  ('lockout_due', 'The invitation link is locked out', '{"event_seen": "workflow.timer.s02_lockout.due"}', 'Scheduled by Step 2, 72 hours after the invitation.'),
  ('step2_done', 'Step 2 is done', '{"fact": "customer_signed_in"}', 'The customer signed in.'),
  ('intake_submitted', 'The intake form was submitted', '{"event_seen": "portal.intake.submitted"}', 'The primary user submitted the answers: the documents Step 4 needs are known.'),
  ('secondary_users_invited', 'Secondary users were added', '{"event_seen": "portal.secondary_users.invited"}', 'The primary user added contacts.'),
  ('secondary_users_approved', 'Sales approved the contacts', '{"event_seen": "command_center.secondary_users.approved"}', 'Sales approved the contacts the customer added.'),
  ('documents_complete', 'Every required document is valid', '{"all": [{"document_status": {"document": "w_9", "scan_any_of": ["clean"], "validation_any_of": ["resolved"]}}, {"document_status": {"document": "credit_application", "scan_any_of": ["clean"], "validation_any_of": ["resolved"]}}, {"document_status": {"document": "state_license_copy", "scan_any_of": ["clean"], "validation_any_of": ["resolved"]}}, {"document_status": {"document": "dea_registration_copy", "scan_any_of": ["clean"], "validation_any_of": ["resolved"]}}, {"document_status": {"document": "attestation_letter", "scan_any_of": ["clean"], "validation_any_of": ["resolved"]}}]}', 'Each document of the intake set was uploaded, scanned clean and judged Valid by the team that owns it (Step 4). PLACEHOLDER set until the document catalogue (open item Q3) says which documents a case needs; the small intake set is not told apart yet.'),
  ('intake_closed', 'The intake is closed', '{"event_seen": "portal.intake.closed"}', 'The primary user closed the intake task.'),
  ('intake_classified', 'The intake answers are classified', '{"event_seen": "adapters.intake.classified"}', 'The classifier sorted the answers by data group: each team has its part.'),
  ('step3_done', 'Step 3 is done', '{"all": [{"fact": "intake_closed"}, {"fact": "intake_classified"}]}', 'The primary user closed the intake and the classifier sorted the answers.'),
  ('steps_4_to_7_not_built', 'Steps 4 to 7 are not built yet', '{"event_seen": "workflow.steps_4_to_7.not_built"}', 'Never true: keeps the case open until those steps are built.'),
  ('step4_done', 'Step 4 is done', '{"fact": "documents_complete"}', 'Every required document is valid: each was uploaded and then judged Valid by its owning team.'),
  ('step5_done', 'Step 5 is done', '{"fact": "step5_gate"}', 'Credit and MDM are green and pricing is loaded: the gate to Step 6.'),
  ('step6_done', 'Step 6 is done', '{"all": [{"fact": "account_unlocked"}, {"fact": "test_order_done"}]}', 'The order block is lifted and the test order was placed.'),
  ('step7_done', 'Step 7 is done', '{"fact": "handover_done"}', 'The hand-over was acknowledged.'),
  ('milestone_intake_complete', 'Customer intake complete', '{"fact": "step3_done"}', 'Handoff readiness milestone: reached when the intake was closed and classified.'),
  ('milestone_credit_documents_received', 'Credit documents received', '{"event_seen": "milestone.credit_documents_received.reached"}', 'Handoff readiness milestone: reached when the event milestone.credit_documents_received.reached has been seen.'),
  ('milestone_ready_for_credit_review', 'Ready for credit review', '{"event_seen": "milestone.ready_for_credit_review.reached"}', 'Handoff readiness milestone: reached when the event milestone.ready_for_credit_review.reached has been seen.'),
  ('milestone_credit_review_in_progress', 'Credit review in progress', '{"event_seen": "milestone.credit_review_in_progress.reached"}', 'Handoff readiness milestone: reached when the event milestone.credit_review_in_progress.reached has been seen.'),
  ('milestone_credit_decision_complete', 'Credit decision complete', '{"event_seen": "milestone.credit_decision_complete.reached"}', 'Handoff readiness milestone: reached when the event milestone.credit_decision_complete.reached has been seen.'),
  ('milestone_gpo_form_signed', 'GPO enrollment form signed', '{"event_seen": "milestone.gpo_form_signed.reached"}', 'Handoff readiness milestone: reached when the event milestone.gpo_form_signed.reached has been seen.'),
  ('milestone_manufacturer_declarations_signed', 'Manufacturer declarations signed', '{"event_seen": "milestone.manufacturer_declarations_signed.reached"}', 'Handoff readiness milestone: reached when the event milestone.manufacturer_declarations_signed.reached has been seen.'),
  ('milestone_gpo_enrollment_complete', 'GPO enrollment complete', '{"event_seen": "milestone.gpo_enrollment_complete.reached"}', 'Handoff readiness milestone: reached when the event milestone.gpo_enrollment_complete.reached has been seen.'),
  ('milestone_manufacturer_responses_received', 'Manufacturer responses received', '{"event_seen": "milestone.manufacturer_responses_received.reached"}', 'Handoff readiness milestone: reached when the event milestone.manufacturer_responses_received.reached has been seen.'),
  ('milestone_pricing_complete', 'Pricing complete', '{"event_seen": "milestone.pricing_complete.reached"}', 'Handoff readiness milestone: reached when the event milestone.pricing_complete.reached has been seen.'),
  ('milestone_shell_account_requested', 'Shell account requested', '{"fact": "released"}', 'Handoff readiness milestone: the request goes out with the release, at the same time as the invitation.'),
  ('milestone_shell_account_created', 'Shell account created', '{"event_seen": "salesforce.account.number_returned"}', 'Handoff readiness milestone: the SAP account number came back (E03) and the engine recorded it.'),
  ('milestone_ordering_block_removed', 'Ordering block removed', '{"event_seen": "milestone.ordering_block_removed.reached"}', 'Handoff readiness milestone: reached when the event milestone.ordering_block_removed.reached has been seen.')
) AS f(fact_key, label, expression, description)
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label, scope = EXCLUDED.scope, expression = EXCLUDED.expression, rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- ---------------------------------------------------------------- rules this version pins
-- The rule engine reads the pinned markdown. The rule ids use dashes (credit-application), the keys here underscores.
-- Approved by the dev approver, who is not the author (rule_version_approved_by_ck). required_documents also reads the list
-- documents-per-archetype, which is not pinned yet: the local engine reads it from the seed files (see app/rules/engine.py).
INSERT INTO config.rule (created_by, updated_by, rule_key, name, kind, owner_function, description)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'credit_application', 'Credit application', 'decision', 'Credit', 'Pinned by onboarding_v2 version 3 (the rule engine evaluates it).')
ON CONFLICT (rule_key) DO NOTHING;
INSERT INTO config.rule_version (created_by, updated_by, rule_uid, version_no, expression, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', r.uid, 1, '{"format": "markdown", "markdown": "---\nid: credit-application\nname: Credit application by number of owners\nkind: decision rule\nowner: Credit\nversion: 1\neffective: 2026-01-01\nuses: [existing_customer, number_of_owners]\nproduces: [credit_application]\n---\n\n## What It Does\n\nDecides which credit application a customer is asked to complete, based on whether they already have an account and how many owners they have.\n\n## Rule\n\n1. If the customer is an existing customer with more than 1 owner, ask for a Full application.\n2. If the customer is an existing customer, ask for None.\n3. If the number of owners is 1, ask for a Short form.\n4. Otherwise, ask for a Full application.\n\n## Examples\n\n| Example              | Existing customer | Number of owners | Credit application |\n| -------------------- | ----------------- | ---------------- | ------------------ |\n| Existing, one owner  | Yes               | 1                | None               |\n| Existing, two owners | Yes               | 2                | Full application   |\n| New, one owner       | No                | 1                | Short form         |\n| New, three owners    | No                | 3                | Full application   |\n\n## Notes\n\nSample data: the owner bands and application names are placeholders.\n", "effective_date": "2026-01-01", "author": "Credit"}'::jsonb, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.rule r WHERE r.rule_key = 'credit_application'
ON CONFLICT (rule_uid, version_no) DO NOTHING;
INSERT INTO config.workflow_version_rule (created_by, updated_by, workflow_version_uid, rule_uid, rule_version_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', wv.uid, r.uid, rv.uid
FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid, config.rule r
JOIN config.rule_version rv ON rv.rule_uid = r.uid AND rv.status = 'approved'
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3 AND r.rule_key = 'credit_application'
ON CONFLICT (workflow_version_uid, rule_uid) DO NOTHING;

INSERT INTO config.rule (created_by, updated_by, rule_key, name, kind, owner_function, description)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'required_documents', 'Required documents', 'decision', 'Onboarding', 'Pinned by onboarding_v2 version 3 (the rule engine evaluates it).')
ON CONFLICT (rule_key) DO NOTHING;
INSERT INTO config.rule_version (created_by, updated_by, rule_uid, version_no, expression, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', r.uid, 1, '{"format": "markdown", "markdown": "---\nid: required-documents\nname: Required documents\nkind: data requirement\nowner: Onboarding\nversion: 1\neffective: 2026-01-01\nuses: [archetype, license_state]\nproduces: [required_documents]\nlists: [documents-per-archetype]\n---\n\n## What It Does\n\nDecides which documents a customer is asked to provide, from the documents for their customer type and the license state.\n\n## Rule\n\n1. Always ask for the documents listed for the customer''s archetype in the Documents per archetype list.\n2. For every license state, ask for a State license copy.\n\n## Examples\n\n| Example                 | Customer type        | License state | Required documents                                          |\n| ----------------------- | -------------------- | ------------- | ----------------------------------------------------------- |\n| Pharmacy in Texas       | Independent pharmacy | Texas         | W-9, Bank statement, State license copy                     |\n| Pharmacy in Ohio        | Independent pharmacy | Ohio          | W-9, Bank statement, State license copy                     |\n| GPO in Colorado         | GPO                  | Colorado      | W-9, State license copy                                     |\n| LTC facility in Florida | LTC facility         | Florida       | W-9, Bank statement, Credit application, State license copy |\n\n## Notes\n\nSample data: document names are placeholders. This rule does not ask Ohio customers for the TDDD license yet.\n", "effective_date": "2026-01-01", "author": "Onboarding"}'::jsonb, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.rule r WHERE r.rule_key = 'required_documents'
ON CONFLICT (rule_uid, version_no) DO NOTHING;
INSERT INTO config.workflow_version_rule (created_by, updated_by, workflow_version_uid, rule_uid, rule_version_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', wv.uid, r.uid, rv.uid
FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid, config.rule r
JOIN config.rule_version rv ON rv.rule_uid = r.uid AND rv.status = 'approved'
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3 AND r.rule_key = 'required_documents'
ON CONFLICT (workflow_version_uid, rule_uid) DO NOTHING;

-- the facts that read the rules (a fact that names a rule is satisfied when the engine has an answer for it)
WITH v AS (
  SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, f.fact_key, f.label, 'onboarding', f.expression::jsonb, r.uid, f.description
FROM v
CROSS JOIN (VALUES
  ('credit_application_decided', 'The credit application is decided', 'credit_application', '{"rule_satisfied": "credit_application"}', 'The rule credit_application has an answer: short form, full application or none.'),
  ('required_documents_known', 'The required documents are decided', 'required_documents', '{"rule_satisfied": "required_documents"}', 'The rule required_documents has an answer for the intake answers (the Runner shows which documents it would ask for; Step 4 still asks for its fixed list).')
) AS f(fact_key, label, rule_key, expression, description)
JOIN config.rule r ON r.rule_key = f.rule_key
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label, expression = EXCLUDED.expression, rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;


-- ---------------------------------------------------------------- handoff readiness
-- The milestones each function needs, in order. Done when its fact is true; the next one is the first not done.
-- The functions are listed for Provider Solutions (phase 1 has one internal tenant); product may vary them by customer type later.
INSERT INTO config.milestone
  (created_by, updated_by, workflow_version_uid, function_key, function_label, function_position, position, milestone_key, label, fact_key)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, m.function_key, m.function_label, m.function_position, m.position, m.milestone_key, m.label, m.fact_key
FROM (SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
      WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3) v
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
  WHERE w.workflow_key = 'onboarding_v2' AND v.version_no = 3);
DELETE FROM config.dependency WHERE workflow_step_uid IN (
  SELECT s.uid FROM config.workflow_step s JOIN config.workflow_version v ON v.uid = s.workflow_version_uid
  JOIN config.workflow w ON w.uid = v.workflow_uid WHERE w.workflow_key = 'onboarding_v2' AND v.version_no = 3);
DELETE FROM config.workflow_step_action WHERE workflow_step_uid IN (
  SELECT s.uid FROM config.workflow_step s JOIN config.workflow_version v ON v.uid = s.workflow_version_uid
  JOIN config.workflow w ON w.uid = v.workflow_uid WHERE w.workflow_key = 'onboarding_v2' AND v.version_no = 3);

WITH v AS (
  SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3
)
INSERT INTO config.workflow_step
  (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when, group_label, position, description, documents)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, s.step_key, s.code, s.name, 'onboarding', s.who::text[], s.done_when::jsonb, s.group_label, s.position, s.description, '[]'::jsonb
FROM v
CROSS JOIN (VALUES
  ('on_svoc', 'S01', 'ON SVOC', '{system,sales}', '{"fact": "step1_complete"}', 'Step 1', 1,
   'Starts when: the onboarding exists (Sales moved the opportunity to Secure VOC). Done when: Sales released the case. The step creates the onboarding''s entities and checks the mandatory fields (a missing one gives Sales a task: correct it or override it with a reason). It then asks NPI, HIBCC and LexisNexis at the same time; a HIN HIBCC does not have is requested by the system itself. The case always goes to Sales review when the lookups are done: release, run the lookups again, or cancel the case. Material inputs: legal name, address, NPI. If an input changes: Sales runs the lookups again.'),
  ('step_2', 'S02', 'Step 2: Invitation', '{system,onboarding_specialist}', '{"fact": "step2_done"}', 'Step 2', 2,
   'Starts when: Sales released the case. Done when: the customer signed in. The invitation service invites the primary contact (valid 72 hours); a failed call gives a task (retry or terminate). After 48 hours without sign-in the customer gets a reminder and the Onboarding Specialist a task; after 72 hours the link is locked out and a task offers Resend or Terminate; a bounce gives a task to correct the address, then the step restarts. At the release, at the same time, a team lead assigns the case to an Onboarding Specialist and MDM creates the shell account in SAP. Material inputs: contact email. If an input changes: not defined yet.'),
  ('step_3', 'S03', 'Step 3: Customer setup', '{customer,sales}', '{"fact": "step3_done"}', 'Step 3', 3, 'Starts when: the customer signed in. Done when: the primary user closed the intake task and the classifier sorted the answers (a mock). The primary user answers the intake form (the answers decide the required documents), may add secondary users (Sales approves them), and closes the intake once every document of Step 4 has passed.'),
  ('step_4', 'S04', 'Step 4: Documents', '{customer}', '{"fact": "step4_done"}', 'Step 4', 4, 'Starts when: the intake form was submitted. Done when: every required document is valid. The customer uploads each document (a task for the primary contact); once it scans clean, a separate task goes to the team that owns that document type (config.document_type.owner_role): Valid, or Not valid with a note, which asks the customer to upload it again. The document set is a placeholder until the catalogue exists (open item Q3).'),
  ('step_5', 'S05', 'Step 5: Team review', '{system}', '{"fact": "step5_done"}', 'Step 5', 5, 'Starts when: the intake is classified. Done when: Credit and MDM are green and the approved pricing is loaded (Technology, GPO enrollment, Manufacturer Declaration and Customer Success do not block). Each function is a task for its team on its own start condition (MDM waits for Credit, pricing, the intake and GPO enrollment; GPO enrollment waits for the account number and the HIN). A failure gives the team lead a task (Terminate / Restart with a reason / Return to onboarding); a problem gives the case owner a task. Credit declined: Sales decides; the override is off for every customer type until Credit agrees.'),
  ('step_6', 'S06', 'Step 6: Order block', '{mdm_specialist}', '{"fact": "step6_done"}', 'Step 6', 6, 'Starts when: Step 5 is done. Done when: the test order was placed after the order block was lifted. MDM confirms the lift; the server check refuses it with a new task for each refusal, listing what is missing (the HIN, the approved pricing, credit), or unlocks through Salesforce, once. The specialist then places the test order; Master data may reject the account (E18): MDM fixes it and the lift is asked again.'),
  ('step_7', 'S07', 'Step 7: First order and close', '{system}', '{"fact": "step7_done"}', 'Step 7', 7, 'Starts when: Step 6 is done. Done when: Sales and Account Management acknowledged the hand-over. The first order (E27) records the success and starts the 10 day support period; 30 days with no first order only tells the team lead.')
) AS s(step_key, code, name, who, done_when, group_label, position, description)
ON CONFLICT (workflow_version_uid, step_key) DO UPDATE SET
  code = EXCLUDED.code, name = EXCLUDED.name, who = EXCLUDED.who, done_when = EXCLUDED.done_when, group_label = EXCLUDED.group_label,
  position = EXCLUDED.position, description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- the documents Step 4 needs: a stand-in for the catalogue (open item Q3, Connor), all of them for now
UPDATE config.workflow_step s SET documents = '[{"type": "w_9"}, {"type": "credit_application"}, {"type": "state_license_copy"}, {"type": "dea_registration_copy"}, {"type": "attestation_letter"}]'::jsonb
FROM config.workflow_version wv, config.workflow w
WHERE wv.uid = s.workflow_version_uid AND w.uid = wv.workflow_uid
  AND w.workflow_key = 'onboarding_v2' AND wv.version_no = 3 AND s.step_key = 'step_4';

-- when each step starts
WITH d AS (
  INSERT INTO config.dependency (created_by, updated_by, workflow_step_uid, label, condition, is_material, position)
  SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.label, x.condition::jsonb, false, 1
  FROM config.workflow_step s
  JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  JOIN (VALUES
    ('on_svoc', 'The onboarding exists', '{"fact": "onboarding_exists"}', 'onboarding_exists'),
    ('step_2', 'Step 1 is complete', '{"fact": "step1_complete"}', 'step1_complete'),
    ('step_3', 'The customer signed in', '{"fact": "step2_done"}', 'step2_done'),
    ('step_4', 'The intake form was submitted', '{"fact": "intake_submitted"}', 'intake_submitted'),
    ('step_5', 'The intake is classified', '{"fact": "intake_classified"}', 'intake_classified'),
    ('step_6', 'Step 5 is done', '{"fact": "step5_done"}', 'step5_done'),
    ('step_7', 'Step 6 is done', '{"fact": "step6_done"}', 'step6_done')
  ) AS x(step_key, label, condition, fact_key) ON x.step_key = s.step_key
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3
  RETURNING uid, workflow_step_uid, label
)
INSERT INTO config.dependency_fact (created_by, updated_by, dependency_uid, fact_definition_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, fd.uid
FROM d
JOIN config.workflow_step s ON s.uid = d.workflow_step_uid
JOIN config.fact_definition fd ON fd.workflow_version_uid = s.workflow_version_uid
 AND fd.fact_key = CASE d.label WHEN 'The onboarding exists' THEN 'onboarding_exists' WHEN 'Step 1 is complete' THEN 'step1_complete' WHEN 'The customer signed in' THEN 'step2_done' WHEN 'The intake form was submitted' THEN 'intake_submitted' WHEN 'The intake is classified' THEN 'intake_classified' WHEN 'Step 5 is done' THEN 'step5_done' WHEN 'Step 6 is done' THEN 'step6_done' END
ON CONFLICT (dependency_uid, fact_definition_uid) DO NOTHING;

-- ---------------------------------------------------------------- the actions of S01
-- All fire on an event: once their "when" is true while the step runs, queued once (see workflow_engine/actions.py).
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
  -- 2. the mandatory fields: a missing one is a task for Sales. The lookups start when none is missing, or Sales overrode it
  (11, 'create_task', NULL, NULL,
   '{"title": "Mandatory fields are missing: correct them, or override with a reason", "when": {"fact": "mandatory_fields_missing"}, "answers": [{"status": "corrected", "label": "Fields corrected", "event": "command_center.customer_data.corrected", "ask_values": ["legal_name", "address", "primary_contact_email", "specialty", "location_count"]}, {"status": "override", "label": "Override with a reason", "event": "command_center.mandatory_fields.overridden", "requires_note": true}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "sales.account_manager", "user_type": "internal"}'),
  -- 3. the three lookups, at the same time, once the workflow has started and the mandatory fields are settled
  (8, 'call_adapter', 'lexisnexis.lookup', NULL,
   '{"when": {"fact": "mandatory_fields_settled"}, "inputs": {"legal_name": {"field": "legal_name"}, "address": {"field": "address"}}}'),
  (9, 'call_adapter', 'hibcc.lookup', NULL,
   '{"when": {"fact": "mandatory_fields_settled"}, "inputs": {"legal_name": {"field": "legal_name"}, "address": {"field": "address"}}}'),
  (10, 'call_adapter', 'npi.lookup', NULL,
   '{"when": {"fact": "mandatory_fields_settled"}, "inputs": {"npi": {"identifier": "npi"}}}'),
  -- 4. no HIN: the system asks HIBCC to issue one (no task, no timers). HIBCC answers later with hibcc.hin.issued, which records it.
  (12, 'call_adapter', 'hibcc.request_hin', NULL,
   '{"when": {"fact": "hin_needed"}, "inputs": {"legal_name": {"field": "legal_name"}, "address": {"field": "address"}}}'),
  -- an unexpected error from an outside system always goes to the team lead (the case is not stopped by it)
  (20, 'create_task', NULL, NULL,
   '{"title": "LexisNexis lookup failed unexpectedly: check it, then choose what to do", "when": {"fact": "lexisnexis_failed"}, "answers": [{"status": "retry", "label": "Retry", "event": "onboard.setup.restarted"}, {"status": "ignore", "label": "Ignore and continue", "event": "adapters.lookup.responded", "event_status": "ignored", "values": {"lexisnexis_result": {"ignored": true}, "lexisnexis_failed": false}}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  (21, 'create_task', NULL, NULL,
   '{"title": "HIBCC lookup failed unexpectedly: check it, then choose what to do", "when": {"fact": "hibcc_failed"}, "answers": [{"status": "retry", "label": "Retry", "event": "onboard.setup.restarted"}, {"status": "ignore", "label": "Ignore and continue", "event": "adapters.lookup.responded", "event_status": "ignored", "values": {"hibcc_result": {"ignored": true}, "hibcc_failed": false}}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  (22, 'create_task', NULL, NULL,
   '{"title": "NPI registry lookup failed unexpectedly: check it, then choose what to do", "when": {"fact": "npi_failed"}, "answers": [{"status": "retry", "label": "Retry", "event": "onboard.setup.restarted"}, {"status": "ignore", "label": "Ignore and continue", "event": "adapters.lookup.responded", "event_status": "ignored", "values": {"npi_result": {"ignored": true}, "npi_failed": false}}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  -- 5. the lookups are done: the case ALWAYS goes to Sales review, whatever they returned
  (30, 'create_task', NULL, NULL,
   '{"title": "Sales review of what was found: release the case, run the lookups again, or cancel it", "when": {"fact": "sales_review_needed"}, "answers": [{"status": "release", "label": "Release to the customer (the launch)", "event": "command_center.case.released"}, {"status": "rerun", "label": "Run the lookups again", "event": "command_center.customer_data.corrected"}, {"status": "cancel", "label": "Cancel the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "sales.account_manager", "user_type": "internal"}')
) AS x(position, action_type, operation, queue_key, params) ON true
LEFT JOIN config.adapter_operation o ON o.uid = (
  SELECT ao.uid FROM config.adapter_operation ao JOIN config.adapter ad ON ad.uid = ao.adapter_uid
  WHERE ad.adapter_key || '.' || ao.operation_key = x.operation)
LEFT JOIN config.queue q ON q.queue_key = x.queue_key
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3 AND s.code = 'S01';

-- ---------------------------------------------------------------- the actions of S02 (the invitation)
INSERT INTO config.notification_template (created_by, updated_by, template_key, channel, language, subject, body)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'invitation_reminder', 'email', 'en', 'Your invitation is waiting',
   'Your invitation to onboard with McKesson (reference {{onboarding_ref}}) has not been used yet. Please sign in with the link in the invitation email before it expires.')
ON CONFLICT (template_key, channel, language) DO UPDATE SET subject = EXCLUDED.subject, body = EXCLUDED.body, updated_by = EXCLUDED.updated_by;

INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, notification_template_uid, notification_audience_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.position, 'on_event', x.action_type, t.uid, au.uid, x.params::jsonb
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN (VALUES
  -- 1. the invitation, as soon as Sales released the case. It runs again each time the step restarts
  (1, 'invite_user', NULL, NULL, '{"when": {"fact": "step1_complete"}}'),
  -- 2. once it was sent: the 48 hour reminder and the 72 hour lock-out are scheduled
  (2, 'schedule_event', NULL, NULL, '{"event": "workflow.timer.s02_reminder.due", "after": "48 hours", "when": {"fact": "invitation_sent"}}'),
  (3, 'schedule_event', NULL, NULL, '{"event": "workflow.timer.s02_lockout.due", "after": "72 hours", "when": {"fact": "invitation_sent"}}'),
  (4, 'send_notice', 'invitation_reminder', 'customer', '{"when": {"all": [{"fact": "reminder_due"}, {"not": {"fact": "customer_signed_in"}}]}, "variables": {"onboarding_ref": {"case": "opportunity_id"}}}'),
  (5, 'create_task', NULL, NULL,
   '{"open_question": "Open item Q6: who gets this task is not decided (the Onboarding Specialist, as in the flow, or the team lead, as in the 9 December definition).", "title": "48 hours, no sign-in: reach out to the customer", "when": {"all": [{"fact": "reminder_due"}, {"not": {"fact": "customer_signed_in"}}]}, "answers": [{"status": "contacted", "label": "Customer contacted"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.specialist", "user_type": "internal"}'),
  -- 3. the invitation did not go out (a dead letter), bounced, or the link is locked out
  (6, 'create_task', NULL, NULL,
   '{"title": "The invitation call failed: retry it, or terminate the case", "when": {"all": [{"fact": "invitation_failed"}, {"not": {"fact": "invitation_sent"}}]}, "answers": [{"status": "retry", "label": "Retry the invitation", "event": "command_center.invitation.resend_requested"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.specialist", "user_type": "internal"}'),
  (7, 'create_task', NULL, NULL,
   '{"open_question": "Open item Q6: who gets this task is not decided (the Onboarding Specialist, as in the flow, or the team lead, as in the 9 December definition).", "title": "The invitation bounced: correct the address in Salesforce, then send it again", "when": {"all": [{"fact": "invitation_bounced"}, {"not": {"fact": "customer_signed_in"}}]}, "answers": [{"status": "corrected", "label": "Address corrected: send the invitation again", "event": "command_center.invitation.resend_requested"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.specialist", "user_type": "internal"}'),
  (8, 'create_task', NULL, NULL,
   '{"open_question": "Open item Q6: who gets this task is not decided (the Onboarding Specialist, as in the flow, or the team lead). Who contacts the customer after 72 hours is also open.", "title": "72 hours: the invitation link is locked out. Resend it, or terminate the case", "when": {"all": [{"fact": "lockout_due"}, {"not": {"fact": "customer_signed_in"}}]}, "answers": [{"status": "resend", "label": "Resend the invitation", "event": "command_center.invitation.resend_requested"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.specialist", "user_type": "internal"}'),
  -- 4. at the release, at the same time: who owns the case, and the shell account. Nothing waits for them
  (9, 'create_task', NULL, NULL,
   '{"title": "Assign the case: pick the Onboarding Specialist who owns it", "when": {"all": [{"fact": "step1_complete"}, {"not": {"fact": "owner_assigned"}}]}, "answers": [{"status": "assign", "label": "Assign an Onboarding Specialist as the case owner", "event": "command_center.case.assigned", "ask_owner": true, "owner_role": "onboarding.specialist"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  (10, 'create_task', NULL, NULL,
   '{"title": "Create the shell account (stub values) in SAP", "open_question": "How the SAP account number gets back to OnBoard is not decided (a person typing it in, Salesforce or SAP through an integration, or OnBoard reading it). Open item Q9. Until then the number is sent as the event salesforce.account.number_returned by hand.", "when": {"all": [{"fact": "step1_complete"}, {"not": {"fact": "shell_account_created_in_sap"}}]}, "answers": [{"status": "created", "label": "Done: account created in SAP (the number is recorded when it comes back)", "event": "command_center.shell_account.created"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "mdm.specialist", "user_type": "internal"}')
) AS x(position, action_type, template_key, audience_key, params) ON true
LEFT JOIN config.notification_template t ON t.template_key = x.template_key AND t.channel = 'email' AND t.language = 'en'
LEFT JOIN config.notification_audience au ON au.audience_key = x.audience_key
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3 AND s.code = 'S02';

-- ---------------------------------------------------------------- the actions of S03 (customer setup: the intake)
INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, queue_uid, adapter_operation_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.position, 'on_event', x.action_type, NULL, o.uid, x.params::jsonb
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN (VALUES
  (1, 'create_task', NULL, NULL,
   '{"title": "Intake form: answer the questionnaire", "when": {"fact": "customer_signed_in"}, "answers": [{"status": "submitted", "label": "Submit the answers: the rules decide which documents are required", "event": "portal.intake.submitted", "ask_values": ["license_state", "number_of_owners", "existing_customer"], "values": {"intake_document_set": "full"}}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "primary", "user_type": "external"}'),
  (2, 'create_task', NULL, NULL,
   '{"title": "Invite secondary users (only the primary user can)", "when": {"fact": "customer_signed_in"}, "open_question": "Open item Q2: whether the primary user fills in the whole intake form or hands sections to secondary users is not decided. Whether secondary users are enabled is a setting that is not built: this task is always raised.", "answers": [{"status": "added", "label": "Contacts added", "event": "portal.secondary_users.invited"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "primary", "user_type": "external"}'),
  (3, 'create_task', NULL, NULL,
   '{"title": "Approve each contact the customer added", "when": {"all": [{"fact": "secondary_users_invited"}, {"not": {"fact": "secondary_users_approved"}}]}, "answers": [{"status": "approved", "label": "Contacts approved", "event": "command_center.secondary_users.approved"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "sales.account_manager", "user_type": "internal"}'),
  (4, 'create_task', NULL, NULL,
   '{"title": "Close the intake: it is complete from your side", "when": {"all": [{"fact": "intake_submitted"}, {"fact": "documents_complete"}, {"not": {"fact": "intake_closed"}}]}, "open_question": "The documents are Step 4, which is not built yet: the Runner can send portal.documents.complete (Play an event) to stand for them.", "answers": [{"status": "closed", "label": "Close the intake task", "event": "portal.intake.closed"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "primary", "user_type": "external"}'),
  -- the intake is closed: the classifier (a mock adapter) sorts the answers by data group and queues adapters.intake.classified
  (5, 'call_adapter', 'intake.classify', NULL,
   '{"when": {"fact": "intake_closed"}, "inputs": {"document_set": {"field": "intake_document_set"}}}')
) AS x(position, action_type, operation, audience_key, params) ON true
LEFT JOIN config.adapter_operation o ON o.uid = (
  SELECT ao.uid FROM config.adapter_operation ao JOIN config.adapter ad ON ad.uid = ao.adapter_uid
  WHERE ad.adapter_key || '.' || ao.operation_key = x.operation)
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3 AND s.code = 'S03';


-- ---------------------------------------------------------------- Step 5: the team review (V2.1)
-- Each function (Credit, MDM, GPO enrollment, Manufacturer Declaration, Technology, Customer Success) starts on its own
-- start condition (a fact <function>_start: V2.1 defaults, until the conditions Connor is working on replace them, open item Q3),
-- and reports its outcome with the event command_center.<function>.reported, recorded as the decision <function>_function:
-- green, failed, exception, restarted (credit also declined and green_overridden). A failed function gives the team lead a task
-- (Terminate the case / Restart the task, with a reason / Return to onboarding). An exception gives the case owner a task (send
-- the work back, or terminate). A restart is a new version of the decision, so the function's task is asked again (generation_of).
-- The gate to Step 6 is Credit and MDM green and pricing loaded: Technology, GPO and Customer Success never block.
INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.credit.reported', 'command_center', NULL, '$.onboarding_id', '$.status', ARRAY['green', 'failed', 'exception', 'restarted', 'declined', 'green_overridden']::text[],
   'Credit reports its outcome (a person answers the Credit task): green, failed, exception, or restarted by the team lead.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.mdm.reported', 'command_center', NULL, '$.onboarding_id', '$.status', ARRAY['green', 'failed', 'exception', 'restarted']::text[],
   'MDM reports its outcome (a person answers the MDM task): green, failed, exception, or restarted by the team lead.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.gpoe.reported', 'command_center', NULL, '$.onboarding_id', '$.status', ARRAY['green', 'failed', 'exception', 'restarted']::text[],
   'GPO enrollment reports its outcome (a person answers the GPO enrollment task): green, failed, exception, or restarted by the team lead.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.gpom.reported', 'command_center', NULL, '$.onboarding_id', '$.status', ARRAY['green', 'failed', 'exception', 'restarted']::text[],
   'Manufacturer Declaration reports its outcome (a person answers the Manufacturer Declaration task): green, failed, exception, or restarted by the team lead.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.tech.reported', 'command_center', NULL, '$.onboarding_id', '$.status', ARRAY['green', 'failed', 'exception', 'restarted']::text[],
   'Technology reports its outcome (a person answers the Technology task): green, failed, exception, or restarted by the team lead.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.cs.reported', 'command_center', NULL, '$.onboarding_id', '$.status', ARRAY['green', 'failed', 'exception', 'restarted']::text[],
   'Customer Success reports its outcome (a person answers the Customer Success task): green, failed, exception, or restarted by the team lead.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.customer_center.requested', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary contact asked for Customer Center access: a ticket goes to the Customer Center team.')
ON CONFLICT (event_type) DO NOTHING;

INSERT INTO config.event_prerequisite_action
  (created_by, updated_by, event_definition_uid, position, action_type, params, enabled, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, x.position, x.action_type, x.params::jsonb, true, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM (VALUES
  ('command_center.credit.reported', 1, 'record_decision', '{"kind": "credit_function", "outcome_from": "status"}'),
  ('command_center.mdm.reported', 1, 'record_decision', '{"kind": "mdm_function", "outcome_from": "status"}'),
  ('command_center.gpoe.reported', 1, 'record_decision', '{"kind": "gpoe_function", "outcome_from": "status"}'),
  ('command_center.gpom.reported', 1, 'record_decision', '{"kind": "gpom_function", "outcome_from": "status"}'),
  ('command_center.tech.reported', 1, 'record_decision', '{"kind": "tech_function", "outcome_from": "status"}'),
  ('command_center.cs.reported', 1, 'record_decision', '{"kind": "cs_function", "outcome_from": "status"}')
) AS x(event_type, position, action_type, params)
JOIN config.event_definition d ON d.event_type = x.event_type
ON CONFLICT (event_definition_uid, position) DO UPDATE SET action_type = EXCLUDED.action_type, params = EXCLUDED.params, updated_by = EXCLUDED.updated_by;

WITH v AS (
  SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, f.fact_key, f.label, 'onboarding', f.expression::jsonb, NULL, f.description
FROM v
CROSS JOIN (VALUES
  ('pricing_loaded', '"Approved pricing is loaded"', '{"event_seen": "salesforce.pricing.approved"}', '"Salesforce E04: the approved pricing arrived."'),
  ('customer_center_requested', '"Customer Center access was requested"', '{"event_seen": "command_center.customer_center.requested"}', '"The primary contact asked for access."'),
  ('paperwork_signed', '"The paperwork is signed"', '{"document_signed": "credit_application"}', '"The credit application is signed (DocuSign E09). Customer Center access is held until then."'),
  ('credit_decline_override_enabled', '"Credit decline can be overridden for this customer type"', '{"customer_type_in": ["__none__"]}', '"Per customer type, off for every type until Credit agrees: put the customer types that may override in this list."'),
  ('credit_start', '"Credit can start"', '{"fact": "intake_classified"}', '"The V2.1 start condition of Credit. A placeholder until the per-customer conditions (open item Q3) replace it."'),
  ('credit_green', '"Credit is green"', '{"decision_is": {"kind": "credit_function", "outcomes": ["green", "green_overridden"]}}', '"Credit passed."'),
  ('credit_failed', '"Credit failed"', '{"decision_is": {"kind": "credit_function", "outcomes": ["failed"]}}', '"The Credit task failed: the team lead decides."'),
  ('credit_exception', '"Credit needs attention"', '{"decision_is": {"kind": "credit_function", "outcomes": ["exception"]}}', '"Credit found a problem: the case owner handles it."'),
  ('credit_open', '"Credit is being worked"', '{"all": [{"fact": "credit_start"}, {"not": {"decision_is": {"kind": "credit_function", "outcomes": ["green", "green_overridden", "failed", "exception", "declined"]}}}]}', '"Credit can start and has no outcome (or was restarted)."'),
  ('mdm_start', '"MDM can start"', '{"all": [{"fact": "credit_green"}, {"fact": "pricing_loaded"}, {"fact": "intake_classified"}, {"fact": "gpoe_green"}]}', '"The V2.1 start condition of MDM. A placeholder until the per-customer conditions (open item Q3) replace it."'),
  ('mdm_green', '"MDM is green"', '{"decision_is": {"kind": "mdm_function", "outcomes": ["green", "green_overridden"]}}', '"MDM passed."'),
  ('mdm_failed', '"MDM failed"', '{"decision_is": {"kind": "mdm_function", "outcomes": ["failed"]}}', '"The MDM task failed: the team lead decides."'),
  ('mdm_exception', '"MDM needs attention"', '{"decision_is": {"kind": "mdm_function", "outcomes": ["exception"]}}', '"MDM found a problem: the case owner handles it."'),
  ('mdm_open', '"MDM is being worked"', '{"all": [{"fact": "mdm_start"}, {"not": {"decision_is": {"kind": "mdm_function", "outcomes": ["green", "green_overridden", "failed", "exception", "declined"]}}}]}', '"MDM can start and has no outcome (or was restarted)."'),
  ('gpoe_start', '"GPO enrollment can start"', '{"all": [{"value_present": "sap_account_number"}, {"identifier_present": "hin"}, {"fact": "intake_classified"}]}', '"The V2.1 start condition of GPO enrollment. A placeholder until the per-customer conditions (open item Q3) replace it."'),
  ('gpoe_green', '"GPO enrollment is green"', '{"decision_is": {"kind": "gpoe_function", "outcomes": ["green", "green_overridden"]}}', '"GPO enrollment passed."'),
  ('gpoe_failed', '"GPO enrollment failed"', '{"decision_is": {"kind": "gpoe_function", "outcomes": ["failed"]}}', '"The GPO enrollment task failed: the team lead decides."'),
  ('gpoe_exception', '"GPO enrollment needs attention"', '{"decision_is": {"kind": "gpoe_function", "outcomes": ["exception"]}}', '"GPO enrollment found a problem: the case owner handles it."'),
  ('gpoe_open', '"GPO enrollment is being worked"', '{"all": [{"fact": "gpoe_start"}, {"not": {"decision_is": {"kind": "gpoe_function", "outcomes": ["green", "green_overridden", "failed", "exception", "declined"]}}}]}', '"GPO enrollment can start and has no outcome (or was restarted)."'),
  ('gpom_start', '"Manufacturer Declaration can start"', '{"fact": "intake_classified"}', '"The V2.1 start condition of Manufacturer Declaration. A placeholder until the per-customer conditions (open item Q3) replace it."'),
  ('gpom_green', '"Manufacturer Declaration is green"', '{"decision_is": {"kind": "gpom_function", "outcomes": ["green", "green_overridden"]}}', '"Manufacturer Declaration passed."'),
  ('gpom_failed', '"Manufacturer Declaration failed"', '{"decision_is": {"kind": "gpom_function", "outcomes": ["failed"]}}', '"The Manufacturer Declaration task failed: the team lead decides."'),
  ('gpom_exception', '"Manufacturer Declaration needs attention"', '{"decision_is": {"kind": "gpom_function", "outcomes": ["exception"]}}', '"Manufacturer Declaration found a problem: the case owner handles it."'),
  ('gpom_open', '"Manufacturer Declaration is being worked"', '{"all": [{"fact": "gpom_start"}, {"not": {"decision_is": {"kind": "gpom_function", "outcomes": ["green", "green_overridden", "failed", "exception", "declined"]}}}]}', '"Manufacturer Declaration can start and has no outcome (or was restarted)."'),
  ('tech_start', '"Technology can start"', '{"fact": "intake_classified"}', '"The V2.1 start condition of Technology. A placeholder until the per-customer conditions (open item Q3) replace it."'),
  ('tech_green', '"Technology is green"', '{"decision_is": {"kind": "tech_function", "outcomes": ["green", "green_overridden"]}}', '"Technology passed."'),
  ('tech_failed', '"Technology failed"', '{"decision_is": {"kind": "tech_function", "outcomes": ["failed"]}}', '"The Technology task failed: the team lead decides."'),
  ('tech_exception', '"Technology needs attention"', '{"decision_is": {"kind": "tech_function", "outcomes": ["exception"]}}', '"Technology found a problem: the case owner handles it."'),
  ('tech_open', '"Technology is being worked"', '{"all": [{"fact": "tech_start"}, {"not": {"decision_is": {"kind": "tech_function", "outcomes": ["green", "green_overridden", "failed", "exception", "declined"]}}}]}', '"Technology can start and has no outcome (or was restarted)."'),
  ('cs_start', '"Customer Success can start"', '{"all": [{"fact": "intake_classified"}, {"fact": "paperwork_signed"}]}', '"The V2.1 start condition of Customer Success. A placeholder until the per-customer conditions (open item Q3) replace it."'),
  ('cs_green', '"Customer Success is green"', '{"decision_is": {"kind": "cs_function", "outcomes": ["green", "green_overridden"]}}', '"Customer Success passed."'),
  ('cs_failed', '"Customer Success failed"', '{"decision_is": {"kind": "cs_function", "outcomes": ["failed"]}}', '"The Customer Success task failed: the team lead decides."'),
  ('cs_exception', '"Customer Success needs attention"', '{"decision_is": {"kind": "cs_function", "outcomes": ["exception"]}}', '"Customer Success found a problem: the case owner handles it."'),
  ('cs_open', '"Customer Success is being worked"', '{"all": [{"fact": "cs_start"}, {"not": {"decision_is": {"kind": "cs_function", "outcomes": ["green", "green_overridden", "failed", "exception", "declined"]}}}]}', '"Customer Success can start and has no outcome (or was restarted)."'),
  ('credit_declined', '"Credit declined"', '{"decision_is": {"kind": "credit_function", "outcomes": ["declined"]}}', '"Credit declined: Sales decides."'),
  ('step5_gate', '"Gate to Step 6"', '{"all": [{"fact": "credit_green"}, {"fact": "mdm_green"}, {"fact": "pricing_loaded"}]}', '"Credit and MDM are green and pricing is loaded. Technology, GPO and Customer Success do not block."')
) AS f(fact_key, label, expression, description)
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label, scope = EXCLUDED.scope, expression = EXCLUDED.expression, rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- ---------------------------------------------------------------- the actions of S05
INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, queue_uid, adapter_operation_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.position, 'on_event', x.action_type, NULL, NULL, x.params::jsonb
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN (VALUES
  (1, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Credit review", "role": "credit.specialist", "when": {"fact": "credit_open"}, "generation_of": "credit_function", "answers": [{"status": "approved", "label": "Approved", "event": "command_center.credit.reported", "event_status": "green"}, {"status": "declined", "label": "Declined", "event": "command_center.credit.reported", "event_status": "declined"}, {"status": "needs_info", "label": "Needs more information (exception)", "event": "command_center.credit.reported", "event_status": "exception"}, {"status": "fail", "label": "Fail", "event": "command_center.credit.reported", "event_status": "failed"}]}'),
  (2, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Credit failed: the lead decides", "role": "onboarding.team_lead", "when": {"fact": "credit_failed"}, "generation_of": "credit_function", "answers": [{"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}, {"status": "restart", "label": "Restart the task, with a reason", "event": "command_center.credit.reported", "event_status": "restarted", "requires_note": true}, {"status": "return", "label": "Return to onboarding", "event": "command_center.credit.reported", "event_status": "exception"}]}'),
  (3, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Credit found a problem: handle it", "role": "onboarding.specialist", "when": {"fact": "credit_exception"}, "generation_of": "credit_function", "answers": [{"status": "resolved", "label": "Resolved: send the work back to Credit", "event": "command_center.credit.reported", "event_status": "restarted"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  (4, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Review and create the SAP account", "role": "mdm.specialist", "when": {"fact": "mdm_open"}, "generation_of": "mdm_function", "answers": [{"status": "pass", "label": "Pass", "event": "command_center.mdm.reported", "event_status": "green"}, {"status": "fail", "label": "Fail", "event": "command_center.mdm.reported", "event_status": "failed"}]}'),
  (5, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "MDM failed: the lead decides", "role": "onboarding.team_lead", "when": {"fact": "mdm_failed"}, "generation_of": "mdm_function", "answers": [{"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}, {"status": "restart", "label": "Restart the task, with a reason", "event": "command_center.mdm.reported", "event_status": "restarted", "requires_note": true}, {"status": "return", "label": "Return to onboarding", "event": "command_center.mdm.reported", "event_status": "exception"}]}'),
  (6, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "MDM found a problem: handle it", "role": "onboarding.specialist", "when": {"fact": "mdm_exception"}, "generation_of": "mdm_function", "answers": [{"status": "resolved", "label": "Resolved: send the work back to MDM", "event": "command_center.mdm.reported", "event_status": "restarted"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  (7, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "GPO enrollment", "role": "gpo.specialist", "when": {"fact": "gpoe_open"}, "generation_of": "gpoe_function", "answers": [{"status": "pass", "label": "Pass", "event": "command_center.gpoe.reported", "event_status": "green"}, {"status": "fail", "label": "Fail", "event": "command_center.gpoe.reported", "event_status": "failed"}]}'),
  (8, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "GPO enrollment failed: the lead decides", "role": "onboarding.team_lead", "when": {"fact": "gpoe_failed"}, "generation_of": "gpoe_function", "answers": [{"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}, {"status": "restart", "label": "Restart the task, with a reason", "event": "command_center.gpoe.reported", "event_status": "restarted", "requires_note": true}, {"status": "return", "label": "Return to onboarding", "event": "command_center.gpoe.reported", "event_status": "exception"}]}'),
  (9, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "GPO enrollment found a problem: handle it", "role": "onboarding.specialist", "when": {"fact": "gpoe_exception"}, "generation_of": "gpoe_function", "answers": [{"status": "resolved", "label": "Resolved: send the work back to GPO enrollment", "event": "command_center.gpoe.reported", "event_status": "restarted"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  (10, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Manufacturer Declaration (one row per manufacturer)", "role": "gpo.specialist", "when": {"fact": "gpom_open"}, "generation_of": "gpom_function", "answers": [{"status": "pass", "label": "Pass", "event": "command_center.gpom.reported", "event_status": "green"}, {"status": "fail", "label": "Fail", "event": "command_center.gpom.reported", "event_status": "failed"}]}'),
  (11, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Manufacturer Declaration failed: the lead decides", "role": "onboarding.team_lead", "when": {"fact": "gpom_failed"}, "generation_of": "gpom_function", "answers": [{"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}, {"status": "restart", "label": "Restart the task, with a reason", "event": "command_center.gpom.reported", "event_status": "restarted", "requires_note": true}, {"status": "return", "label": "Return to onboarding", "event": "command_center.gpom.reported", "event_status": "exception"}]}'),
  (12, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Manufacturer Declaration found a problem: handle it", "role": "onboarding.specialist", "when": {"fact": "gpom_exception"}, "generation_of": "gpom_function", "answers": [{"status": "resolved", "label": "Resolved: send the work back to Manufacturer Declaration", "event": "command_center.gpom.reported", "event_status": "restarted"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  (13, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Technology setup for each service in scope (Lynx, RetinaOS, IKM). Does not block", "role": "technology.specialist", "when": {"fact": "tech_open"}, "generation_of": "tech_function", "answers": [{"status": "pass", "label": "Pass", "event": "command_center.tech.reported", "event_status": "green"}, {"status": "fail", "label": "Fail", "event": "command_center.tech.reported", "event_status": "failed"}]}'),
  (14, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Technology failed: the lead decides", "role": "onboarding.team_lead", "when": {"fact": "tech_failed"}, "generation_of": "tech_function", "answers": [{"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}, {"status": "restart", "label": "Restart the task, with a reason", "event": "command_center.tech.reported", "event_status": "restarted", "requires_note": true}, {"status": "return", "label": "Return to onboarding", "event": "command_center.tech.reported", "event_status": "exception"}]}'),
  (15, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Technology found a problem: handle it", "role": "onboarding.specialist", "when": {"fact": "tech_exception"}, "generation_of": "tech_function", "answers": [{"status": "resolved", "label": "Resolved: send the work back to Technology", "event": "command_center.tech.reported", "event_status": "restarted"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  (16, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Activate Customer Center and run the training. Does not block", "role": "customer_success.specialist", "when": {"fact": "cs_open"}, "generation_of": "cs_function", "answers": [{"status": "pass", "label": "Pass", "event": "command_center.cs.reported", "event_status": "green"}, {"status": "fail", "label": "Fail", "event": "command_center.cs.reported", "event_status": "failed"}]}'),
  (17, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Customer Success failed: the lead decides", "role": "onboarding.team_lead", "when": {"fact": "cs_failed"}, "generation_of": "cs_function", "answers": [{"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}, {"status": "restart", "label": "Restart the task, with a reason", "event": "command_center.cs.reported", "event_status": "restarted", "requires_note": true}, {"status": "return", "label": "Return to onboarding", "event": "command_center.cs.reported", "event_status": "exception"}]}'),
  (18, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Customer Success found a problem: handle it", "role": "onboarding.specialist", "when": {"fact": "cs_exception"}, "generation_of": "cs_function", "answers": [{"status": "resolved", "label": "Resolved: send the work back to Customer Success", "event": "command_center.cs.reported", "event_status": "restarted"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  (19, 'create_task', NULL, NULL,
   '{"user_type": "external", "title": "Credit approved", "role": "primary", "when": {"fact": "credit_green"}, "answers": [{"status": "ack", "label": "Acknowledge"}]}'),
  (20, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Credit declined: Sales is told and decides", "role": "bd.sales_ae", "when": {"all": [{"fact": "credit_declined"}, {"not": {"fact": "credit_decline_override_enabled"}}]}, "generation_of": "credit_function", "answers": [{"status": "terminate", "label": "Terminate the case (credit declined)", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  (21, 'create_task', NULL, NULL,
   '{"user_type": "internal", "title": "Credit declined: Sales is told and decides", "role": "bd.sales_ae", "when": {"all": [{"fact": "credit_declined"}, {"fact": "credit_decline_override_enabled"}]}, "generation_of": "credit_function", "answers": [{"status": "terminate", "label": "Terminate the case (credit declined)", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}, {"status": "continue", "label": "Continue: override the decline (a reason is required)", "event": "command_center.credit.reported", "event_status": "green_overridden", "requires_note": true}]}'),
  (22, 'create_task', NULL, NULL,
   '{"user_type": "external", "title": "Request Customer Center access (held until the paperwork is signed)", "role": "primary", "when": {"all": [{"fact": "intake_classified"}, {"fact": "paperwork_signed"}, {"not": {"fact": "customer_center_requested"}}]}, "answers": [{"status": "sent", "label": "Request sent", "event": "command_center.customer_center.requested"}]}')
) AS x(position, action_type, template_key, audience_key, params) ON true
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3 AND s.code = 'S05';


-- ---------------------------------------------------------------- Step 6: the order block, and Step 7: the first order (V2.1)
-- Step 6 starts at the gate of Step 5. MDM confirms the lift: the server check (facts lift_ready, with what is missing named) refuses it
-- with a new task for each refusal, or unlocks through Salesforce (salesforce.unlock_account, once even if confirmed twice; E17 records
-- it). A test order follows; Master data may reject the account (E18), which blocks it again until MDM fixes it. Step 7 waits for the
-- first order (E27), starts the 10 day support period and ends with the hand-over. 30 days with no first order only tells the lead.
INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.order_block.lift_requested', 'command_center', NULL, '$.onboarding_id', '$.status', ARRAY['requested', 'recheck_a', 'recheck_b', 'reset']::text[],
   'MDM asked to lift the order block (Step 6). The status alternates when MDM asks again after a refusal, so each refusal is a new decision.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.master_data.rejected', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E18 Master data rejects the account at the test order: the case stays blocked.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.master_data.fixed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'MDM fixed what Master data rejected: the account is blocked again and the lift is asked again.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.handover.acknowledged', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Sales and Account Management took over after the support period (Step 7): the onboarding is complete.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.timer.s07_late_order.due', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Scheduled by Step 7: 30 days passed (optional).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.timer.s07_support.due', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Scheduled by Step 7: the 10 day support period is over.')
ON CONFLICT (event_type) DO NOTHING;

INSERT INTO config.event_prerequisite_action
  (created_by, updated_by, event_definition_uid, position, action_type, params, enabled, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, x.position, x.action_type, x.params::jsonb, true, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM (VALUES
  ('command_center.order_block.lift_requested', 1, 'record_decision', '{"kind": "order_block_lift", "outcome_from": "status"}'),
  ('command_center.master_data.rejected', 1, 'record_decision', '{"kind": "master_data_rejection", "outcome": "rejected"}'),
  ('command_center.master_data.fixed', 1, 'record_decision', '{"kind": "master_data_rejection", "outcome": "fixed"}'),
  ('command_center.master_data.fixed', 2, 'record_decision', '{"kind": "master_data_unblock", "outcome": "blocked"}'),
  ('command_center.master_data.fixed', 3, 'record_decision', '{"kind": "order_block_lift", "outcome": "reset"}'),
  ('customer.first_order_placed', 1, 'record_decision', '{"kind": "onboarding_outcome", "outcome": "success"}')
) AS x(event_type, position, action_type, params)
JOIN config.event_definition d ON d.event_type = x.event_type
ON CONFLICT (event_definition_uid, position) DO UPDATE SET action_type = EXCLUDED.action_type, params = EXCLUDED.params, updated_by = EXCLUDED.updated_by;

WITH v AS (
  SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, f.fact_key, f.label, 'onboarding', f.expression::jsonb, NULL, f.description
FROM v
CROSS JOIN (VALUES
  ('lift_pending', '"A lift of the order block was asked"', '{"decision_is": {"kind": "order_block_lift", "outcomes": ["requested", "recheck_a", "recheck_b"]}}', '"MDM confirmed the lift and the server check has not unlocked yet."'),
  ('lift_pending_a', '"The lift was asked (first variant)"', '{"decision_is": {"kind": "order_block_lift", "outcomes": ["requested", "recheck_b"]}}', '"Alternates with the second variant so that each refusal is a new decision."'),
  ('lift_pending_b', '"The lift was asked (second variant)"', '{"decision_is": {"kind": "order_block_lift", "outcomes": ["recheck_a"]}}', '"Alternates with the first variant."'),
  ('hin_present', '"The customer has a HIN"', '{"identifier_present": "hin"}', '"HIBCC issued or confirmed the HIN."'),
  ('lift_ready', '"The account record is complete for the lift"', '{"all": [{"fact": "hin_present"}, {"fact": "pricing_loaded"}, {"fact": "credit_green"}]}', '"The server check of the lift: HIN, pricing and credit."'),
  ('account_unlocked', '"The ordering block is lifted"', '{"decision_is": {"kind": "master_data_unblock", "outcomes": ["unblocked"]}}', '"Salesforce unlocked the account (E17)."'),
  ('lift_open', '"MDM can lift the order block"', '{"all": [{"not": {"fact": "account_unlocked"}}, {"not": {"fact": "lift_pending"}}]}', '"Step 6 started, the block is on, and no lift is waiting for the check."'),
  ('master_data_rejected', '"Master data rejected the account (E18)"', '{"decision_is": {"kind": "master_data_rejection", "outcomes": ["rejected"]}}', '"The test order was rejected: MDM fixes it."'),
  ('test_order_done', '"The test order was placed"', '{"decision_is": {"kind": "test_order", "outcomes": ["done"]}}', '"The specialist placed and cancelled the $0.01 test order (E26)."'),
  ('first_order_placed', '"The first order was placed"', '{"event_seen": "customer.first_order_placed"}', '"E27."'),
  ('late_order_due', '"30 days passed"', '{"event_seen": "workflow.timer.s07_late_order.due"}', '"Scheduled by Step 7."'),
  ('support_over', '"The support period is over"', '{"event_seen": "workflow.timer.s07_support.due"}', '"Scheduled by Step 7, 10 days after the first order."'),
  ('handover_done', '"The hand-over was acknowledged"', '{"event_seen": "command_center.handover.acknowledged"}', '"Sales and Account Management took over."')
) AS f(fact_key, label, expression, description)
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label, scope = EXCLUDED.scope, expression = EXCLUDED.expression, rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- the actions of S06
INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, queue_uid, adapter_operation_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.position, 'on_event', x.action_type, NULL, o.uid, x.params::jsonb
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN (VALUES
  (1, 'create_task', NULL, '{"user_type": "internal", "title": "Check the account record is complete and lift the order block", "role": "mdm.specialist", "when": {"fact": "lift_open"}, "generation_of": "order_block_lift", "answers": [{"status": "confirm", "label": "Confirm", "event": "command_center.order_block.lift_requested", "event_status": "requested"}]}'),
  (2, 'create_task', NULL, '{"user_type": "internal", "title": "Lift refused: the HIN is missing", "role": "mdm.specialist", "when": {"all": [{"fact": "lift_pending_a"}, {"not": {"fact": "hin_present"}}]}, "generation_of": "order_block_lift", "answers": [{"status": "fixed", "label": "Fixed: confirm again", "event": "command_center.order_block.lift_requested", "event_status": "recheck_a"}]}'),
  (3, 'create_task', NULL, '{"user_type": "internal", "title": "Lift refused: the HIN is missing", "role": "mdm.specialist", "when": {"all": [{"fact": "lift_pending_b"}, {"not": {"fact": "hin_present"}}]}, "generation_of": "order_block_lift", "answers": [{"status": "fixed", "label": "Fixed: confirm again", "event": "command_center.order_block.lift_requested", "event_status": "recheck_b"}]}'),
  (4, 'create_task', NULL, '{"user_type": "internal", "title": "Lift refused: approved pricing is missing", "role": "mdm.specialist", "when": {"all": [{"fact": "lift_pending_a"}, {"not": {"fact": "pricing_loaded"}}]}, "generation_of": "order_block_lift", "answers": [{"status": "fixed", "label": "Fixed: confirm again", "event": "command_center.order_block.lift_requested", "event_status": "recheck_a"}]}'),
  (5, 'create_task', NULL, '{"user_type": "internal", "title": "Lift refused: approved pricing is missing", "role": "mdm.specialist", "when": {"all": [{"fact": "lift_pending_b"}, {"not": {"fact": "pricing_loaded"}}]}, "generation_of": "order_block_lift", "answers": [{"status": "fixed", "label": "Fixed: confirm again", "event": "command_center.order_block.lift_requested", "event_status": "recheck_b"}]}'),
  (6, 'create_task', NULL, '{"user_type": "internal", "title": "Lift refused: credit is missing", "role": "mdm.specialist", "when": {"all": [{"fact": "lift_pending_a"}, {"not": {"fact": "credit_green"}}]}, "generation_of": "order_block_lift", "answers": [{"status": "fixed", "label": "Fixed: confirm again", "event": "command_center.order_block.lift_requested", "event_status": "recheck_a"}]}'),
  (7, 'create_task', NULL, '{"user_type": "internal", "title": "Lift refused: credit is missing", "role": "mdm.specialist", "when": {"all": [{"fact": "lift_pending_b"}, {"not": {"fact": "credit_green"}}]}, "generation_of": "order_block_lift", "answers": [{"status": "fixed", "label": "Fixed: confirm again", "event": "command_center.order_block.lift_requested", "event_status": "recheck_b"}]}'),
  (8, 'call_adapter', 'salesforce.unlock_account', '{"inputs": {}, "when": {"all": [{"fact": "lift_pending"}, {"fact": "lift_ready"}, {"not": {"fact": "account_unlocked"}}]}, "generation_of": "master_data_unblock"}'),
  (9, 'create_task', NULL, '{"user_type": "internal", "title": "Place and cancel the $0.01 test order and set the go-live date", "role": "onboarding.specialist", "when": {"all": [{"fact": "account_unlocked"}, {"not": {"fact": "test_order_done"}}, {"not": {"fact": "master_data_rejected"}}]}, "generation_of": "master_data_unblock", "answers": [{"status": "done", "label": "Test order done", "event": "command_center.test_order.placed"}, {"status": "rejected", "label": "Master data rejects the account (E18)", "event": "command_center.master_data.rejected"}]}'),
  (10, 'create_task', NULL, '{"user_type": "internal", "title": "Master data rejection: fix it (the case stays blocked)", "role": "mdm.specialist", "when": {"fact": "master_data_rejected"}, "generation_of": "master_data_rejection", "answers": [{"status": "fixed", "label": "Fixed: confirm again", "event": "command_center.master_data.fixed"}]}'),
  (11, 'create_task', NULL, '{"user_type": "internal", "title": "CUSTOMER_READY: the account is ready to order (read-only notice)", "role": "bd.sales_ae", "when": {"fact": "test_order_done"}, "answers": [{"status": "ack", "label": "Acknowledge"}]}')
) AS x(position, action_type, operation, params) ON true
LEFT JOIN config.adapter_operation o ON o.uid = (
  SELECT ao.uid FROM config.adapter_operation ao JOIN config.adapter ad ON ad.uid = ao.adapter_uid
  WHERE ad.adapter_key || '.' || ao.operation_key = x.operation)
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3 AND s.code = 'S06';

-- the actions of S07
INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, queue_uid, adapter_operation_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.position, 'on_event', x.action_type, NULL, o.uid, x.params::jsonb
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN (VALUES
  (1, 'schedule_event', NULL, '{"event": "workflow.timer.s07_late_order.due", "after": "30 days", "when": {"fact": "step6_done"}}'),
  (2, 'schedule_event', NULL, '{"event": "workflow.timer.s07_support.due", "after": "10 days", "when": {"fact": "first_order_placed"}}'),
  (3, 'create_task', NULL, '{"user_type": "internal", "title": "No first order yet (read-only, not a breach)", "role": "onboarding.team_lead", "when": {"all": [{"fact": "late_order_due"}, {"not": {"fact": "first_order_placed"}}]}, "answers": [{"status": "ack", "label": "Acknowledge"}]}'),
  (4, 'create_task', NULL, '{"user_type": "internal", "title": "Hand-over to Sales and Account Management", "role": "bd.sales_ae", "when": {"fact": "support_over"}, "answers": [{"status": "ack", "label": "Acknowledge", "event": "command_center.handover.acknowledged"}]}')
) AS x(position, action_type, operation, params) ON true
LEFT JOIN config.adapter_operation o ON o.uid = (
  SELECT ao.uid FROM config.adapter_operation ao JOIN config.adapter ad ON ad.uid = ao.adapter_uid
  WHERE ad.adapter_key || '.' || ao.operation_key = x.operation)
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 3 AND s.code = 'S07';

-- ---------------------------------------------------------------- which customer types start on it (all five archetypes)
INSERT INTO config.workflow_for_customer_type
  (created_by, updated_by, config_scope, customer_type_uid, workflow_uid, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'provider', ct.uid, w.uid, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.workflow w, config.customer_type ct
WHERE w.workflow_key = 'onboarding_v2'
  AND ct.customer_type_key IN ('healthcare_network', 'gpo', 'independent_pharmacy', 'ltc_facility', 'other')
  AND NOT EXISTS (SELECT 1 FROM config.workflow_for_customer_type x WHERE x.workflow_uid = w.uid AND x.customer_type_uid = ct.uid);
