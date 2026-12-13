-- The named settings the timers and the controller read. Safe to run again (existing rows are updated).
-- Scope provider: they belong to the Provider Solutions workflow. Every value is a first guess from the design discussion and
-- has to be confirmed. value_text holds the value as text; unit says what it is.

INSERT INTO config.config_parameter (created_by, updated_by, param_key, config_scope, value_text, unit)
VALUES
  -- S06: the first customer reminder, after this long with no activity (E32). From the design discussion, not confirmed.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'reminder_first_gap', 'provider', '14', 'days'),
  -- S06: the second reminder (E32). Not confirmed.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'reminder_second_gap', 'provider', '21', 'days'),
  -- An SLA warning point (E33) comes due at this share of the target.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'sla_warning_percent', 'provider', '80', 'percent'),
  -- A signed declaration is warned about this many days before its 30-day limit (E34).
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'declaration_expiry_warning', 'provider', '3', 'days'),
  -- HIBCC takes two to three weeks to issue a HIN (E12), so the hold for HIBCC is expected to last this long.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hin_expected_lead_time', 'provider', '21', 'days'),
  -- A pending third party, such as HIBCC, is checked again after this long without an answer (E35).
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'third_party_recheck_gap', 'provider', '3', 'days'),
  -- The daily sweep (E36) looks at every open onboarding at this time, in the calendar time zone.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'daily_sweep_time', 'provider', '02:00', 'time'),
  -- The action executor marks an outbox action dead letter after this many failed sends, and tells the controller. Read when a send fails, so a change applies without a restart.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'outbox_max_attempts', 'provider', '5', 'attempts'),
  -- A failed send is tried again after this long, doubling with each failure (30, 60, 120 ... up to an hour).
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'outbox_retry_base_seconds', 'provider', '30', 'seconds'),
  -- The worker marks an inbox event failed after this many failed evaluations. Read by the consumer when an event fails, so a change applies without a restart.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'inbox_max_attempts', 'provider', '5', 'attempts')
ON CONFLICT (param_key, config_scope) DO UPDATE SET
  value_text = EXCLUDED.value_text,
  unit = EXCLUDED.unit,
  updated_by = EXCLUDED.updated_by;
