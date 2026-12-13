-- The reasons for a hold or a cancel, and the exception types steps raise. Safe to run again (existing rows are updated).
--   * reason codes: scope hold (an onboarding put on hold, E28) or cancel (E30). awaiting_hibcc is named in the design.
--   * exception types: what the walkthrough raises to a person: S02 mismatch, S07 and S08 failed checks, a declined form,
--     a bounced invitation, an outside call that fails after retries, a master data rejection. The exception list is not confirmed.
-- Severities are first guesses. No customer message template yet.

INSERT INTO config.reason_code (created_by, updated_by, code_key, scope, name)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'awaiting_customer', 'hold', 'Waiting for the customer'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'awaiting_hibcc', 'hold', 'Waiting for HIBCC to issue the HIN'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'awaiting_manufacturer', 'hold', 'Waiting for a manufacturer'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'awaiting_credit_information', 'hold', 'Waiting for more credit information'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'chose_other_vendor', 'cancel', 'The customer chose another vendor'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'duplicate_request', 'cancel', 'A duplicate of another onboarding'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'customer_unresponsive', 'cancel', 'The customer did not respond'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'not_eligible', 'cancel', 'The customer is not eligible'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'rejected', 'cancel', 'The case was rejected'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'expired', 'cancel', 'The case expired'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'credit_declined', 'cancel', 'Credit was declined'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'document_limit_reached', 'cancel', 'The limit of document resends was reached'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'terminated_by_person', 'cancel', 'Terminated by a person')
ON CONFLICT (scope, code_key) DO UPDATE SET
  name = EXCLUDED.name,
  updated_by = EXCLUDED.updated_by;

INSERT INTO config.exception_type (created_by, updated_by, type_key, name, default_severity, requires_note)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'lookup_mismatch', 'A lookup does not match what Sales entered', 'medium', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'value_discrepancy', 'A value failed its check', 'medium', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'document_check_failed', 'A document failed the scan or the AI check', 'medium', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'form_declined', 'A form was declined or voided', 'medium', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'invitation_bounced', 'The invitation to the primary contact bounced', 'high', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'outside_call_failed', 'A call to an outside system failed after retries', 'high', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'master_data_rejected', 'Master data rejected the account setup', 'high', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hibcc_unavailable', 'HIBCC cannot be reached for a HIN request', 'medium', false)
ON CONFLICT (type_key) DO UPDATE SET
  name = EXCLUDED.name,
  default_severity = EXCLUDED.default_severity,
  requires_note = EXCLUDED.requires_note,
  updated_by = EXCLUDED.updated_by;
