-- What a step does when an input changes, for the 12 steps that have material inputs or are a freeze point,
-- and the expiry rule of S13. Safe to run again (existing rows are updated).
-- The three responses are the defaults (rerun while automated, flag a person while one works on it, raise a change once committed).
-- freezes_inputs is true at the five freeze points of the stage catalog: S04, S11, S12, S13 and S15.
-- Expiry: S13's signed declaration form goes stale 30 days after it was signed and has to be signed again. The catalog says "some
-- manufacturers need a recent signature, such as 30 days for Amgen", so this one limit is for all declarations until the real
-- limits are known per manufacturer.

WITH v AS (
  SELECT wv.uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
)
INSERT INTO config.change_response (created_by, updated_by, workflow_step_uid, freezes_inputs, freeze_note)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, c.freezes_inputs, c.freeze_note
FROM v
JOIN config.workflow_step s ON s.workflow_version_uid = v.uid
JOIN (VALUES
  ('onboarding_launch', false, NULL),
  ('account_number_request', true, 'Identity and address are locked once requested.'),
  ('customer_access', false, NULL),
  ('hin', false, NULL),
  ('credit_package', false, NULL),
  ('credit_decision', true, 'After the decision, a change of legal entity or ownership reopens credit and is raised to a person.'),
  ('gpo_enrollment', true, 'Answers on the signed enrollment form cannot be corrected. A change sends the form back to the customer to re-attest.'),
  ('manufacturer_declarations', true, 'Answers on the signed form cannot be corrected.'),
  ('account_setup_completion', true, 'Once sent, a change becomes a change request to master data, raised to a person. It is not a resend.'),
  ('customer_center_setup', false, NULL),
  ('technology_services_setup', false, NULL),
  ('contact_approval', false, NULL)
) AS c(step_key, freezes_inputs, freeze_note) ON c.step_key = s.step_key
ON CONFLICT (workflow_step_uid) DO UPDATE SET
  freezes_inputs = EXCLUDED.freezes_inputs,
  freeze_note = EXCLUDED.freeze_note,
  updated_by = EXCLUDED.updated_by;

WITH v AS (
  SELECT wv.uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
)
INSERT INTO config.expiry_rule (created_by, updated_by, dependency_uid, counts_from_document_type_uid, max_age, on_expiry)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', dep.uid, dt.uid, '30 days'::interval, 'resign'
FROM v
JOIN config.workflow_step s ON s.workflow_version_uid = v.uid AND s.step_key = 'manufacturer_declarations'
JOIN config.dependency dep ON dep.workflow_step_uid = s.uid AND dep.label = 'The declaration information is validated'
JOIN config.document_type dt ON dt.type_key = 'declaration_form'
ON CONFLICT (dependency_uid) DO UPDATE SET
  counts_from_document_type_uid = EXCLUDED.counts_from_document_type_uid,
  max_age = EXCLUDED.max_age,
  on_expiry = EXCLUDED.on_expiry,
  updated_by = EXCLUDED.updated_by;
