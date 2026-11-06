# example-service — internal service blueprint

A working FastAPI + PostgreSQL + Alembic service to copy when you build a new
internal backend (`auth-service`, `notification-service`, …). Services under
`services/` sit **behind** a BFF (`apps/bff-*`); nothing here is called by a
browser.

What you get:

| Concern       | Implementation                                                                                                               |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| HTTP          | FastAPI app factory (`src/app/main.py`), request-id + structured request logging middleware                                  |
| Config        | `pydantic-settings` (`src/app/config.py`); `DATABASE_URL` is required                                                        |
| Database      | SQLAlchemy 2.x async + asyncpg; engine per app on `app.state`; one session per request                                       |
| Schema        | Typed ORM models (`src/app/db/models.py`) + Alembic migrations (`alembic/versions/`)                                         |
| Health        | `GET /health` (readiness): 200 only if Postgres answers `SELECT 1`, **503** when unreachable. `GET /livez` (liveness): no DB |
| Sample domain | `items` CRUD: route → schema → repository → model → migration (delete it when you copy)                                      |
| Logging       | structlog JSON lines (`LOG_FORMAT=pretty` locally), secrets redacted                                                         |
| Container     | Multi-stage `python:3.11-slim`, non-root, `HEALTHCHECK` on `/health`; same image runs migrations                             |
| Local stack   | `docker-compose.yml`: Postgres 16 → `migrate` (one-shot) → app                                                               |
| Tests         | Unit (no DB) + integration against real Postgres, schema built by the real migrations                                        |

## Layout

```
alembic.ini, alembic/            env.py (async, URL from DATABASE_URL), versions/0001_create_items.py
src/app/
  main.py                        create_app(): lifespan (settings, logging, engine), middleware, routers
  config.py                      Settings / get_settings()
  logging.py                     structlog setup
  db/base.py                     DeclarativeBase + constraint naming convention
  db/models.py                   ORM models (import every model here so Alembic sees it)
  db/engine.py                   normalize_url, create_engine, create_sessionmaker, check_database
  db/session.py                  get_session dependency / SessionDep
  schemas/                       Pydantic request/response models
  repositories/                  data access (flush, never commit)
  routes/                        health.py, items.py
tests/unit/                      no database
tests/integration/               real Postgres via TEST_DATABASE_URL (skipped when unset)
```

## Run it locally

Prerequisites: Python 3.11+, Poetry, Docker (for the local Postgres).

```bash
cd services/example-service
poetry install
cp .env.example .env            # DATABASE_URL points at the compose Postgres on :5433
docker compose up -d db         # Postgres 16 (also creates example_service_test)
poetry run alembic upgrade head
pnpm dev                        # http://localhost:8002/health, http://localhost:8002/docs
```

Whole stack in containers instead: `docker compose up --build` (runs migrations, then the app on :8002).
The image is `mckesson/example-service:local`; the container listens on **8002**, the same port as
`pnpm dev` and the kind cluster.

In the local Kubernetes (kind) cluster: `infra/k8s/local/kind-local up` runs example-service
alongside the other apps, with its own `example_service` database on the in-cluster Postgres.
Migrations run as the `example-service-migrate` Job. Readiness probes `/health`; liveness probes
`/livez`. See [infra/k8s/local/README.md](../../infra/k8s/local/README.md).

Using a Postgres you already have: create a database and put its URL in `DATABASE_URL`.
`postgresql://`, `postgres://` and `postgresql+asyncpg://` all work; `?sslmode=require`
(Azure) is translated for asyncpg.

## Tests

```bash
poetry run pytest                                   # unit only; integration tests skip
export TEST_DATABASE_URL=postgresql://example:example@localhost:5433/example_service_test
poetry run pytest --cov                             # everything, against real Postgres
```

`TEST_DATABASE_URL` must be exported in the shell; pytest does not read `.env`. Run the
integration tests with `poetry run pytest`, not through turbo: turbo's strict env mode does not
pass `TEST_DATABASE_URL` through, so under `pnpm test` they always skip.

**The integration tests wipe `TEST_DATABASE_URL`** (downgrade to base, upgrade, truncate), so
its database name must end in `_test`; pytest refuses to start otherwise. With
`REQUIRE_INTEGRATION_DB=1` (set in CI), a missing URL is an error instead of a skip.

They cover:

- migration on an empty database and full downgrade;
- model/migration drift (`alembic check`);
- every `ItemStatus` accepted by the database. `alembic check` does not compare CHECK
  constraints, so this test catches that gap.
- `/health` 200, CRUD, 409 on duplicates, validation and pagination.

The `/health` → 503 case with Postgres down is a unit test that connects to a closed port, with
no mocks, as are `/livez`, request-id handling and the structured 500 response.

Lint / types (repo conventions: ruff line length 100, rules E/F/I/UP; mypy strict):

```bash
poetry run ruff check . && poetry run ruff format --check .
poetry run mypy src alembic tests
```

## Migrations

```bash
poetry run alembic upgrade head
poetry run alembic revision --autogenerate -m "add widgets" --rev-id 0002   # then REVIEW it
poetry run alembic check                    # fails on table/column/type/default/index/unique drift (not CHECK)
poetry run alembic downgrade -1
```

- Every model must be imported in `src/app/db/models.py`.
- Always review autogenerated migrations and write a real `downgrade()`.
- Migrations run as a **separate release step** (compose `migrate`, a pipeline step, or
  `docker run <image> alembic upgrade head`), never at app startup — several replicas starting
  together must not race on the schema.

## Create a new service from this blueprint

Example: creating `notification-service`. Run from the repo root.

1. **Copy** (without local artefacts):

   ```bash
   mkdir services/notification-service
   tar -C services/example-service \
     --exclude=.venv --exclude=.turbo --exclude=__pycache__ --exclude=.pytest_cache \
     --exclude=.mypy_cache --exclude=.ruff_cache --exclude=.coverage --exclude=.env \
     -cf - . | tar -C services/notification-service -xf -
   cd services/notification-service
   ```

2. **Rename** (the Python package stays `app`, like every app in this repo):

   | File                  | Change                                                                                               |
   | --------------------- | ---------------------------------------------------------------------------------------------------- |
   | `pyproject.toml`      | `name = "mckesson-notification-service"`, `description`                                              |
   | `package.json`        | `"name": "@mckesson/notification-service"`, pick a free `--port` in `dev` (8002 is taken)            |
   | `src/app/config.py`   | `service_name` default → `notification-service`                                                      |
   | `src/app/main.py`     | `FastAPI(title=...)`                                                                                 |
   | `docker-compose.yml`  | `name:`, image name, DB/user names, `EXAMPLE_SERVICE_*` port variables, host ports (avoid 5433/8002) |
   | `Dockerfile`          | port in `EXPOSE`, `HEALTHCHECK` URL and uvicorn `--port`; image name in the header comment           |
   | `docker/initdb/*.sql` | test database name                                                                                   |
   | `.env.example`        | `SERVICE_NAME`, `DATABASE_URL`, `TEST_DATABASE_URL`                                                  |
   | `README.md`           | rewrite for the new service                                                                          |

   The first two rows are enough for the service to start; the rest keep databases, ports and
   logs from colliding with `example-service`.

3. **Replace the sample domain**: delete `items` (`db/models.py` `Item`/`ItemStatus`,
   `schemas/item.py`, `repositories/items.py`, `routes/items.py` + its `include_router`,
   `tests/integration/test_api_postgres.py`, `tests/unit/test_schemas.py`) and
   `alembic/versions/0001_create_items.py`. Add your models, then generate your own `0001`:
   `poetry run alembic revision --autogenerate -m "initial schema" --rev-id 0001`, review it,
   and update `tests/integration/test_migrations.py` for your tables.

4. **Install and verify**:

   ```bash
   poetry lock && poetry install
   poetry run ruff check . && poetry run mypy src alembic tests
   DATABASE_URL=... poetry run alembic upgrade head
   pnpm dev                     # curl http://localhost:<port>/health -> {"status":"ok",...,"database":"ok"}
   export TEST_DATABASE_URL=...   # a database whose name ends in _test
   poetry run pytest
   ```

   `pnpm install` at the root picks the new package up (`services/*` is in
   `pnpm-workspace.yaml`), so `pnpm turbo run test` includes it.

5. **Wire into CI** (`bitbucket-pipelines.yml`): copy the `example-service` lines in the
   _Lint & Typecheck_ and _Test_ steps, and the `test-example-service-postgres` step (rename it,
   use your own test database), and add your directory to `lint:python` in the root
   `package.json`.

6. **Run it in the local kind cluster** (optional): follow "Adding a new service" in
   [infra/k8s/local/README.md](../../infra/k8s/local/README.md). For a database-backed service,
   copy the example-service wiring:
   - a manifest with `envFrom` on a `<name>-db` Secret;
   - a `jobs/<name>-migrate.yaml`;
   - the Secret, `CREATE DATABASE` and migrate-job lines in `local-cluster.sh`.

7. **Before exposing it**: add service-to-service authentication (this blueprint has none —
   it assumes a private network behind a BFF), and provision Postgres + a Container App in
   `infra/pulumi` (not covered here).

## Key decisions

**Typed ORM instead of SQLAlchemy Core (what `apps/bff-customer` uses).** bff-customer's tables
mirror a large, pre-existing Pydantic contract (`lasso-schemas`) and its repository code is
mostly bulk upserts and hand-shaped queries, where Core's explicit SQL fits. A new service
usually starts from its own domain model and CRUD-style access, and there the 2.x typed ORM
(`Mapped[...]`, `mapped_column`) is the better default:

- models are real Python types, so `mypy --strict` checks attribute access in routes and
  repositories (Core rows are untyped `Row`/`RowMapping`);
- the declarative metadata plus a fixed naming convention gives deterministic constraint names
  and clean `alembic revision --autogenerate` / `alembic check` output;
- the session's unit of work (identity map, `flush`, change tracking) makes partial updates
  and "load, modify, commit" handlers short and safe.

Both styles share the same engine, URL normalization and Alembic layout, and the ORM still lets
you drop to Core (`select(...)`, `insert(...)`) for bulk or reporting queries. Async caveat: no
lazy loading — use `selectinload()` for relationships and `expire_on_commit=False` (already set).

**Other decisions**

- `DATABASE_URL` is mandatory; there is no in-memory fallback (that is a bff-customer PoC
  feature). Startup fails fast on a missing or non-PostgreSQL URL.
- Connections are lazy: the app starts while Postgres is down and `/health` reports 503, so
  orchestrators restart/route around it instead of the process crash-looping.
- `/health` includes the database because a service that cannot reach its own database cannot
  serve anything.
  - The probe is bounded by `DB_CONNECT_TIMEOUT_SECONDS`.
  - It uses its own unpooled engine, so a saturated request pool can't make a healthy database
    look down.
  - The failure's exception class (e.g. `InvalidPasswordError`) goes to the log; driver messages
    never reach the response.
- Use `/health` as the readiness/startup probe and `/livez` as the liveness probe. If liveness
  checked the database, a database outage would restart every replica, which fixes nothing.
- Unhandled errors are logged as structured `request_failed` events with the request id and
  return a plain 500 that carries `x-request-id`. Inbound request ids are reused only if they
  match `[A-Za-z0-9._-]{1,128}`.
- Compose publishes Postgres and the API on `127.0.0.1` only; the blueprint has no auth.
- Handlers commit explicitly; repositories only flush; the session dependency only rolls back
  and closes. A failed commit therefore always produces an error response.
- Enum-like columns are `text` + `CHECK` (generated from a Python `StrEnum`), UUID keys come from
  `gen_random_uuid()`, timestamps are `timestamptz` — same conventions as bff-customer.
