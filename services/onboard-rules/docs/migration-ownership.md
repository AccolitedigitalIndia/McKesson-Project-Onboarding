# Migration ownership (shared PostgreSQL)

**Status:** proposed, for Tech Lead review. Covers the last acceptance criterion of MPL-234 and the migration-ownership item of MPL-219.

## Context
All services share one PostgreSQL instance. `apps/bff-customer` already runs Alembic with the default `alembic_version` table in the `public` schema. Two services using the same version table would see each other's revisions as "unknown" and fail.

## Decision
1. **Each service owns one schema and only that schema.** `onboard-rules` owns `rules_editor`. `bff-customer` keeps `public`. A service never creates, alters or drops objects in another service's schema.
2. **Each service keeps its own Alembic version table inside its own schema** (`rules_editor.alembic_version`, via `version_table_schema`).
3. **Cross-service data access goes through the service's API**, not by joining across schemas. No foreign keys between schemas.
4. **Migrations take a Postgres advisory lock** (`pg_advisory_lock`) so two pods cannot migrate the same service at once.
5. **Migrations run on a direct connection, not through pgBouncer.** Transaction-mode pooling breaks session advisory locks and can split DDL across connections. Application traffic may use the pooler if performance requires it.
6. **Downgrade removes the service's tables and functions.** The empty schema and its version table stay, because the version table is still needed to record the downgrade.
7. **Migrations run as a deploy step** (one runner per service per release), not on application start.

## Adding a migration
`cd services/onboard-rules`, then `alembic revision -m "..."` and write both `upgrade` and `downgrade`. The integration tests in `tests/integration/test_migrations.py` run upgrade, downgrade and upgrade again, and `alembic check` guards against model/migration drift. CI wiring (Bitbucket Pipelines) is pending.

## Local run
```bash
export DATABASE_URL=postgresql://user:pass@localhost:5432/db
alembic upgrade head
TEST_DATABASE_URL=postgresql://.../onboard_rules_test pytest   # disposable database only (name must end in _test)
```
