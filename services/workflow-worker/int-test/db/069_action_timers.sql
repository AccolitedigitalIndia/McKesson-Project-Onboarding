-- Reminders and expiries on actions (designdocs/wf/SLA_Timers_Proposal.html, section 3). Safe to run again. Draft version only.
-- DRAFT: every duration is a first guess to make the timers testable, as the other McKesson-pending values are. McKesson has to say
-- which actions have an SLA and what the durations are (proposal, section 6).
--
-- What is here: the two tasks the customer has to do, "Sign the credit application" (S06) and "Sign the manufacturer declaration form"
-- (S13).
--   * reminder: the outstanding-items notice to the customer 14 days after the task is made, then 7 days later (day 21), two in all.
--     14 and 21 are the reminder_first_gap and reminder_second_gap parameters; they are written here as intervals because a timer
--     holds an interval, not a parameter name.
--   * expiry: after 30 days a task for the onboarding specialist to decide what to do. Nothing is cancelled.
-- Not here yet: the reminders and escalations of the tasks in the internal queues (a queue has no target time in the schema yet),
-- and the signature expiry of S13 (it needs the signed date, the third source of a timer).

WITH a AS (
  SELECT wa.uid, s.step_key, wa.position
  FROM config.workflow_step_action wa
  JOIN config.workflow_step s ON s.uid = wa.workflow_step_uid
  JOIN config.workflow_version v ON v.uid = s.workflow_version_uid
  JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND v.version_no = 1
    AND (s.step_key, wa.position) IN (('customer_intake', 2), ('manufacturer_declarations', 4))
)
INSERT INTO config.action_timer
  (created_by, updated_by, workflow_step_action_uid, kind, after_interval, repeat_gap, max_repeats, effect, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', a.uid, t.kind, t.after_interval::interval,
       t.repeat_gap::interval, t.max_repeats, t.effect, t.params::jsonb
FROM a
CROSS JOIN (VALUES
  ('reminder', '14 days', '7 days', 2, 'send_notice',
   '{"template": "outstanding_items", "audience": "customer"}'),
  ('expiry', '30 days', NULL, NULL, 'create_review_task',
   '{"queue": "onboarding_specialist", "title": "The customer has not signed after 30 days: decide what to do"}')
) AS t(kind, after_interval, repeat_gap, max_repeats, effect, params)
ON CONFLICT (workflow_step_action_uid, kind) DO UPDATE SET
  after_interval = EXCLUDED.after_interval,
  repeat_gap = EXCLUDED.repeat_gap,
  max_repeats = EXCLUDED.max_repeats,
  effect = EXCLUDED.effect,
  params = EXCLUDED.params,
  updated_by = EXCLUDED.updated_by;
