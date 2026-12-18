-- One internal test user for each internal role (the five department team leads are 110 to 114), so a task for a role (and "assign the case") has someone to pick. Safe to run again.
-- Each is active, a member of Provider Solutions (the tenant that works the cases of phase 1, ADR-0008) and holds its one role there.
-- They cannot be reached: .invalid never resolves. The roles are the ones migration ROLE_0001 made (auth_group, role_type internal); Sales is bd.sales_ae since ROLE_0004.

INSERT INTO onboard."user" (uid, user_type, email, display_name, status)
VALUES
  ('00000000-0000-0000-0002-000000000101', 'internal', 'dev.onboarding.specialist@example.invalid', 'Olivia Specialist (test)', 'active'),
  ('00000000-0000-0000-0002-000000000102', 'internal', 'dev.onboarding.team_lead@example.invalid', 'Tariq Team Lead (test)', 'active'),
  ('00000000-0000-0000-0002-000000000103', 'internal', 'dev.credit.specialist@example.invalid', 'Carla Credit (test)', 'active'),
  ('00000000-0000-0000-0002-000000000104', 'internal', 'dev.mdm.specialist@example.invalid', 'Mateo MDM (test)', 'active'),
  ('00000000-0000-0000-0002-000000000105', 'internal', 'dev.gpo.specialist@example.invalid', 'Greta GPO (test)', 'active'),
  ('00000000-0000-0000-0002-000000000106', 'internal', 'dev.sales.account_manager@example.invalid', 'Sanjay Sales (test)', 'active'),
  ('00000000-0000-0000-0002-000000000107', 'internal', 'dev.customer_success.specialist@example.invalid', 'Cleo Customer Success (test)', 'active'),
  ('00000000-0000-0000-0002-000000000108', 'internal', 'dev.technology.specialist@example.invalid', 'Theo Technology (test)', 'active'),
  ('00000000-0000-0000-0002-000000000109', 'internal', 'dev.portal.admin@example.invalid', 'Priya Portal Admin (test)', 'active'),
  ('00000000-0000-0000-0002-000000000110', 'internal', 'dev.credit.team_lead@example.invalid', 'Clara Credit Lead (test)', 'active'),
  ('00000000-0000-0000-0002-000000000111', 'internal', 'dev.mdm.team_lead@example.invalid', 'Marco MDM Lead (test)', 'active'),
  ('00000000-0000-0000-0002-000000000112', 'internal', 'dev.gpo.team_lead@example.invalid', 'Gina GPO Lead (test)', 'active'),
  ('00000000-0000-0000-0002-000000000113', 'internal', 'dev.technology.team_lead@example.invalid', 'Toni Technology Lead (test)', 'active'),
  ('00000000-0000-0000-0002-000000000114', 'internal', 'dev.customer_success.team_lead@example.invalid', 'Cara Customer Success Lead (test)', 'active')
ON CONFLICT (uid) DO NOTHING;

INSERT INTO onboard.user_tenant (user_uid, tenant_uid)
SELECT u.uid, '00000000-0000-0000-0000-000000020000'
FROM onboard."user" u
WHERE u.uid::text LIKE '00000000-0000-0000-0002-0000000001%'
ON CONFLICT (user_uid, tenant_uid) DO NOTHING;

INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid)
SELECT x.user_uid::uuid, g.uid, '00000000-0000-0000-0000-000000020000'
FROM (VALUES
  ('00000000-0000-0000-0002-000000000101', 'onboarding.specialist'),
  ('00000000-0000-0000-0002-000000000102', 'onboarding.team_lead'),
  ('00000000-0000-0000-0002-000000000103', 'credit.specialist'),
  ('00000000-0000-0000-0002-000000000104', 'mdm.specialist'),
  ('00000000-0000-0000-0002-000000000105', 'gpo.specialist'),
  ('00000000-0000-0000-0002-000000000106', 'bd.sales_ae'),
  ('00000000-0000-0000-0002-000000000107', 'customer_success.specialist'),
  ('00000000-0000-0000-0002-000000000108', 'technology.specialist'),
  ('00000000-0000-0000-0002-000000000109', 'portal.admin'),
  ('00000000-0000-0000-0002-000000000110', 'credit.team_lead'),
  ('00000000-0000-0000-0002-000000000111', 'mdm.team_lead'),
  ('00000000-0000-0000-0002-000000000112', 'gpo.team_lead'),
  ('00000000-0000-0000-0002-000000000113', 'technology.team_lead'),
  ('00000000-0000-0000-0002-000000000114', 'customer_success.team_lead')
) AS x(user_uid, group_name)
JOIN onboard.auth_group g ON g.group_name = x.group_name
ON CONFLICT (user_uid, group_uid, tenant_uid) DO NOTHING;

-- A test database is migrated down and up again, and ROLE_0001 deactivates a role someone holds on the way: the department team lead roles are active again for these users.
UPDATE onboard.auth_group SET is_active = true WHERE group_name IN ('credit.team_lead', 'mdm.team_lead', 'gpo.team_lead', 'technology.team_lead', 'customer_success.team_lead');
