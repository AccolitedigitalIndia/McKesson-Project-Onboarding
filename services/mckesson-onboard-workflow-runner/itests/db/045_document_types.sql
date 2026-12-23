-- The document types the facts and rules name. Safe to run again (an existing type is updated).
--   * The first 8 are the choices of the outcome required_documents in the Rules Editor POC catalog.
--   * manufacturer_response and declaration_form are named by the stage-catalog facts and steps.
--   * The last four are the credit categories the Baseline Brief names (profit and loss, insurance, AR aging, voided check).
-- The last five (ACH form, personal guarantee, GPO enrollment form, Merck and Pfizer declarations) are the documents the customer signs in flow v2.2 and v2.3 (Step 4, DocuSign; the ACH form went away in v2.3):
-- DocuSign confirms the signature, so no team owns them.
-- owner_role: the team that decides whether a document of the type is valid (Step 4). PLACEHOLDER until the document
-- catalogue (open item Q3, Connor) says: the five of the full intake set are owned here, the rest by nobody.
-- Which documents credit requires for which case is not supplied; the rule credit_submission_complete says so.

INSERT INTO config.document_type (created_by, updated_by, type_key, name, owner_role)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'w_9', 'W-9', 'credit.specialist'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'bank_statement', 'Bank statement', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'credit_application', 'Credit application', 'credit.specialist'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'state_license_copy', 'State license copy', 'mdm.specialist'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'dea_registration_copy', 'DEA registration copy', 'gpo.specialist'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'tddd_license', 'TDDD license', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'tddd_exemption', 'TDDD exemption', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'attestation_letter', 'Attestation letter', 'technology.specialist'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'manufacturer_response', 'Manufacturer response', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'declaration_form', 'Manufacturer declaration form', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'profit_and_loss', 'Profit and loss statement', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'insurance_certificate', 'Insurance certificate', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ar_aging', 'Accounts receivable aging', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'voided_check', 'Voided check', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ach_form', 'ACH authorisation form', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'personal_guarantee', 'Security interest / personal guarantee (optional)', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'gpo_enrollment_form', 'GPO enrollment form', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'declaration_merck', 'Manufacturer declaration: Merck', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'declaration_pfizer', 'Manufacturer declaration: Pfizer', NULL)
ON CONFLICT (type_key) DO UPDATE SET
  name = EXCLUDED.name,
  owner_role = EXCLUDED.owner_role,
  updated_by = EXCLUDED.updated_by;
