-- The dependencies of the steps: conditions over facts that must all be true before a step can start. Safe to run again: a
-- dependency is found by its step and label, then updated (or created), and dependency_fact is rebuilt from the conditions.
-- is_material: a change to this dependency makes a started step stale. The catalog's "material inputs" decide it. My reading.
-- S14 has none: OnBoard does not start pricing. S09's second dependency says "no HIN found by lookup, or the customer has none".
-- dependency_fact is filled by the service in the real system (from the condition, on every save). Here a script does it.

WITH v AS (
  SELECT wv.uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
),
x AS (
  SELECT s.uid AS step_uid, d.label, d.condition, d.is_material, d.position
  FROM v
  JOIN config.workflow_step s ON s.workflow_version_uid = v.uid
  JOIN (VALUES
    ('onboarding_started', 'Opportunity is at Secure VOC', '{"fact": "opportunity_at_secure_voc"}', false, 1),
    ('contact_approval', 'The primary contact is recorded', '{"fact": "primary_contact_email_known"}', true, 1),
    ('external_data_augmentation', 'The onboarding exists', '{"fact": "onboarding_exists"}', false, 1),
    ('onboarding_launch', 'The three lookups are back and checked', '{"fact": "augmentation_complete"}', true, 1),
    ('account_number_request', 'Onboarding launched', '{"fact": "launch_confirmed"}', false, 1),
    ('customer_access', 'Onboarding launched', '{"fact": "launch_confirmed"}', false, 1),
    ('customer_access', 'Primary contact email known', '{"fact": "primary_contact_email_known"}', true, 2),
    ('customer_access', 'The primary contact is approved', '{"fact": "contact_approved"}', false, 3),
    ('customer_intake', 'The customer has signed in', '{"fact": "customer_signed_in"}', false, 1),
    ('value_validation', 'A value needs checking', '{"fact": "value_needs_check"}', false, 1),
    ('document_validation', 'The document is scanned clean', '{"fact": "document_scanned_clean"}', false, 1),
    ('hin', 'HIBCC has no HIN for the customer, or the customer has none', '{"any": [{"all": [{"fact": "hibcc_answered"}, {"not": {"fact": "hin_lookup_found"}}]}, {"fact": "customer_has_no_hin"}]}', true, 1),
    ('credit_package', 'Credit information and documents validated', '{"fact": "credit_info_complete"}', true, 1),
    ('credit_package', 'Credit application signed', '{"fact": "credit_application_signed"}', false, 2),
    ('credit_decision', 'The credit package is sent', '{"fact": "credit_package_sent"}', true, 1),
    ('gpo_enrollment', 'The GPO requires enrollment', '{"fact": "gpo_enrollment_required"}', false, 1),
    ('gpo_enrollment', 'The enrollment form information is validated', '{"fact": "gpo_form_info_validated"}', true, 2),
    ('gpo_enrollment', 'Account number exists', '{"fact": "account_number_exists"}', false, 3),
    ('manufacturer_declarations', 'Declarations determined', '{"fact": "declarations_determined"}', false, 1),
    ('manufacturer_declarations', 'The declaration information is validated', '{"fact": "declaration_info_validated"}', true, 2),
    ('manufacturer_declarations', 'Account number exists', '{"fact": "account_number_exists"}', false, 3),
    ('manufacturer_declarations', 'HIN present', '{"fact": "hin_present"}', false, 4),
    ('manufacturer_declarations', 'Declaration form signed and recent', '{"fact": "declaration_form_signed"}', true, 5),
    ('account_setup_completion', 'Account values validated', '{"fact": "account_values_validated"}', true, 1),
    ('account_setup_completion', 'Credit approved', '{"fact": "credit_approved"}', true, 2),
    ('account_setup_completion', 'Approved pricing available', '{"fact": "pricing_approved"}', false, 3),
    ('account_setup_completion', 'HIN present', '{"fact": "hin_present"}', true, 4),
    ('account_unblocked', 'Account setup sent to master data', '{"fact": "account_setup_sent"}', false, 1),
    ('customer_center_setup', 'Customer Center information validated', '{"fact": "customer_center_info_validated"}', true, 1),
    ('technology_services_setup', 'The customer bought the service', '{"fact": "service_purchased"}', false, 1),
    ('technology_services_setup', 'Technology setup information validated', '{"fact": "tech_setup_info_validated"}', true, 2),
    ('test_order', 'The account is unblocked', '{"fact": "account_unblocked"}', false, 1),
    ('test_order', 'Customer Center is set up', '{"fact": "customer_center_activated"}', false, 2),
    ('first_order', 'The test order is done', '{"fact": "test_order_done"}', false, 1)
  ) AS d(step_key, label, condition, is_material, position) ON d.step_key = s.step_key
),
upd AS (
  UPDATE config.dependency t
  SET condition = x.condition::jsonb, is_material = x.is_material, position = x.position, updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
  FROM x
  WHERE t.workflow_step_uid = x.step_uid AND t.label = x.label
  RETURNING t.uid
)
INSERT INTO config.dependency (created_by, updated_by, workflow_step_uid, label, condition, is_material, position)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', x.step_uid, x.label, x.condition::jsonb, x.is_material, x.position
FROM x
WHERE NOT EXISTS (
  SELECT 1 FROM config.dependency t WHERE t.workflow_step_uid = x.step_uid AND t.label = x.label
);

WITH v AS (
  SELECT wv.uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
),
l AS (
  SELECT dep.uid AS dependency_uid, fd.uid AS fact_uid, dep.workflow_step_uid
  FROM v
  JOIN config.workflow_step s ON s.workflow_version_uid = v.uid
  JOIN config.dependency dep ON dep.workflow_step_uid = s.uid
  JOIN (VALUES
    ('onboarding_started', 'Opportunity is at Secure VOC', 'opportunity_at_secure_voc'),
    ('contact_approval', 'The primary contact is recorded', 'primary_contact_email_known'),
    ('external_data_augmentation', 'The onboarding exists', 'onboarding_exists'),
    ('onboarding_launch', 'The three lookups are back and checked', 'augmentation_complete'),
    ('account_number_request', 'Onboarding launched', 'launch_confirmed'),
    ('customer_access', 'Onboarding launched', 'launch_confirmed'),
    ('customer_access', 'Primary contact email known', 'primary_contact_email_known'),
    ('customer_access', 'The primary contact is approved', 'contact_approved'),
    ('customer_intake', 'The customer has signed in', 'customer_signed_in'),
    ('value_validation', 'A value needs checking', 'value_needs_check'),
    ('document_validation', 'The document is scanned clean', 'document_scanned_clean'),
    ('hin', 'HIBCC has no HIN for the customer, or the customer has none', 'customer_has_no_hin'),
    ('hin', 'HIBCC has no HIN for the customer, or the customer has none', 'hibcc_answered'),
    ('hin', 'HIBCC has no HIN for the customer, or the customer has none', 'hin_lookup_found'),
    ('credit_package', 'Credit information and documents validated', 'credit_info_complete'),
    ('credit_package', 'Credit application signed', 'credit_application_signed'),
    ('credit_decision', 'The credit package is sent', 'credit_package_sent'),
    ('gpo_enrollment', 'The GPO requires enrollment', 'gpo_enrollment_required'),
    ('gpo_enrollment', 'The enrollment form information is validated', 'gpo_form_info_validated'),
    ('gpo_enrollment', 'Account number exists', 'account_number_exists'),
    ('manufacturer_declarations', 'Declarations determined', 'declarations_determined'),
    ('manufacturer_declarations', 'The declaration information is validated', 'declaration_info_validated'),
    ('manufacturer_declarations', 'Account number exists', 'account_number_exists'),
    ('manufacturer_declarations', 'HIN present', 'hin_present'),
    ('manufacturer_declarations', 'Declaration form signed and recent', 'declaration_form_signed'),
    ('account_setup_completion', 'Account values validated', 'account_values_validated'),
    ('account_setup_completion', 'Credit approved', 'credit_approved'),
    ('account_setup_completion', 'Approved pricing available', 'pricing_approved'),
    ('account_setup_completion', 'HIN present', 'hin_present'),
    ('account_unblocked', 'Account setup sent to master data', 'account_setup_sent'),
    ('customer_center_setup', 'Customer Center information validated', 'customer_center_info_validated'),
    ('technology_services_setup', 'The customer bought the service', 'service_purchased'),
    ('technology_services_setup', 'Technology setup information validated', 'tech_setup_info_validated'),
    ('test_order', 'The account is unblocked', 'account_unblocked'),
    ('test_order', 'Customer Center is set up', 'customer_center_activated'),
    ('first_order', 'The test order is done', 'test_order_done')
  ) AS k(step_key, label, fact_key) ON k.step_key = s.step_key AND k.label = dep.label
  JOIN config.fact_definition fd ON fd.workflow_version_uid = v.uid AND fd.fact_key = k.fact_key
)
INSERT INTO config.dependency_fact (created_by, updated_by, dependency_uid, fact_definition_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', l.dependency_uid, l.fact_uid
FROM l
ON CONFLICT (dependency_uid, fact_definition_uid) DO NOTHING;

-- a link that no condition needs any more
DELETE FROM config.dependency_fact df
USING config.dependency dep, config.workflow_step s
WHERE df.dependency_uid = dep.uid AND dep.workflow_step_uid = s.uid
  AND s.workflow_version_uid = (SELECT uid FROM config.workflow_version
                                WHERE version_no = 1 AND workflow_uid = (SELECT uid FROM config.workflow WHERE workflow_key = 'provider_solutions'))
  AND NOT EXISTS (
    SELECT 1
    FROM (VALUES
      ('onboarding_started', 'Opportunity is at Secure VOC', 'opportunity_at_secure_voc'),
      ('contact_approval', 'The primary contact is recorded', 'primary_contact_email_known'),
      ('external_data_augmentation', 'The onboarding exists', 'onboarding_exists'),
      ('onboarding_launch', 'The three lookups are back and checked', 'augmentation_complete'),
      ('account_number_request', 'Onboarding launched', 'launch_confirmed'),
      ('customer_access', 'Onboarding launched', 'launch_confirmed'),
      ('customer_access', 'Primary contact email known', 'primary_contact_email_known'),
      ('customer_access', 'The primary contact is approved', 'contact_approved'),
      ('customer_intake', 'The customer has signed in', 'customer_signed_in'),
      ('value_validation', 'A value needs checking', 'value_needs_check'),
      ('document_validation', 'The document is scanned clean', 'document_scanned_clean'),
      ('hin', 'HIBCC has no HIN for the customer, or the customer has none', 'customer_has_no_hin'),
      ('hin', 'HIBCC has no HIN for the customer, or the customer has none', 'hibcc_answered'),
      ('hin', 'HIBCC has no HIN for the customer, or the customer has none', 'hin_lookup_found'),
      ('credit_package', 'Credit information and documents validated', 'credit_info_complete'),
      ('credit_package', 'Credit application signed', 'credit_application_signed'),
      ('credit_decision', 'The credit package is sent', 'credit_package_sent'),
      ('gpo_enrollment', 'The GPO requires enrollment', 'gpo_enrollment_required'),
      ('gpo_enrollment', 'The enrollment form information is validated', 'gpo_form_info_validated'),
      ('gpo_enrollment', 'Account number exists', 'account_number_exists'),
      ('manufacturer_declarations', 'Declarations determined', 'declarations_determined'),
      ('manufacturer_declarations', 'The declaration information is validated', 'declaration_info_validated'),
      ('manufacturer_declarations', 'Account number exists', 'account_number_exists'),
      ('manufacturer_declarations', 'HIN present', 'hin_present'),
      ('manufacturer_declarations', 'Declaration form signed and recent', 'declaration_form_signed'),
      ('account_setup_completion', 'Account values validated', 'account_values_validated'),
      ('account_setup_completion', 'Credit approved', 'credit_approved'),
      ('account_setup_completion', 'Approved pricing available', 'pricing_approved'),
      ('account_setup_completion', 'HIN present', 'hin_present'),
      ('account_unblocked', 'Account setup sent to master data', 'account_setup_sent'),
      ('customer_center_setup', 'Customer Center information validated', 'customer_center_info_validated'),
      ('technology_services_setup', 'The customer bought the service', 'service_purchased'),
      ('technology_services_setup', 'Technology setup information validated', 'tech_setup_info_validated'),
      ('test_order', 'The account is unblocked', 'account_unblocked'),
      ('test_order', 'Customer Center is set up', 'customer_center_activated'),
      ('first_order', 'The test order is done', 'test_order_done')
    ) AS k(step_key, label, fact_key)
    JOIN config.fact_definition fd ON fd.fact_key = k.fact_key AND fd.workflow_version_uid = s.workflow_version_uid
    WHERE k.step_key = s.step_key AND k.label = dep.label AND fd.uid = df.fact_definition_uid
  );
