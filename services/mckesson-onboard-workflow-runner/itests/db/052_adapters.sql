-- The adapters (outside systems) the steps call, and their operations. Safe to run again (existing rows are updated).
-- param_schema is a JSON schema for the params of an action. Every operation here takes no required params; the call is about
-- the onboarding the action belongs to. idempotent is true where calling twice does no harm (a lookup, a check), false where it
-- creates something (an account request, a user, an envelope). Timeouts are first guesses.

INSERT INTO config.adapter (created_by, updated_by, adapter_key, name, owner_system)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'lexisnexis', 'LexisNexis', 'LexisNexis'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hibcc', 'HIBCC', 'HIBCC'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'npi', 'NPI registry', 'NPPES'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'salesforce', 'Salesforce', 'Salesforce'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'okta', 'Okta', 'Okta'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'value_sources', 'Value source checks', 'OnBoard'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'document_ai', 'Document AI', 'OnBoard'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'docusign', 'DocuSign', 'DocuSign'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'intake', 'Intake form data classifier', 'OnBoard'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'contact_email', 'Contact email check', 'OnBoard'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'technology', 'Technology team (setup information)', 'Technology'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'customer_success', 'Customer Success team (setup and training information)', 'Customer Success')
ON CONFLICT (adapter_key) DO UPDATE SET
  name = EXCLUDED.name,
  owner_system = EXCLUDED.owner_system,
  updated_by = EXCLUDED.updated_by;

INSERT INTO config.adapter_operation
  (created_by, updated_by, adapter_uid, operation_key, param_schema, idempotent, default_timeout)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', a.uid, o.operation_key, o.param_schema::jsonb, o.idempotent, o.default_timeout::interval
FROM (VALUES
  ('lexisnexis', 'lookup', '{"type": "object", "properties": {"legal_name": {"type": "string"}, "address": {"type": "object"}}, "additionalProperties": false, "required": ["address", "legal_name"]}', true, '30 seconds'),
  ('hibcc', 'lookup', '{"type": "object", "properties": {"legal_name": {"type": "string"}, "address": {"type": "object"}}, "additionalProperties": false, "required": ["address", "legal_name"]}', true, '30 seconds'),
  ('hibcc', 'request_hin', '{"type": "object", "properties": {"legal_name": {"type": "string"}, "address": {"type": "object"}}, "additionalProperties": false, "required": ["address", "legal_name"]}', false, '60 seconds'),
  ('npi', 'lookup', '{"type": "object", "properties": {"npi": {"type": "string"}}, "additionalProperties": false, "required": ["npi"]}', true, '30 seconds'),
  ('salesforce', 'request_account_number', '{"type": "object", "properties": {}, "additionalProperties": false}', false, '60 seconds'),
  ('salesforce', 'complete_account', '{"type": "object", "properties": {}, "additionalProperties": false}', false, '60 seconds'),
  ('salesforce', 'unlock_account', '{"type": "object", "properties": {}, "additionalProperties": false}', false, '60 seconds'),
  ('okta', 'create_user_and_invite', '{"type": "object", "properties": {}, "additionalProperties": false}', false, '60 seconds'),
  ('value_sources', 'check_value', '{"type": "object", "properties": {"field_key": {"type": "string"}}, "additionalProperties": false}', true, '30 seconds'),
  ('document_ai', 'validate_document', '{"type": "object", "properties": {"document_type": {"type": "string"}, "version": {"type": "integer"}, "file_name": {"type": "string"}}, "additionalProperties": false}', true, '120 seconds'),
  ('docusign', 'send_prefilled_form', '{"type": "object", "properties": {}, "additionalProperties": false}', false, '60 seconds'),
  ('docusign', 'check_signature', '{"type": "object", "properties": {"document_type": {"type": "string"}}, "additionalProperties": false, "required": ["document_type"]}', true, '60 seconds'),
  ('docusign', 'send_declarations', '{"type": "object", "properties": {"declaration": {"type": "string"}}, "additionalProperties": false}', false, '60 seconds'),
  ('intake', 'classify', '{"type": "object", "properties": {"document_set": {"type": "string"}}, "additionalProperties": false, "required": ["document_set"]}', true, '30 seconds'),
  ('contact_email', 'check', '{"type": "object", "properties": {"email": {"type": "string"}}, "additionalProperties": false, "required": ["email"]}', true, '30 seconds'),
  ('technology', 'send_setup_info', '{"type": "object", "properties": {}, "additionalProperties": false}', false, '60 seconds'),
  ('customer_success', 'send_setup_info', '{"type": "object", "properties": {}, "additionalProperties": false}', false, '60 seconds')
) AS o(adapter_key, operation_key, param_schema, idempotent, default_timeout)
JOIN config.adapter a ON a.adapter_key = o.adapter_key
ON CONFLICT (adapter_uid, operation_key) DO UPDATE SET
  param_schema = EXCLUDED.param_schema,
  idempotent = EXCLUDED.idempotent,
  default_timeout = EXCLUDED.default_timeout,
  updated_by = EXCLUDED.updated_by;
