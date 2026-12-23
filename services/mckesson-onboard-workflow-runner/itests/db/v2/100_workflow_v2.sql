-- The onboarding workflow ("onboarding_v2"), built one step at a time. Safe to run again while it is a draft. It is the only
-- workflow: the 21-step Provider Solutions workflow was removed, and every customer archetype (healthcare_network, gpo,
-- independent_pharmacy, ltc_facility, other) starts on it. Run it after the scripts in the folder above, and publish it with
-- 190_publish_v2.sql.
--
-- Defined so far (Release 1, flow v2.2: designdocs/wf/WF_V2_Flow.html, tab Flow v2.2):
--
--   S01  ON SVOC (from Secure VOC to Sales releasing the case)
--     1. Create the required entities (the onboard.* operations).
--     2. Mandatory opportunity fields (the list is the fact mandatory_fields_present). One missing -> a task for Sales: correct them
--        (the lookups start) or override with a reason. The lookups wait for it.
--     3. Lookups at the same time: NPI, HIBCC and LexisNexis. No HIN at HIBCC -> the system asks HIBCC itself (no task, no timers).
--     4. Sales review, ALWAYS raised once the lookups are done (no score, no gate): Release / Run the lookups again (the step restarts,
--        the earlier answers no longer count) / Cancel the case (a reason and a note; every open task is cancelled).
--     5. Release: Sales answers "Release" (command_center.case.released = release_requested). The contact email is checked first (contact_email.check:
--        a well-formed business email, not a free provider). Valid -> released, S01 ends. Not valid -> a task for Sales
--        shows the reason; they correct the address (the lookups run again) or cancel.
--   S02  Step 2: Invitation (starts at the release)
--     1. invite_user (the invitation service). It fails -> a task: Retry / Terminate. It succeeds (okta.invitation.sent) -> two clocks:
--        48 hours (a task for the team lead: reach out to the customer; no email, everything is in the app) and 72 hours (the link is
--        locked out: a task for the team lead, Resend or Terminate). A bounce (okta.invitation.bounced) -> a task for the team lead: correct the
--        address, then Step 2 restarts.
--     2. The customer signs in (portal.customer.signed_in) -> S02 is done.
--     3. At the release, at the same time: a task for the team lead to assign the case to an Onboarding Specialist (command_center.case.assigned
--        sets the owner), and a task for MDM to create the shell account in SAP. The SAP account number then comes back as the event
--        salesforce.account.number_returned (E03), from the UI or an integration, and the engine records it.
--   Step 3  Customer setup, one intake task per external team (there is no separate document step any more).
--     S03  Secondary users (always on), their approval, and the classifier once every team is approved.
--     S31 / S32  One step per external team (Licensing and compliance, Accounts payable; the complete list is Open Item Q10). The primary user
--        assigns the intake to a member of the team or answers it; the member answers the team's questionnaire; the form shows the team's
--        document; the upload is an event (portal.document.uploaded) and document_ai.validate_document (a mock) validates it. A failed
--        check restarts the step and asks for a new upload; a passed one lets the primary user approve (the step is done) or reject with a
--        reason (the step restarts, the member answers again). Every team is its own step so that one rework never touches another team.
--   Step 4  Team review (the functions work in parallel):
--     S41 Credit review -> S42 Credit signing (Accounts payable signs 2 documents)
--     S44 GPO enrollment review -> S45 GPO signing (Licensing and compliance signs 3 documents) -> S46 manufacturer declaration review
--     S43 MDM (the last function), S47 Technology, S48 Customer Success (held until the paperwork is signed)
--     Signing: one task per external team holds every document of the packet. Each document the customer marks as signed
--        (portal.document.uploaded) is checked with DocuSign by docusign.check_signature (a mock); a signature that is not valid leaves
--        that document open (the step restarts) and keeps the others. The task closes by itself (complete_tasks) when every document is
--        signed and confirmed.
--   Step 5 Order block (S05) and Step 6 First order and close (S06): built (the order block lift, the test order, the master data
--     rejection, the first order, the 10 day support period and the hand-over), taken from the flow v2.1 build of Steps 6 and 7.
--   The step codes S04 and S07 are not used any more: the old "Documents" step went away and the old Steps 5 to 7 became Steps 4 to 6.
--   This script builds version 6 of onboarding_v2 (versions 1 to 5 are the releases WFR_0001, WFR_0002, WFR_0004, WFR_0005 and WFR_0006).
--
-- Placeholders (marked in the text as TODO):
--   * TODO(external-teams): an external team is an external role (WFV22_0001); the member is typed in, picking a real user needs the team members to exist.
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
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', w.uid, 6, 'draft'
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
   'Handoff readiness: the milestone "Credit paperwork complete" was reached. Raised by the step that finishes it (a placeholder until that step is defined; the Runner can send it).'),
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
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.secondary_users.invited', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user added secondary users (contacts) of the customer.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.secondary_users.approved', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Sales approved the contacts the customer added.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'adapters.intake.classified', 'adapters', NULL, '$.onboarding_id', '$.result', ARRAY['classified', 'error']::text[],
   'The intake form data classifier sorted the answers by data group (each team gets its part). Raised by the classifier (a mock for now).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'adapters.contact_email.checked', 'adapters', NULL, '$.onboarding_id', '$.result', ARRAY['valid', 'invalid', 'free_domain', 'error']::text[],
   'The contact email check answered before the release: valid, invalid or free_domain (the reason is in the result). Raised by the check (a real adapter).')
ON CONFLICT (event_type) DO UPDATE SET
  source_system = EXCLUDED.source_system, topic = EXCLUDED.topic, correlation_path = EXCLUDED.correlation_path,
  status_path = EXCLUDED.status_path, statuses = EXCLUDED.statuses, description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- ---------------------------------------------------------------- the events of flow v2.2 (the team intakes, the functions, DocuSign)
INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.team_lic.assigned', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user assigned the intake of Licensing and compliance to a member of the team (the member''s name travels with it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.team_lic.self_answering', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user will answer the questionnaire of Licensing and compliance himself or herself.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.team_lic.answers_submitted', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The questionnaire of Licensing and compliance was answered. The form now asks for this team''s documents.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.team_lic.approved', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user approved the intake of Licensing and compliance: it goes back to the workflow engine.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.team_lic.rejected', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user sent the intake of Licensing and compliance back for rework (a reason is given): the team''s step restarts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.team_ap.assigned', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user assigned the intake of Accounts payable to a member of the team (the member''s name travels with it).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.team_ap.self_answering', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user will answer the questionnaire of Accounts payable himself or herself.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.team_ap.answers_submitted', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The questionnaire of Accounts payable was answered. The form now asks for this team''s documents.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.team_ap.approved', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user approved the intake of Accounts payable: it goes back to the workflow engine.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.team_ap.rejected', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user sent the intake of Accounts payable back for rework (a reason is given): the team''s step restarts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'docusign.signature.checked', 'docusign', NULL, '$.envelope_id', '$.result', ARRAY['passed', 'failed']::text[],
   'DocuSign answered the signature check of one document (passed or failed). Raised by the check; a passed one marks the document signed. TODO(adapter): the answer of a DocuSign failure is not defined: the status error is not accepted (invalid_status), so the real client must map DocuSign''s own failures to a retry or to a task for the team lead.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.credit.reviewed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Credit reviewed the customer''s data: the customer is asked to sign the Credit forms (Step S42).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.credit.declined', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Credit declined the customer: Sales is told and decides.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.credit.decline_overridden', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Sales decided to continue although Credit declined (the override is recorded).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.credit.failed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Credit review: the task failed. The team lead decides (retry or terminate).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.credit.retry', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Credit review: the lead asked to try the step again: it restarts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.gpo_enrol.reviewed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'GPO reviewed the customer''s data: the customer is asked to sign the GPO packet (Step S45).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.gpo_enrol.failed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'GPO enrollment: the task failed. The team lead decides (retry or terminate).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.gpo_enrol.retry', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'GPO enrollment: the lead asked to try the step again: it restarts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.gpo_decl.passed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'GPO reviewed the manufacturer declarations: passed.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.gpo_decl.failed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Manufacturer declaration: the task failed. The team lead decides (retry or terminate).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.gpo_decl.retry', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Manufacturer declaration: the lead asked to try the step again: it restarts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.mdm.account_created', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'MDM reviewed the case and created the SAP account.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.mdm.failed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'MDM account: the task failed. The team lead decides (retry or terminate).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.mdm.retry', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'MDM account: the lead asked to try the step again: it restarts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.tech.passed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Technology finished the setup for each service in scope: passed.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.tech.failed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Technology setup: the task failed. The team lead decides (retry or terminate).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.tech.retry', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Technology setup: the lead asked to try the step again: it restarts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.customer_center.requested', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The primary user requested Customer Center access for the practice (the customer''s own portal login).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.cs.passed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Customer Success activated the Customer Center account and ran the training: passed.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.cs.failed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Customer Success: the task failed. The team lead decides (retry or terminate).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.cs.retry', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Customer Success: the lead asked to try the step again: it restarts.')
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
SET params = '{"step": "S01", "reset_values": ["lexisnexis_failed", "hibcc_failed", "npi_failed"], "forget_events": ["onboard.%", "adapters.contact_email.%"], "clear_values": ["lexisnexis_result", "hibcc_result", "npi_result", "contact_email_check"]}'::jsonb,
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
  ('command_center.customer_data.corrected', 2, 'restart_step', '{"step": "S01", "reset_values": ["lexisnexis_failed", "hibcc_failed", "npi_failed"], "forget_events": ["onboard.%", "command_center.case.released", "adapters.contact_email.%"], "clear_values": ["lexisnexis_result", "hibcc_result", "npi_result", "contact_email_check"]}'),
  ('adapters.contact_email.checked', 1, 'record_values', '{"source": "system", "fields": ["contact_email_check"]}'),
  ('adapters.intake.classified', 1, 'record_values', '{"source": "system", "fields": ["intake_classification"]}'),
  -- the release is the launch decision
  ('command_center.case.released', 1, 'record_decision', '{"kind": "launch", "outcome": "confirmed"}'),
  -- Step 2 starts again: what the earlier run saw (the Okta events, the failure, its two clocks) no longer counts
  ('command_center.invitation.resend_requested', 1, 'restart_step', '{"step": "S02", "forget_events": ["okta.%", "executor.%", "workflow.timer.s02_%"]}')
) AS x(event_type, position, action_type, params)
JOIN config.event_definition d ON d.event_type = x.event_type
ON CONFLICT (event_definition_uid, position) DO UPDATE SET action_type = EXCLUDED.action_type, params = EXCLUDED.params, updated_by = EXCLUDED.updated_by;

-- the prerequisite actions of the events of flow v2.2
INSERT INTO config.event_prerequisite_action
  (created_by, updated_by, event_definition_uid, position, action_type, params, enabled, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, x.position, x.action_type, x.params::jsonb, true, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM (VALUES
  ('portal.team_lic.assigned', 1, 'record_values', '{"source": "customer", "fields": ["team_lic_member"]}'),
  ('portal.team_lic.answers_submitted', 1, 'record_values', '{"source": "customer", "fields": ["license_state"]}'),
  ('portal.team_ap.answers_submitted', 1, 'record_values', '{"source": "customer", "fields": ["number_of_owners", "existing_customer"]}'),
  ('portal.team_lic.rejected', 1, 'restart_step', '{"step": "S31", "forget_events": ["portal.team_lic.answers_submitted", "portal.team_lic.rejected"], "cancel_open_tasks": true}'),
  ('portal.team_ap.assigned', 1, 'record_values', '{"source": "customer", "fields": ["team_ap_member"]}'),
  ('portal.team_ap.rejected', 1, 'restart_step', '{"step": "S32", "forget_events": ["portal.team_ap.answers_submitted", "portal.team_ap.rejected"], "cancel_open_tasks": true}'),
  ('document_ai.document.checked', 2, 'restart_step', '{"step": "S31", "only_status": "failed", "only_document": "state_license_copy", "cancel_open_tasks": true}'),
  ('document_ai.document.checked', 3, 'complete_tasks', '{"step": "S31", "title": "Licensing and compliance: upload State pharmacy licence", "only_status": "passed", "only_document": "state_license_copy"}'),
  ('portal.document.uploaded', 2, 'complete_tasks', '{"step": "S31", "title": "Licensing and compliance: the validation of State pharmacy licence failed, upload it again", "only_document": "state_license_copy"}'),
  ('document_ai.document.checked', 4, 'restart_step', '{"step": "S32", "only_status": "failed", "only_document": "voided_check", "cancel_open_tasks": true}'),
  ('document_ai.document.checked', 5, 'complete_tasks', '{"step": "S32", "title": "Accounts payable: upload Voided cheque", "only_status": "passed", "only_document": "voided_check"}'),
  ('portal.document.uploaded', 3, 'complete_tasks', '{"step": "S32", "title": "Accounts payable: the validation of Voided cheque failed, upload it again", "only_document": "voided_check"}'),
  ('docusign.signature.checked', 1, 'record_document', '{"mode": "checked"}'),
  ('docusign.signature.checked', 2, 'record_document', '{"mode": "signed", "only_status": "passed"}'),
  ('docusign.signature.checked', 3, 'complete_tasks', '{"step": "S42", "title": "Accounts payable: sign the Credit documents (2 in one signing request)", "only_status": "passed", "require_signed": ["credit_application", "ach_form"]}'),
  ('docusign.signature.checked', 4, 'complete_tasks', '{"step": "S45", "title": "Licensing and compliance: sign the GPO documents (3 in one signing request)", "only_status": "passed", "require_signed": ["gpo_enrollment_form", "declaration_merck", "declaration_pfizer"]}'),
  ('docusign.signature.checked', 5, 'restart_step', '{"step": "S42", "only_status": "failed", "only_document": "credit_application", "cancel_open_tasks": true}'),
  ('docusign.signature.checked', 6, 'restart_step', '{"step": "S42", "only_status": "failed", "only_document": "ach_form", "cancel_open_tasks": true}'),
  ('docusign.signature.checked', 7, 'restart_step', '{"step": "S45", "only_status": "failed", "only_document": "gpo_enrollment_form", "cancel_open_tasks": true}'),
  ('docusign.signature.checked', 8, 'restart_step', '{"step": "S45", "only_status": "failed", "only_document": "declaration_merck", "cancel_open_tasks": true}'),
  ('docusign.signature.checked', 9, 'restart_step', '{"step": "S45", "only_status": "failed", "only_document": "declaration_pfizer", "cancel_open_tasks": true}'),
  -- credit.retry does NOT forget credit.decline_overridden: the engine never re-opens a step that is saved as done, and an override
  -- finishes S42 at once (credit_paper_done = cr_signed OR credit_overridden). Forgetting the override later would turn credit_paper_done
  -- false with S42 still done, and S48 / cs_ready would wait for a signature no task asks for. The override is Sales' decision and sticks.
  ('command_center.credit.retry', 1, 'restart_step', '{"step": "S41", "forget_events": ["command_center.credit.reviewed", "command_center.credit.declined", "command_center.credit.failed", "command_center.credit.retry"], "cancel_open_tasks": true}'),
  ('command_center.gpo_enrol.retry', 1, 'restart_step', '{"step": "S44", "forget_events": ["command_center.gpo_enrol.reviewed", "command_center.gpo_enrol.failed", "command_center.gpo_enrol.retry"], "cancel_open_tasks": true}'),
  ('command_center.gpo_decl.retry', 1, 'restart_step', '{"step": "S46", "forget_events": ["command_center.gpo_decl.passed", "command_center.gpo_decl.failed", "command_center.gpo_decl.retry"], "cancel_open_tasks": true}'),
  ('command_center.mdm.retry', 1, 'restart_step', '{"step": "S43", "forget_events": ["command_center.mdm.account_created", "command_center.mdm.failed", "command_center.mdm.retry"], "cancel_open_tasks": true}'),
  ('command_center.tech.retry', 1, 'restart_step', '{"step": "S47", "forget_events": ["command_center.tech.passed", "command_center.tech.failed", "command_center.tech.retry"], "cancel_open_tasks": true}'),
  ('command_center.cs.retry', 1, 'restart_step', '{"step": "S48", "forget_events": ["command_center.cs.passed", "command_center.cs.failed", "command_center.cs.retry"], "cancel_open_tasks": true}')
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
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6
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
  ('lexisnexis_not_enriched', 'LexisNexis did not answer', '{"value_equals": {"field": "lexisnexis_result", "value": {"not_enriched": true}}}', 'LexisNexis did not answer in time, even on the second try: its result is the not-enriched marker.'),
  ('hibcc_not_enriched', 'HIBCC did not answer', '{"value_equals": {"field": "hibcc_result", "value": {"not_enriched": true}}}', 'HIBCC did not answer in time, even on the second try: its result is the not-enriched marker.'),
  ('npi_not_enriched', 'The NPI registry did not answer', '{"value_equals": {"field": "npi_result", "value": {"not_enriched": true}}}', 'The NPI registry did not answer in time, even on the second try: its result is the not-enriched marker.'),
  ('lookups_not_enriched', 'The case is not enriched', '{"any": [{"fact": "lexisnexis_not_enriched"}, {"fact": "hibcc_not_enriched"}, {"fact": "npi_not_enriched"}]}', 'At least one lookup did not answer (timeout 60 s, one retry): the case goes on to Sales review marked not enriched.'),
  ('hin_needed', 'A HIN has to be requested', '{"all": [{"fact": "hibcc_looked_up"}, {"not": {"fact": "hibcc_not_enriched"}}, {"not": {"fact": "hin_present"}}]}',
   'HIBCC answered and the customer has no HIN: it has to be requested. A HIBCC that did not answer says nothing about the HIN.'),
  ('lookups_done', 'The lookups are done', '{"all": [{"any": [{"fact": "lexisnexis_looked_up"}, {"fact": "lexisnexis_failed"}]}, {"any": [{"fact": "hibcc_looked_up"}, {"fact": "hibcc_failed"}]}, {"any": [{"fact": "npi_looked_up"}, {"fact": "npi_failed"}]}]}',
   'The three lookups have answered: the case is ready for Sales review. It always goes to Sales, whatever the lookups returned. The HIN does not hold it back.'),
  ('release_requested', 'Sales asked to release the case', '{"event_seen": "command_center.case.released"}', 'Sales answered "Release". The contact email is checked before the case is released.'),
  ('contact_email_valid', 'The contact email passed the check', '{"value_equals": {"field": "contact_email_check", "value": {"status": "valid"}}}', 'A well-formed business email (not a free provider). The result is exactly {"status": "valid"}.'),
  ('contact_email_rejected', 'The contact email stopped the release', '{"all": [{"fact": "release_requested"}, {"any": [{"not": {"value_present": "primary_contact_email"}}, {"all": [{"value_present": "contact_email_check"}, {"not": {"fact": "contact_email_valid"}}]}]}]}', 'The release was asked for and the contact email is missing, not an email address, or at a free provider. The reason is in contact_email_check.'),
  ('released', 'Sales released the case', '{"all": [{"fact": "release_requested"}, {"fact": "contact_email_valid"}]}', 'Sales asked to release the case and the contact email passed the check.'),
  ('sales_review_needed', 'The case waits for Sales review', '{"all": [{"fact": "lookups_done"}, {"not": {"fact": "release_requested"}}]}', 'The lookups are done and Sales has not asked to release the case yet.'),
  ('step1_complete', 'Step 1 is complete', '{"fact": "released"}', 'Sales released the case and the contact email passed the check.'),
  ('owner_assigned', 'The case has an owner', '{"event_seen": "command_center.case.assigned"}', 'A team lead assigned an Onboarding Specialist.'),
  ('shell_account_created_in_sap', 'MDM created the shell account in SAP', '{"event_seen": "command_center.shell_account.created"}', 'The MDM task was completed. The account number comes later (E03).'),
  ('invitation_sent', 'The invitation was sent', '{"event_seen": "okta.invitation.sent"}', 'The invitation service sent it: the 48 and 72 hour clocks run from now.'),
  ('invitation_failed', 'The invitation call failed', '{"event_seen": "executor.call.failed"}', 'A call failed for good (a dead letter). TODO(failed-call): the event does not say which call.'),
  ('invitation_bounced', 'The invitation email bounced', '{"event_seen": "okta.invitation.bounced"}', 'Okta reports the invitation email did not arrive.'),
  ('customer_signed_in', 'The customer signed in', '{"event_seen": "portal.customer.signed_in"}', 'The primary contact signed in (E05): Step 2 is done.'),
  ('reminder_due', 'The 48 hour reminder is due', '{"event_seen": "workflow.timer.s02_reminder.due"}', 'Scheduled by Step 2.'),
  ('lockout_due', 'The invitation link is locked out', '{"event_seen": "workflow.timer.s02_lockout.due"}', 'Scheduled by Step 2, 72 hours after the invitation.'),
  ('step2_done', 'Step 2 is done', '{"fact": "customer_signed_in"}', 'The customer signed in.'),
  ('secondary_users_invited', 'Secondary users were added', '{"event_seen": "portal.secondary_users.invited"}', 'The primary user added contacts.'),
  ('secondary_users_approved', 'Sales approved the contacts', '{"event_seen": "command_center.secondary_users.approved"}', 'Sales approved the contacts the customer added.'),
  ('intake_classified', 'The intake answers are classified', '{"event_seen": "adapters.intake.classified"}', 'The classifier sorted the answers by data group: each team has its part.'),
  ('milestone_intake_complete', 'Customer intake complete', '{"fact": "step3_done"}', 'Handoff readiness milestone: reached when the intake was closed and classified.'),
  ('milestone_credit_documents_received', 'Credit documents received', '{"fact": "d_ap_passed"}', 'Handoff readiness milestone: the Accounts payable documents (the voided cheque) passed their validations.'),
  ('milestone_ready_for_credit_review', 'Ready for credit review', '{"fact": "t_ap_approved"}', 'Handoff readiness milestone: the primary user approved the Accounts payable intake: Credit can review.'),
  ('milestone_credit_review_in_progress', 'Credit review in progress', '{"any": [{"fact": "credit_reviewed"}, {"fact": "credit_declined"}]}', 'Handoff readiness milestone: Credit has answered the review (reviewed, or declined).'),
  ('milestone_credit_decision_complete', 'Credit paperwork complete', '{"fact": "credit_green"}', 'Handoff readiness milestone: Credit is green: reviewed and the customer signed the Credit forms, or Sales overrode a decline.'),
  ('milestone_gpo_form_signed', 'GPO enrollment form signed', '{"fact": "sg_gpo_enrollment_form_signed"}', 'Handoff readiness milestone: the customer signed the GPO enrollment form and DocuSign confirmed the signature.'),
  ('milestone_manufacturer_declarations_signed', 'Manufacturer declarations signed', '{"all": [{"fact": "sg_declaration_merck_signed"}, {"fact": "sg_declaration_pfizer_signed"}]}', 'Handoff readiness milestone: the customer signed the manufacturer declarations and DocuSign confirmed the signatures.'),
  ('milestone_gpo_enrollment_complete', 'GPO enrollment complete', '{"fact": "gpo_enrol_green"}', 'Handoff readiness milestone: GPO reviewed the enrollment data and the customer signed the GPO packet.'),
  ('milestone_manufacturer_responses_received', 'Manufacturer responses received', '{"fact": "gpo_decl_green"}', 'Handoff readiness milestone: GPO passed the manufacturer declarations.'),
  ('milestone_pricing_complete', 'Pricing complete', '{"fact": "pricing_loaded"}', 'Handoff readiness milestone: the approved pricing is loaded.'),
  ('milestone_shell_account_requested', 'Shell account requested', '{"fact": "released"}', 'Handoff readiness milestone: the request goes out with the release, at the same time as the invitation.'),
  ('milestone_shell_account_created', 'Shell account created', '{"event_seen": "salesforce.account.number_returned"}', 'Handoff readiness milestone: the SAP account number came back (E03) and the engine recorded it.'),
  ('milestone_ordering_block_removed', 'Ordering block removed', '{"fact": "account_unlocked"}', 'Handoff readiness milestone: Salesforce unlocked the account (the order block is lifted).')
) AS f(fact_key, label, expression, description)
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label, scope = EXCLUDED.scope, expression = EXCLUDED.expression, rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- the facts of flow v2.2
WITH v AS (
  SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, f.fact_key, f.label, 'onboarding', f.expression::jsonb, NULL, f.description
FROM v
CROSS JOIN (VALUES
  ('t_lic_assigned', 'Licensing and compliance: assigned to a member', '{"event_seen": "portal.team_lic.assigned"}', 'Licensing and compliance: assigned to a member'),
  ('t_lic_self', 'Licensing and compliance: answered by the primary user', '{"event_seen": "portal.team_lic.self_answering"}', 'Licensing and compliance: answered by the primary user'),
  ('t_lic_routed', 'Licensing and compliance: the primary user chose who answers', '{"any": [{"fact": "t_lic_assigned"}, {"fact": "t_lic_self"}]}', 'Licensing and compliance: the primary user chose who answers'),
  ('t_lic_submitted', 'Licensing and compliance: questionnaire answered', '{"event_seen": "portal.team_lic.answers_submitted"}', 'Licensing and compliance: questionnaire answered'),
  ('t_lic_approved', 'Licensing and compliance: intake approved', '{"event_seen": "portal.team_lic.approved"}', 'Licensing and compliance: intake approved'),
  ('d_lic_pending', 'State pharmacy licence waits for its validation', '{"document_status": {"document": "state_license_copy", "validation_any_of": ["pending"]}}', 'State pharmacy licence waits for its validation'),
  ('d_lic_passed', 'State pharmacy licence passed its validations', '{"document_status": {"document": "state_license_copy", "validation_any_of": ["passed", "resolved"]}}', 'State pharmacy licence passed its validations'),
  ('d_lic_failed', 'State pharmacy licence failed a validation', '{"document_status": {"document": "state_license_copy", "validation_any_of": ["discrepancy"]}}', 'State pharmacy licence failed a validation'),
  ('t_ap_assigned', 'Accounts payable: assigned to a member', '{"event_seen": "portal.team_ap.assigned"}', 'Accounts payable: assigned to a member'),
  ('t_ap_self', 'Accounts payable: answered by the primary user', '{"event_seen": "portal.team_ap.self_answering"}', 'Accounts payable: answered by the primary user'),
  ('t_ap_routed', 'Accounts payable: the primary user chose who answers', '{"any": [{"fact": "t_ap_assigned"}, {"fact": "t_ap_self"}]}', 'Accounts payable: the primary user chose who answers'),
  ('t_ap_submitted', 'Accounts payable: questionnaire answered', '{"event_seen": "portal.team_ap.answers_submitted"}', 'Accounts payable: questionnaire answered'),
  ('t_ap_approved', 'Accounts payable: intake approved', '{"event_seen": "portal.team_ap.approved"}', 'Accounts payable: intake approved'),
  ('d_ap_pending', 'Voided cheque waits for its validation', '{"document_status": {"document": "voided_check", "validation_any_of": ["pending"]}}', 'Voided cheque waits for its validation'),
  ('d_ap_passed', 'Voided cheque passed its validations', '{"document_status": {"document": "voided_check", "validation_any_of": ["passed", "resolved"]}}', 'Voided cheque passed its validations'),
  ('d_ap_failed', 'Voided cheque failed a validation', '{"document_status": {"document": "voided_check", "validation_any_of": ["discrepancy"]}}', 'Voided cheque failed a validation'),
  ('intake_all_approved', 'Every team intake is approved', '{"all": [{"fact": "t_lic_approved"}, {"fact": "t_ap_approved"}]}', 'Every team intake is approved'),
  ('step3_done', 'Step 3 is done', '{"all": [{"fact": "intake_all_approved"}, {"fact": "intake_classified"}]}', 'Every team intake is approved and the classifier sorted the answers.'),
  ('sg_credit_application_pending', 'Credit application was signed by the customer and waits for DocuSign''s check', '{"document_status": {"document": "credit_application", "validation_any_of": ["pending"]}}', 'Credit application was signed by the customer and waits for DocuSign''s check'),
  ('sg_credit_application_signed', 'Credit application is signed and confirmed by DocuSign', '{"document_signed": "credit_application"}', 'Credit application is signed and confirmed by DocuSign'),
  ('sg_ach_form_pending', 'ACH authorisation form was signed by the customer and waits for DocuSign''s check', '{"document_status": {"document": "ach_form", "validation_any_of": ["pending"]}}', 'ACH authorisation form was signed by the customer and waits for DocuSign''s check'),
  ('sg_ach_form_signed', 'ACH authorisation form is signed and confirmed by DocuSign', '{"document_signed": "ach_form"}', 'ACH authorisation form is signed and confirmed by DocuSign'),
  ('cr_signed', 'Every Credit document is signed and confirmed', '{"all": [{"fact": "sg_credit_application_signed"}, {"fact": "sg_ach_form_signed"}]}', 'Every Credit document is signed and confirmed'),
  ('sg_gpo_enrollment_form_pending', 'GPO enrollment form was signed by the customer and waits for DocuSign''s check', '{"document_status": {"document": "gpo_enrollment_form", "validation_any_of": ["pending"]}}', 'GPO enrollment form was signed by the customer and waits for DocuSign''s check'),
  ('sg_gpo_enrollment_form_signed', 'GPO enrollment form is signed and confirmed by DocuSign', '{"document_signed": "gpo_enrollment_form"}', 'GPO enrollment form is signed and confirmed by DocuSign'),
  ('sg_declaration_merck_pending', 'Manufacturer declaration: Merck (v1.5) was signed by the customer and waits for DocuSign''s check', '{"document_status": {"document": "declaration_merck", "validation_any_of": ["pending"]}}', 'Manufacturer declaration: Merck (v1.5) was signed by the customer and waits for DocuSign''s check'),
  ('sg_declaration_merck_signed', 'Manufacturer declaration: Merck (v1.5) is signed and confirmed by DocuSign', '{"document_signed": "declaration_merck"}', 'Manufacturer declaration: Merck (v1.5) is signed and confirmed by DocuSign'),
  ('sg_declaration_pfizer_pending', 'Manufacturer declaration: Pfizer (v2.0) was signed by the customer and waits for DocuSign''s check', '{"document_status": {"document": "declaration_pfizer", "validation_any_of": ["pending"]}}', 'Manufacturer declaration: Pfizer (v2.0) was signed by the customer and waits for DocuSign''s check'),
  ('sg_declaration_pfizer_signed', 'Manufacturer declaration: Pfizer (v2.0) is signed and confirmed by DocuSign', '{"document_signed": "declaration_pfizer"}', 'Manufacturer declaration: Pfizer (v2.0) is signed and confirmed by DocuSign'),
  ('gpo_signed', 'Every GPO document is signed and confirmed', '{"all": [{"fact": "sg_gpo_enrollment_form_signed"}, {"fact": "sg_declaration_merck_signed"}, {"fact": "sg_declaration_pfizer_signed"}]}', 'Every GPO document is signed and confirmed'),
  ('credit_reviewed', 'Credit reviewed the data', '{"event_seen": "command_center.credit.reviewed"}', 'Credit reviewed the data'),
  ('credit_declined', 'Credit declined', '{"event_seen": "command_center.credit.declined"}', 'Credit declined'),
  ('credit_overridden', 'Sales overrode the Credit decline', '{"event_seen": "command_center.credit.decline_overridden"}', 'Sales overrode the Credit decline'),
  ('credit_green', 'Credit is green', '{"any": [{"all": [{"fact": "credit_reviewed"}, {"fact": "cr_signed"}]}, {"fact": "credit_overridden"}]}', 'Credit reviewed the data and the customer signed the Credit forms (or Sales overrode a decline).'),
  ('credit_sign_open', 'The Credit packet can be signed', '{"any": [{"fact": "credit_reviewed"}, {"fact": "credit_overridden"}]}', 'Credit reviewed the data, or Sales overrode a decline: Step S42 can start (after an override it has nothing to sign and is done at once).'),
  ('credit_paper_done', 'The Credit paperwork is settled', '{"any": [{"fact": "cr_signed"}, {"fact": "credit_overridden"}]}', 'The Credit packet is signed and confirmed, or Sales overrode a decline (the override wins: there is no packet to sign, even if a Credit review answer arrives late).'),
  ('credit_failed', 'Credit review failed', '{"event_seen": "command_center.credit.failed"}', 'Credit review failed'),
  ('pricing_loaded', 'Pricing is loaded', '{"event_seen": "salesforce.pricing.approved"}', 'Pricing is loaded'),
  ('shell_account_number_received', 'The SAP account number came back', '{"event_seen": "salesforce.account.number_returned"}', 'The SAP account number came back'),
  ('gpo_enrol_reviewed', 'GPO reviewed the enrollment data', '{"event_seen": "command_center.gpo_enrol.reviewed"}', 'GPO reviewed the enrollment data'),
  ('gpo_enrol_green', 'GPO enrollment is green', '{"all": [{"fact": "gpo_enrol_reviewed"}, {"fact": "gpo_signed"}]}', 'GPO enrollment is green'),
  ('gpo_enrol_start', 'GPO enrollment can start', '{"all": [{"fact": "shell_account_number_received"}, {"fact": "hin_present"}, {"fact": "t_lic_approved"}]}', 'The SAP account number and the HIN are in, and the Licensing and compliance intake is approved.'),
  ('gpo_enrol_failed', 'GPO enrollment failed', '{"event_seen": "command_center.gpo_enrol.failed"}', 'GPO enrollment failed'),
  ('gpo_decl_passed', 'Manufacturer declaration passed', '{"event_seen": "command_center.gpo_decl.passed"}', 'Manufacturer declaration passed'),
  ('gpo_decl_green', 'Manufacturer declaration is green', '{"fact": "gpo_decl_passed"}', 'Manufacturer declaration is green'),
  ('gpo_decl_failed', 'Manufacturer declaration failed', '{"event_seen": "command_center.gpo_decl.failed"}', 'Manufacturer declaration failed'),
  ('mdm_account_created', 'MDM created the SAP account', '{"event_seen": "command_center.mdm.account_created"}', 'MDM created the SAP account'),
  ('mdm_green', 'MDM is green', '{"fact": "mdm_account_created"}', 'MDM is green'),
  ('mdm_ready', 'MDM can start', '{"all": [{"fact": "credit_green"}, {"fact": "gpo_enrol_green"}, {"fact": "pricing_loaded"}, {"fact": "intake_classified"}]}', 'The last function: Credit green, GPO enrollment done, pricing loaded and the intake classified.'),
  ('mdm_failed', 'MDM account failed', '{"event_seen": "command_center.mdm.failed"}', 'MDM account failed'),
  ('tech_passed', 'Technology passed', '{"event_seen": "command_center.tech.passed"}', 'Technology passed'),
  ('tech_failed', 'Technology setup failed', '{"event_seen": "command_center.tech.failed"}', 'Technology setup failed'),
  ('cs_requested', 'Customer Center access was requested', '{"event_seen": "portal.customer_center.requested"}', 'Customer Center access was requested'),
  ('cs_passed', 'Customer Success passed', '{"event_seen": "command_center.cs.passed"}', 'Customer Success passed'),
  ('cs_ready', 'Customer Center access can be requested', '{"all": [{"fact": "credit_paper_done"}, {"fact": "gpo_signed"}]}', 'Held until the paperwork is settled: the Credit packet (or Sales overrode a decline) and the GPO packet are signed.'),
  ('cs_failed', 'Customer Success failed', '{"event_seen": "command_center.cs.failed"}', 'Customer Success failed'),
  ('gate_open', 'The gate to Step 5 is open', '{"all": [{"fact": "credit_green"}, {"fact": "mdm_green"}, {"fact": "pricing_loaded"}]}', 'Credit and MDM are green and pricing is loaded (Technology, GPO and Customer Success do not block).')
) AS f(fact_key, label, expression, description)
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label, scope = EXCLUDED.scope, expression = EXCLUDED.expression, rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- ---------------------------------------------------------------- rules this version pins
-- The rule engine reads the pinned markdown. The rule ids use dashes (credit-application), the keys here underscores.
-- The joins write the rule version as IN (1): workflow_release reads any equals filter on version_no as a workflow version.
-- Approved by the dev approver, who is not the author (rule_version_approved_by_ck). required_documents also reads the list
-- documents-per-archetype, which is not pinned yet: the local engine reads it from the seed files (see app/rules/engine.py).
INSERT INTO config.rule (created_by, updated_by, rule_key, name, kind, owner_function, description)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'credit_application', 'Credit application', 'decision', 'Credit', 'Pinned by onboarding_v2 version 6 (the rule engine evaluates it).')
ON CONFLICT (rule_key) DO NOTHING;
INSERT INTO config.rule_version (created_by, updated_by, rule_uid, version_no, expression, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', r.uid, 1, '{"format": "markdown", "markdown": "---\nid: credit-application\nname: Credit application by number of owners\nkind: decision rule\nowner: Credit\nversion: 1\neffective: 2026-01-01\nuses: [existing_customer, number_of_owners]\nproduces: [credit_application]\n---\n\n## What It Does\n\nDecides which credit application a customer is asked to complete, based on whether they already have an account and how many owners they have.\n\n## Rule\n\n1. If the customer is an existing customer with more than 1 owner, ask for a Full application.\n2. If the customer is an existing customer, ask for None.\n3. If the number of owners is 1, ask for a Short form.\n4. Otherwise, ask for a Full application.\n\n## Examples\n\n| Example              | Existing customer | Number of owners | Credit application |\n| -------------------- | ----------------- | ---------------- | ------------------ |\n| Existing, one owner  | Yes               | 1                | None               |\n| Existing, two owners | Yes               | 2                | Full application   |\n| New, one owner       | No                | 1                | Short form         |\n| New, three owners    | No                | 3                | Full application   |\n\n## Notes\n\nSample data: the owner bands and application names are placeholders.\n", "effective_date": "2026-01-01", "author": "Credit"}'::jsonb, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.rule r WHERE r.rule_key = 'credit_application'
ON CONFLICT (rule_uid, version_no) DO NOTHING;
INSERT INTO config.workflow_version_rule (created_by, updated_by, workflow_version_uid, rule_uid, rule_version_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', wv.uid, r.uid, rv.uid
FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid, config.rule r
JOIN config.rule_version rv ON rv.rule_uid = r.uid AND rv.version_no IN (1)
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6 AND r.rule_key = 'credit_application'
ON CONFLICT (workflow_version_uid, rule_uid) DO NOTHING;

INSERT INTO config.rule (created_by, updated_by, rule_key, name, kind, owner_function, description)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'required_documents', 'Required documents', 'decision', 'Onboarding', 'Pinned by onboarding_v2 version 6 (the rule engine evaluates it).')
ON CONFLICT (rule_key) DO NOTHING;
INSERT INTO config.rule_version (created_by, updated_by, rule_uid, version_no, expression, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', r.uid, 1, '{"format": "markdown", "markdown": "---\nid: required-documents\nname: Required documents\nkind: data requirement\nowner: Onboarding\nversion: 1\neffective: 2026-01-01\nuses: [archetype, license_state]\nproduces: [required_documents]\nlists: [documents-per-archetype]\n---\n\n## What It Does\n\nDecides which documents a customer is asked to provide, from the documents for their customer type and the license state.\n\n## Rule\n\n1. Always ask for the documents listed for the customer''s archetype in the Documents per archetype list.\n2. For every license state, ask for a State license copy.\n\n## Examples\n\n| Example                 | Customer type        | License state | Required documents                                          |\n| ----------------------- | -------------------- | ------------- | ----------------------------------------------------------- |\n| Pharmacy in Texas       | Independent pharmacy | Texas         | W-9, Bank statement, State license copy                     |\n| Pharmacy in Ohio        | Independent pharmacy | Ohio          | W-9, Bank statement, State license copy                     |\n| GPO in Colorado         | GPO                  | Colorado      | W-9, State license copy                                     |\n| LTC facility in Florida | LTC facility         | Florida       | W-9, Bank statement, Credit application, State license copy |\n\n## Notes\n\nSample data: document names are placeholders. This rule does not ask Ohio customers for the TDDD license yet.\n", "effective_date": "2026-01-01", "author": "Onboarding"}'::jsonb, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.rule r WHERE r.rule_key = 'required_documents'
ON CONFLICT (rule_uid, version_no) DO NOTHING;
INSERT INTO config.workflow_version_rule (created_by, updated_by, workflow_version_uid, rule_uid, rule_version_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', wv.uid, r.uid, rv.uid
FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid, config.rule r
JOIN config.rule_version rv ON rv.rule_uid = r.uid AND rv.version_no IN (1)
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6 AND r.rule_key = 'required_documents'
ON CONFLICT (workflow_version_uid, rule_uid) DO NOTHING;

-- the facts that read the rules (a fact that names a rule is satisfied when the engine has an answer for it)
WITH v AS (
  SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, f.fact_key, f.label, 'onboarding', f.expression::jsonb, r.uid, f.description
FROM v
CROSS JOIN (VALUES
  ('credit_application_decided', 'The credit application is decided', 'credit_application', '{"rule_satisfied": "credit_application"}', 'The rule credit_application has an answer: short form, full application or none.'),
  ('required_documents_known', 'The required documents are decided', 'required_documents', '{"rule_satisfied": "required_documents"}', 'The rule required_documents has an answer for the intake answers: Step 4 asks for those documents.')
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
      WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6) v
CROSS JOIN (VALUES
  ('credit', 'Credit', 1, 1, 'intake_complete', 'Customer intake complete', 'milestone_intake_complete'),
  ('credit', 'Credit', 1, 2, 'credit_documents_received', 'Credit documents received', 'milestone_credit_documents_received'),
  ('credit', 'Credit', 1, 3, 'ready_for_credit_review', 'Ready for credit review', 'milestone_ready_for_credit_review'),
  ('credit', 'Credit', 1, 4, 'credit_review_in_progress', 'Credit review in progress', 'milestone_credit_review_in_progress'),
  ('credit', 'Credit', 1, 5, 'credit_decision_complete', 'Credit paperwork complete', 'milestone_credit_decision_complete'),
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
  WHERE w.workflow_key = 'onboarding_v2' AND v.version_no = 6);
DELETE FROM config.dependency WHERE workflow_step_uid IN (
  SELECT s.uid FROM config.workflow_step s JOIN config.workflow_version v ON v.uid = s.workflow_version_uid
  JOIN config.workflow w ON w.uid = v.workflow_uid WHERE w.workflow_key = 'onboarding_v2' AND v.version_no = 6);
DELETE FROM config.workflow_step_action WHERE workflow_step_uid IN (
  SELECT s.uid FROM config.workflow_step s JOIN config.workflow_version v ON v.uid = s.workflow_version_uid
  JOIN config.workflow w ON w.uid = v.workflow_uid WHERE w.workflow_key = 'onboarding_v2' AND v.version_no = 6);

WITH v AS (
  SELECT wv.uid FROM config.workflow_version wv JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6
)
INSERT INTO config.workflow_step
  (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when, group_label, position, description, documents)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, s.step_key, s.code, s.name, 'onboarding', s.who::text[], s.done_when::jsonb, s.group_label, s.position, s.description, '[]'::jsonb
FROM v
CROSS JOIN (VALUES
  ('on_svoc', 'S01', 'ON SVOC', '{system,sales}', '{"fact": "step1_complete"}', 'Step 1', 1,
   'Starts when: the onboarding exists (Sales moved the opportunity to Secure VOC). Done when: Sales released the case. The step creates the onboarding''s entities and checks the mandatory fields (a missing one gives Sales a task: correct it or override it with a reason). It then asks NPI, HIBCC and LexisNexis at the same time; a HIN HIBCC does not have is requested by the system itself. The case always goes to Sales review when the lookups are done: release, run the lookups again, or cancel the case. Material inputs: legal name, address, NPI. If an input changes: Sales runs the lookups again.'),
  ('step_2', 'S02', 'Step 2: Invitation', '{system,onboarding_specialist}', '{"fact": "step2_done"}', 'Step 2', 2,
   'Starts when: Sales released the case. Done when: the customer signed in. The invitation service invites the primary contact (valid 72 hours); a failed call gives a task (retry or terminate). After 48 hours without sign-in the team lead gets a task to reach out (no email goes to the customer); after 72 hours the link is locked out and a team lead task offers Resend or Terminate; a bounce gives the team lead a task to correct the address, then the step restarts. At the release, at the same time, a team lead assigns the case to an Onboarding Specialist and MDM creates the shell account in SAP. Material inputs: contact email. If an input changes: not defined yet.'),
  ('step_3', 'S03', 'Step 3: Customer setup', '{customer,sales}', '{"fact": "step3_done"}', 'Step 3', 3, 'Starts when: the customer signed in. Done when: every external team''s intake is approved (Steps S31 and S32) and the classifier sorted the answers (a mock). The primary user may add secondary users (Sales approves them). When every team is approved the answers are classified: each team gets its part. Material inputs: none. If an input changes: not defined yet.'),
  ('step_3_lic', 'S31', 'Step 3: Intake, Licensing and compliance', '{customer}', '{"fact": "t_lic_approved"}', 'Step 3', 4, 'Starts when: the customer signed in. Done when: the primary user approved this team''s intake. One intake task for the external team Licensing and compliance: the primary user assigns it to a member of the team (or answers it) and the member answers the team''s own questionnaire. The form then shows the documents this team must upload (State pharmacy licence); the upload is an event and the document check validates it (a failed check asks for a new upload). When the validations pass, the task goes back to the primary user, who approves it (it goes back to the workflow engine) or rejects it with a reason (it returns to the member). Material inputs: the team''s answers and documents. If an input changes: not defined yet.'),
  ('step_3_ap', 'S32', 'Step 3: Intake, Accounts payable', '{customer}', '{"fact": "t_ap_approved"}', 'Step 3', 5, 'Starts when: the customer signed in. Done when: the primary user approved this team''s intake. One intake task for the external team Accounts payable: the primary user assigns it to a member of the team (or answers it) and the member answers the team''s own questionnaire. The form then shows the documents this team must upload (Voided cheque); the upload is an event and the document check validates it (a failed check asks for a new upload). When the validations pass, the task goes back to the primary user, who approves it (it goes back to the workflow engine) or rejects it with a reason (it returns to the member). Material inputs: the team''s answers and documents. If an input changes: not defined yet.'),
  ('step_4_credit', 'S41', 'Step 4: Credit review', '{credit.specialist}', '{"fact": "credit_green"}', 'Step 4', 6, 'Starts when: the Accounts payable intake is approved. Done when: Credit reviewed the data and the customer signed the Credit forms (Step S42), or Sales overrode a decline. Credit reviews the customer''s data; a decline goes to Sales (continue or terminate), a failure to the team lead (retry or terminate). Material inputs: the Accounts payable answers and documents. If an input changes: not defined yet.'),
  ('step_4_credit_sign', 'S42', 'Step 4: Credit signing, Accounts payable', '{customer}', '{"fact": "credit_paper_done"}', 'Step 4', 7, 'Starts when: Credit reviewed the customer''s data, or Sales overrode a decline (the step then has nothing to sign and is done at once). Done when: every document of the packet is signed and DocuSign confirmed each signature, or Sales overrode a decline. The packet is built and pre-filled (a DocuSign mock, sent once for the whole case, by design: a later change of the case data, a re-review or a restart of the step does not send it again) and one signing task goes to the member of the external team Accounts payable the primary user named, or to the primary user who answers for the team: Credit application, ACH authorisation form. Each document the customer marks as signed is checked with DocuSign by the engine; one that is not valid stays open, the others are kept. The task completes only when every document is confirmed. Material inputs: the case data. If an input changes: not defined yet.'),
  ('step_4_mdm', 'S43', 'Step 4: MDM account', '{mdm.specialist}', '{"fact": "mdm_green"}', 'Step 4', 8, 'Starts when: Credit is green, GPO enrollment is done, pricing is loaded and the intake is classified (MDM is the last function). Done when: MDM created the SAP account. A failure goes to the team lead (retry or terminate). Material inputs: the case data and the pricing. If an input changes: not defined yet.'),
  ('step_4_gpo', 'S44', 'Step 4: GPO enrollment review', '{gpo.specialist}', '{"fact": "gpo_enrol_green"}', 'Step 4', 9, 'Starts when: the SAP account number came back, the HIN is in and the Licensing and compliance intake is approved. Done when: GPO reviewed the data and the customer signed the GPO packet (Step S45). A failure goes to the team lead (retry or terminate). Material inputs: the account number, the HIN and the Licensing and compliance answers. If an input changes: not defined yet.'),
  ('step_4_gpo_sign', 'S45', 'Step 4: GPO signing, Licensing and compliance', '{customer}', '{"fact": "gpo_signed"}', 'Step 4', 10, 'Starts when: GPO reviewed the customer''s data. Done when: every document of the packet is signed and DocuSign confirmed each signature. The packet is built and pre-filled (a DocuSign mock, sent once for the whole case, by design: a later change of the case data, a re-review or a restart of the step does not send it again) and one signing task goes to the member of the external team Licensing and compliance the primary user named, or to the primary user who answers for the team: GPO enrollment form, Manufacturer declaration: Merck (v1.5), Manufacturer declaration: Pfizer (v2.0). Each document the customer marks as signed is checked with DocuSign by the engine; one that is not valid stays open, the others are kept. The task completes only when every document is confirmed. Material inputs: the case data. If an input changes: not defined yet.'),
  ('step_4_gpo_decl', 'S46', 'Step 4: GPO manufacturer declaration', '{gpo.specialist}', '{"fact": "gpo_decl_green"}', 'Step 4', 11, 'Starts when: the customer signed the GPO packet (it holds the manufacturer declarations). Done when: GPO passed the declarations. A failure goes to the team lead (retry or terminate). Material inputs: the signed declarations. If an input changes: not defined yet.'),
  ('step_4_tech', 'S47', 'Step 4: Technology setup', '{technology.specialist}', '{"fact": "tech_passed"}', 'Step 4', 12, 'Starts when: the intake is classified. Done when: Technology passed. It does not block the order block. A failure goes to the team lead (retry or terminate). Material inputs: the services in scope. If an input changes: not defined yet.'),
  ('step_4_cs', 'S48', 'Step 4: Customer Success (Customer Center)', '{customer,customer_success.specialist}', '{"fact": "cs_passed"}', 'Step 4', 13, 'Starts when: the Credit and the GPO packets are signed (the access is held until the paperwork is signed; after a Sales override of a Credit decline there is no Credit packet). Done when: Customer Success activated the Customer Center account and ran the training. It does not block the order block. A failure goes to the team lead (retry or terminate). Material inputs: the signed paperwork. If an input changes: not defined yet.'),
  ('step_5', 'S05', 'Step 5: Order block', '{mdm.specialist}', '{"fact": "step5_done"}', 'Step 5', 14, 'Starts when: the gate is open: Credit and MDM are green and pricing is loaded. Done when: the test order was placed after the order block was lifted. MDM confirms the lift; the server check refuses it with a new task for each refusal, listing what is missing (the HIN, the approved pricing, credit), or unlocks through Salesforce, once. The specialist then places the test order; Master data may reject the account (E18): MDM fixes it and the lift is asked again.'),
  ('step_6', 'S06', 'Step 6: First order and close', '{system}', '{"fact": "step6_done"}', 'Step 6', 15, 'Starts when: Step 5 is done. Done when: Sales and Account Management acknowledged the hand-over. The first order (E27) records the success and starts the 10 day support period; 30 days with no first order only tells the team lead.')
) AS s(step_key, code, name, who, done_when, group_label, position, description)
ON CONFLICT (workflow_version_uid, step_key) DO UPDATE SET
  code = EXCLUDED.code, name = EXCLUDED.name, who = EXCLUDED.who, done_when = EXCLUDED.done_when, group_label = EXCLUDED.group_label,
  position = EXCLUDED.position, description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- when each step starts
WITH d AS (
  INSERT INTO config.dependency (created_by, updated_by, workflow_step_uid, label, condition, is_material, position)
  SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.label, jsonb_build_object('fact', x.fact_key), false, 1
  FROM config.workflow_step s
  JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  JOIN (VALUES
    ('on_svoc', 'The onboarding exists', 'onboarding_exists'),
    ('step_2', 'Step 1 is complete', 'step1_complete'),
    ('step_3_lic', 'The customer signed in', 'step2_done'),
    ('step_3_ap', 'The customer signed in', 'step2_done'),
    ('step_3', 'The customer signed in', 'step2_done'),
    ('step_4_credit', 'The Accounts payable intake is approved', 't_ap_approved'),
    ('step_4_credit_sign', 'Credit reviewed the data, or Sales overrode a decline', 'credit_sign_open'),
    ('step_4_gpo_sign', 'GPO reviewed the data', 'gpo_enrol_reviewed'),
    ('step_4_gpo', 'The account number and the HIN are in, and Licensing and compliance is approved', 'gpo_enrol_start'),
    ('step_4_gpo_decl', 'The customer signed the GPO packet', 'gpo_signed'),
    ('step_4_mdm', 'Credit green, GPO enrollment done, pricing loaded and the intake classified', 'mdm_ready'),
    ('step_4_tech', 'The intake is classified', 'intake_classified'),
    ('step_4_cs', 'The Credit and the GPO packets are signed', 'cs_ready'),
    ('step_5', 'The gate is open: Credit and MDM green, pricing loaded', 'gate_open'),
    ('step_6', 'Step 5 is done', 'step5_done')
  ) AS x(step_key, label, fact_key) ON x.step_key = s.step_key
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6
  RETURNING uid, workflow_step_uid, condition
)
INSERT INTO config.dependency_fact (created_by, updated_by, dependency_uid, fact_definition_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, fd.uid
FROM d
JOIN config.workflow_step s ON s.uid = d.workflow_step_uid
JOIN config.fact_definition fd ON fd.workflow_version_uid = s.workflow_version_uid AND fd.fact_key = d.condition->>'fact'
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
   '{"title": "Mandatory fields are missing: correct them, or override with a reason", "when": {"fact": "mandatory_fields_missing"}, "answers": [{"status": "corrected", "label": "Fields corrected", "event": "command_center.customer_data.corrected", "ask_values": ["legal_name", "address", "primary_contact_email", "specialty", "location_count"]}, {"status": "override", "label": "Override with a reason", "event": "command_center.mandatory_fields.overridden", "requires_note": true}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "bd.sales_ae", "user_type": "internal"}'),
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
  -- 4b. Sales asked to release: the contact email is checked first (a well-formed business email, not a free provider)
  (13, 'call_adapter', 'contact_email.check', NULL,
   '{"when": {"all": [{"fact": "release_requested"}, {"value_present": "primary_contact_email"}, {"not": {"value_present": "contact_email_check"}}]}, "inputs": {"email": {"field": "primary_contact_email"}}}'),
  -- an unexpected error from an outside system always goes to the team lead (the case is not stopped by it)
  (20, 'create_task', NULL, NULL,
   '{"title": "LexisNexis lookup failed unexpectedly: check it, then choose what to do", "when": {"fact": "lexisnexis_failed"}, "answers": [{"status": "retry", "label": "Retry", "event": "onboard.setup.restarted"}, {"status": "ignore", "label": "Ignore and continue", "event": "adapters.lookup.responded", "event_status": "ignored", "values": {"lexisnexis_result": {"ignored": true}, "lexisnexis_failed": false}}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  (21, 'create_task', NULL, NULL,
   '{"title": "HIBCC lookup failed unexpectedly: check it, then choose what to do", "when": {"fact": "hibcc_failed"}, "answers": [{"status": "retry", "label": "Retry", "event": "onboard.setup.restarted"}, {"status": "ignore", "label": "Ignore and continue", "event": "adapters.lookup.responded", "event_status": "ignored", "values": {"hibcc_result": {"ignored": true}, "hibcc_failed": false}}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  (22, 'create_task', NULL, NULL,
   '{"title": "NPI registry lookup failed unexpectedly: check it, then choose what to do", "when": {"fact": "npi_failed"}, "answers": [{"status": "retry", "label": "Retry", "event": "onboard.setup.restarted"}, {"status": "ignore", "label": "Ignore and continue", "event": "adapters.lookup.responded", "event_status": "ignored", "values": {"npi_result": {"ignored": true}, "npi_failed": false}}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal"}'),
  -- 5. the lookups are done: the case ALWAYS goes to Sales review, whatever they returned
  (30, 'create_task', NULL, NULL,
   '{"title": "Sales review of what was found: release the case, run the lookups again, or cancel it", "when": {"all": [{"fact": "sales_review_needed"}, {"not": {"fact": "lookups_not_enriched"}}]}, "answers": [{"status": "release", "label": "Release to the customer (the launch)", "event": "command_center.case.released"}, {"status": "rerun", "label": "Run the lookups again", "event": "command_center.customer_data.corrected"}, {"status": "cancel", "label": "Cancel the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "LexisNexis result": {"optional": "lexisnexis_result"}, "HIBCC result": {"optional": "hibcc_result"}, "NPI registry result": {"optional": "npi_result"}, "Missing fields": {"missing": ["legal_name", "address", "primary_contact_email", "specialty", "location_count"]}}, "role": "sales.account_manager", "user_type": "internal"}'),
  -- the same task when a lookup did not answer: the title says so (exactly one of the two is raised)
  (31, 'create_task', NULL, NULL,
   '{"title": "Sales review of what was found, NOT ENRICHED (a lookup did not answer): release the case, run the lookups again, or cancel it", "when": {"all": [{"fact": "sales_review_needed"}, {"fact": "lookups_not_enriched"}]}, "answers": [{"status": "release", "label": "Release to the customer (the launch)", "event": "command_center.case.released"}, {"status": "rerun", "label": "Run the lookups again", "event": "command_center.customer_data.corrected"}, {"status": "cancel", "label": "Cancel the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "LexisNexis result": {"optional": "lexisnexis_result"}, "HIBCC result": {"optional": "hibcc_result"}, "NPI registry result": {"optional": "npi_result"}, "Missing fields": {"missing": ["legal_name", "address", "primary_contact_email", "specialty", "location_count"]}}, "role": "sales.account_manager", "user_type": "internal"}'),
  -- the contact email stopped the release: Sales sees the reason and corrects the address (the lookups run again) or cancels
  (32, 'create_task', NULL, NULL,
   '{"title": "Release stopped: the contact email is missing or not valid (see Email check). Correct it, or cancel the case", "when": {"fact": "contact_email_rejected"}, "answers": [{"status": "corrected", "label": "Email corrected", "event": "command_center.customer_data.corrected", "ask_values": ["primary_contact_email"]}, {"status": "cancel", "label": "Cancel the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Email check": {"optional": "contact_email_check"}, "Contact email": {"missing": ["primary_contact_email"]}}, "role": "sales.account_manager", "user_type": "internal"}')
) AS x(position, action_type, operation, queue_key, params) ON true
LEFT JOIN config.adapter_operation o ON o.uid = (
  SELECT ao.uid FROM config.adapter_operation ao JOIN config.adapter ad ON ad.uid = ao.adapter_uid
  WHERE ad.adapter_key || '.' || ao.operation_key = x.operation)
LEFT JOIN config.queue q ON q.queue_key = x.queue_key
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6 AND s.code = 'S01';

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
  (5, 'create_task', NULL, NULL,
   '{"title": "48 hours, no sign-in: reach out to the customer", "when": {"all": [{"fact": "reminder_due"}, {"not": {"fact": "customer_signed_in"}}]}, "answers": [{"status": "contacted", "label": "Customer contacted"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "assign_round_robin": "onboarding.specialist"}'),
  -- 3. the invitation did not go out (a dead letter), bounced, or the link is locked out
  (6, 'create_task', NULL, NULL,
   '{"title": "The invitation call failed: retry it, or terminate the case", "when": {"all": [{"fact": "invitation_failed"}, {"not": {"fact": "invitation_sent"}}]}, "answers": [{"status": "retry", "label": "Retry the invitation", "event": "command_center.invitation.resend_requested"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "assign_round_robin": "onboarding.specialist"}'),
  (7, 'create_task', NULL, NULL,
   '{"title": "The invitation bounced: correct the address in Salesforce, then send it again", "when": {"all": [{"fact": "invitation_bounced"}, {"not": {"fact": "customer_signed_in"}}]}, "answers": [{"status": "corrected", "label": "Address corrected: send the invitation again", "event": "command_center.invitation.resend_requested"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "assign_round_robin": "onboarding.specialist"}'),
  (8, 'create_task', NULL, NULL,
   '{"title": "72 hours: the invitation link is locked out. Resend it, or terminate the case", "when": {"all": [{"fact": "lockout_due"}, {"not": {"fact": "customer_signed_in"}}]}, "answers": [{"status": "resend", "label": "Resend the invitation", "event": "command_center.invitation.resend_requested"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "assign_round_robin": "onboarding.specialist"}'),
  -- 4. at the release, at the same time: who owns the case, and the shell account. Nothing waits for them
  (9, 'create_task', NULL, NULL,
   '{"title": "Assign the case: pick the Onboarding Specialist who owns it", "when": {"all": [{"fact": "step1_complete"}, {"not": {"fact": "owner_assigned"}}]}, "answers": [{"status": "assign", "label": "Assign an Onboarding Specialist as the case owner", "event": "command_center.case.assigned", "ask_owner": true, "owner_role": "onboarding.specialist"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "auto_assign_owner": "onboarding.specialist"}'),
  (10, 'create_task', NULL, NULL,
   '{"title": "Create the shell account (stub values) in SAP", "open_question": "How the SAP account number gets back to OnBoard is not decided (a person typing it in, Salesforce or SAP through an integration, or OnBoard reading it). Open item Q9. Until then the number is sent as the event salesforce.account.number_returned by hand.", "when": {"all": [{"fact": "step1_complete"}, {"not": {"fact": "shell_account_created_in_sap"}}]}, "answers": [{"status": "created", "label": "Done: account created in SAP (the number is recorded when it comes back)", "event": "command_center.shell_account.created"}], "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "mdm.specialist", "user_type": "internal"}')
) AS x(position, action_type, template_key, audience_key, params) ON true
LEFT JOIN config.notification_template t ON t.template_key = x.template_key AND t.channel = 'email' AND t.language = 'en'
LEFT JOIN config.notification_audience au ON au.audience_key = x.audience_key
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6 AND s.code = 'S02';

-- ---------------------------------------------------------------- the actions of S03 and of Steps 3 and 4 (the team intakes, the functions, the signing)
-- All fire on an event: once their "when" is true while the step runs, queued once. A rework or a retry restarts the step (a new run), which queues them again,
-- except the packet sends of S42 and S45 ("once": true): the pre-filled packet is sent once for the whole case, whatever changes after (decided by the product owner).
INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, queue_uid, adapter_operation_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.position, 'on_event', x.action_type, NULL, o.uid, x.params::jsonb
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN (VALUES
  ('S03', 2, 'create_task', NULL::text, '{"title": "Invite secondary users (only the primary user can)", "when": {"fact": "step2_done"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "primary", "user_type": "external", "answers": [{"status": "added", "label": "Contacts added", "event": "portal.secondary_users.invited"}], "open_question": "Secondary users are always on (the setting was removed in flow v2.2)."}'),
  ('S03', 3, 'create_task', NULL::text, '{"title": "Approve each contact the customer added", "when": {"all": [{"fact": "secondary_users_invited"}, {"not": {"fact": "secondary_users_approved"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "bd.sales_ae", "user_type": "internal", "answers": [{"status": "approved", "label": "Contacts approved", "event": "command_center.secondary_users.approved"}]}'),
  ('S03', 5, 'call_adapter', 'intake.classify', '{"when": {"fact": "intake_all_approved"}, "inputs": {"document_set": {"value": "two"}}}'),
  ('S31', 1, 'create_task', NULL::text, '{"title": "Licensing and compliance: assign this team''s intake to a member of the team, or answer it yourself", "when": {"all": [{"fact": "step2_done"}, {"not": {"fact": "t_lic_routed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "primary", "user_type": "external", "answers": [{"status": "assign", "label": "Assign to a member of Licensing and compliance (type the member''s name)", "event": "portal.team_lic.assigned", "ask_values": ["team_lic_member"]}, {"status": "self", "label": "Answer this team''s questionnaire myself", "event": "portal.team_lic.self_answering"}], "open_question": "Open item Q10: the complete list of external teams is not decided (two are shown). The member is typed in: picking a real user needs the team members to exist as users of the customer."}'),
  ('S31', 2, 'create_task', NULL::text, '{"title": "Licensing and compliance: answer the team''s questionnaire", "when": {"all": [{"fact": "t_lic_assigned"}, {"not": {"fact": "t_lic_submitted"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "State pharmacy licence"}}, "role": "external.licensing_compliance", "user_type": "external", "answers": [{"status": "submit", "label": "Submit the answers: the documents of this team are then asked for", "event": "portal.team_lic.answers_submitted", "ask_values": ["license_state"]}]}'),
  ('S31', 3, 'create_task', NULL::text, '{"title": "Licensing and compliance: answer the team''s questionnaire", "when": {"all": [{"fact": "t_lic_self"}, {"not": {"fact": "t_lic_submitted"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "State pharmacy licence"}}, "role": "primary", "user_type": "external", "answers": [{"status": "submit", "label": "Submit the answers: the documents of this team are then asked for", "event": "portal.team_lic.answers_submitted", "ask_values": ["license_state"]}]}'),
  ('S31', 4, 'create_task', NULL::text, '{"title": "Licensing and compliance: upload State pharmacy licence", "when": {"all": [{"fact": "t_lic_assigned"}, {"fact": "t_lic_submitted"}, {"not": {"fact": "d_lic_passed"}}, {"not": {"fact": "d_lic_failed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "State pharmacy licence"}}, "role": "external.licensing_compliance", "user_type": "external", "open_question": "Upload by event: play portal.document.uploaded in the Runner (data.document_type = state_license_copy, data.file_name). The task closes by itself when the validations pass."}'),
  ('S31', 5, 'create_task', NULL::text, '{"title": "Licensing and compliance: upload State pharmacy licence", "when": {"all": [{"fact": "t_lic_self"}, {"fact": "t_lic_submitted"}, {"not": {"fact": "d_lic_passed"}}, {"not": {"fact": "d_lic_failed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "State pharmacy licence"}}, "role": "primary", "user_type": "external", "open_question": "Upload by event: play portal.document.uploaded in the Runner (data.document_type = state_license_copy, data.file_name). The task closes by itself when the validations pass."}'),
  ('S31', 6, 'call_adapter', 'document_ai.validate_document', '{"when": {"fact": "d_lic_pending"}, "inputs": {"document_type": {"value": "state_license_copy"}}}'),
  ('S31', 7, 'create_task', NULL::text, '{"title": "Licensing and compliance: the validation of State pharmacy licence failed, upload it again", "when": {"all": [{"fact": "t_lic_assigned"}, {"fact": "d_lic_failed"}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "State pharmacy licence"}}, "role": "external.licensing_compliance", "user_type": "external"}'),
  ('S31', 8, 'create_task', NULL::text, '{"title": "Licensing and compliance: the validation of State pharmacy licence failed, upload it again", "when": {"all": [{"fact": "t_lic_self"}, {"fact": "d_lic_failed"}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "State pharmacy licence"}}, "role": "primary", "user_type": "external"}'),
  ('S31', 9, 'create_task', NULL::text, '{"title": "Licensing and compliance: approve this team''s intake, or send it back for rework", "when": {"all": [{"fact": "d_lic_passed"}, {"fact": "t_lic_submitted"}, {"not": {"fact": "t_lic_approved"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "State pharmacy licence"}}, "role": "primary", "user_type": "external", "answers": [{"status": "approve", "label": "Approve: this team''s intake goes back to the workflow engine", "event": "portal.team_lic.approved"}, {"status": "reject", "label": "Reject: send it back for rework (a reason is required)", "event": "portal.team_lic.rejected", "requires_note": true}]}'),
  ('S32', 1, 'create_task', NULL::text, '{"title": "Accounts payable: assign this team''s intake to a member of the team, or answer it yourself", "when": {"all": [{"fact": "step2_done"}, {"not": {"fact": "t_ap_routed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "primary", "user_type": "external", "answers": [{"status": "assign", "label": "Assign to a member of Accounts payable (type the member''s name)", "event": "portal.team_ap.assigned", "ask_values": ["team_ap_member"]}, {"status": "self", "label": "Answer this team''s questionnaire myself", "event": "portal.team_ap.self_answering"}], "open_question": "Open item Q10: the complete list of external teams is not decided (two are shown). The member is typed in: picking a real user needs the team members to exist as users of the customer."}'),
  ('S32', 2, 'create_task', NULL::text, '{"title": "Accounts payable: answer the team''s questionnaire", "when": {"all": [{"fact": "t_ap_assigned"}, {"not": {"fact": "t_ap_submitted"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "Voided cheque"}}, "role": "external.accounts_payable", "user_type": "external", "answers": [{"status": "submit", "label": "Submit the answers: the documents of this team are then asked for", "event": "portal.team_ap.answers_submitted", "ask_values": ["number_of_owners", "existing_customer"]}]}'),
  ('S32', 3, 'create_task', NULL::text, '{"title": "Accounts payable: answer the team''s questionnaire", "when": {"all": [{"fact": "t_ap_self"}, {"not": {"fact": "t_ap_submitted"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "Voided cheque"}}, "role": "primary", "user_type": "external", "answers": [{"status": "submit", "label": "Submit the answers: the documents of this team are then asked for", "event": "portal.team_ap.answers_submitted", "ask_values": ["number_of_owners", "existing_customer"]}]}'),
  ('S32', 4, 'create_task', NULL::text, '{"title": "Accounts payable: upload Voided cheque", "when": {"all": [{"fact": "t_ap_assigned"}, {"fact": "t_ap_submitted"}, {"not": {"fact": "d_ap_passed"}}, {"not": {"fact": "d_ap_failed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "Voided cheque"}}, "role": "external.accounts_payable", "user_type": "external", "open_question": "Upload by event: play portal.document.uploaded in the Runner (data.document_type = voided_check, data.file_name). The task closes by itself when the validations pass."}'),
  ('S32', 5, 'create_task', NULL::text, '{"title": "Accounts payable: upload Voided cheque", "when": {"all": [{"fact": "t_ap_self"}, {"fact": "t_ap_submitted"}, {"not": {"fact": "d_ap_passed"}}, {"not": {"fact": "d_ap_failed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "Voided cheque"}}, "role": "primary", "user_type": "external", "open_question": "Upload by event: play portal.document.uploaded in the Runner (data.document_type = voided_check, data.file_name). The task closes by itself when the validations pass."}'),
  ('S32', 6, 'call_adapter', 'document_ai.validate_document', '{"when": {"fact": "d_ap_pending"}, "inputs": {"document_type": {"value": "voided_check"}}}'),
  ('S32', 7, 'create_task', NULL::text, '{"title": "Accounts payable: the validation of Voided cheque failed, upload it again", "when": {"all": [{"fact": "t_ap_assigned"}, {"fact": "d_ap_failed"}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "Voided cheque"}}, "role": "external.accounts_payable", "user_type": "external"}'),
  ('S32', 8, 'create_task', NULL::text, '{"title": "Accounts payable: the validation of Voided cheque failed, upload it again", "when": {"all": [{"fact": "t_ap_self"}, {"fact": "d_ap_failed"}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "Voided cheque"}}, "role": "primary", "user_type": "external"}'),
  ('S32', 9, 'create_task', NULL::text, '{"title": "Accounts payable: approve this team''s intake, or send it back for rework", "when": {"all": [{"fact": "d_ap_passed"}, {"fact": "t_ap_submitted"}, {"not": {"fact": "t_ap_approved"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents this team must upload": {"value": "Voided cheque"}}, "role": "primary", "user_type": "external", "answers": [{"status": "approve", "label": "Approve: this team''s intake goes back to the workflow engine", "event": "portal.team_ap.approved"}, {"status": "reject", "label": "Reject: send it back for rework (a reason is required)", "event": "portal.team_ap.rejected", "requires_note": true}]}'),
  ('S41', 1, 'create_task', NULL::text, '{"title": "Credit review of the customer''s data (the customer then signs the Credit forms)", "when": {"all": [{"fact": "t_ap_approved"}, {"not": {"fact": "credit_reviewed"}}, {"not": {"fact": "credit_declined"}}, {"not": {"fact": "credit_failed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "credit.specialist", "user_type": "internal", "answers": [{"status": "reviewed", "label": "Data reviewed: request the customer''s signatures", "event": "command_center.credit.reviewed"}, {"status": "declined", "label": "Declined", "event": "command_center.credit.declined"}, {"status": "fail", "label": "Fail", "event": "command_center.credit.failed"}]}'),
  ('S41', 2, 'create_task', NULL::text, '{"title": "Credit declined: Sales is told and decides", "when": {"all": [{"fact": "credit_declined"}, {"not": {"fact": "credit_overridden"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "bd.sales_ae", "user_type": "internal", "answers": [{"status": "continue", "label": "Continue: override the decline", "event": "command_center.credit.decline_overridden"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  ('S41', 3, 'create_task', NULL::text, '{"title": "Credit review failed: the lead decides", "when": {"all": [{"fact": "credit_failed"}, {"not": {"fact": "credit_green"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "answers": [{"status": "retry", "label": "Retry the step", "event": "command_center.credit.retry"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  ('S41', 4, 'create_task', NULL::text, '{"title": "Credit approved (read-only notice)", "when": {"all": [{"fact": "credit_green"}, {"not": {"fact": "credit_overridden"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "primary", "user_type": "external", "answers": [{"status": "acknowledged", "label": "Acknowledge"}], "open_question": "A read-only notice: the Distribution Agreement release and the customer notification are not built."}'),
  ('S42', 1, 'call_adapter', 'docusign.send_prefilled_form', '{"when": {"all": [{"fact": "credit_reviewed"}, {"not": {"fact": "credit_overridden"}}]}, "inputs": {}, "once": true}'),
  ('S42', 2, 'create_task', NULL::text, '{"title": "Accounts payable: sign the Credit documents (2 in one signing request)", "when": {"all": [{"fact": "credit_reviewed"}, {"not": {"fact": "credit_overridden"}}, {"fact": "t_ap_assigned"}, {"not": {"fact": "cr_signed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents to sign": {"value": "Credit application; ACH authorisation form"}}, "role": "external.accounts_payable", "user_type": "external", "open_question": "The customer marks each document as signed by playing portal.document.uploaded (data.document_type = the document, data.file_name); the engine then asks DocuSign (a mock) whether the signature is valid. A signature that is not valid leaves the document open to be signed again. The task closes by itself when every document is confirmed. Open item Q11: which team signs which packet is not decided."}'),
  ('S42', 5, 'create_task', NULL::text, '{"title": "Accounts payable: sign the Credit documents (2 in one signing request)", "when": {"all": [{"fact": "credit_reviewed"}, {"not": {"fact": "credit_overridden"}}, {"fact": "t_ap_self"}, {"not": {"fact": "cr_signed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents to sign": {"value": "Credit application; ACH authorisation form"}}, "role": "primary", "user_type": "external", "open_question": "The customer marks each document as signed by playing portal.document.uploaded (data.document_type = the document, data.file_name); the engine then asks DocuSign (a mock) whether the signature is valid. A signature that is not valid leaves the document open to be signed again. The task closes by itself when every document is confirmed. Open item Q11: which team signs which packet is not decided."}'),
  ('S42', 3, 'call_adapter', 'docusign.check_signature', '{"when": {"fact": "sg_credit_application_pending"}, "inputs": {"document_type": {"value": "credit_application"}}}'),
  ('S42', 4, 'call_adapter', 'docusign.check_signature', '{"when": {"fact": "sg_ach_form_pending"}, "inputs": {"document_type": {"value": "ach_form"}}}'),
  ('S43', 1, 'create_task', NULL::text, '{"title": "MDM: review and create the SAP account", "when": {"all": [{"fact": "mdm_ready"}, {"not": {"fact": "mdm_account_created"}}, {"not": {"fact": "mdm_failed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "mdm.specialist", "user_type": "internal", "answers": [{"status": "created", "label": "Account created", "event": "command_center.mdm.account_created"}, {"status": "fail", "label": "Fail", "event": "command_center.mdm.failed"}]}'),
  ('S43', 2, 'create_task', NULL::text, '{"title": "MDM account failed: the lead decides", "when": {"all": [{"fact": "mdm_failed"}, {"not": {"fact": "mdm_green"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "answers": [{"status": "retry", "label": "Retry the step", "event": "command_center.mdm.retry"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  ('S44', 1, 'create_task', NULL::text, '{"title": "GPO enrollment review (the customer then signs the GPO packet)", "when": {"all": [{"fact": "gpo_enrol_start"}, {"not": {"fact": "gpo_enrol_reviewed"}}, {"not": {"fact": "gpo_enrol_failed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "gpo.specialist", "user_type": "internal", "answers": [{"status": "reviewed", "label": "Data reviewed: request the customer''s signatures", "event": "command_center.gpo_enrol.reviewed"}, {"status": "fail", "label": "Fail", "event": "command_center.gpo_enrol.failed"}]}'),
  ('S44', 2, 'create_task', NULL::text, '{"title": "GPO enrollment failed: the lead decides", "when": {"all": [{"fact": "gpo_enrol_failed"}, {"not": {"fact": "gpo_enrol_green"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "answers": [{"status": "retry", "label": "Retry the step", "event": "command_center.gpo_enrol.retry"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  ('S45', 1, 'call_adapter', 'docusign.send_prefilled_form', '{"when": {"fact": "gpo_enrol_reviewed"}, "inputs": {}, "once": true}'),
  ('S45', 2, 'call_adapter', 'docusign.send_declarations', '{"when": {"fact": "gpo_enrol_reviewed"}, "inputs": {}, "once": true}'),
  ('S45', 3, 'create_task', NULL::text, '{"title": "Licensing and compliance: sign the GPO documents (3 in one signing request)", "when": {"all": [{"fact": "gpo_enrol_reviewed"}, {"fact": "t_lic_assigned"}, {"not": {"fact": "gpo_signed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents to sign": {"value": "GPO enrollment form; Manufacturer declaration: Merck (v1.5); Manufacturer declaration: Pfizer (v2.0)"}}, "role": "external.licensing_compliance", "user_type": "external", "open_question": "The customer marks each document as signed by playing portal.document.uploaded (data.document_type = the document, data.file_name); the engine then asks DocuSign (a mock) whether the signature is valid. A signature that is not valid leaves the document open to be signed again. The task closes by itself when every document is confirmed. Open item Q11: which team signs which packet is not decided."}'),
  ('S45', 7, 'create_task', NULL::text, '{"title": "Licensing and compliance: sign the GPO documents (3 in one signing request)", "when": {"all": [{"fact": "gpo_enrol_reviewed"}, {"fact": "t_lic_self"}, {"not": {"fact": "gpo_signed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Documents to sign": {"value": "GPO enrollment form; Manufacturer declaration: Merck (v1.5); Manufacturer declaration: Pfizer (v2.0)"}}, "role": "primary", "user_type": "external", "open_question": "The customer marks each document as signed by playing portal.document.uploaded (data.document_type = the document, data.file_name); the engine then asks DocuSign (a mock) whether the signature is valid. A signature that is not valid leaves the document open to be signed again. The task closes by itself when every document is confirmed. Open item Q11: which team signs which packet is not decided."}'),
  ('S45', 4, 'call_adapter', 'docusign.check_signature', '{"when": {"fact": "sg_gpo_enrollment_form_pending"}, "inputs": {"document_type": {"value": "gpo_enrollment_form"}}}'),
  ('S45', 5, 'call_adapter', 'docusign.check_signature', '{"when": {"fact": "sg_declaration_merck_pending"}, "inputs": {"document_type": {"value": "declaration_merck"}}}'),
  ('S45', 6, 'call_adapter', 'docusign.check_signature', '{"when": {"fact": "sg_declaration_pfizer_pending"}, "inputs": {"document_type": {"value": "declaration_pfizer"}}}'),
  ('S46', 1, 'create_task', NULL::text, '{"title": "Manufacturer declaration review (one row per manufacturer)", "when": {"all": [{"fact": "gpo_signed"}, {"not": {"fact": "gpo_decl_passed"}}, {"not": {"fact": "gpo_decl_failed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "gpo.specialist", "user_type": "internal", "answers": [{"status": "pass", "label": "Pass", "event": "command_center.gpo_decl.passed"}, {"status": "fail", "label": "Fail", "event": "command_center.gpo_decl.failed"}]}'),
  ('S46', 2, 'create_task', NULL::text, '{"title": "Manufacturer declaration failed: the lead decides", "when": {"all": [{"fact": "gpo_decl_failed"}, {"not": {"fact": "gpo_decl_green"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "answers": [{"status": "retry", "label": "Retry the step", "event": "command_center.gpo_decl.retry"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  ('S47', 1, 'create_task', NULL::text, '{"title": "Technology setup for each service in scope (Lynx, RetinaOS, IKM). Does not block", "when": {"all": [{"fact": "intake_classified"}, {"not": {"fact": "tech_passed"}}, {"not": {"fact": "tech_failed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "technology.specialist", "user_type": "internal", "answers": [{"status": "pass", "label": "Pass", "event": "command_center.tech.passed"}, {"status": "fail", "label": "Fail", "event": "command_center.tech.failed"}]}'),
  ('S47', 2, 'create_task', NULL::text, '{"title": "Technology setup failed: the lead decides", "when": {"all": [{"fact": "tech_failed"}, {"not": {"fact": "tech_passed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "answers": [{"status": "retry", "label": "Retry the step", "event": "command_center.tech.retry"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}'),
  ('S48', 1, 'create_task', NULL::text, '{"title": "Request Customer Center access for your practice (the customer''s own portal login)", "when": {"all": [{"fact": "cs_ready"}, {"not": {"fact": "cs_requested"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "primary", "user_type": "external", "answers": [{"status": "requested", "label": "Request sent", "event": "portal.customer_center.requested"}]}'),
  ('S48', 2, 'create_task', NULL::text, '{"title": "Activate the customer''s Customer Center account and run the training. Does not block", "when": {"all": [{"fact": "cs_requested"}, {"not": {"fact": "cs_passed"}}, {"not": {"fact": "cs_failed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "customer_success.specialist", "user_type": "internal", "answers": [{"status": "pass", "label": "Pass", "event": "command_center.cs.passed"}, {"status": "fail", "label": "Fail", "event": "command_center.cs.failed"}]}'),
  ('S48', 3, 'create_task', NULL::text, '{"title": "Customer Success failed: the lead decides", "when": {"all": [{"fact": "cs_failed"}, {"not": {"fact": "cs_passed"}}]}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "role": "onboarding.team_lead", "user_type": "internal", "answers": [{"status": "retry", "label": "Retry the step", "event": "command_center.cs.retry"}, {"status": "terminate", "label": "Terminate the case", "event": "command_center.onboarding.cancelled", "reason": "terminated_by_person", "requires_note": true}]}')
) AS x(code, position, action_type, operation, params) ON x.code = s.code
LEFT JOIN config.adapter_operation o ON o.uid = (
  SELECT ao.uid FROM config.adapter_operation ao JOIN config.adapter ad ON ad.uid = ao.adapter_uid
  WHERE ad.adapter_key || '.' || ao.operation_key = x.operation)
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6;

-- ---------------------------------------------------------------- Step 5: the order block, and Step 6: the first order (built for flow v2.1, renumbered S05 and S06)
-- Step 5 starts at the gate of Step 4 (Credit and MDM green, pricing loaded). MDM confirms the lift: the server check (facts lift_ready, with what
-- is missing named) refuses it with a new task for each refusal, or unlocks through Salesforce (salesforce.unlock_account, once even if confirmed
-- twice; E17 records it). A test order follows; Master data may reject the account (E18), which blocks it again until MDM fixes it. Step 6 waits
-- for the first order (E27), starts the 10 day support period and ends with the hand-over. 30 days with no first order only tells the lead.
INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.order_block.lift_requested', 'command_center', NULL, '$.onboarding_id', '$.status', ARRAY['requested', 'recheck_a', 'recheck_b', 'reset']::text[],
   'MDM asked to lift the order block (Step 5). The status alternates when MDM asks again after a refusal, so each refusal is a new decision.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.master_data.rejected', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E18 Master data rejects the account at the test order: the case stays blocked.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.master_data.fixed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'MDM fixed what Master data rejected: the account is blocked again and the lift is asked again.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.handover.acknowledged', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Sales and Account Management took over after the support period (Step 6): the onboarding is complete.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.timer.s06_late_order.due', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Scheduled by Step 6: 30 days passed (optional).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.timer.s06_support.due', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'Scheduled by Step 6: the 10 day support period is over.')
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
  WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, f.fact_key, f.label, 'onboarding', f.expression::jsonb, NULL, f.description
FROM v
CROSS JOIN (VALUES
  ('lift_pending', 'A lift of the order block was asked', '{"decision_is": {"kind": "order_block_lift", "outcomes": ["requested", "recheck_a", "recheck_b"]}}', 'MDM confirmed the lift and the server check has not unlocked yet.'),
  ('lift_pending_a', 'The lift was asked (first variant)', '{"decision_is": {"kind": "order_block_lift", "outcomes": ["requested", "recheck_b"]}}', 'Alternates with the second variant so that each refusal is a new decision.'),
  ('lift_pending_b', 'The lift was asked (second variant)', '{"decision_is": {"kind": "order_block_lift", "outcomes": ["recheck_a"]}}', 'Alternates with the first variant.'),
  ('lift_ready', 'The account record is complete for the lift', '{"all": [{"fact": "hin_present"}, {"fact": "pricing_loaded"}, {"fact": "credit_green"}]}', 'The server check of the lift: HIN, pricing and credit.'),
  ('account_unlocked', 'The ordering block is lifted', '{"decision_is": {"kind": "master_data_unblock", "outcomes": ["unblocked"]}}', 'Salesforce unlocked the account (E17).'),
  ('lift_open', 'MDM can lift the order block', '{"all": [{"not": {"fact": "account_unlocked"}}, {"not": {"fact": "lift_pending"}}]}', 'Step 5 started, the block is on, and no lift is waiting for the check.'),
  ('master_data_rejected', 'Master data rejected the account (E18)', '{"decision_is": {"kind": "master_data_rejection", "outcomes": ["rejected"]}}', 'The test order was rejected: MDM fixes it.'),
  ('test_order_done', 'The test order was placed', '{"decision_is": {"kind": "test_order", "outcomes": ["done"]}}', 'The specialist placed and cancelled the $0.01 test order (E26).'),
  ('first_order_placed', 'The first order was placed', '{"event_seen": "customer.first_order_placed"}', 'E27.'),
  ('late_order_due', '30 days passed', '{"event_seen": "workflow.timer.s06_late_order.due"}', 'Scheduled by Step 6.'),
  ('support_over', 'The support period is over', '{"event_seen": "workflow.timer.s06_support.due"}', 'Scheduled by Step 6, 10 days after the first order.'),
  ('step5_done', 'Step 5 is done', '{"all": [{"fact": "account_unlocked"}, {"fact": "test_order_done"}]}', 'The order block is lifted and the test order was placed.'),
  ('step6_done', 'Step 6 is done', '{"fact": "handover_done"}', 'The hand-over was acknowledged.'),
  ('handover_done', 'The hand-over was acknowledged', '{"event_seen": "command_center.handover.acknowledged"}', 'Sales and Account Management took over.')
) AS f(fact_key, label, expression, description)
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label, scope = EXCLUDED.scope, expression = EXCLUDED.expression, rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description, updated_by = EXCLUDED.updated_by;

-- the actions of S05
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
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6 AND s.code = 'S05';

-- the actions of S06
INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, queue_uid, adapter_operation_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, x.position, 'on_event', x.action_type, NULL, o.uid, x.params::jsonb
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN (VALUES
  (1, 'schedule_event', NULL, '{"event": "workflow.timer.s06_late_order.due", "after": "30 days", "when": {"fact": "step5_done"}}'),
  (2, 'schedule_event', NULL, '{"event": "workflow.timer.s06_support.due", "after": "10 days", "when": {"fact": "first_order_placed"}}'),
  (3, 'create_task', NULL, '{"user_type": "internal", "title": "No first order yet (read-only, not a breach)", "role": "onboarding.team_lead", "when": {"all": [{"fact": "late_order_due"}, {"not": {"fact": "first_order_placed"}}]}, "answers": [{"status": "ack", "label": "Acknowledge"}]}'),
  (4, 'create_task', NULL, '{"user_type": "internal", "title": "Hand-over to Sales and Account Management", "role": "bd.sales_ae", "when": {"fact": "support_over"}, "answers": [{"status": "ack", "label": "Acknowledge", "event": "command_center.handover.acknowledged"}]}')
) AS x(position, action_type, operation, params) ON true
LEFT JOIN config.adapter_operation o ON o.uid = (
  SELECT ao.uid FROM config.adapter_operation ao JOIN config.adapter ad ON ad.uid = ao.adapter_uid
  WHERE ad.adapter_key || '.' || ao.operation_key = x.operation)
WHERE w.workflow_key = 'onboarding_v2' AND wv.version_no = 6 AND s.code = 'S06';

-- S03: the documents come from the rule. One upload task per document required_documents asks for, once the team questionnaires
-- gave it the license state (before that the rule has no answer and asks for nothing). A step's documents do not gate its done_when.
UPDATE config.workflow_step s SET documents = '[{"from_rule": "required_documents"}]'::jsonb, updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM config.workflow_version wv, config.workflow w
WHERE wv.uid = s.workflow_version_uid AND w.uid = wv.workflow_uid
  AND w.workflow_key = 'onboarding_v2' AND wv.version_no = 6 AND s.code = 'S03';

-- ---------------------------------------------------------------- which customer types start on it (all five archetypes)
INSERT INTO config.workflow_for_customer_type
  (created_by, updated_by, config_scope, customer_type_uid, workflow_uid, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'provider', ct.uid, w.uid, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.workflow w, config.customer_type ct
WHERE w.workflow_key = 'onboarding_v2'
  AND ct.customer_type_key IN ('healthcare_network', 'gpo', 'independent_pharmacy', 'ltc_facility', 'other')
  AND NOT EXISTS (SELECT 1 FROM config.workflow_for_customer_type x WHERE x.workflow_uid = w.uid AND x.customer_type_uid = ct.uid);
