# onboard-decision-service

Execution side of the Rules POC (MPL-232). It evaluates **approved rule versions** against **case facts** and
logs every decision. It does execution only: rules come from `onboard-rules`, fact definitions from the fact
catalog, both read-only. Temporal's `evaluate_rule` Activity will call it later; Temporal never reads the rule
markdown.

Built from the [example-service blueprint](../example-service/README.md) (FastAPI, async SQLAlchemy, Alembic,
structlog). Port **8006**, local Postgres **5435**.

## How a decision is made

```
POST /evaluate {rule_id, facts, case_id?, as_of_date?}
  1. every fact name must be in the fact catalog            -> else 422 unknown_facts   (not logged)
  2. onboard-rules: GET /rules/{id}/versions                -> unknown rule 404; no version in effect 404 (not logged)
     pick the latest version with effective_date <= as_of_date (default: today, UTC)
  3. rule_schema.parse_rule(markdown) -> Rule               -> unreadable: 422 rule_unreadable (logged, status "error")
  4. Evaluator.evaluate(rule, facts)                        -> cannot decide: 422 rule_unreadable (logged, status "error")
  5. append to decision_log, return {decision_id, outcome, rule_version, matched_steps, flags, ...}
```

`as_of_date` is the replay switch: the same facts with an earlier date use the version that was in effect then.
A decision's `status` is `decided`, `no_match` (no step applied) or `error`. Every request that reaches a rule
version is logged, including failures.

## API

| Endpoint | Purpose |
| --- | --- |
| `POST /evaluate` | Evaluate a rule against facts and log the decision |
| `GET /decisions/{id}` | One logged decision with its inputs |
| `GET /decisions?rule_id=&case_id=&limit=&offset=` | Logged decisions, newest first |
| `GET /health`, `GET /livez` | Readiness (database) and liveness |

Callers identify themselves with the placeholder `X-Actor` header (same as the rule API today). Docs at
`http://localhost:8006/docs`.

## Decision log

Table `decision_service.decision_log` (own schema and own Alembic version table, no foreign keys to other
services; see [onboard-rules/docs/migration-ownership.md](../onboard-rules/docs/migration-ownership.md)).
Columns: rule and version, `as_of_date`, the version's effective date, `case_id`, `inputs` (as received),
`effective_inputs` (after `assume` steps), `status`, `outputs`, `matched_steps` (the matched "row"), `flags`,
`detail`, `engine`, `requested_by`, `decided_at`. **Append-only**: a trigger rejects UPDATE and DELETE.

## The engine is pluggable (MPL-233)

`app/engine/base.py` defines `Evaluator` (`evaluate(rule: rule_schema.Rule, facts) -> EvaluationResult`). The
only implementation today is `StepEvaluator` (`app/engine/stepwise.py`, engine name `steps-v0`): a thin
interpreter of the shared step grammar, **interim until MPL-233 picks the engine**. It supports `is`,
`is not`, ordering comparisons, `is one of`, `includes`, `is not stated`/`is empty`/`is not empty`, `and`/`or`,
and the `set`, `add`, `flag` and `assume` actions, `Always` steps, with `match: first | all`. It refuses, rather than
guesses: steps or values still in `[ ]` (unconfirmed), `is within`, list `lookup`, `set ... plus/minus ...`,
`raise ... one level`, list rules, and ordering on non-numbers. A new engine is a new adapter wired in `app/main.py`; nothing else changes.

## Rule format: known gap

The service reads rules with the shared **`rule-schema`** parser (`packages/python/rule-schema`, grammar v2,
see its `GRAMMAR.md`). This branch is based on `feature/format-switch`, where the rule API stores rules in that
format; until that merges into `rule-editor-poc` the older plain-English rules there cannot be evaluated.

Of the seeded rules, the interim `steps-v0` evaluator decides everything except `ohio-tddd` (date-window
`is within`) and `required-documents` (list `lookup`). Those are refused up front and logged as an `error`
(422 `rule_unreadable`), as are `calc`, `raise` and `kind: list` rules. Running them is the engine work of MPL-233.

## Run it locally

Prerequisites: Python 3.11+, Poetry, Docker (for Postgres), and the rule API running.

```bash
cd services/onboard-decision-service
poetry install
cp .env.example .env              # DATABASE_URL -> compose Postgres on :5435; upstreams -> :8004
docker compose up -d db           # Postgres 16 (also creates onboard_decision_test)
poetry run alembic upgrade head
poetry run uvicorn app.main:app --reload --app-dir src --port 8006     # or: pnpm dev
```

Start the rule API first (`services/onboard-rules`, `poetry run uvicorn onboard_rules.main:app --app-dir src
--port 8004`); the fact catalog is served by it too (`CATALOG_URL`) until `fact-catalog-service` exists.

`rule_schema` is not an installed package: pytest puts it on the path (`pythonpath` in `pyproject.toml`), the
Docker image sets `PYTHONPATH`, and `app/__init__.py` adds the repo-relative path for `uvicorn`/`alembic` run
from a checkout.

Whole stack in containers: `docker compose up --build`. The **build context is the repo root** (the image bundles
`rule-schema`; `Dockerfile.dockerignore` replaces the root `.dockerignore` for it):

```bash
docker build -f services/onboard-decision-service/Dockerfile -t mckesson/onboard-decision-service:local .
```

## Tests

```bash
poetry run pytest                                   # unit only; integration tests skip
export TEST_DATABASE_URL=postgresql://decision:decision@localhost:5435/onboard_decision_test
poetry run pytest --cov                             # everything, against real Postgres
poetry run ruff check . && poetry run ruff format --check .
poetry run mypy src alembic tests
```

`TEST_DATABASE_URL` must name a database ending in `_test` (the tests wipe it). Unit tests cover the evaluator,
version selection and both upstream clients (HTTP faked with `httpx.MockTransport`). Integration tests run the
real migrations, check drift (`alembic check`), prove the log is append-only, and exercise `/evaluate` end to
end with in-process fakes for the two upstreams.

## Configuration

See [.env.example](.env.example). Required: `DATABASE_URL`. Upstreams: `RULES_SERVICE_URL`, `CATALOG_URL`,
`UPSTREAM_ACTOR`, `UPSTREAM_TIMEOUT_SECONDS`, `CATALOG_CACHE_TTL_SECONDS` (the catalog is cached; if a refresh
fails the last good copy is used).

## Not done here

- Real engine and executable rule format (MPL-233, with MPL-225).
- Reading `content_json` from `onboard-rules` (not populated today) and a server-side as-of-date lookup.
- Switching `CATALOG_URL` to `fact-catalog-service` (MPL-231) once the onboarding facts are seeded (MPL-235).
- Service-to-service authentication (`X-Actor` is a placeholder), kind/K8s manifests, Azure deployment (MPL-224).
- Temporal `evaluate_rule` Activity (no ticket yet).
