-- Local demo only: the seeded matrix gives no staff group a task-answer permission yet.
insert into onboard.auth_group_permission (group_uid, permission_uid)
select g.uid, p.uid from onboard.auth_group g, onboard.auth_permission p
where g.group_name in ('bd.sales_ae','onboarding.team_lead','onboarding.specialist')
  and p.code in ('task.reassign','validation.override','document.review','signoff.business_unit')
on conflict do nothing;

-- Case owners are checked in the "Provider Solutions" tenant (00000000-0000-0000-0000-000000020000):
-- the demo staff need a membership and the same groups there, or assigning a specialist is a 422.
insert into onboard.user_tenant (user_uid, tenant_uid)
select u.uid, '00000000-0000-0000-0000-000000020000' from onboard."user" u
where u.email like '%.demo@example.invalid' and u.email not like 'demo.admin%' on conflict do nothing;
insert into onboard.user_group (user_uid, group_uid, tenant_uid)
select ug.user_uid, ug.group_uid, '00000000-0000-0000-0000-000000020000' from onboard.user_group ug
where ug.tenant_uid = '00000000-0000-0000-0000-000000010000' and ug.user_uid::text like '00000000-0000-0000-0002-%'
  and not exists (select 1 from onboard.user_group x where x.user_uid = ug.user_uid and x.group_uid = ug.group_uid
                  and x.tenant_uid = '00000000-0000-0000-0000-000000020000');

-- Reading the task queues and the staff list, and the runner test page (wf_runner.access).
insert into onboard.auth_group_permission (group_uid, permission_uid)
select g.uid, p.uid from onboard.auth_group g, onboard.auth_permission p
where (g.group_name in ('bd.sales_ae', 'onboarding.team_lead', 'onboarding.specialist') and p.code in ('queue.view_team', 'case.view_cross_team'))
   or (g.group_name = 'portal.admin' and p.code in ('wf_runner.access', 'queue.view_team', 'case.view_cross_team'))
on conflict do nothing;
