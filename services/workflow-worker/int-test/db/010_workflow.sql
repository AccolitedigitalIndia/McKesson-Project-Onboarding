-- The Provider Solutions workflow and its first version, a draft. Safe to run again.
-- Author is the system user (seeded by migration 0003). Everything else in this folder hangs from this version.

INSERT INTO config.workflow (created_by, updated_by, workflow_key, name, config_scope, description)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'provider_solutions', 'Provider Solutions onboarding', 'provider',
        'The Provider Solutions customer onboarding, from the opportunity reaching Secure VOC to the first order.')
ON CONFLICT (workflow_key) DO NOTHING;

INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no, status)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', w.uid, 1, 'draft'
FROM config.workflow w
WHERE w.workflow_key = 'provider_solutions'
ON CONFLICT (workflow_uid, version_no) DO NOTHING;
