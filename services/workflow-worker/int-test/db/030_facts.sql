-- The 39 facts of the stage catalog, in version 1 (the draft from 010_workflow.sql): the start and done conditions of the 20 steps.
-- Safe to run again: a fact that exists is updated, so editing a row here and re-running changes the draft.
-- A published or approved version cannot be changed (a database trigger refuses), so this only works on the draft.
--
-- Each row: key, label, scope, expression, rule key, description.
--   scope       what one evaluation of the fact is about: onboarding, account, value, document or form.
--   expression  a condition over facts and the primitives below. Primitives appear only inside a fact.
--   rule key    the rule the fact depends on; it is linked to the rule row from 020_rules.sql.
--
-- Primitives:  event_seen, case_exists, value_present, identifier_present, value_equals, value_includes, value_status,
--              document_present, document_signed, document_status, decision_is, step_done, rule_satisfied.
-- Combinators: all, any, not, and {"fact": key} to use another fact.
--
-- Draft: the stage catalog is a first draft by Bounteous and has not been validated with McKesson.

WITH v AS (
  SELECT wv.uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, f.fact_key, f.label, f.scope, f.expression::jsonb, r.uid, f.description
FROM v
CROSS JOIN (VALUES
  -- [event] used by S01 start
  ('opportunity_at_secure_voc',
   'Opportunity is at Secure VOC',
   'onboarding',
   '{"event_seen": "salesforce.opportunity.secure_voc"}',
   NULL,
   'The start event arrived: the opportunity moved to Secure VOC.'),
  -- [record] used by S01 done, S02 start
  ('onboarding_exists',
   'The onboarding record exists',
   'onboarding',
   '{"case_exists": true}',
   NULL,
   'An onboarding_case row exists.'),
  -- [value] used by S02 done, S03 start
  ('augmentation_complete',
   'The three lookups are back and checked',
   'onboarding',
   '{"all": [{"value_present": "lexisnexis_result"}, {"value_present": "hibcc_result"}, {"value_present": "npi_result"}]}',
   NULL,
   'Results are present for LexisNexis, HIBCC and NPI, and compared with what Sales entered.'),
  -- [decision] used by S03 done, S04 start, S05 start
  ('launch_confirmed',
   'Sales Ops confirmed the launch',
   'onboarding',
   '{"decision_is": {"kind": "launch", "outcomes": ["confirmed"]}}',
   NULL,
   'A launch decision by Sales Ops exists.'),
  -- [value] used by S04 done, S12 start, S13 start
  ('account_number_exists',
   'The SAP account number has come back',
   'account',
   '{"value_present": "sap_account_number"}',
   NULL,
   'The value sap_account_number is present.'),
  -- [value] used by S05 start
  ('primary_contact_email_known',
   'The primary contact email is known',
   'onboarding',
   '{"value_present": "primary_contact_email"}',
   NULL,
   'The value primary_contact_email is present.'),
  -- [event] used by S05 done, S06 start
  ('customer_signed_in',
   'The primary contact has signed in',
   'onboarding',
   '{"event_seen": "portal.customer.signed_in"}',
   NULL,
   'The portal sign-in was recorded.'),
  -- [rule] used by S06 done
  ('intake_complete',
   'Every required answer, document and signed form is in',
   'onboarding',
   '{"rule_satisfied": "intake_requirements"}',
   'intake_requirements',
   'The rule intake_requirements is satisfied. It can go back to false.'),
  -- [value] used by S07 start
  ('value_needs_check',
   'A value the intake rules check was entered or changed',
   'value',
   '{"value_status": {"any_of": ["pending"]}}',
   NULL,
   'A current value whose validation is pending.'),
  -- [value] used by S07 done
  ('value_validated',
   'The value passed its rules, or the team resolved it',
   'value',
   '{"value_status": {"any_of": ["passed", "resolved"]}}',
   NULL,
   'The value validation status is passed or resolved.'),
  -- [document] used by S08 start
  ('document_scanned_clean',
   'The upload passed the malware scan',
   'document',
   '{"document_status": {"scan_any_of": ["clean"]}}',
   NULL,
   'The document scan status is clean.'),
  -- [document] used by S08 done
  ('document_validated',
   'The document is the expected one and complete, or the team dealt with it',
   'document',
   '{"document_status": {"validation_any_of": ["passed", "resolved"]}}',
   NULL,
   'The document validation status is passed or resolved.'),
  -- [value] used by S09 start
  ('ship_to_confirmed',
   'The ship-to address is confirmed',
   'onboarding',
   '{"value_present": "ship_to_confirmed"}',
   NULL,
   'The value ship_to_confirmed is present.'),
  -- [value] used by S09 start
  ('hin_lookup_found',
   'A HIN was found for the customer',
   'onboarding',
   '{"identifier_present": "hin"}',
   NULL,
   'The customer has a HIN on record: found by the HIBCC lookup (S02), a row of tenant_id.'),
  -- [value] used by S09 start
  ('customer_has_no_hin',
   'The customer says they have no HIN',
   'onboarding',
   '{"value_equals": {"field": "hin_declared_none", "value": true}}',
   NULL,
   'The value hin_declared_none is true.'),
  -- [value] used by S09 done
  ('hin_issued',
   'HIBCC issued the HIN',
   'onboarding',
   '{"all": [{"event_seen": "hibcc.hin.issued"}, {"identifier_present": "hin"}]}',
   NULL,
   'HIBCC sent the event hibcc.hin.issued and the HIN is recorded for the customer.'),
  -- [value] used by S13 start, S15 start
  ('hin_present',
   'A HIN exists, found or issued',
   'onboarding',
   '{"any": [{"fact": "hin_lookup_found"}, {"fact": "hin_issued"}]}',
   NULL,
   'hin_lookup_found or hin_issued.'),
  -- [rule] used by S10 start
  ('credit_info_complete',
   'The information and documents credit requires are in and validated',
   'onboarding',
   '{"rule_satisfied": "credit_requirements"}',
   'credit_requirements',
   'The rule credit_requirements is satisfied for the customer type.'),
  -- [document] used by S10 start
  ('credit_application_signed',
   'The credit application is signed',
   'onboarding',
   '{"document_signed": "credit_application"}',
   NULL,
   'The document credit_application is present and signed.'),
  -- [step result] used by S10 done, S11 start
  ('credit_package_sent',
   'The package is in the credit queue and the person is notified',
   'onboarding',
   '{"step_done": "S10"}',
   NULL,
   'The credit task was created (S10 done).'),
  -- [decision] used by S11 done
  ('credit_decision_entered',
   'The credit team entered a decision',
   'onboarding',
   '{"decision_is": {"kind": "credit_decision", "outcomes": ["approved", "denied"]}}',
   NULL,
   'A credit decision exists, approved or denied.'),
  -- [decision] used by S15 start
  ('credit_approved',
   'Credit is approved',
   'onboarding',
   '{"decision_is": {"kind": "credit_decision", "outcomes": ["approved"]}}',
   NULL,
   'The credit decision is approved.'),
  -- [rule] used by S12 start
  ('gpo_enrollment_required',
   'The GPO requires enrollment',
   'account',
   '{"rule_satisfied": "gpo_enrollment_needed"}',
   'gpo_enrollment_needed',
   'The rule gpo_enrollment_needed is true for this customer.'),
  -- [rule] used by S12 start
  ('gpo_form_info_validated',
   'The information the GPO form needs is validated',
   'account',
   '{"rule_satisfied": "gpo_form_requirements"}',
   'gpo_form_requirements',
   'The rule gpo_form_requirements is satisfied.'),
  -- [value] used by S12 done
  ('gpo_enrollment_returned',
   'The GPO team entered the enrollment and returned its status',
   'account',
   '{"value_present": "gpo_status"}',
   NULL,
   'The value gpo_status is present.'),
  -- [rule] used by S13 start
  ('declarations_determined',
   'The rules have determined which declarations apply',
   'form',
   '{"rule_satisfied": "declarations_required"}',
   'declarations_required',
   'The rule declarations_required has an answer.'),
  -- [rule] used by S13 start
  ('declaration_info_validated',
   'The information a declaration needs is collected and validated',
   'form',
   '{"rule_satisfied": "declaration_form_requirements"}',
   'declaration_form_requirements',
   'The rule declaration_form_requirements is satisfied.'),
  -- [document] used by S13 done
  ('manufacturer_response_captured',
   'The manufacturer response is captured',
   'form',
   '{"document_present": "manufacturer_response"}',
   NULL,
   'The document manufacturer_response is present.'),
  -- [value] used by S14 done, S15 start
  ('pricing_approved',
   'Approved pricing has reached Salesforce and SAP and OnBoard has read it',
   'onboarding',
   '{"value_present": "pricing_approved"}',
   NULL,
   'The value pricing_approved is present.'),
  -- [rule] used by S15 start
  ('account_values_validated',
   'Every value the account needs in SAP is validated',
   'account',
   '{"rule_satisfied": "sap_account_requirements"}',
   'sap_account_requirements',
   'The rule sap_account_requirements is satisfied.'),
  -- [step result] used by S15 done, S16 start
  ('account_setup_sent',
   'The account setup is in the master data queue and the person is notified',
   'account',
   '{"step_done": "S15"}',
   NULL,
   'The master data task was created (S15 done).'),
  -- [decision] used by S16 done, S19 start
  ('account_unblocked',
   'Master data confirmed the record and lifted the ordering block',
   'account',
   '{"decision_is": {"kind": "master_data_unblock", "outcomes": ["unblocked"]}}',
   NULL,
   'A master data decision exists that lifts the block.'),
  -- [rule] used by S17 start
  ('customer_center_info_validated',
   'The information Customer Center setup needs is validated',
   'account',
   '{"rule_satisfied": "customer_center_requirements"}',
   'customer_center_requirements',
   'The rule customer_center_requirements is satisfied.'),
  -- [decision] used by S17 done, S19 start
  ('customer_center_activated',
   'Customer Success activated the accounts and ran the training',
   'account',
   '{"decision_is": {"kind": "customer_center_activation", "outcomes": ["activated"]}}',
   NULL,
   'A Customer Success decision exists.'),
  -- [value] used by S18 start
  ('service_purchased',
   'The customer has bought the technology service',
   'account',
   '{"value_includes": {"field": "services", "value": "technology"}}',
   NULL,
   'The value services includes a technology service.'),
  -- [rule] used by S18 start
  ('tech_setup_info_validated',
   'The information technology setup needs is validated',
   'account',
   '{"rule_satisfied": "tech_setup_requirements"}',
   'tech_setup_requirements',
   'The rule tech_setup_requirements is satisfied.'),
  -- [decision] used by S18 done
  ('tech_setup_done',
   'The team set the customer up and contacted the practice',
   'account',
   '{"decision_is": {"kind": "tech_setup", "outcomes": ["done"]}}',
   NULL,
   'A technology services decision exists.'),
  -- [decision] used by S19 done, S20 start
  ('test_order_done',
   'The test order is placed, cancelled and reported',
   'account',
   '{"decision_is": {"kind": "test_order", "outcomes": ["done"]}}',
   NULL,
   'A specialist decision exists.'),
  -- [event] used by S20 done
  ('first_order_placed',
   'The practice placed its first order',
   'account',
   '{"event_seen": "customer.first_order_placed"}',
   NULL,
   'The first order event was recorded.')
) AS f(fact_key, label, scope, expression, rule_key, description)
LEFT JOIN config.rule r ON r.rule_key = f.rule_key
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label,
  scope = EXCLUDED.scope,
  expression = EXCLUDED.expression,
  rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description,
  updated_by = EXCLUDED.updated_by;
