-- The business calendar the queues and the SLA targets use. Safe to run again (existing rows are updated).
-- Monday to Friday, 08:00 to 17:00, Eastern time, with the US holidays of 2026 and one half day. A fixed calendar for tests: the
-- real hours and holidays are McKesson's to give. weekday 1 is Monday.

INSERT INTO config.calendar (created_by, updated_by, calendar_key, time_zone)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'mckesson_business', 'America/New_York')
ON CONFLICT (calendar_key) DO UPDATE SET
  time_zone = EXCLUDED.time_zone,
  updated_by = EXCLUDED.updated_by;

INSERT INTO config.calendar_working_period (created_by, updated_by, calendar_uid, weekday, opens, closes)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', c.uid, w.weekday, '08:00'::time, '17:00'::time
FROM config.calendar c
CROSS JOIN (VALUES (1), (2), (3), (4), (5)) AS w(weekday)
WHERE c.calendar_key = 'mckesson_business'
ON CONFLICT (calendar_uid, weekday, opens) DO UPDATE SET
  closes = EXCLUDED.closes,
  updated_by = EXCLUDED.updated_by;

INSERT INTO config.calendar_holiday (created_by, updated_by, calendar_uid, holiday_date, opens, closes, name)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', c.uid, h.holiday_date::date, h.opens::time, h.closes::time, h.name
FROM config.calendar c
CROSS JOIN (VALUES
  ('2026-01-01', 'New Year''s Day', NULL, NULL),
  ('2026-05-25', 'Memorial Day', NULL, NULL),
  ('2026-07-03', 'Independence Day (observed)', NULL, NULL),
  ('2026-09-07', 'Labor Day', NULL, NULL),
  ('2026-11-26', 'Thanksgiving', NULL, NULL),
  ('2026-11-27', 'Day after Thanksgiving', '08:00', '12:00'),
  ('2026-12-25', 'Christmas Day', NULL, NULL),
  ('2027-01-01', 'New Year''s Day', NULL, NULL)
) AS h(holiday_date, name, opens, closes)
WHERE c.calendar_key = 'mckesson_business'
ON CONFLICT (calendar_uid, holiday_date) DO UPDATE SET
  opens = EXCLUDED.opens,
  closes = EXCLUDED.closes,
  name = EXCLUDED.name,
  updated_by = EXCLUDED.updated_by;
