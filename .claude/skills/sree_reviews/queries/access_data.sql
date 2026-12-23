select 'R', g.group_name, g.role_type, g.is_active::text, coalesce(g.description,'') from onboard.auth_group g order by 2;
select 'P', p.code, p.is_active::text, coalesce(p.description,'') from onboard.auth_permission p order by 2;
select 'M', g.group_name, string_agg(p.code, ',' order by p.code) from onboard.auth_group_permission gp join onboard.auth_group g on g.uid=gp.group_uid join onboard.auth_permission p on p.uid=gp.permission_uid where gp.is_active and g.is_active and p.is_active group by g.group_name order by 2;
select 'N', g.group_name, count(distinct ug.user_uid) from onboard.user_group ug join onboard.auth_group g on g.uid=ug.group_uid where ug.is_active group by g.group_name order by 2;
select 'TI', t.tenant_code, t.tenant_type, t.name, t.status, (select count(*) from onboard.user_tenant ut where ut.tenant_uid=t.uid) from onboard.tenant t where t.tenant_type not in ('customer','external') order by 2;
select 'TC', t.tenant_type, t.status, count(*) from onboard.tenant t where t.tenant_type in ('customer','external') group by 2,3 order by 2,3;
