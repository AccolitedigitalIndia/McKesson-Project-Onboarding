-- The notification templates and audiences the step notices use. Safe to run again (existing rows are updated).
-- Templates are English, with {{placeholders}} and no personal data. The wording is a first draft for the business to replace.
-- An audience says who receives a notice: a role, the customer's contact, or the owner of the task the step created.

INSERT INTO config.notification_audience (created_by, updated_by, audience_key, audience_kind, role_key)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'customer', 'customer_contact', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'sales', 'role', 'sales'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'account_manager', 'role', 'account_manager'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'assigned_credit_person', 'task_owner', NULL),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'assigned_master_data_person', 'task_owner', NULL)
ON CONFLICT (audience_key) DO UPDATE SET
  audience_kind = EXCLUDED.audience_kind,
  role_key = EXCLUDED.role_key,
  updated_by = EXCLUDED.updated_by;

INSERT INTO config.notification_template (created_by, updated_by, template_key, channel, language, subject, body)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'outstanding_items', 'in_app', 'en', 'What is still needed', 'These items are still needed for onboarding {{onboarding_ref}}: {{outstanding_items}}.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hin_call_expected', 'email', 'en', 'HIBCC will call you', 'HIBCC will contact you to issue your Health Industry Number for onboarding {{onboarding_ref}}.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'credit_package_ready', 'email', 'en', 'Credit package ready', 'The credit package for onboarding {{onboarding_ref}} is in the credit queue.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'credit_approved_customer', 'email', 'en', 'Your credit is approved', 'Credit for onboarding {{onboarding_ref}} is approved.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'credit_denied_sales', 'email', 'en', 'Credit denied', 'Credit for onboarding {{onboarding_ref}} was denied. Reason code: {{reason_code}}.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'gpo_enrolled', 'email', 'en', 'You are enrolled with your GPO', 'GPO enrollment for onboarding {{onboarding_ref}} is complete.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'declaration_response_received', 'email', 'en', 'Manufacturer response received', 'A manufacturer responded to a declaration for onboarding {{onboarding_ref}}.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'account_setup_ready', 'email', 'en', 'Account setup ready', 'The account setup for onboarding {{onboarding_ref}} is in the master data queue.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'customer_ready', 'email', 'en', 'Customer ready for first order', 'The test order for onboarding {{onboarding_ref}} is done. The customer is ready.')
ON CONFLICT (template_key, channel, language) DO UPDATE SET
  subject = EXCLUDED.subject,
  body = EXCLUDED.body,
  updated_by = EXCLUDED.updated_by;
