# db-migrations

The database migrations (Alembic) for every service. This module belongs to no service: it imports nothing from `apps/` or `services/`, and any service, job or pipeline step can run it.

## Run

```bash
cd packages/python/db-migrations
poetry install
DATABASE_URL=postgresql://user:pass@localhost:5432/mckesson poetry run alembic upgrade head
```

`DATABASE_URL` is the only configuration. `postgres://` and `postgresql://` URLs are accepted, and `sslmode=` is translated for asyncpg.

| Command                                 | What it does                            |
| --------------------------------------- | --------------------------------------- |
| `alembic upgrade head`                  | Apply every pending migration           |
| `alembic downgrade 0002`                | Go back to a revision                   |
| `alembic current` / `alembic history`   | Show where the database is              |
| `alembic revision -m "what it changes"` | Start a new migration (written by hand) |

Migrations are written by hand as DDL. There is no model metadata, so autogenerate is not used.

## Layout

```
alembic.ini
migrations/
  env.py                              async engine, URL from DATABASE_URL
  versions/
    0001_customers_and_users.py       customers, contacts, addresses, customer_users   (public schema)
    0002_customer_insights.py         customer_insights                                (public schema)
    0003_onboard_user_auth_schema.py  tenant, user, auth_* tables                      (onboard schema)
tests/                                every test needs a real PostgreSQL 16
  conftest.py                         wipes and migrates the database once per run, shared fixtures
  helpers.py                          constants and helpers used by the tests
  integration/
    test_tenant_rules.py              the reserved internal tenant, who may sit in which tenant
    test_standard_columns.py          uid, created_at, updated_at, created_by, updated_by, retention_days
    test_users.py                     users and their Okta details
    test_groups_permissions.py        groups, permissions and the mappings
    test_migration_paths.py           one head, upgrade twice, undo and redo, upgrade from 0002
```

Revision ids and the version table (`public.alembic_version`) are unchanged from when these migrations lived in `apps/bff-customer`, so a database already at `0002` upgrades to `0003` without any extra step.

## Conventions

- One migration chain for the whole database, one file per change, revision ids `0001`, `0002`, ...
- New tables go in the `onboard` schema.
- Every table has the same standard columns: `uid` (uuid, primary key), `created_at`, `updated_at`, `created_by` and `updated_by` (foreign keys to `onboard."user"(uid)`), and `retention_days`.
- Foreign key columns are named `<table>_uid`.
- Constraint names: `<table>_pk`, `<table>_<columns>_uk`, `<table>_<what>_ck`, `<table>_<what>_fk`, `<table>_<columns>_idx` for indexes.

## Tests

The tests rebuild a database from scratch, so point them at a throwaway database, never a real one:

```bash
docker run -d --name migrations-test-db -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=migrations_test -p 5441:5432 postgres:16
cd packages/python/db-migrations
TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5441/migrations_test poetry run pytest
```

Without `TEST_DATABASE_URL` the tests are skipped.

The checks cover: one Alembic head, a clean upgrade from an empty database, upgrading twice, undoing every migration and redoing it, upgrading a database already at `0002` without losing data, and the tenant, column, constraint and trigger rules of the `onboard` schema.

## Where it runs

- **Kubernetes migrate Job:** the `bff-customer` image copies this module in (see its Dockerfile), so the existing Job keeps running `alembic upgrade head` unchanged.
