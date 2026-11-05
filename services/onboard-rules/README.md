# onboard-rules

The rules store for the Rules Editor POC: rules, immutable versions with effective
dates, drafts, approvals and an audit log, in PostgreSQL. Built from the
`services/example-service` blueprint (FastAPI + SQLAlchemy 2 async + Alembic).

Today it contains the database layer and the service skeleton (`/health`, `/livez`).
Rules routes, the repository layer and the approval workflow come later (WI-3, WI-8).

## Database

All tables live in the **`rules_editor`** schema. This service owns that schema and
nothing else; its Alembic version table is `rules_editor.alembic_version`, so it never
collides with `bff-customer`'s `public.alembic_version` on the shared instance. See
[docs/migration-ownership.md](docs/migration-ownership.md).

| Table                | Purpose                                                              |
| -------------------- | -------------------------------------------------------------------- |
| `rules`              | Stable identity of a rule (`rule_code`, kind, owner, copy flag)      |
| `rule_versions`      | Immutable approved versions: markdown + parsed JSON + effective date |
| `rule_drafts`        | Working copies; drafts sharing an `approval_id` are approved together |
| `rule_audit_log`     | Append-only event history                                            |
| `approvals`          | One row per submission                                               |
| `approval_decisions` | The reviewer's decision (reviewer must differ from the submitter)    |

The design is in `rules-editor-schema-proposal.html` (repo root). The database enforces:
append-only `rule_versions` and `rule_audit_log`, unique `(rule_id, version_num)` and
`(rule_id, effective_date)`, reject-needs-reason, approve-needs-effective-date, and
reviewer-is-not-submitter.

## Layout

```
alembic.ini, alembic/            env.py (async, schema + advisory lock), versions/0001_rules_tables.py
src/app/
  main.py                        create_app(): lifespan, request-id + logging middleware, health router
  config.py                      Settings / get_settings()
  db/base.py                     DeclarativeBase, naming convention, schema = rules_editor
  db/enums.py                    RuleStatus, DraftStatus, ApprovalStatus, Decision (CHECK values)
  db/models.py                   the six ORM models
  db/engine.py, db/session.py    engine, sessions, health probe
  routes/health.py               /health (readiness), /livez (liveness)
tests/unit/                      no database
tests/integration/               real Postgres via TEST_DATABASE_URL (skipped when unset)
```

## Run it

```bash
cd services/onboard-rules
cp .env.example .env            # DATABASE_URL points at the compose Postgres on :5434
docker compose up -d db         # Postgres 16 (also creates onboard_rules_test)
poetry install
poetry run alembic upgrade head # creates the rules_editor schema and six tables
pnpm dev                        # http://localhost:8003  (/health, /livez)
```

Migrations need a **direct** database connection, not pgBouncer in transaction mode (the
advisory lock is a session lock). Migrations are a separate release step; the app never
runs them on startup.

## Tests

```bash
poetry run pytest                                   # unit tests; integration tests skip
export TEST_DATABASE_URL=postgresql://onboard:onboard@localhost:5434/onboard_rules_test
poetry run pytest                                   # + integration tests (REQUIRE_INTEGRATION_DB=1 in CI)
poetry run alembic check                            # model/migration drift (CHECK constraints excepted)
```

The integration database name must end in `_test`; the tests downgrade it to base. Never
point `TEST_DATABASE_URL` at real data. `alembic check` ignores CHECK constraints, so
`tests/integration/test_migrations.py` compares them with the models and enums.

## Changing the schema

Add a migration (`alembic revision --autogenerate -m "..." --rev-id 0002`), review it,
write the `downgrade()`, update the models, and run the tests. Wrap constraint names in
`op.f()` so the naming convention is not applied twice. Do not edit `0001` once it has
shipped.
