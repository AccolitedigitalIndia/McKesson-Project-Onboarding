-- The customer types: the five customer archetypes of the application, which are also the values of the `archetype` fact of the
-- Rules Editor POC catalog. Safe to run again (an existing type is updated).
-- The pilot customer is an "infusion services" customer in the design; how that relates to these five is an open question, so it
-- is not added here.

INSERT INTO config.customer_type (created_by, updated_by, customer_type_key, name)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'healthcare_network', 'Healthcare network'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'gpo', 'GPO'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'independent_pharmacy', 'Independent pharmacy'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ltc_facility', 'LTC facility'),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'other', 'Other')
ON CONFLICT (customer_type_key) DO UPDATE SET
  name = EXCLUDED.name,
  updated_by = EXCLUDED.updated_by;
