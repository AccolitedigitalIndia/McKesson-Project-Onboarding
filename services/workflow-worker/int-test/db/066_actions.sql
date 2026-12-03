-- What each step does when it starts or finishes: create a task in a queue, call an outside system, or send a notice.
-- Safe to run again: an action is found by its step and position, then updated (or created).
-- Not here, on purpose:
--   * S01 and S14 have no action: nothing for OnBoard to do.
--   * S16 and S20 each have one STAND-IN task: Salesforce lifting the block (E17) and the first order (E27) come from outside
--     systems that are not connected. Approving the task raises the event the system would send (TODO(integration)).
--   * Tasks that exist only when a check fails (S07, S08), and the notice of a lookup mismatch (S02), are exceptions raised by the
--     step, not actions of the step. They come with the exception types.
--   * S03's "the invitation is triggered" is S05 starting on the launch, so it is S05's Okta call, not a notice of S03.
--   * D&B lookup, until it is contracted.
--   * The PS shell account process (MVP release 1): S04 is the request for a SHELL account (task "Create the shell account", with the
--     identity and address, plus the mock call salesforce.request_account_number) and S15 is the FINISHED request (task "Complete the
--     account setup", plus the mock call salesforce.complete_account). Both tasks stand for MDM's work item; approving the S04 task
--     returns the account number (E-event number_returned). Every customer gets a shell account (the rule shell_account_eligible is not
--     used), and a child site makes its own two requests. TODO(mdm): the real requests and what they carry are not settled.
--   * S06's "Sign the credit application" task is a STAND-IN for the customer signing in DocuSign: nothing sends the credit
--     application for signature yet. Approving it raises E09, which marks the document signed (TODO(docusign)).
--   * S13's "Sign the manufacturer declaration form" (E09) and "Record the manufacturer response" (E14, accepted) tasks are
--     STAND-INS for the customer signing in DocuSign and for the manufacturer answering. Nothing sends the form or reads the answer
--     yet (TODO(docusign), TODO(integration)). A rejected response and the 30-day expiry are not handled.
-- params.only_if: a condition over facts (the same format as a dependency). The notice is sent only if it is true. S11 sends the
-- approval to the customer and the denial to Sales. This is a proposal: the action table has no condition column of its own.

WITH v AS (
  SELECT wv.uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
),
x AS (
  SELECT s.uid AS step_uid, a.position, a.fires_when, a.action_type, q.uid AS queue_uid, o.uid AS operation_uid,
         t.uid AS template_uid, au.uid AS audience_uid, a.params
  FROM v
  JOIN config.workflow_step s ON s.workflow_version_uid = v.uid
  JOIN (VALUES
    ('external_data_augmentation', 1, 'on_start', 'call_adapter', NULL, 'lexisnexis', 'lookup', NULL, NULL, '{"inputs": {"legal_name": {"field": "legal_name"}, "address": {"field": "address"}}}'),
    ('external_data_augmentation', 2, 'on_start', 'call_adapter', NULL, 'hibcc', 'lookup', NULL, NULL, '{"inputs": {"legal_name": {"field": "legal_name"}, "address": {"field": "address"}}}'),
    ('external_data_augmentation', 3, 'on_start', 'call_adapter', NULL, 'npi', 'lookup', NULL, NULL, '{"inputs": {"npi": {"identifier": "npi"}}}'),
    ('onboarding_launch', 1, 'on_start', 'create_task', 'sales_ops', NULL, NULL, NULL, NULL, '{"title": "Launch the onboarding", "on_complete": {"event": "command_center.launch.confirmed"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}}'),
    ('contact_approval', 1, 'on_start', 'create_task', 'sales_ops', NULL, NULL, NULL, NULL, '{"title": "Approve the primary contact", "on_complete": {"event": "command_center.contact.decided"}, "context": {"Contact email": {"field": "primary_contact_email"}, "Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}, "Customer type": {"case": "customer_type"}}}'),
    ('contact_approval', 2, 'on_done', 'invite_user', NULL, NULL, NULL, NULL, NULL, '{}'),
    ('account_number_request', 1, 'on_start', 'call_adapter', NULL, 'salesforce', 'request_account_number', NULL, NULL, '{}'),
    ('account_number_request', 2, 'on_start', 'create_task', 'master_data', NULL, NULL, NULL, NULL, '{"title": "Create the shell account and record the SAP account number", "on_complete": {"event": "salesforce.account.number_returned"}, "context": {"Legal name": {"field": "legal_name"}, "Address": {"field": "address"}, "Customer type": {"case": "customer_type"}, "Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}}'),
    ('customer_intake', 1, 'on_start', 'send_notice', NULL, NULL, NULL, 'outstanding_items', 'customer', '{}'),
    ('customer_intake', 2, 'on_start', 'create_task', 'customer_documents', NULL, NULL, NULL, NULL, '{"title": "Sign the credit application", "on_complete": {"event": "docusign.envelope.completed", "data": {"document_type": "credit_application"}}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}}'),
    ('value_validation', 1, 'on_start', 'call_adapter', NULL, 'value_sources', 'check_value', NULL, NULL, '{"fields": ["dea_number", "license_state", "license_type"]}'),
    ('document_validation', 1, 'on_start', 'call_adapter', NULL, 'document_ai', 'validate_document', NULL, NULL, '{}'),
    ('hin', 1, 'on_start', 'call_adapter', NULL, 'hibcc', 'request_hin', NULL, NULL, '{"inputs": {"legal_name": {"field": "legal_name"}, "address": {"field": "address"}}}'),
    ('hin', 2, 'on_start', 'create_task', 'onboarding_specialist', NULL, NULL, NULL, NULL, '{"title": "Record the HIN HIBCC issued", "on_complete": {"event": "hibcc.hin.issued"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}}'),
    ('hin', 3, 'on_start', 'send_notice', NULL, NULL, NULL, 'hin_call_expected', 'customer', '{}'),
    ('credit_package', 1, 'on_start', 'create_credit_application', NULL, NULL, NULL, NULL, NULL, '{}'),
    ('credit_package', 2, 'on_start', 'send_credit_package', NULL, NULL, NULL, NULL, NULL, '{}'),
    ('credit_package', 3, 'on_start', 'create_task', 'credit', NULL, NULL, NULL, NULL, '{}'),
    ('credit_package', 4, 'on_start', 'create_task', 'getpaid', NULL, NULL, NULL, NULL, '{"title": "Submit the credit application to GetPaid"}'),
    ('credit_package', 5, 'on_done', 'send_notice', NULL, NULL, NULL, 'credit_package_ready', 'assigned_credit_person', '{}'),
    ('credit_decision', 1, 'on_start', 'create_task', 'credit', NULL, NULL, NULL, NULL, '{"title": "Record the credit decision", "on_complete": {"event": "salesforce.credit.decided"}}'),
    ('credit_decision', 2, 'on_done', 'send_notice', NULL, NULL, NULL, 'credit_approved_customer', 'customer', '{"only_if": {"fact": "credit_approved"}}'),
    ('credit_decision', 3, 'on_done', 'send_notice', NULL, NULL, NULL, 'credit_denied_sales', 'sales', '{"only_if": {"not": {"fact": "credit_approved"}}}'),
    ('gpo_enrollment', 1, 'on_start', 'call_adapter', NULL, 'docusign', 'send_prefilled_form', NULL, NULL, '{}'),
    ('gpo_enrollment', 2, 'on_start', 'create_task', 'gpo_enrollment_team', NULL, NULL, NULL, NULL, '{"title": "Enter the GPO enrollment", "on_complete": {"event": "command_center.gpo_enrollment.returned"}}'),
    ('gpo_enrollment', 3, 'on_done', 'send_notice', NULL, NULL, NULL, 'gpo_enrolled', 'customer', '{}'),
    ('manufacturer_declarations', 1, 'on_start', 'call_adapter', NULL, 'docusign', 'send_declarations', NULL, NULL, '{}'),
    ('manufacturer_declarations', 2, 'on_start', 'create_task', 'gpo_team', NULL, NULL, NULL, NULL, '{"title": "Send the declaration to the manufacturer", "on_complete": {"event": "command_center.declaration.sent"}}'),
    ('manufacturer_declarations', 3, 'on_done', 'send_notice', NULL, NULL, NULL, 'declaration_response_received', 'customer', '{}'),
    ('manufacturer_declarations', 4, 'on_start', 'create_task', 'customer_documents', NULL, NULL, NULL, NULL, '{"title": "Sign the manufacturer declaration form", "on_complete": {"event": "docusign.envelope.completed", "data": {"document_type": "declaration_form"}}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}}'),
    ('manufacturer_declarations', 5, 'on_start', 'create_task', 'gpo_team', NULL, NULL, NULL, NULL, '{"title": "Record the manufacturer response", "on_complete": {"event": "manufacturer.declaration.responded", "status": "accepted"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}}'),
    ('account_setup_completion', 1, 'on_start', 'create_task', 'master_data', NULL, NULL, NULL, NULL, '{"title": "Complete the account setup (finished request)", "context": {"Account number": {"field": "sap_account_number"}, "Pricing approved": {"field": "pricing_approved"}, "HIN": {"identifier": "hin"}, "Customer type": {"case": "customer_type"}, "Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}}'),
    ('account_setup_completion', 2, 'on_done', 'send_notice', NULL, NULL, NULL, 'account_setup_ready', 'assigned_master_data_person', '{}'),
    ('account_setup_completion', 3, 'on_start', 'call_adapter', NULL, 'salesforce', 'complete_account', NULL, NULL, '{}'),
    ('account_unblocked', 1, 'on_start', 'create_task', 'master_data', NULL, NULL, NULL, NULL, '{"title": "Confirm the account is unblocked", "on_complete": {"event": "salesforce.account.unblocked"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}}'),
    ('customer_center_setup', 1, 'on_start', 'create_task', 'customer_center_team', NULL, NULL, NULL, NULL, '{"title": "Set up Customer Center", "on_complete": {"event": "command_center.customer_center.activated"}}'),
    ('technology_services_setup', 1, 'on_start', 'create_task', 'technology_services_team', NULL, NULL, NULL, NULL, '{"title": "Set up the technology services", "on_complete": {"event": "command_center.tech_setup.done"}}'),
    ('test_order', 1, 'on_start', 'create_task', 'onboarding_specialist', NULL, NULL, NULL, NULL, '{"title": "Place the test order", "on_complete": {"event": "command_center.test_order.placed"}}'),
    ('test_order', 2, 'on_done', 'send_notice', NULL, NULL, NULL, 'customer_ready', 'account_manager', '{}'),
    ('first_order', 1, 'on_start', 'create_task', 'onboarding_specialist', NULL, NULL, NULL, NULL, '{"title": "Confirm the first order was placed", "on_complete": {"event": "customer.first_order_placed"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}}')
  ) AS a(step_key, position, fires_when, action_type, queue_key, adapter_key, operation_key, template_key, audience_key, params)
    ON a.step_key = s.step_key
  LEFT JOIN config.queue q ON q.queue_key = a.queue_key
  LEFT JOIN config.adapter ad ON ad.adapter_key = a.adapter_key
  LEFT JOIN config.adapter_operation o ON o.adapter_uid = ad.uid AND o.operation_key = a.operation_key
  LEFT JOIN config.notification_template t ON t.template_key = a.template_key
  LEFT JOIN config.notification_audience au ON au.audience_key = a.audience_key
),
upd AS (
  UPDATE config.workflow_step_action t
  SET fires_when = x.fires_when, action_type = x.action_type, queue_uid = x.queue_uid, adapter_operation_uid = x.operation_uid,
      notification_template_uid = x.template_uid, notification_audience_uid = x.audience_uid, params = x.params::jsonb,
      updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
  FROM x
  WHERE t.workflow_step_uid = x.step_uid AND t.position = x.position
  RETURNING t.uid
)
INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, queue_uid, adapter_operation_uid,
   notification_template_uid, notification_audience_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', x.step_uid, x.position, x.fires_when, x.action_type, x.queue_uid, x.operation_uid,
       x.template_uid, x.audience_uid, x.params::jsonb
FROM x
WHERE NOT EXISTS (
  SELECT 1 FROM config.workflow_step_action t WHERE t.workflow_step_uid = x.step_uid AND t.position = x.position
);
