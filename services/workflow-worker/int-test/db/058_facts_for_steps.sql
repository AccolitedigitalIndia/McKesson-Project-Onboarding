-- 2 fact the steps need and the stage catalog does not have, in version 1. Safe to run again.
-- declaration_form_signed: S13 depends on it, and its expiry rule (30 days) counts from the signed form.

WITH v AS (
  SELECT wv.uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, f.fact_key, f.label, f.scope, f.expression::jsonb, f.description
FROM v
CROSS JOIN (VALUES
  ('declaration_form_signed', 'The declaration form is signed', 'form', '{"document_signed": "declaration_form"}', 'The customer has signed the manufacturer declaration form. S13 counts its age for the expiry rule.'),
  ('contact_approved', 'The primary contact is approved', 'onboarding', '{"decision_is": {"kind": "contact_approval", "outcomes": ["approved"]}}', 'A person in Sales Ops approved the primary contact (S21). The decision is recorded from the event command_center.contact.decided.')
) AS f(fact_key, label, scope, expression, description)
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label,
  scope = EXCLUDED.scope,
  expression = EXCLUDED.expression,
  description = EXCLUDED.description,
  updated_by = EXCLUDED.updated_by;
