-- Time as an event (designdocs/wf/SLA_Timers_Proposal.html). Safe to run again. Draft version only.
-- DRAFT: every duration is a first guess to make it testable, as the other McKesson-pending values are. McKesson has to say which
-- steps have a reminder or an expiry, and the durations (proposal, section 6).
--
-- Nothing in the engine fires on a timer. A step asks for an event to arrive later (the action schedule_event); when it arrives it is an
-- ordinary event, and the on_event actions of the steps that watch for it respond. So a reminder and an expiry are three kinds of
-- configuration: an event definition, a schedule_event action, and the action that responds to the event.
--
-- The invitation flow, on S05 Customer access (the customer has been invited and must sign in):
--   1. the invitation is sent (okta.invitation.sent)  ->  schedule workflow.timer.s05_invitation.reminder_due for 48 hours later
--   2. workflow.timer.s05_invitation.reminder_due arrives        ->  a reminder task for the onboarding specialist, and
--                                                          schedule workflow.timer.s05_invitation.expiry_due for 72 hours later
--   3. workflow.timer.s05_invitation.expiry_due arrives          ->  an invitation-expiry task for the onboarding specialist
-- If the customer signs in first, S05 is done, and the events that arrive later find no action to run: nothing has to be cancelled.
-- The 72 hours count from the reminder event arriving (the moment the reminder task is made), not from the invitation.
--
-- The SLA clocks schedule their own warning and breach events (workflow.sla.<clock>.warning and .breach). No step responds to them yet.
-- Not here yet: reminders on the customer signing tasks (S06, S13), on the tasks of the internal queues (a queue has no target time in
-- the schema), and the signature expiry of S13.

INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.timer.s05_invitation.reminder_due', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The reminder of SLA rule invitation on step S05 is due. Scheduled by the step; arrives like any other event.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.timer.s05_invitation.expiry_due', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The expiry of SLA rule invitation on step S05 is due. Scheduled by the step; arrives like any other event.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.sla.onboarding_time.warning', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The onboarding_time clock reached its warning point. Scheduled when the clock starts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.sla.onboarding_time.breach', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The onboarding_time clock reached its target. Scheduled when the clock starts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.sla.credit_time.warning', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The credit_time clock reached its warning point. Scheduled when the clock starts.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'workflow.sla.credit_time.breach', 'workflow', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The credit_time clock reached its target. Scheduled when the clock starts.')
ON CONFLICT (event_type) DO UPDATE SET
  source_system = EXCLUDED.source_system,
  topic = EXCLUDED.topic,
  correlation_path = EXCLUDED.correlation_path,
  status_path = EXCLUDED.status_path,
  statuses = EXCLUDED.statuses,
  description = EXCLUDED.description,
  updated_by = EXCLUDED.updated_by;

WITH v AS (
  SELECT wv.uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
),
x AS (
  SELECT s.uid AS step_uid, a.position, a.fires_when, a.action_type, q.uid AS queue_uid, a.params
  FROM v
  JOIN config.workflow_step s ON s.workflow_version_uid = v.uid
  JOIN (VALUES
    ('customer_access', 1, 'on_event', 'schedule_event', NULL,
     '{"event": "workflow.timer.s05_invitation.reminder_due", "after": "48 hours", "when": {"event_seen": "okta.invitation.sent"}, "rule": "invitation", "part": "reminder_schedule"}'),
    ('customer_access', 2, 'on_event', 'create_task', 'onboarding_specialist',
     '{"title": "Remind the customer to sign in: the invitation was sent 48 hours ago", "when": {"event_seen": "workflow.timer.s05_invitation.reminder_due"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "rule": "invitation", "part": "reminder_response", "while_held": "skip"}'),
    ('customer_access', 3, 'on_event', 'schedule_event', NULL,
     '{"event": "workflow.timer.s05_invitation.expiry_due", "after": "72 hours", "when": {"event_seen": "workflow.timer.s05_invitation.reminder_due"}, "rule": "invitation", "part": "expiry_schedule"}'),
    ('customer_access', 4, 'on_event', 'create_task', 'onboarding_specialist',
     '{"title": "The invitation has expired: decide what to do", "when": {"event_seen": "workflow.timer.s05_invitation.expiry_due"}, "context": {"Customer": {"case": "tenant_name"}, "Opportunity": {"case": "opportunity_id"}}, "rule": "invitation", "part": "expiry_response", "while_held": "run"}')
  ) AS a(step_key, position, fires_when, action_type, queue_key, params)
    ON a.step_key = s.step_key
  LEFT JOIN config.queue q ON q.queue_key = a.queue_key
),
upd AS (
  UPDATE config.workflow_step_action t
  SET fires_when = x.fires_when, action_type = x.action_type, queue_uid = x.queue_uid, params = x.params::jsonb,
      updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
  FROM x
  WHERE t.workflow_step_uid = x.step_uid AND t.position = x.position
  RETURNING t.uid
)
INSERT INTO config.workflow_step_action
  (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, queue_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', x.step_uid, x.position, x.fires_when, x.action_type, x.queue_uid, x.params::jsonb
FROM x
WHERE NOT EXISTS (
  SELECT 1 FROM config.workflow_step_action t WHERE t.workflow_step_uid = x.step_uid AND t.position = x.position
);
