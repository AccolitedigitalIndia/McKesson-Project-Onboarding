select 'C', conrelid::regclass::text, contype::text, left(pg_get_constraintdef(oid),230) from pg_constraint where connamespace in (select oid from pg_namespace where nspname in ('audit','config','onboard','public','runtime')) and contype in ('p','f','u','c') order by 2,3,4;
select 'I', schemaname||'.'||tablename, indexname, left(regexp_replace(indexdef,'^.* USING ',''),160) from pg_indexes where schemaname in ('audit','config','onboard','public','runtime') order by 2,3;
select 'V', version_num from public.alembic_version;
