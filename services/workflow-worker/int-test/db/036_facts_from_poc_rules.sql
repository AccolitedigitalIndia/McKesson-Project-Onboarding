-- 22 facts that follow from the outcomes of the 12 rules of the Rules Editor POC branch, in version 1. Safe to run again.
-- Same shape as 035: the rule has run, and its answer is this. The values are the exact choices of the POC catalog ("Short form",
-- "Attestation accepted", "DBA name mismatch").
--   * send_back_reason is produced by three rules (dba_matches_hibcc, bank_statement_matches, same_license_holder). A fact links to
--     one rule, so there is one fact for each, and case_must_be_sent_back is any of the three.
--   * The outcome license_copy_required is in the POC catalog but no POC rule produces it, so it has no fact.
--   * An outcome that is a list (required_documents) gives only "the rule has an answer".
--
-- Each row: key, label, scope, expression, rule key, description.
--   scope       what one evaluation of the fact is about: onboarding, account, value, document or form.
--   expression  a condition over facts and the primitives below. Primitives appear only inside a fact.
--   rule key    the rule the fact depends on; it is linked to the rule row from 020_rules.sql.
--
-- Primitives:  event_seen, case_exists, value_present, identifier_present, value_equals, value_includes, value_status,
--              document_present, document_signed, document_status, decision_is, step_done, rule_satisfied.
-- Combinators: all, any, not, and {"fact": key} to use another fact.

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
  -- [rule outcome]
  ('credit_application_not_needed',
   'No credit application is asked',
   'onboarding',
   '{"all": [{"rule_satisfied": "credit_application"}, {"value_equals": {"field": "credit_application", "value": "None"}}]}',
   'credit_application',
   'The rule credit_application decided credit_application = None.'),
  -- [rule outcome]
  ('credit_application_short_form',
   'A short credit application is asked',
   'onboarding',
   '{"all": [{"rule_satisfied": "credit_application"}, {"value_equals": {"field": "credit_application", "value": "Short form"}}]}',
   'credit_application',
   'The rule credit_application decided credit_application = Short form.'),
  -- [rule outcome]
  ('credit_application_full',
   'A full credit application is asked',
   'onboarding',
   '{"all": [{"rule_satisfied": "credit_application"}, {"value_equals": {"field": "credit_application", "value": "Full application"}}]}',
   'credit_application',
   'The rule credit_application decided credit_application = Full application.'),
  -- [rule outcome]
  ('case_is_monitored',
   'The case follows the monitored path',
   'onboarding',
   '{"all": [{"rule_satisfied": "monitored_path"}, {"value_equals": {"field": "path", "value": "Monitored"}}]}',
   'monitored_path',
   'The rule monitored_path decided path = Monitored.'),
  -- [rule outcome]
  ('case_is_automated',
   'The case follows the automated path',
   'onboarding',
   '{"all": [{"rule_satisfied": "monitored_path"}, {"value_equals": {"field": "path", "value": "Automated"}}]}',
   'monitored_path',
   'The rule monitored_path decided path = Automated.'),
  -- [rule outcome]
  ('dea_registration_required',
   'A DEA registration is asked',
   'account',
   '{"all": [{"rule_satisfied": "dea_registration"}, {"value_equals": {"field": "dea_required", "value": true}}]}',
   'dea_registration',
   'The rule dea_registration decided dea_required = true.'),
  -- [rule outcome]
  ('attestation_letter_required',
   'An attestation letter is asked',
   'account',
   '{"all": [{"rule_satisfied": "attestation_request"}, {"value_equals": {"field": "attestation_required", "value": true}}]}',
   'attestation_request',
   'The rule attestation_request decided attestation_required = true.'),
  -- [rule outcome]
  ('license_is_acceptable',
   'The license is acceptable',
   'account',
   '{"all": [{"rule_satisfied": "acceptable_license_types"}, {"value_equals": {"field": "license_acceptable", "value": true}}]}',
   'acceptable_license_types',
   'The rule acceptable_license_types decided license_acceptable = true.'),
  -- [rule outcome]
  ('license_is_not_acceptable',
   'The license is not acceptable',
   'account',
   '{"all": [{"rule_satisfied": "acceptable_license_types"}, {"value_equals": {"field": "license_acceptable", "value": false}}]}',
   'acceptable_license_types',
   'The rule acceptable_license_types decided license_acceptable = false.'),
  -- [rule outcome]
  ('address_check_matched',
   'The account address matches',
   'account',
   '{"all": [{"rule_satisfied": "license_address_check"}, {"value_equals": {"field": "address_check_result", "value": "Match"}}]}',
   'license_address_check',
   'The rule license_address_check decided address_check_result = Match.'),
  -- [rule outcome]
  ('address_check_attestation_accepted',
   'The address check passed on an attestation',
   'account',
   '{"all": [{"rule_satisfied": "license_address_check"}, {"value_equals": {"field": "address_check_result", "value": "Attestation accepted"}}]}',
   'license_address_check',
   'The rule license_address_check decided address_check_result = Attestation accepted.'),
  -- [rule outcome]
  ('address_check_blocked',
   'The address check blocks the account',
   'account',
   '{"all": [{"rule_satisfied": "license_address_check"}, {"value_equals": {"field": "address_check_result", "value": "Blocked"}}]}',
   'license_address_check',
   'The rule license_address_check decided address_check_result = Blocked.'),
  -- [rule outcome]
  ('address_check_not_required',
   'No address check is required',
   'account',
   '{"all": [{"rule_satisfied": "license_address_check"}, {"value_equals": {"field": "address_check_result", "value": "Not required"}}]}',
   'license_address_check',
   'The rule license_address_check decided address_check_result = Not required.'),
  -- [rule outcome]
  ('controlled_substances_are_allowed',
   'Controlled substances are allowed',
   'account',
   '{"all": [{"rule_satisfied": "controlled_substance_limits"}, {"value_equals": {"field": "controlled_substances_allowed", "value": true}}]}',
   'controlled_substance_limits',
   'The rule controlled_substance_limits decided controlled_substances_allowed = true.'),
  -- [rule outcome]
  ('controlled_substances_are_not_allowed',
   'Controlled substances are not allowed',
   'account',
   '{"all": [{"rule_satisfied": "controlled_substance_limits"}, {"value_equals": {"field": "controlled_substances_allowed", "value": false}}]}',
   'controlled_substance_limits',
   'The rule controlled_substance_limits decided controlled_substances_allowed = false.'),
  -- [rule outcome]
  ('tddd_requirement_is_met',
   'The Ohio TDDD requirement is met',
   'account',
   '{"all": [{"rule_satisfied": "ohio_tddd"}, {"value_equals": {"field": "tddd_requirement_met", "value": true}}]}',
   'ohio_tddd',
   'The rule ohio_tddd decided tddd_requirement_met = true.'),
  -- [rule outcome]
  ('tddd_requirement_is_not_met',
   'The Ohio TDDD requirement is not met',
   'account',
   '{"all": [{"rule_satisfied": "ohio_tddd"}, {"value_equals": {"field": "tddd_requirement_met", "value": false}}]}',
   'ohio_tddd',
   'The rule ohio_tddd decided tddd_requirement_met = false.'),
  -- [rule outcome]
  ('send_back_dba_mismatch',
   'Send the case back: the DBA name does not match HIBCC',
   'onboarding',
   '{"all": [{"rule_satisfied": "dba_matches_hibcc"}, {"value_equals": {"field": "send_back_reason", "value": "DBA name mismatch"}}]}',
   'dba_matches_hibcc',
   'The rule dba_matches_hibcc decided send_back_reason = DBA name mismatch.'),
  -- [rule outcome]
  ('send_back_bank_statement_mismatch',
   'Send the case back: the bank statement is for another entity',
   'onboarding',
   '{"all": [{"rule_satisfied": "bank_statement_matches"}, {"value_equals": {"field": "send_back_reason", "value": "Bank statement mismatch"}}]}',
   'bank_statement_matches',
   'The rule bank_statement_matches decided send_back_reason = Bank statement mismatch.'),
  -- [rule outcome]
  ('send_back_same_holder_mismatch',
   'Send the case back: the identifiers belong to different holders',
   'account',
   '{"all": [{"rule_satisfied": "same_license_holder"}, {"value_equals": {"field": "send_back_reason", "value": "Same holder mismatch"}}]}',
   'same_license_holder',
   'The rule same_license_holder decided send_back_reason = Same holder mismatch.'),
  -- [rule outcome]
  ('required_documents_determined',
   'The required documents have been decided',
   'account',
   '{"rule_satisfied": "required_documents"}',
   'required_documents',
   'The rule required_documents has an answer.'),
  -- [rule outcome]
  ('case_must_be_sent_back',
   'The case must be sent back',
   'account',
   '{"any": [{"fact": "send_back_dba_mismatch"}, {"fact": "send_back_bank_statement_mismatch"}, {"fact": "send_back_same_holder_mismatch"}]}',
   NULL,
   'Any of the three send-back checks says so.')
) AS f(fact_key, label, scope, expression, rule_key, description)
LEFT JOIN config.rule r ON r.rule_key = f.rule_key
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label,
  scope = EXCLUDED.scope,
  expression = EXCLUDED.expression,
  rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description,
  updated_by = EXCLUDED.updated_by;
