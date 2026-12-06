-- The SLA data: two clocks, their milestones and targets, and the steps that mark them. Safe to run again.
-- DRAFT: the design names onboarding_time (10 business days for provider) and four step events (S01 done starts it, S16 done
-- stops it, S10 done starts credit_time, S11 done stops it). The twelve clock events are not given, so these are the four
-- the design names. McKesson has to confirm the clocks, the milestones and the targets.
--   * Targets: onboarding_time 10 days, credit_time 2 days (a guess), both counted in business hours on the mckesson_business
--     calendar. warn_after is 80 percent (the sla_warning_percent parameter). "10 days" is read as 10 business days.
--     In a business calendar a day is a working day and an hour is a working hour (wf_engine/clock.py), so the credit warning is
--     "1 day 5 hours" (about 80 percent of 2 working days of 9 hours), not "1 day 16 hours".
--   * A target that a workflow version has pinned cannot be changed: to change one, add a new target row. So the targets are
--     created once here, and never updated.

INSERT INTO config.sla_clock (created_by, updated_by, clock_key, name, description)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboarding_time', 'Onboarding time', 'From the onboarding starting to the account being unblocked.'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'credit_time', 'Credit time', 'From the credit package being sent to the credit decision.')
ON CONFLICT (clock_key) DO UPDATE SET
  name = EXCLUDED.name,
  description = EXCLUDED.description,
  updated_by = EXCLUDED.updated_by;

INSERT INTO config.sla_milestone (created_by, updated_by, milestone_key, clock_uid, name)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', m.milestone_key, c.uid, m.name
FROM (VALUES
  ('onboarding_started', 'onboarding_time', 'Onboarding started'),
  ('account_unlocked', 'onboarding_time', 'Account unblocked'),
  ('credit_package_sent', 'credit_time', 'Credit package sent'),
  ('credit_decided', 'credit_time', 'Credit decided')
) AS m(milestone_key, clock_key, name)
JOIN config.sla_clock c ON c.clock_key = m.clock_key
ON CONFLICT (milestone_key) DO UPDATE SET
  clock_uid = EXCLUDED.clock_uid,
  name = EXCLUDED.name,
  updated_by = EXCLUDED.updated_by;

INSERT INTO config.sla_target
  (created_by, updated_by, clock_uid, config_scope, customer_type_uid, target_duration, warn_after, business_hours, calendar_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', c.uid, 'provider', NULL, t.target::interval, t.warn::interval, true, cal.uid
FROM (VALUES
  ('onboarding_time', '10 days', '8 days'),
  ('credit_time', '2 days', '1 day 5 hours')
) AS t(clock_key, target, warn)
JOIN config.sla_clock c ON c.clock_key = t.clock_key
CROSS JOIN config.calendar cal
WHERE cal.calendar_key = 'mckesson_business'
  AND NOT EXISTS (
    SELECT 1 FROM config.sla_target x
    WHERE x.clock_uid = c.uid AND x.config_scope = 'provider' AND x.customer_type_uid IS NULL
  );

-- the steps that mark a clock event
WITH v AS (
  SELECT wv.uid, wv.workflow_uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
)
INSERT INTO config.workflow_step_clock_event (created_by, updated_by, workflow_step_uid, fires_when, sla_milestone_uid, effect)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, e.fires_when, m.uid, e.effect
FROM v
JOIN (VALUES
  ('onboarding_started', 'on_done', 'onboarding_started', 'start'),
  ('account_unblocked', 'on_done', 'account_unlocked', 'stop'),
  ('credit_package', 'on_done', 'credit_package_sent', 'start'),
  ('credit_decision', 'on_done', 'credit_decided', 'stop')
) AS e(step_key, fires_when, milestone_key, effect) ON TRUE
JOIN config.workflow_step s ON s.workflow_version_uid = v.uid AND s.step_key = e.step_key
JOIN config.sla_milestone m ON m.milestone_key = e.milestone_key
ON CONFLICT (workflow_step_uid, fires_when, sla_milestone_uid) DO UPDATE SET
  effect = EXCLUDED.effect,
  updated_by = EXCLUDED.updated_by;
