-- The document types the facts and rules name. Safe to run again (an existing type is updated).
--   * The first 8 are the choices of the outcome required_documents in the Rules Editor POC catalog.
--   * manufacturer_response and declaration_form are named by the stage-catalog facts and steps.
--   * The last four are the credit categories the Baseline Brief names (profit and loss, insurance, AR aging, voided check).
-- Which documents credit requires for which case is not supplied; the rule credit_submission_complete says so.

INSERT INTO config.document_type (created_by, updated_by, type_key, name)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'w_9', 'W-9'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'bank_statement', 'Bank statement'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'credit_application', 'Credit application'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'state_license_copy', 'State license copy'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'dea_registration_copy', 'DEA registration copy'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'tddd_license', 'TDDD license'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'tddd_exemption', 'TDDD exemption'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'attestation_letter', 'Attestation letter'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'manufacturer_response', 'Manufacturer response'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'declaration_form', 'Manufacturer declaration form'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'profit_and_loss', 'Profit and loss statement'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'insurance_certificate', 'Insurance certificate'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ar_aging', 'Accounts receivable aging'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'voided_check', 'Voided check'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ach_form', 'ACH authorisation form'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'gpo_enrollment_form', 'GPO enrollment form'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'declaration_merck', 'Manufacturer declaration: Merck'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'declaration_pfizer', 'Manufacturer declaration: Pfizer')
ON CONFLICT (type_key) DO UPDATE SET
  name = EXCLUDED.name,
  updated_by = EXCLUDED.updated_by;
