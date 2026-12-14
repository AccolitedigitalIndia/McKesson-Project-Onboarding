# db (`mckesson-onboard-db`)

The database, for every service: the SQLAlchemy models (`src/mckesson_db`) and the Alembic migrations (`migrations/`). It belongs to no service: it imports nothing from `apps/` or `services/`, and any service, job or pipeline step can use it.

- **Migrations** are hand-written DDL and are the source of truth for what is in the database.
- **Models** describe the same schema for application code. `alembic check` and the tests fail if the two ever disagree.

## Run the migrations

From the repo root, with `DATABASE_URL` set in the environment or in `apps/mckesson-onboard-bff-customer/.env`:

```bash
pnpm db:migrate        # applies every pending migration; fails if DATABASE_URL is not set
pnpm dev               # applies them first when DATABASE_URL is set (skips with a message otherwise), then starts the servers
pnpm build             # JS build, Python build, then the migrations (same rule as dev)
pnpm winit             # same, as its last step
```

This is developer tooling, so it has two guards. It only migrates a database on this machine (`localhost`, `127.0.0.1`, `::1`, `host.docker.internal`) unless `DB_MIGRATE_ALLOW_REMOTE=1`, and it refuses when `ENVIRONMENT` is `production` (override: `DB_MIGRATE_ALLOW_PRODUCTION=1`). A deployed environment applies migrations as a release step (the Kubernetes migrate Job), not through a build. `DATABASE_URL` is read from the environment or from `apps/mckesson-onboard-bff-customer/.env` (`export` and quoted values are fine).

Or directly, from this folder:

```bash
poetry install
DATABASE_URL=postgresql://user:pass@localhost:5432/mckesson poetry run alembic upgrade head
```

| Command                                    | What it does                                                            |
| ------------------------------------------ | ----------------------------------------------------------------------- |
| `alembic upgrade head`                     | Apply every pending migration                                           |
| `alembic downgrade 0002`                   | Go back to a revision                                                   |
| `alembic current` / `alembic history`      | Show where the database is                                              |
| `alembic check`                            | Fail if the models and the migrated database differ                     |
| `alembic revision -m "what it changes"`    | Start a new migration                                                   |
| `alembic revision --autogenerate -m "..."` | Draft a migration from a model change (review it, see "Adding a table") |

Two runs at once (a migrate Job with several pods, two developers) are safe: a PostgreSQL advisory lock makes the second wait and then find the database up to date. A run that cannot get its locks within `MIGRATION_LOCK_TIMEOUT_SECONDS` (default 120) fails with a lock-timeout error instead of hanging.

## Use the models in a service

```python
from mckesson_db import create_db_engine, create_session_factory
from mckesson_db.models import User

engine = create_db_engine(database_url, application_name="bff-internal")
sessions = create_session_factory(engine)

async with sessions() as session:
    ...
```

`create_db_engine` gives every service the same protections: connections are checked before use and recycled, the server cuts off a statement after 30 s and a transaction left idle after 60 s, `application_name` shows in `pg_stat_activity`, and bound parameters (emails, names) are never logged. Both timeouts are arguments: `0` disables one, and `None` leaves the server's own setting alone (use `None` behind a pooler in transaction mode such as PgBouncer, which rejects unknown startup parameters). A transaction left open longer than the idle timeout, for instance while waiting on an LLM call, is ended by the server: release the session first or raise the value.

Things the models do on purpose:

- The composite-key relationships (Okta details, grants) join on the uid and never copy `user_type` between rows, so a user whose type does not match is rejected by the database instead of being rewritten to match.
- Migration 0003 seeds two reserved rows: the internal tenant (McKesson) and the **system user**, who work the system does itself (background jobs, timers, integrations, the workflow engine) is recorded against, so a table that requires `created_by` and `updated_by` has a user to point at. Its uid is the maximum UUID (`ffffffff-ffff-ffff-ffff-ffffffffffff`, RFC 9562 "Max UUID", which `gen_random_uuid()` can never produce); it is internal, `disabled` (it can never sign in and is never offered as an assignee), a member of the internal tenant, and its email is `workflow-engine@system.invalid` (`.invalid` never resolves). `constants.SYSTEM_USER_UID` is the same value. A database that had already run 0003 before this seed was added does not get it from Alembic: insert it by hand (see the migration for the values).
- An Okta lifecycle event (activate, suspend, unsuspend, deactivate, delete) applied to an external user is a row in `onboard.user_okta_status_event`: Okta's event uuid (unique, so a redelivery is not applied twice), Okta's time (`occurred_at`; the user follows the newest event, an older one is kept as `superseded`), and the OnBoard status before and after. It is the user's history of Okta-driven transitions and is deleted with the user. Ids and statuses only, no personal data.
- A signed-in session is a row in `onboard.user_session`, for a user of any type: only the SHA-256 of the cookie secret is stored (`token_hash`, unique), the Okta refresh token is stored encrypted by the application (`idp_refresh_token_enc`), and the row is deleted when the session ends or the user is deleted. It holds no groups, no permissions and no tenant: those are read from `user_permission` and `user_tenant` on every call. The library that uses it is `packages/python/mckesson-onboard-session-core` (ADR-0006).
- A user belongs to one or more tenants through `onboard.user_tenant` (`User.tenant_links` / `Tenant.user_links` are the writable side, `User.tenants` / `Tenant.users` read-only shortcuts). The user's type must equal the tenant's type: a trigger (`user_tenant_check_type`) rejects a mismatch, and two more refuse to change a user's or tenant's type while memberships exist. The database does not require a user to have a tenant; the service that creates the user creates the first membership in the same transaction.
- Relationships use `lazy="raise"`. An unloaded relationship is an error, not a hidden query (which would crash in async code): load what you need with `selectinload`.
- Server-generated values (`uid`, `created_at`, the trigger-maintained `updated_at`) come back with the INSERT/UPDATE, so reading them needs no second query.
- `repr()` shows the class and `uid` only: never personal data.
- `User.email` and `User.display_name` are personal data. Do not log them.

## Configure the connection

The connection is one variable, `DATABASE_URL` (host, port, user, password, database, SSL). The pool and the timeouts are separate variables, read by `create_db_engine_from_env` (the function services call), so an operator can tune them per environment without a code change or a new image.

| Variable                            | Meaning                                        | Default      |
| ----------------------------------- | ---------------------------------------------- | ------------ |
| `DB_POOL_SIZE`                      | connections kept open per process              | `5`          |
| `DB_MAX_OVERFLOW`                   | extra connections allowed under load           | `5`          |
| `DB_POOL_TIMEOUT_SECONDS`           | how long to wait for a free connection         | `10`         |
| `DB_POOL_RECYCLE_SECONDS`           | replace a connection older than this           | `1800`       |
| `DB_CONNECT_TIMEOUT_SECONDS`        | give up opening a connection after this        | `10`         |
| `DB_STATEMENT_TIMEOUT_MS`           | the server aborts a statement that runs longer | `30000`      |
| `DB_IDLE_IN_TRANSACTION_TIMEOUT_MS` | the server ends a transaction left idle        | `60000`      |
| `DB_APPLICATION_NAME`               | shown in `pg_stat_activity` (max 63 bytes)     | service name |

- **Unset or blank** means the default, so an empty line in a `.env` file changes nothing.
- **A bad value** (not a number, out of range) raises `DbSettingsError` naming the variable. `bff-internal` checks everything at start-up, so a typo stops the deploy instead of the first request.
- **The two timeouts** also accept `0` (disabled in PostgreSQL) and `none` (the setting is not sent, so the server's or the role's own value applies). Use `none` behind a pooler in transaction mode, such as PgBouncer.
- **Not a secret:** none of these hold credentials. Keep passwords in `DATABASE_URL`, in a Secret.
- **In code:** `DbSettings.from_env(application_name="my-service")` returns the validated values; `create_db_engine_from_env(url, application_name="my-service")` builds the engine. `create_db_engine(url, ...)` still takes the same arguments directly, with the same defaults.

## Layout

```
alembic.ini
pyproject.toml                          the package metadata (PEP 621) and its dev tools
src/mckesson_db/
  constants.py                          schema name, the reserved internal tenant and system user uids, the allowed values
  base.py                               Base, naming convention, the standard columns every table has
  engine.py                             create_db_engine / create_session_factory / normalize_url
  alembic_options.py                    what Alembic compares (only the onboard schema)
  models/
    tenant.py                           tenant
    user.py                             user, user_addon_info
    user_tenant.py                      user_tenant (which tenants a user belongs to)
    session.py                          user_session (signed-in sessions)
    okta_status_event.py                user_okta_status_event (Okta lifecycle events per user)
    access.py                           auth_group, auth_permission, auth_group_permission, user_group
migrations/
  env.py                                async engine, models as the comparison target, advisory lock
  versions/
    0001_customers_and_users.py         customers, contacts, addresses, customer_users   (public schema)
    0002_customer_insights.py           customer_insights                                (public schema)
    0003_onboard_user_auth_schema.py    tenant, user, auth_* tables                      (onboard schema)
    0004_add_invited_status_and_unique_email.py  invited status, unique external email, UNASSIGNED tenant
    0005_user_tenant.py                 user_tenant; user.tenant_uid dropped, type-match triggers
    0006_user_addon_info_okta_user_id.py  user_addon_info.okta_user_id
    0007_drop_user_idp_columns.py       user.idp_issuer / idp_user_id dropped (the Okta id lives on user_addon_info)
    0008_user_group.py                  user_group replaces user_permission (staff roles assigned in the portal)
    0009_user_session.py                user_session (sessions of users of any type)
    0011_permission_matrix.py           permission matrix of Epic E5 (proposed): staff roles, customer roles, permission codes
    MTIS_0001_internal_tenants.py       more than one internal tenant: Provider Solutions (PS) and SES, staff copied into PS (its "only a primary external user in several tenants" rule was dropped by MPL971_0001)
    OKTA_0001_user_okta_status_event.py user_okta_status_event: Okta lifecycle events applied to a user (MPL344-D1)
    OKTA_0002_user_okta_status_event_factors_reset.py  factors_reset_at: when a reactivation's factor reset was done
    MPL971_0001_drop_primary_only_tenant_triggers.py  any external user may belong to several tenants (drops the MTIS_0001 primary-only triggers; its downgrade refuses while a non-primary customer has several tenants)
    WFE_0001_workflow_engine_schema.py  the workflow engine: the config and runtime schemas (follows MPL971_0001)
    WFE_0002_case_owning_tenant.py      runtime.onboarding_case.owning_tenant_uid: the internal tenant that owns a case
    WFE_0003_task_for_role_and_user_type.py  runtime.task.for_role / for_user_type: who a task is for (role, internal or external)
    WFE_0004_retire_queue_part1.py      tasks are addressed by role, user type and priority, not by a queue: backfill, queue_uid optional, escalation tables dropped (part 2 drops config.queue)
    WFE_0005_milestones.py              handoff readiness: config.milestone, the milestones each function needs and the fact that marks each
    WFE_0006_scheduled_event_cancelled.py  a restarted step cancels the events it had scheduled (status cancelled)
    WFE_0007_case_owner_user.py            a case can have an owner (a person), set by the assign_owner action
    CCD_0002_case_action_permissions.py the permission code case.release, for the Command Center's "Start onboarding" (runs after WFRUNNER_0001)
    ROLE_0004_rename_sales_role.py      renames the role key sales.account_manager to bd.sales_ae, with the workflow's Sales tasks (runs after CCD_0002)
tests/
  unit/                                 no database needed
  integration/                          needs PostgreSQL 16 (see Tests)
```

Revision ids and the version table (`public.alembic_version`) are unchanged from when these migrations lived in `apps/mckesson-onboard-bff-customer`, so a database already at `0002` upgrades to `0003` without any extra step.

The older tables in `public` (`customers`, `customer_users`, ...) are defined by the `bff-customer` service, not by these models. Alembic only compares the `onboard` schema, so it never proposes to drop them.

## Conventions

- One migration chain for the whole database, one file per change, revision ids `0001`, `0002`, ...
- Migrations are frozen snapshots: they never import `mckesson_db` (a test enforces it). Models change over time; a migration must not.
- New tables go in the `onboard` schema.
- Every table has the same standard columns, from `StandardColumns`: `uid` (uuid, primary key), `created_at`, `updated_at`, `created_by` and `updated_by` (foreign keys to `onboard."user"(uid)`, nullable), and `retention_days` (null means no limit, otherwise above 0).
- Foreign key columns are named `<table>_uid`.
- Every constraint and index is named explicitly: `<table>_pk`, `<table>_<columns>_uk`, `<table>_<what>_fk`, `<table>_<what>_ck`, `<table>_<columns>_idx`. A test rejects an unnamed or misnamed one.
- Enumerations are `text` plus a `CHECK`, never a native PostgreSQL enum. The allowed values live once, in `constants.py`.
- No hard deletes of users: `status = 'disabled'`.

### Adding a table

1. Write the model in `src/mckesson_db/models/` using `StandardColumns` and `retention_days_check()`, and import it in `models/__init__.py`.
2. Write the migration by hand in `migrations/versions/` (`alembic revision -m "..."`). `--autogenerate` can draft it, but it does not see triggers, functions, check constraints or data: add those yourself, including the `updated_at` trigger and the two audit foreign keys (copy migration 0003).
3. Run the tests. `alembic check` fails if the model and the migration disagree, and the unit tests fail if a name or a standard column is wrong.

## Tests

Unit tests need nothing. Integration tests rebuild a database from scratch, so point them at a throwaway database, never a real one:

```bash
docker run -d --name migrations-test-db -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=migrations_test -p 5441:5432 postgres:16
cd packages/python/mckesson-onboard-db
poetry run pytest tests                # model and permission-matrix unit tests: no database
TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5441/migrations_test poetry run pytest itests
```

From the repo root, `pnpm db:test` does the same. `MIGRATION_TEST_DATABASE_URL`, when set, takes the place of `TEST_DATABASE_URL` for these tests (CI gives them a database of their own, so packages that run at the same time do not wipe each other). Without either the integration tests are skipped and the unit tests still run.

What they cover:

- **Models** (no database): the standard columns and their types, explicit and conventional constraint names, no native enums, `lazy="raise"` everywhere, safe `repr`, the engine defaults, and that the migrations never import the models.
- **Models against the database:** `alembic check` finds no drift; every constraint and index name matches; and the models' schema is built in a scratch schema so that the definition of every check constraint, key and index can be compared with the migrated one as PostgreSQL normalises it (autogenerate cannot see check constraints, so this covers them).
- **ORM behaviour:** server defaults come back with the insert, the tenant rules hold through the ORM, relationships load when asked and refuse otherwise, cascades, constraint violations surface with their names, `updated_at` moves, the engine's timeouts are applied.
- **Schema rules:** the reserved tenant, users and Okta details, groups and permissions, `user_tenant` (several tenants per user, who may sit in which tenant, the type-change guards, cascades), and `user_session` (columns, the unique secret hash, the expiry check, cascade on user delete, any user type, the downgrade).
- **Migration paths:** exactly one head, upgrading twice changes nothing, every migration can be undone and redone, a database already at `0002` upgrades without losing data, `0005` gives every existing user a membership (and its downgrade restores the column, or refuses when a user has none or several), three simultaneous upgrades all succeed, and a stuck lock makes a run fail fast instead of hanging.
- **Test safety:** the integration tests refuse to wipe a database unless its name contains `test` and it is not the one `DATABASE_URL` points at, and a unit-only run never connects to any database.

## Build

`pnpm build:python` (also part of `pnpm build`) checks that every Python project's `pyproject.toml` and `poetry.lock` agree (`poetry check --lock`) and builds this package into `dist/` (a wheel and a source archive). `pnpm verify` runs the whole gate: lint, types, tests, migration tests and both builds.

## Where it runs

- **Its own image:** `Dockerfile` in this folder builds Alembic, the migrations and the models, and nothing from any service (`docker build -t mckesson/db-migrate:local packages/python/mckesson-onboard-db`). The default command is `alembic upgrade head`.
- **Local Kubernetes:** `kind-local migrate` runs that image as the `db-migrate` Job (own Secret, non-root, read-only filesystem), then seeds the demo customers with a separate Job on the `bff-customer` image. No service image carries migration code.
- **Everywhere else:** run the same image as a separate step before the services start, with `DATABASE_URL` as its only configuration.

### Running the tests faster

- `pnpm db:test` runs them on 4 workers (`pytest -n 4 --dist loadfile`, pytest-xdist). Each worker
  uses a database of its own: the one in `MIGRATION_TEST_DATABASE_URL` / `TEST_DATABASE_URL` with the
  worker's id added (`..._gw0`), created on first use, so the user needs the right to create
  databases. A test file stays on one worker (`loadfile`): its tests rely on running in order.
- `testing/helpers.alembic()` runs Alembic inside the test process (starting `python -m alembic` for
  every call cost seconds each). Only the concurrency and held-lock tests start real processes.
- A template database (`CREATE DATABASE ... TEMPLATE`) was tried to put the schema back after a
  test took it apart: it was slower than running the migrations in-process (it forces a checkpoint
  and a file copy), so it is not used.
