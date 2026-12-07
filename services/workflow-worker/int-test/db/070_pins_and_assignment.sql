-- What version 1 pins, and which customer types get this workflow. Safe to run again.
--   * workflow_version_rule: for every rule, the latest approved rule version (version 2 of the 9 stage-catalog rules, version 1 of the rest).
--   * workflow_version_sla_target: the two provider targets from 068.
--   * workflow_for_customer_type: the Provider Solutions workflow is the default for scope provider (no customer type), valid
--     from now, approved by the dev approver. Created once.
-- These can change while the version is a draft, in review or approved. Once it is published they are fixed.

WITH v AS (
  SELECT wv.uid, wv.workflow_uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
)
INSERT INTO config.workflow_version_rule (created_by, updated_by, workflow_version_uid, rule_uid, rule_version_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, r.uid,
       (SELECT rv.uid FROM config.rule_version rv
        WHERE rv.rule_uid = r.uid AND rv.status = 'approved' ORDER BY rv.version_no DESC LIMIT 1)
FROM v
CROSS JOIN config.rule r
WHERE EXISTS (SELECT 1 FROM config.rule_version rv WHERE rv.rule_uid = r.uid AND rv.status = 'approved')
ON CONFLICT (workflow_version_uid, rule_uid) DO UPDATE SET
  rule_version_uid = EXCLUDED.rule_version_uid,
  updated_by = EXCLUDED.updated_by;

WITH v AS (
  SELECT wv.uid, wv.workflow_uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
)
INSERT INTO config.workflow_version_sla_target (created_by, updated_by, workflow_version_uid, sla_target_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, t.uid
FROM v
JOIN config.sla_target t ON t.config_scope = 'provider' AND t.customer_type_uid IS NULL
ON CONFLICT (workflow_version_uid, sla_target_uid) DO NOTHING;

INSERT INTO config.workflow_for_customer_type
  (created_by, updated_by, config_scope, customer_type_uid, workflow_uid, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'provider', NULL, w.uid, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.workflow w
WHERE w.workflow_key = 'provider_solutions'
  AND NOT EXISTS (
    SELECT 1 FROM config.workflow_for_customer_type x
    WHERE x.workflow_uid = w.uid AND x.config_scope = 'provider' AND x.customer_type_uid IS NULL
  );
