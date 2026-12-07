-- A dev user who approves rule versions. Safe to run again.
-- The author of every row in this folder is the system user (seeded by migration 0003), and an author cannot approve their own
-- rule version, so approval needs a second user. This one is internal, a member of the internal tenant, and cannot be reached:
-- .invalid never resolves.

INSERT INTO onboard."user" (uid, user_type, email, display_name, status)
VALUES ('00000000-0000-0000-0002-000000000001', 'internal', 'dev.approver@example.invalid', 'Dev approver', 'active')
ON CONFLICT (uid) DO NOTHING;

INSERT INTO onboard.user_tenant (user_uid, tenant_uid)
VALUES ('00000000-0000-0000-0002-000000000001', '00000000-0000-0000-0000-000000000001')
ON CONFLICT (user_uid, tenant_uid) DO NOTHING;
