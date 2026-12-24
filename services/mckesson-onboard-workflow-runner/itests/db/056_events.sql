-- The 32 events OnBoard receives (E01 to E31 of the End-to-end tab, and command_center.contact.decided for S21), and what
-- the worker does before it passes E01 on. Safe to run again.
-- event_type is the key of the event: dot-separated, and the three that facts name (event_seen) are exactly
-- salesforce.opportunity.secure_voc, portal.customer.signed_in and customer.first_order_placed.
-- The worker's event listener (POST /events) takes ONE defined input format, not source messages (services/mckesson-onboard-workflow-runner
-- README). From a definition it reads only event_type, source_system and statuses. The rest describes the SOURCE message and is
-- for the transformer between the integration layer and the listener, which is not written: topic, correlation_path and
-- status_path. They are PLACEHOLDERS: the design gives the events and their sources, not the message formats.
-- Not here: E32 to E36 (reminder, SLA warning, signature expiry, recheck, daily sweep) are scheduled events the worker raises
-- itself when they are due. The built ones (S05 invitation, the SLA clocks) are defined in 069_scheduled_events.sql. E27 (first order) is "not defined in the stage catalog".

INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'salesforce.opportunity.secure_voc', 'salesforce', 'salesforce.opportunity', '$.opportunity.id', NULL, NULL::text[],
   'E01 Opportunity moves to Secure VOC. Sales moves the opportunity to the secure vendor of choice status. This starts an onboarding.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'salesforce.opportunity.edited', 'salesforce', 'salesforce.opportunity', '$.opportunity.id', NULL, NULL::text[],
   'E02 Opportunity edited. Sales changes what was captured on the opportunity.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'salesforce.account.number_returned', 'salesforce', 'salesforce.account', '$.opportunity.id', NULL, NULL::text[],
   'E03 SAP account number returned. The SAP customer account number comes back to OnBoard through Salesforce. The account is created blocked for ordering.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'salesforce.pricing.approved', 'salesforce', 'salesforce.pricing', '$.opportunity.id', NULL, NULL::text[],
   'E04 Approved pricing arrives. The pricing team finishes outside OnBoard and the approved pricing reaches Salesforce and SAP, where OnBoard reads it.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.customer.signed_in', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E05 Customer signs in. The primary contact signs in after the invitation.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.value.changed', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E06 Customer enters or changes a value. The customer enters or changes an answer, such as an address, a license or whether they have a HIN.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.document.uploaded', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E07 Customer uploads a document. The customer uploads a document, as a PDF or a photo.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'portal.users.changed', 'portal', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E08 Customer adds or changes users. The primary contact adds users or delegates to them.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'docusign.envelope.completed', 'docusign', NULL, '$.envelope_id', NULL, NULL::text[],
   'E09 Form signed. A DocuSign envelope for the credit application, the GPO enrollment or a manufacturer declaration is completed.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'docusign.envelope.declined_or_voided', 'docusign', NULL, '$.envelope_id', '$.status', ARRAY['declined', 'voided']::text[],
   'E10 Form declined or voided. A DocuSign envelope is declined or voided, so the form is not signed.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'adapters.lookup.responded', 'adapters', NULL, '$.onboarding_id', '$.result', ARRAY['found', 'not_found', 'error', 'ignored']::text[],
   'E11 LexisNexis, HIBCC and NPI respond. The data enrichment sources answer the lookups the step asked for.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hibcc.hin.issued', 'hibcc', NULL, '$.request_id', NULL, NULL::text[],
   'E12 HIBCC issues the HIN. HIBCC issues a HIN for a ship-to site. It takes two to three weeks, and HIBCC phones the physician.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'document_ai.document.checked', 'document_ai', NULL, '$.document_id', '$.result', ARRAY['clean', 'infected', 'passed', 'failed', 'resolved', 'rejected', 'error']::text[],
   'E13 Document AI or the malware scan finishes. The scan and the AI check of an uploaded document are finished.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'manufacturer.declaration.responded', 'manufacturer', NULL, '$.declaration_id', '$.response', ARRAY['accepted', 'rejected']::text[],
   'E14 Manufacturer responds. A manufacturer answers a declaration.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'okta.invitation.bounced', 'okta', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E15 Invitation bounces. The invitation to the primary contact is not delivered.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'executor.call.failed', 'executor', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E16 An outside call fails after retries. A call to an outside system has failed and run out of retries.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'salesforce.account.unblocked', 'salesforce', 'salesforce.account', '$.opportunity.id', NULL, NULL::text[],
   'E17 Master data lifts the ordering block. Master data confirms the account record is complete and lifts the block.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'salesforce.account.setup_rejected', 'salesforce', 'salesforce.account', '$.opportunity.id', NULL, NULL::text[],
   'E18 Master data rejects the setup. Master data sends the account setup back, with a reason.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.launch.confirmed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E19 Sales Ops confirms the launch. Sales Ops has reviewed the augmented record and confirmed the requirements. This triggers the invitation.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'salesforce.credit.decided', 'salesforce', 'salesforce.credit_application', '$.opportunity.id', '$.approval.outcome', ARRAY['approved', 'denied']::text[],
   'E20 Credit decision arrives from Salesforce. The Salesforce approval process (Credit_Approval_Manual) ends in approved or denied; the credit team no longer enters it in Command Center.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.exception.resolved', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E21 Team resolves a discrepancy or failed check. The team settles a value that did not match, or a document that failed its check.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.gpo_enrollment.returned', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E22 GPO team returns the enrollment status. The GPO enrollment team has entered the enrollment in SAP PRD and returns its status.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.declaration.sent', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E23 GPO team sends a declaration out. The GPO team emails a signed declaration to the manufacturer.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.customer_center.activated', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E24 Customer Success activates Customer Center. Customer Success has activated the Customer Center accounts and run the training.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.tech_setup.done', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E25 Technology team finishes a setup. A technology team, such as Lynx, Retina OS or IKM, has set the customer up.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.test_order.placed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E26 Specialist places the test order. The specialist places a $0.01 test order, cancels it, and tells the account manager.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'customer.first_order_placed', 'order_system', NULL, '$.account_number', NULL, NULL::text[],
   'E27 Customer places the first order. The practice places its first order.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.onboarding.held', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E28 Hold. A person puts the onboarding on hold.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.onboarding.resumed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E29 Resume. A person resumes a held onboarding.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.onboarding.cancelled', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E30 Cancel. A person cancels the onboarding.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.onboarding.closed', 'command_center', NULL, '$.onboarding_id', NULL, NULL::text[],
   'E32 Close. The GPO specialist closes the onboarding when every manufacturer response is in and the account is unblocked (flow v2.4). The case becomes complete.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.change_request.decided', 'command_center', NULL, '$.onboarding_id', '$.decision', ARRAY['accepted', 'rejected']::text[],
   'E31 Staff accept or reject a change request. A person decides a change request that was raised for a frozen or committed value.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'command_center.contact.decided', 'command_center', NULL, '$.onboarding_id', '$.decision.outcome', ARRAY['approved', 'rejected']::text[],
   'Sales Ops approved or rejected the primary contact of an onboarding (S21 Contact approval).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'executor.replay.succeeded', 'executor', NULL, '$.onboarding_id', NULL, NULL::text[],
   'A dead-lettered action was replayed and succeeded. The counterpart of executor.call.failed (E16).'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'value_sources.value.checked', 'value_sources', NULL, '$.onboarding_id', '$.result', ARRAY['passed', 'failed', 'resolved', 'error']::text[],
   'The check of one value finished (S07 Value validation). The data names the field; the status is passed, failed, or resolved by a person.')
ON CONFLICT (event_type) DO UPDATE SET
  source_system = EXCLUDED.source_system,
  topic = EXCLUDED.topic,
  correlation_path = EXCLUDED.correlation_path,
  status_path = EXCLUDED.status_path,
  statuses = EXCLUDED.statuses,
  description = EXCLUDED.description,
  updated_by = EXCLUDED.updated_by;

-- What the worker does before it passes an event on: config.event_prerequisite_action, in order, in the transaction that
-- stores the event. DATA, NOT CODE: change a row and the next event follows it, with no deployment and no restart. enabled is
-- the kill switch. A row counts only when it is approved (here by the dev approver, because an author cannot approve their own).
-- The kinds of action are a closed list in the worker (check_start_event, create_tenant, create_onboarding, create_user, create_account,
-- record_values, record_decision, record_document, add_external_ref); all but create_account and record_document are written, and
-- a row for one of those is refused. Every runtime row carries the tenant of its onboarding.
-- E01, the opportunity reaching Secure VOC (the event carries tenant.name and contact.email):
--   1 check_start_event   the event's shape (tenant, its Salesforce Account, the contact), and the gate: an opportunity that already
--                         has an onboarding is an existing customer, its event is kept as ignored and nothing more happens (WFE_0011)
--   2 create_tenant       the customer's new tenant, external, its code made from the opportunity id (one tenant for each onboarding)
--   3 create_onboarding   the onboarding for the opportunity, in that tenant, on the published workflow of the customer type
-- The records of the onboarding (the values, the opportunity id, the contact's user, the numbers, the accounts) are made by
-- step S01 (onboard.* operations), not here: the cut-over of MPL-1061. The old rows stay, DISABLED, at positions
-- 13 to 17, so setting enabled back restores the old behaviour with no deployment:
--   13 record_values       the envelope's values, as version 1 of the onboarding's values, from Sales
--   14 add_external_ref    the opportunity id against the onboarding, so later events from Salesforce find it
--   15 create_user         the contact as the primary user of the tenant, in the status pending_approval: recorded, not invited
--   16 record_identifier   the numbers the event gives (the NPI)
--   17 create_account      the parent account and the sites
-- command_center.contact.decided (E37, S21 Contact approval): Sales Ops approves or rejects the contact.
--   1 record_decision     a decision of kind contact_approval, its outcome the event's status (approved or rejected)
-- The same value or decision sent again changes nothing, and a different one becomes the next version.
INSERT INTO config.event_prerequisite_action
  (created_by, updated_by, event_definition_uid, position, action_type, params, enabled, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, a.position, a.action_type, a.params::jsonb, (a.position < 10), 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM (VALUES
  ('portal.document.uploaded', 1, 'record_document', '{"mode": "uploaded"}'),
  ('document_ai.document.checked', 1, 'record_document', '{"mode": "checked"}'),
  ('value_sources.value.checked', 1, 'record_value_check', '{}'),
  ('docusign.envelope.completed', 1, 'record_document', '{"mode": "signed"}'),
  ('manufacturer.declaration.responded', 1, 'record_document', '{"mode": "received", "document_type": "manufacturer_response"}'),
  ('salesforce.opportunity.secure_voc', 1, 'check_start_event', '{}'),
  ('salesforce.opportunity.secure_voc', 2, 'create_tenant', '{}'),
  ('salesforce.opportunity.secure_voc', 3, 'create_onboarding', '{}'),
  ('salesforce.opportunity.secure_voc', 13, 'record_values', '{"source": "sales"}'),
  ('salesforce.opportunity.secure_voc', 14, 'add_external_ref', '{}'),
  ('salesforce.opportunity.secure_voc', 15, 'create_user', '{"is_primary": true}'),
  ('salesforce.opportunity.secure_voc', 16, 'record_identifier', '{"types": ["npi"], "status": "unverified"}'),
  ('salesforce.opportunity.secure_voc', 17, 'create_account', '{}'),
  ('salesforce.account.number_returned', 1, 'record_values', '{"source": "system", "fields": ["sap_account_number"]}'),
  ('command_center.contact.decided', 1, 'record_decision', '{"kind": "contact_approval", "outcome_from": "status"}'),
  ('command_center.launch.confirmed', 1, 'record_decision', '{"kind": "launch", "outcome": "confirmed"}'),
  ('command_center.onboarding.held', 1, 'record_decision', '{"kind": "case_status", "outcome": "on_hold", "reason_scope": "hold"}'),
  ('command_center.onboarding.resumed', 1, 'record_decision', '{"kind": "case_status", "outcome": "active"}'),
  ('command_center.onboarding.cancelled', 1, 'record_decision', '{"kind": "case_status", "outcome": "cancelled", "reason_scope": "cancel"}'),
  ('command_center.onboarding.closed', 1, 'record_decision', '{"kind": "case_status", "outcome": "complete"}'),
  ('salesforce.credit.decided', 1, 'record_decision', '{"kind": "credit_decision", "outcome_from": "status"}'),
  ('salesforce.account.unblocked', 1, 'record_decision', '{"kind": "master_data_unblock", "outcome": "unblocked"}'),
  ('command_center.customer_center.activated', 1, 'record_decision', '{"kind": "customer_center_activation", "outcome": "activated"}'),
  ('command_center.tech_setup.done', 1, 'record_decision', '{"kind": "tech_setup", "outcome": "done"}'),
  ('command_center.test_order.placed', 1, 'record_decision', '{"kind": "test_order", "outcome": "done"}'),
  ('salesforce.opportunity.edited', 1, 'record_values', '{"source": "sales", "fields": ["specialty", "est_drug_spend", "services", "location_count", "existing_customer", "legal_name", "address"]}'),
  ('salesforce.pricing.approved', 1, 'record_values', '{"source": "sales", "fields": ["pricing_approved"]}'),
  ('command_center.gpo_enrollment.returned', 1, 'record_values', '{"source": "employee", "fields": ["gpo_status"]}'),
  ('hibcc.hin.issued', 1, 'record_identifier', '{"types": ["hin"], "status": "verified"}'),
  ('adapters.lookup.responded', 1, 'record_values', '{"source": "lookup", "fields": ["lexisnexis_result", "hibcc_result", "npi_result", "lexisnexis_failed", "hibcc_failed", "npi_failed"]}'),
  ('adapters.lookup.responded', 2, 'record_identifier', '{"types": ["hin", "npi"], "status": "verified"}')
) AS a(event_type, position, action_type, params)
JOIN config.event_definition d ON d.event_type = a.event_type
ON CONFLICT (event_definition_uid, position) DO UPDATE SET
  action_type = EXCLUDED.action_type,
  params = EXCLUDED.params,
  enabled = EXCLUDED.enabled,
  updated_by = EXCLUDED.updated_by;
