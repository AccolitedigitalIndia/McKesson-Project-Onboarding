-- 22 facts that follow from the outcomes of the 11 rules of the HTML sample, in version 1. Safe to run again.
-- A rule produces outcome values (account_request_type, enhanced_docs_required, mdm_queue, ...), which the rule engine writes as
-- values. A fact here says "the rule has an answer and the answer is this", so a step can depend on it:
--   {"all": [{"rule_satisfied": <rule>}, {"value_equals": {"field": <outcome>, "value": <answer>}}]}
-- Not every outcome gives a fact: form_set, missing_documents, due_date and escalation_threshold are not yes or no.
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
  ('account_request_is_parent_only',
   'The account request is a parent only',
   'onboarding',
   '{"all": [{"rule_satisfied": "intake_account_structure"}, {"value_equals": {"field": "account_request_type", "value": "parent_only"}}]}',
   'intake_account_structure',
   'The rule intake_account_structure decided account_request_type = parent_only.'),
  -- [rule outcome]
  ('account_request_is_child_only',
   'The account request is a child only',
   'onboarding',
   '{"all": [{"rule_satisfied": "intake_account_structure"}, {"value_equals": {"field": "account_request_type", "value": "child_only"}}]}',
   'intake_account_structure',
   'The rule intake_account_structure decided account_request_type = child_only.'),
  -- [rule outcome]
  ('account_request_is_parent_plus_child',
   'The account request is a parent with children',
   'onboarding',
   '{"all": [{"rule_satisfied": "intake_account_structure"}, {"value_equals": {"field": "account_request_type", "value": "parent_plus_child"}}]}',
   'intake_account_structure',
   'The rule intake_account_structure decided account_request_type = parent_plus_child.'),
  -- [rule outcome]
  ('bulk_upload_required',
   'The locations are loaded in bulk',
   'onboarding',
   '{"all": [{"rule_satisfied": "intake_account_structure"}, {"value_equals": {"field": "bulk_upload", "value": true}}]}',
   'intake_account_structure',
   'The rule intake_account_structure decided bulk_upload = true.'),
  -- [rule outcome]
  ('intake_path_is_standard',
   'The standard intake form is used',
   'onboarding',
   '{"all": [{"rule_satisfied": "intake_existing_customer"}, {"value_equals": {"field": "intake_path", "value": "standard"}}]}',
   'intake_existing_customer',
   'The rule intake_existing_customer decided intake_path = standard.'),
  -- [rule outcome]
  ('intake_path_is_manual',
   'The customer goes the manual way, through the onboarding specialist',
   'onboarding',
   '{"all": [{"rule_satisfied": "intake_existing_customer"}, {"value_equals": {"field": "intake_path", "value": "manual"}}]}',
   'intake_existing_customer',
   'The rule intake_existing_customer decided intake_path = manual.'),
  -- [rule outcome]
  ('existing_customer_assumed',
   'Whether the customer already exists was assumed, not stated',
   'onboarding',
   '{"all": [{"rule_satisfied": "intake_existing_customer"}, {"value_equals": {"field": "assumption_flag", "value": true}}]}',
   'intake_existing_customer',
   'The rule intake_existing_customer decided assumption_flag = true.'),
  -- [rule outcome]
  ('account_can_be_created',
   'The account can be created now',
   'account',
   '{"all": [{"rule_satisfied": "account_sequencing"}, {"value_equals": {"field": "can_create", "value": "yes"}}]}',
   'account_sequencing',
   'The rule account_sequencing decided can_create = yes.'),
  -- [rule outcome]
  ('account_must_wait_for_parent',
   'The account has to wait for its parent',
   'account',
   '{"all": [{"rule_satisfied": "account_sequencing"}, {"value_equals": {"field": "can_create", "value": "wait"}}]}',
   'account_sequencing',
   'The rule account_sequencing decided can_create = wait.'),
  -- [rule outcome]
  ('credit_package_complete',
   'The credit package is complete',
   'onboarding',
   '{"all": [{"rule_satisfied": "credit_submission_complete"}, {"value_equals": {"field": "package_complete", "value": true}}]}',
   'credit_submission_complete',
   'The rule credit_submission_complete decided package_complete = true.'),
  -- [rule outcome]
  ('credit_package_incomplete',
   'The credit package is missing documents',
   'onboarding',
   '{"all": [{"rule_satisfied": "credit_submission_complete"}, {"value_equals": {"field": "package_complete", "value": false}}]}',
   'credit_submission_complete',
   'The rule credit_submission_complete decided package_complete = false.'),
  -- [rule outcome]
  ('enhanced_credit_docs_required',
   'Enhanced credit documentation is required',
   'onboarding',
   '{"all": [{"rule_satisfied": "credit_enhanced_docs"}, {"value_equals": {"field": "enhanced_docs_required", "value": true}}]}',
   'credit_enhanced_docs',
   'The rule credit_enhanced_docs decided enhanced_docs_required = true.'),
  -- [rule outcome]
  ('enhanced_credit_docs_not_required',
   'Standard credit documentation is enough',
   'onboarding',
   '{"all": [{"rule_satisfied": "credit_enhanced_docs"}, {"value_equals": {"field": "enhanced_docs_required", "value": false}}]}',
   'credit_enhanced_docs',
   'The rule credit_enhanced_docs decided enhanced_docs_required = false.'),
  -- [rule outcome]
  ('shell_account_allowed',
   'A shell account may be created',
   'account',
   '{"all": [{"rule_satisfied": "shell_account_eligible"}, {"value_equals": {"field": "shell_account_eligible", "value": true}}]}',
   'shell_account_eligible',
   'The rule shell_account_eligible decided shell_account_eligible = true.'),
  -- [rule outcome]
  ('senior_analyst_required',
   'The account goes to the senior master data analyst',
   'account',
   '{"all": [{"rule_satisfied": "mdm_routing"}, {"value_equals": {"field": "mdm_queue", "value": "senior"}}]}',
   'mdm_routing',
   'The rule mdm_routing decided mdm_queue = senior.'),
  -- [rule outcome]
  ('standard_analyst_sufficient',
   'The account goes to a standard master data analyst',
   'account',
   '{"all": [{"rule_satisfied": "mdm_routing"}, {"value_equals": {"field": "mdm_queue", "value": "standard"}}]}',
   'mdm_routing',
   'The rule mdm_routing decided mdm_queue = standard.'),
  -- [rule outcome]
  ('extraction_needs_human_review',
   'A value read by AI goes to a person for review',
   'document',
   '{"all": [{"rule_satisfied": "document_confidence_routing"}, {"value_equals": {"field": "review_route", "value": "human_review"}}]}',
   'document_confidence_routing',
   'The rule document_confidence_routing decided review_route = human_review.'),
  -- [rule outcome]
  ('extraction_can_auto_apply',
   'A value read by AI is applied automatically',
   'document',
   '{"all": [{"rule_satisfied": "document_confidence_routing"}, {"value_equals": {"field": "review_route", "value": "auto_apply"}}]}',
   'document_confidence_routing',
   'The rule document_confidence_routing decided review_route = auto_apply.'),
  -- [rule outcome]
  ('high_priority_case',
   'The case is high priority',
   'onboarding',
   '{"all": [{"rule_satisfied": "queue_priority"}, {"value_equals": {"field": "priority", "value": "high"}}]}',
   'queue_priority',
   'The rule queue_priority decided priority = high.'),
  -- [rule outcome]
  ('normal_priority_case',
   'The case is normal priority',
   'onboarding',
   '{"all": [{"rule_satisfied": "queue_priority"}, {"value_equals": {"field": "priority", "value": "normal"}}]}',
   'queue_priority',
   'The rule queue_priority decided priority = normal.'),
  -- [rule outcome]
  ('packet_form_set_determined',
   'The packet form set has been chosen',
   'account',
   '{"rule_satisfied": "packet_form_set"}',
   'packet_form_set',
   'The rule packet_form_set has an answer.'),
  -- [rule outcome]
  ('sla_due_date_set',
   'The SLA due date and escalation point have been set',
   'onboarding',
   '{"rule_satisfied": "sla_due_date"}',
   'sla_due_date',
   'The rule sla_due_date has an answer.')
) AS f(fact_key, label, scope, expression, rule_key, description)
LEFT JOIN config.rule r ON r.rule_key = f.rule_key
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label,
  scope = EXCLUDED.scope,
  expression = EXCLUDED.expression,
  rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description,
  updated_by = EXCLUDED.updated_by;
