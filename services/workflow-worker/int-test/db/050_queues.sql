-- The queues the step tasks go to. Safe to run again (an existing queue is updated).
-- A queue is the work list of a team. roles is who may take work from it: here the role key is the queue key, a placeholder until
-- the role names of the application are fixed. All use the mckesson_business calendar (046_calendars.sql). No escalation yet.

INSERT INTO config.queue (created_by, updated_by, queue_key, name, roles, calendar_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.queue_key, v.name, v.roles, c.uid
FROM (VALUES
  ('sales_ops', 'Sales Ops', ARRAY['sales_ops']),
  ('master_data', 'Master data', ARRAY['master_data']),
  ('onboarding_specialist', 'Onboarding specialists', ARRAY['onboarding_specialist']),
  ('credit', 'Credit', ARRAY['credit']),
  ('getpaid', 'GetPaid', ARRAY['credit']),
  ('gpo_enrollment_team', 'GPO enrollment team', ARRAY['gpo_enrollment_team']),
  ('gpo_team', 'GPO team', ARRAY['gpo_team']),
  ('customer_center_team', 'Customer Center team', ARRAY['customer_center_team']),
  ('technology_services_team', 'Technology services team', ARRAY['technology_services_team']),
  ('customer_documents', 'Customer documents', ARRAY['customer_documents']),
  ('document_review', 'Document review', ARRAY['document_review'])
) AS v(queue_key, name, roles)
CROSS JOIN config.calendar c
WHERE c.calendar_key = 'mckesson_business'
ON CONFLICT (queue_key) DO UPDATE SET
  name = EXCLUDED.name,
  roles = EXCLUDED.roles,
  calendar_uid = EXCLUDED.calendar_uid,
  updated_by = EXCLUDED.updated_by;
