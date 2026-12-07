<<<<<<< HEAD:services/example-service/README.md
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
=======
# invitation-service

Internal service (behind a BFF): given an email address, it records the person as an `invited` user **through the user-service** and has **Okta** send them the invitation ("welcome aboard") email. When the person creates their account and signs in to the customer app, their user becomes `active`.

This service has **no database and no user repository**. `onboard.user` belongs to the user-service; this service calls its HTTP API (`USER_SERVICE_URL`). The Okta calls go through the shared `packages/python/okta-client` package.

## API

`POST /invitationService` — body `{ "email": "dr.patel@example.com", "tenant_uid": "<tenant uuid>" | "tenant_code": "PATEL_OPHTHALMOLOGY", "is_primary"?: false, "first_name"?: "...", "last_name"?: "..." }`

The customer tenant is **required**, by `tenant_uid` (uid) **or** `tenant_code` — exactly one. A request with neither, or with both, answers 422 before anything is recorded or sent (there is no default tenant). The user-service resolves the code and checks the tenant: it must be an existing **external** tenant; an unknown code or any other tenant answers 422 and nothing is sent to Okta.

`is_primary` (default `false`) is stored as `user_addon_info.is_primary`.

Inviting an address that is already `invited` sends the email again and keeps the tenant and `is_primary` it already has; if the new request asks for a different tenant (compared only when sent as `tenant_uid`) or `is_primary`, the difference is ignored and a `invitation_resend_changes_ignored` warning is logged.

`first_name` / `last_name` are optional: Okta's default user schema requires them, so they default to the email's local part and `Invitee`.

| Status | Meaning                                                                                                        |
| ------ | -------------------------------------------------------------------------------------------------------------- |
| 201    | Invitation sent. Body: `{ uid, email, tenant_uids, status: "invited", created_at }`                              |
| 401    | `X-API-Key` is missing or wrong, or no `INTERNAL_API_KEY` is configured (then every call is refused unless `ENVIRONMENT` is exactly `local`; the service does not start without a non-empty one in any other environment, and an unset `ENVIRONMENT` means production, so local development must set `ENVIRONMENT=local`) |
| 409    | The person already has an account, or the address belongs to an Okta user in another state                     |
| 422    | Invalid email; neither or both of `tenant_uid` / `tenant_code`; or the tenant is not a customer tenant          |
| 502    | Okta or the user-service failed. Send the same request again; it resumes where it stopped                      |

`GET /health` (readiness: 200 only while the user-service answers its `/ready`) and `GET /livez`.

`ENABLE_DOCS=true` exposes `/docs` and `/openapi.json` without authentication: it must not be set outside local development.

## Flow

1. user-service `GET /users?email=…&user_type=external` — is this address already a user?
2. user-service `POST /users` with `status: "invited"` — the person is recorded. The user-service enforces the rules: the tenant must be a customer tenant, and there is one external user per email (409 `email_conflict`).
3. Okta `POST /api/v1/users?activate=false` — user is `STAGED` in Okta.
4. user-service `PATCH /users/{uid}/okta` — `okta_user_id`, `okta_status` (`STAGED`) and `okta_created_at` are stored on `user_addon_info`. This happens before the email, so a failure answers 502 and a retry is safe.
5. Okta `POST /api/v1/users/{id}/lifecycle/activate?sendEmail=true` — invitation email sent (Okta status `PROVISIONED`).
6. user-service `PATCH /users/{uid}/okta` again with `okta_status: PROVISIONED`. The email is already sent, so a failure here is only logged (`okta_details_update_failed`). `sync_state` stays `pending`.
7. The invitee creates their Okta account and signs in to the customer app. `bff-customer` (`GET /me`, right after login) turns the user `active`.

The person is recorded first so a bad tenant is rejected before any email is sent. If an Okta call then fails, the user stays `invited` and the answer is 502; sending the same request again resumes: it finds the `invited` user and the Okta user the failed attempt created (`STAGED`: activate; `PROVISIONED`: re-send the email). Requests for one address run one at a time within a process, so two simultaneous requests don't send two emails.

The email's wording is Okta's **User Activation** template (Okta Admin → Customizations → Emails), not rendered by this service.

## Statuses (`onboard.user.status`)

`invited` (email requested, no account yet) → `active` (account created). `disabled` is set by the user-service and is never reversed by sign-in.

## Okta credentials

Only the Okta **secret** comes from Azure Key Vault (vault `KEY_VAULT_URL`, default the dev vault): the OAuth private key, or, for the local-only static token method, the token and org URL. Non-secret settings (`OKTA_ORG_URL`, `OKTA_CLIENT_ID`, `OKTA_KEY_ID`) are plain configuration in the environment. The secrets are never read from the environment or `.env` (except the local shortcut below); a missing required secret stops the service at startup. Sign in with `az login` locally; deployed, use a managed identity with `Key Vault Secrets User`.

The service authenticates to Okta one of two ways (there is no setting for it: `oauth` when `OKTA_CLIENT_ID` is set or `ENVIRONMENT` is not local/development/dev, otherwise `ssws`):

| Method | Secrets read | Use |
| --- | --- | --- |
| `oauth` | `BFF-EXT-OKTA-PRIVATE-KEY` only; `OKTA_ORG_URL`, `OKTA_CLIENT_ID` and the optional `OKTA_KEY_ID` are plain configuration | **Deployed.** An Okta API service app with a private key. The service signs a short-lived client assertion, trades it at `<org>/oauth2/v1/token` for an access token limited to the granted scopes (default `okta.users.manage`, set `OKTA_SCOPES`), and sends it as `Authorization: Bearer`. The token is cached and refreshed shortly before it expires. |
| `ssws` | `BFF-EXT-OKTA-API-URL`, `BFF-EXT-OKTA-API-TOKEN` | **Local development only.** A static admin API token. The service refuses it when `ENVIRONMENT` is anything but local/development/dev. |

Okta setup for `oauth` (once per org): Applications > Create App Integration > **API Services**; client authentication **Public key / Private key** (add the key, note its id); **DPoP off**; grant the Okta API scope(s) on the app; give the app a limited admin role (not Super Admin). Store the private key (a PEM, or the JWK JSON Okta shows when it generates the key; a JWK's `kid` is used when no key id is set) in Key Vault as `BFF-EXT-OKTA-PRIVATE-KEY`; set `OKTA_ORG_URL` and `OKTA_CLIENT_ID` (and `OKTA_KEY_ID` when the app has more than one key) in the environment. `OKTA_SIGNING_ALG` defaults to `RS256`.

Local shortcut (temporary, until Azure access): `OKTA_PRIVATE_KEY` (a PEM with `\n` for line breaks, or the JWK on **one line**: a multi-line value in `.env` is cut at the first line) or `OKTA_API_TOKEN` in the git-ignored `.env` skips Key Vault.

## Okta response log

Every Okta call is logged (status, and on an error Okta's error code and summary). Set `OKTA_RESPONSE_LOG_FILE` to also keep a rotating file. See `packages/python/okta-client/README.md`.

### Okta exchange archive (Azure cold storage)

Set `OKTA_ARCHIVE_ENABLED=true` and `OKTA_ARCHIVE_ACCOUNT_URL` to write every Okta request and
response (secrets masked, emails and names kept) as one JSON blob each to the `okta-audit-local`
container, in the Cold tier, under `okta/yyyy/MM/dd/`. Uploads are queued and happen in the
background: a storage outage drops records (logged) but never fails an invitation. Auth is the
running identity (workload identity on AKS, `az login` locally), which needs **Storage Blob Data
Contributor** on the container; no keys. Settings are in `.env.example`.

## Run

```bash
cp .env.example .env        # USER_SERVICE_URL (default http://localhost:8003)
node scripts/db-migrate.js  # from the repo root: the user-service's database
az login
pnpm dev                    # http://localhost:8007  (start the user-service on :8003 too)
```

```bash
poetry run pytest           # no database needed: the user-service and Okta are mocked
```
>>>>>>> wf-engine/impl:services/invitation-service/README.md
