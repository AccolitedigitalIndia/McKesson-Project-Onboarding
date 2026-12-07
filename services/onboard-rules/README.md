# onboard-rules

The rules store for the Rules Editor POC: rules, immutable versions with effective
dates, drafts, approvals and an audit log, in PostgreSQL. Built from the
`services/example-service` blueprint (FastAPI + SQLAlchemy 2 async + Alembic).

Today it contains the database layer and the service skeleton (`/health`, `/livez`).
Rules routes, the repository layer and the approval workflow come later (WI-3, WI-8).

## Database

The rule API (`src/onboard_rules/`) keeps its rules in the **`config`** schema, the workflow
engine's schema, created by `packages/python/db-migrations` (migration 0010). This service
does not create or migrate those tables; `init_db()` fails at startup if they are missing.

| Table (config schema)     | What the rule editor keeps in it                                       |
| ------------------------- | ---------------------------------------------------------------------- |
| `rule`                    | One row per rule. `rule_key` is the rule id with `-` written as `_`    |
| `rule_version`            | One row per version. The open change is the highest `version_no` while it is not approved; `expression` holds the markdown, the parsed header, the effective date, the author and approver names, and the review comments |
| `config_change_log`       | The audit trail, keyed by a uuid derived from `rule_key`               |

Actors (`X-Actor`) are matched to `onboard."user"` by email or display name. A name with no
match is recorded as the system user. A change whose author and approver resolve to the same
account is refused, so a reviewer needs an account of their own.

The sample rules are loaded on start when `rule` is empty. They are approved by an internal
user who is not the system user, so the seed fails with a message if there is none.

The `rules_editor` schema below belongs to the separate `src/app/` store (blueprint code) and
is not used by the rule API. This service owns that schema and nothing else; its Alembic
version table is `rules_editor.alembic_version`, so it never collides with `bff-customer`'s
`public.alembic_version` on the shared instance. See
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

---

## Rule API (`src/onboard_rules`)

The sections below describe the rule API (CRUD, drafts, approvals, validation). It lives in the same
folder as the rules store above but is a separate code base: its own app (`onboard_rules.main:app`),
port **8004**, and its own database settings (`ONBOARD_RULES_*`). Both are installed by one `poetry install`.


Rule service: CRUD, drafts, immutable versions, approval workflow, validation and audit trail.
FastAPI + SQLAlchemy + PostgreSQL (SQLite fallback for local dev). Internal-only: called by the MCP server / BFF over HTTP, port **8004**.

### Run

```
cd services/onboard-rules
poetry install --no-root
poetry run uvicorn onboard_rules.main:app --reload --app-dir src --port 8004   # or: pnpm dev
```

Docs: http://127.0.0.1:8004/docs. With no database configured it uses `onboard_rules.db` (SQLite) and loads 14 sample rules on first start. For PostgreSQL set `ONBOARD_RULES_DATABASE_URL` (see `.env.example`).

Test: `poetry run pytest`

### Identity (placeholder)

Callers send `X-Actor: alex` and `X-Actor-Role: author|reviewer`. Approve and reject need `reviewer`. This is the single place to swap in real auth (`deps.py`).

### Endpoints

| Method and path | What it does |
|---|---|
| `POST /rules` | Create a draft from a rule file (`{"content": "..."}`) |
| `GET /rules` | List, paginated: `page`, `page_size` (max 100), `status`, `q` |
| `GET /rules/{id}` | Fetch a rule (latest text, status, current version) |
| `PUT /rules/{id}` | Update the draft. On an approved rule it starts a new revision |
| `DELETE /rules/{id}` | Delete a draft. A revision is discarded back to the approved text |
| `POST /rules/{id}/submit` | Submit for approval (`{"reason"}`); blocked by check errors |
| `POST /rules/{id}/approve` | Reviewer. `{"effective_date", "comment"}`; creates the next version |
| `POST /rules/{id}/reject` | Reviewer. `{"reason"}` required |
| `GET /rules/{id}/versions` | Approved versions, newest first |
| `GET /rules/{id}/audit` | Who, what, when, why |
| `POST /rules/validate` | All checks |
| `POST /rules/validate/syntax` | File reads; every value fits its type |
| `POST /rules/validate/conflicts` | Contradicting examples; overlap with other rules |
| `POST /rules/validate/completeness` | Unknown or undeclared facts/outcomes/lists, too few examples |
| `POST /rules/validate/quality` | Boundary examples, uncovered outcomes, missing fallback |
| `GET /catalog` | Data catalog: facts and outcomes a rule may use |
| `GET /health` | Service and database status |

Validation body: `{"content": "...", "rule_id": "optional"}`. Result: `valid`, `errors[]`, `warnings[]` (each with `category`, `section`, plain-language `message`), `checks_run`. Errors block submit and approve; warnings do not.

Errors come back as `{"error": {"code", "message", "issues": [...]}}` with 401, 403, 404, 409 or 422.

### Workflow rules

- `draft` -> `submitted` -> `approved` or `rejected`. A rejected rule is edited (back to `draft`) and resubmitted.
- A submitted rule cannot be edited. Only the draft's author can edit, delete or submit it.
- Nobody reviews their own change. The checks run again at approval.
- Approval writes version N+1 into `rule_versions` (insert-only) with the version and effective date set in the file header by the server, then removes the draft.
- Every action writes `config.config_change_log`. Its row uid is derived from the rule key, so the trail survives a deleted draft.

### Layout

`domain/` catalog, rule file format and checks (pure Python, no web or DB). `models.py` tables. `service.py` all business logic. `routers/` HTTP only. `schemas.py` the contract. `seed/` 14 sample rules.

`domain/catalog.py` and `domain/format.py` came from the retired `rules-editor` service. `FORMAT.md` documents the rule file format.

### Not done yet

Alembic migrations (tables are created with `create_all`; add migrations before the first PostgreSQL deploy), real authentication, `poetry.lock`.
