# fact-catalog-service

The registry of the **facts** (rule inputs) and **outcomes** (rule outputs) that rules can
reference. Rule files name them in `uses:` / `produces:`; the rule editor
(`onboard-rules`, `onboard-mcp`) validates against this catalog, and the decision service
reads it (and caches it). It is read-only for those consumers.

Built from the `services/example-service` blueprint (FastAPI, SQLAlchemy 2 async, Alembic,
structlog). Work item WI-11, with the seed part of WI-12 (Jira MPL-231).

## API

| Method | Path                | Purpose                                                                                      |
| ------ | ------------------- | -------------------------------------------------------------------------------------------- |
| GET    | `/facts`            | All facts and outcomes. Filters: `?kind=fact\|outcome\|both`, `?category=credit`.            |
| GET    | `/facts/by-category`| The same entries grouped by category.                                                        |
| GET    | `/facts/{name}`     | One entry, with its related facts. `{name}` is the token rules use, e.g. `est_drug_spend`.   |
| GET    | `/catalog`          | `{facts: [...], outcomes: [...]}`: the shape the MCP tool and the editor read (see below).   |
| POST   | `/facts`            | Add a fact. Admin-only (see **Known gap**). Never overwrites; 409 on a duplicate name or label. |
| GET    | `/health`, `/livez` | Readiness (checks PostgreSQL, 503 when unreachable) and liveness.                            |

Each entry has `name`, `label`, `aliases`, `kind` (`fact`, `outcome`, `both`), `type`,
`category`, `description`, `example`, `allowed_values`, `collected_at_intake`,
`downstream_systems` and `source` (`seed` or `admin`). `?kind=fact` also returns `both`
entries, because those are inputs as well.

**Types** are the rule editor's vocabulary, on purpose (see `services/onboard-rules/FORMAT.md`):
`yes/no`, `number`, `money`, `text`, `date`, `choice`, `choices`, `state`. `allowed_values` is
required for `choice` and `choices` and not allowed for the others. Lists (documents, forms)
and durations have no matching type, so they are `text` and the description says what they hold.

**Labels** are how a rule's prose and example-table column headings are matched to a fact (as
are `aliases`). A label is unique ignoring case across facts **and** outcomes: the database, the
seed loader and `POST /facts` (409) all enforce it.

There are deliberately **no PUT, PATCH or DELETE routes**: the contract for the editor and the
decision service is "GET only".

```bash
curl localhost:8007/facts/est_drug_spend
curl 'localhost:8007/facts?kind=outcome'
curl localhost:8007/facts/by-category
curl localhost:8007/catalog
```

## Who reads it

| Consumer | How it uses the catalog |
| --- | --- |
| Rule editor validators (`onboard-rules`, `validators/context.py`) | The `FactCatalog` interface has five methods: `has_fact`, `has_outcome`, `label`, `collected` and `check_value`. `GET /catalog` carries what each is derived from (a `both` entry is in both lists; `label`; `collected_at_intake`; `type` and `allowed_values`, in the editor's own type vocabulary). `tests/integration/test_api_postgres.py` proves it with an adapter over the endpoint for every name the 11 sample rules use. Today the editor's `CatalogAdapter` wraps its local YAML; an adapter over this endpoint would implement the same five methods. |
| MCP tool `get_fact_catalog` (`mcp/onboard-mcp`) | Calls `GET /catalog`, filters by kind and searches `name`, `label`, `aliases`, `description` itself. Its config says onboard-rules serves that endpoint "until it is split out": point `ONBOARD_MCP_CATALOG_SERVICE_URL` here to switch. |
| Decision service | Reads fact types and outcomes and caches them. |

Not in this service: the operator vocabulary (`is above`, `is one of`, ...). It belongs to the
shared `rule-schema` package.

## Source of truth and ownership

This is the recorded decision for MPL-231. Details in [docs/fact-definitions.md](docs/fact-definitions.md).

- **Source of truth:** [`src/app/data/facts.yaml`](src/app/data/facts.yaml), in the repo.
- **Maintainer:** backend developers, through pull requests. The Product Owner confirms the
  business meaning of categories and allowed values.
- **Loaded by** `python -m app.seed` (in the image) or `python scripts/seed_facts.py` (locally): idempotent, validated before the database is touched,
  manages only `source = 'seed'` rows.
- **`POST /facts`** adds `source = 'admin'` rows. The loader never overwrites or deletes them.

## Known gap: no authentication

This service has no authentication (like the blueprint: it assumes a private network behind
a BFF). So **"only an admin can add facts" is not enforced here**: it must be enforced by the
BFF / MCP in front of it. Do not expose this service beyond that network until `POST /facts`
has at least a token check. Tracked as a risk for Tech Lead acknowledgement.

## Database

Own database `fact_catalog` on the shared PostgreSQL instance (default `public` schema and
`alembic_version`, as in the blueprint). Two tables, defined in `src/app/db/models.py` and
`alembic/versions/0001_create_fact_catalog.py`:

- `facts`: unique `name`, `label` (unique ignoring case), `aliases` (JSONB), `kind`, `type`,
  `category`, `description`, `example`, `allowed_values` (JSONB), `collected_at_intake`,
  `downstream_systems` (JSONB), `source`, timestamps. CHECK constraints keep `kind`, `type`,
  `source` and the name format valid, require a non-blank label, and require `allowed_values`
  for `choice` and `choices`.
- `fact_relationships`: links between facts (`derived_from`, `related_to`).

## Layout

```
alembic.ini, alembic/            env.py (async, URL from DATABASE_URL), versions/0001_create_fact_catalog.py
src/app/
  main.py                        create_app(): lifespan, request-id + logging middleware, routers
  config.py                      Settings / get_settings()
  seed.py                        python -m app.seed  (facts.yaml -> PostgreSQL)
scripts/seed_facts.py            local wrapper for the loader (puts src/ on the path)
  data/facts.yaml                the fact definitions
  db/                            base (naming convention), models, engine, session
  schemas/fact.py                request/response models; FactDefinition also validates facts.yaml
  repositories/facts.py          data access (flush, never commit)
  routes/facts.py, health.py     HTTP
tests/unit/                      no database (schemas, YAML coverage of the sample rules, loader)
tests/integration/               real Postgres via TEST_DATABASE_URL (skipped when unset)
```

## Run it

```bash
cd services/fact-catalog-service
cp .env.example .env                  # DATABASE_URL points at the compose Postgres on :5436
docker compose up --build             # db -> migrate -> seed -> app on http://localhost:8007
# or without Docker for the app:
docker compose up -d db
poetry install
poetry run alembic upgrade head
poetry run python scripts/seed_facts.py   # run it twice: the second run reports 0 changes (pnpm seed)
pnpm dev                              # http://localhost:8007/docs
```

Migrations and the seed are release steps; the app never runs them on startup. Ports: app
8007, Postgres 5436 (8002 example-service, 8003 onboard-rules store, 8004 rule API, 8005 onboard-mcp, 8006 decision service;
Postgres 5433 example-service, 5434 onboard-rules, 5435 decision service).

## Tests

```bash
poetry run pytest                                    # unit tests; integration tests skip
export TEST_DATABASE_URL=postgresql://catalog:catalog@localhost:5436/fact_catalog_test
poetry run pytest                                    # + integration tests (REQUIRE_INTEGRATION_DB=1 in CI)
poetry run alembic check                             # model/migration drift (CHECK constraints excepted)
```

The integration database name must end in `_test`; the tests downgrade it to base. Never point
`TEST_DATABASE_URL` at real data. `tests/unit/test_facts_yaml.py` checks that the YAML defines
every name the 11 sample onboarding rules use or produce, so adding a rule input without a
catalog entry fails the build.

## Changing the catalog

Edit `src/app/data/facts.yaml` in a pull request, run `pytest`, and run `python -m app.seed`
as part of the release. To change the schema, add a migration
(`alembic revision --autogenerate -m "..." --rev-id 0002`), review it, write the `downgrade()`,
and wrap constraint names in `op.f()`. Do not edit `0001` once it has shipped.
