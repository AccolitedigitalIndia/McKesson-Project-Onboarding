-- S21 is now "Contact approval & Invitation": it is done only when the contact is approved AND the invitation to sign in has been sent.
-- Safe to run again. Runs BEFORE 072_child_workflow.sql, so the child workflow (a copy of this draft) has it too.
--
--   * The invitation (the action invite_user) used to fire when S21 was done, which was when the contact was approved, and nothing
--     waited for it. Now it fires as soon as the contact is approved (an on_event action: its condition is the fact contact_approved),
--     and S21 stays open until the invitation has flowed back to the system as the event okta.invitation.sent.
--   * Who raises that event: the invitation service, once it has invited the contact through Okta (TODO(invitation): not connected).
--     In the meantime the worker raises it itself: in manual mode (WORKER_ADAPTERS=manual) completing the yellow task "Invitation: send
--     the sign-in invitation to the primary contact" raises it, in any other mode the mock sender raises it as it "sends".
--   * 060_steps.sql and 066_actions.sql make S21 and its two actions first; this script changes them.

INSERT INTO config.event_definition
  (created_by, updated_by, event_type, source_system, topic, correlation_path, status_path, statuses, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'okta.invitation.sent', 'okta', NULL, '$.onboarding_id', NULL, NULL::text[],
   'The invitation to sign in was sent to the primary contact (S21 Contact approval & Invitation). From the invitation service; until it is connected the worker raises it (a person completing the invitation task, or the mock).')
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
)
INSERT INTO config.fact_definition
  (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, 'invitation_sent', 'The invitation was sent', 'onboarding',
       '{"event_seen": "okta.invitation.sent"}'::jsonb, NULL,
       'The invitation to sign in has been sent to the primary contact: the event okta.invitation.sent arrived.'
FROM v
ON CONFLICT (workflow_version_uid, fact_key) DO UPDATE SET
  label = EXCLUDED.label,
  scope = EXCLUDED.scope,
  expression = EXCLUDED.expression,
  rule_uid = EXCLUDED.rule_uid,
  description = EXCLUDED.description,
  updated_by = EXCLUDED.updated_by;

-- the step: its name and its done condition (its description is in 071_step_descriptions.sql)
UPDATE config.workflow_step s
SET name = 'Contact approval & Invitation',
    done_when = '{"all": [{"fact": "contact_approved"}, {"fact": "invitation_sent"}]}'::jsonb,
    updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM config.workflow_version wv, config.workflow w
WHERE s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_solutions' AND wv.version_no = 1 AND s.code = 'S21';

-- the invitation fires when the contact is approved, not when the step is done
UPDATE config.workflow_step_action a
SET fires_when = 'on_event',
    params = '{"when": {"fact": "contact_approved"}}'::jsonb,
    updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM config.workflow_step s, config.workflow_version wv, config.workflow w
WHERE a.workflow_step_uid = s.uid AND s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_solutions' AND wv.version_no = 1 AND s.code = 'S21' AND a.action_type = 'invite_user';
