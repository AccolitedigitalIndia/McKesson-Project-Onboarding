# Project Structure

McKesson customer onboarding transformation: AI-assisted onboarding for pharmaceutical distribution customers (hero customer: Patel Ophthalmology / Dr. Amit Patel). pnpm 10 + turbo 2 monorepo, mixing a TypeScript/React frontend with Python/FastAPI backends.

> Generated from the repository layout on branch `wf-engine/impl`. `CLAUDE.md` remains the source of truth for conventions; this file is a map. Where the two differ, the code on disk wins (see [Drift from CLAUDE.md](#drift-from-claudemd)).

## Architecture at a glance

```
 Browser
   |
   +-- apps/web-customer  (React 19, Vite)      customer onboarding + sign-in + /internal/* views
   +-- apps/web-internal  (React 19, Vite)      internal experience (scaffold)
          |  HTTP (cookie session / JWT)
          v
   +-- apps/mckesson-onboard-bff-customer  (FastAPI)             onboarding, sign-in, legal, LLM chat, workflows, Okta events
   +-- apps/mckesson-onboard-bff-internal  (FastAPI)             staff admin / "me" routes (small)
          |  internal HTTP (service tokens / X-API-Key)
          v
   +-- services/mckesson-onboard-user-service        users, tenants, roles, permissions (owns writes to onboard.user*, onboard.tenant and the Salesforce Account number of a tenant in runtime.tenant_id)
   +-- services/mckesson-onboard-case-service        onboarding cases: the case, its sites, start values, identifiers, workflow init/start (owns writes to runtime.onboarding_case*, external_ref and the NPI row of runtime.tenant_id; the case's primary_user_uid must be a member of its tenant)
   +-- services/mckesson-onboard-invitation-service  invites a user via user-service + Okta (no DB of its own)
          |
          v
   PostgreSQL  (schema managed ONLY by packages/python/mckesson-onboard-db, Alembic)
   Okta (IdP, events hook) / Supabase Auth (interim bridge) / Azure Communication Services (email) / Claude API
```

## Top level

| Path | Purpose |
| --- | --- |
| `apps/` | Deployable apps: two web frontends, two BFFs |
| `services/` | Internal-only backends behind the BFFs |
| `packages/js/` | Shared TypeScript packages |
| `packages/python/` | Shared Python packages |
| `infra/` | Dockerfiles, nginx config, local Kubernetes (kind) manifests |
| `scripts/` | Workspace tooling (init, build, migrate, codegen, preflight, mypy) |
| `docs/` | Okta setup, change requests, email templates, audit/traceability, CI notes; `docs/public/` is published at `/public-docs` (dev and QA, no sign-in) |
| `knowledge/` | ADRs (0005 logging, 0006 sessions), context notes, ER diagram |
| `.claude/` | Agents (python/react/generic reviewers), `/review-code` command, skills (add-logging, github-security-fixer) |
| `package.json`, `turbo.json`, `pnpm-workspace.yaml` | Workspace root (members: `apps/*`, `services/*`, `packages/js/*`, `scripts/*`) |
| `pyproject.toml`, `.pre-commit-config.yaml`, `eslint.config.js`, `.prettierrc` | Shared lint/format config (ruff, ESLint, Prettier) |

## apps/

### `web-customer/` — customer frontend
React 19, TanStack Router (file-based) / Query / Form, Tailwind v4, Vite.

- `src/routes/` — `login/*` (password, passkey, verify, locked, not-activated, ...), `activate`, `recovery`, `legal`, `no-access`, `home`; `onboarding/*` (welcome, step-1..3, chat, upload, review, execution-hub, status-updates); `internal/*` (dashboard, pipeline, customer detail/comms); `dev/*` (design-system, showcase, legal/status page previews).
- `src/components/` — grouped by feature: `onboarding/` (chat, execution-hub, review, status, step1, upload, welcome), `signin/`, `auth/`, `legal/`, `internal/`, `layout/`, `common/` (+ `form/`), `dev/`.
- `src/hooks/` (TanStack Query hooks: onboarding, session, signin, legal), `src/services/`, `src/lib/` (auth, internal), `src/store/`, `src/utils/`, `src/styles/`, `src/content/`.

### `web-internal/` — internal frontend
Scaffold: `src/components/app`, `src/lib`, `src/hooks`, `src/styles`. Admin section: `/internal/admin` (roles) and `/internal/admin/console`, the Workflow Test Console (`src/components/console`, `src/lib/wfConsoleApi.ts`; dev and QA only, reached through bff-internal's `/wfr` proxy; tabs: Read me, Workflows, Start, Inbox, Outbox, Action Register (`ActionRegisterTab`) and Configurator Engine (`ConfiguratorTab`, `ConfiguratorEditors`), all implemented).

### `mckesson-onboard-bff-customer/` — customer backend (FastAPI, Poetry, port set via env)
`src/app/`:

| Area | Contents |
| --- | --- |
| `main.py`, `auth.py`, `access.py`, `limiter.py`, `logging.py`, `debug_controls.py`, `service_calls.py` | App wiring, JWKS verification, rate limiting, `DEMO_MODE` debug controls, calls to internal services |
| `routes/` | `auth`, `current_user`, `customer`, `onboarding`, `requirements`, `intake`, `documents`, `validation`, `insights`, `brokers`, `legal`, `okta_events`, `health`, `debug`, `guard_demo` |
| `signin/` | Okta IDX sign-in gateway (`okta_idx_gateway`, `mock_gateway`), activation and recovery routers, password policy, transactions, audit |
| `session_backend/` | `SessionCoreBackend` (DB sessions, ADR-0006), selector via `SESSION_BACKEND` |
| `okta_events/` | Event-hook processor factory + processors (e.g. `password_set`) |
| `workflow/` | Onboarding state machine, activation, demo seed |
| `workflows/` | Workflow engine (`engine`, `runtime`, `registry`, `markdown_parser`) with `definitions/` — the current branch's focus |
| `llm/` | Claude client, tool-use loop, prompts, tool registry, workflow tools |
| `rules/` | Archetype classifier, confidence scoring |
| `legal/` | Legal document sources, sanitizing, service |
| `email/` | Azure Communication Services client |
| `data/`, `db/` | Customer repo/store (Postgres or in-memory fixtures), `seed_sessions.json`, DB engine/models |

Also `scripts/` (seed customers, link users), `tests/` (unit), `itests/` (integration), `testing/` (helpers), `Dockerfile`, `.env.local` / `.env.dev`.

### `mckesson-onboard-bff-internal/` — internal backend (FastAPI)
`routes/admin.py`, `routes/me.py`, `staff_access.py`, `mock_federation.py`, `deps.py`, `db/engine.py`. Reference implementation of `configure_logging()` + `CorrelationMiddleware`.

## services/

| Service | Role |
| --- | --- |
| `mckesson-onboard-user-service` (port 8003) | CRUD for users, tenants (`onboard.user_tenant`), roles/permissions (`auth-groups`, `auth-permissions`, `user-groups`), staff access lookup, Okta linkage fields, soft delete. Runs no migrations. Has a Postman collection. |
| `mckesson-onboard-case-service` (port 8006) | The onboarding case and what is recorded on it (`/cases...`), and the onboarding settings (`/onboarding-settings`; it writes `config.onboarding_settings`, `config.reason_code`, `config.data_field` and `config.config_change_log` for them, ADR-0013). Called by the workflow runner (cases, and a read of the settings) and by the staff API `bff-internal` (the settings only). Same layering as user-service. |
| `mckesson-onboard-workflow-runner` | Runs the workflow controller (`packages/python/mckesson-onboard-workflow-engine`) for each onboarding: inbox consumer, evaluation, timer poller, daily sweep, outbox executor. It touches the `runtime` schema only: identity comes from the user-service and the workflow definition from the configurator-service. Its console APIs (`/cases`, `/inbox`, ...) serve the Workflow Test Console in web-internal. |
| `mckesson-onboard-configurator-service` | Owns the `config` schema, except the three tables case-service writes for the onboarding settings (ADR-0013) (port 8010): the Configurator (`/configurator/...`, for the staff BFF) and the read API the workflow runner uses at run time (published snapshots, event catalogue, parameters, data fields, adapters, templates; ETag + cache headers). Reads no other schema; who may configure is asked of the user-service. The workflow runner reads `config` only through this service (it touches `runtime` only). |
| `mckesson-onboard-scan-service` | `POST /scan`: virus-scans an uploaded file with ClamAV for the customer API (API key, port 8011). No database. |
| `mckesson-onboard-invitation-service` | `POST /invitationService`: records an `invited` user via user-service, has Okta send the invitation email. No database; uses `okta-client`. |

## packages/

### JavaScript (`packages/js/`)
| Package | Purpose |
| --- | --- |
| `api-types` (`@mckesson/api-types`) | Zod schemas (`src/schemas/`), API path constants, auth, env, testing helpers |
| `auth` | Frontend auth helpers |
| `design-tokens` | Design system tokens |
| `ui` | Shared components: Button, TextField, CodeInput, Modal, LegalPage, StatusPage, UnauthLayout, AppHeader, RequirementList, ... |
| `workflows` | Temporal adapter interfaces (in-memory stubs) |

### Python (`packages/python/`)
| Package | Purpose |
| --- | --- |
| `mckesson-onboard-shared-api` (`shared_api`) | Shared Pydantic v2 models |
| `mckesson-onboard-db` (`mckesson_db`) | SQLAlchemy models (tenant, user, user_tenant, access, session) + Alembic migrations `0001`–`0009`; unit and integration tests |
| `mckesson-onboard-logging` (`mckesson_logging`) | structlog config, correlation middleware, error envelope, PII masking, OpenTelemetry (ADR-0005) |
| `mckesson-onboard-session-core` | Server-side sessions, service tokens, permissions, guard, Okta token reader, purge (ADR-0006) |
| `mckesson-onboard-auth-core` | OIDC verification, routing, and the in-process `session_login` (memory backend, DPoP, cookies) |
| `mckesson-onboard-workflow-engine` (`workflow_engine`) | The workflow controller as a pure library: a published snapshot and the state of one onboarding in, a `Decision` out. No database, HTTP or clock. Structure only so far. |
| `mckesson-onboard-okta-client` | Okta Users API client with retry, redaction, exchange archive |
| `mckesson-onboard-jobs` (`onboard_jobs`) | Scheduled jobs: `run_job` records every run in `onboard.job_run`; the first job lists users with no sign-in for N days (MPL-1172). Scheduled by a Temporal Schedule in the workflow runner |

## infra/ and scripts/

- `infra/docker/` — `web.Dockerfile`, `nginx-spa.conf`. BFF/service Dockerfiles live beside each app.
- `infra/k8s/local/` — kind cluster config, kustomize manifests (postgres, both BFFs, both webs), `db-migrate` and `bff-customer-seed` jobs, `toolbox/local-cluster.sh`.
- `scripts/` — `winit-validate.js`, `winit-python.js`, `build-python.js`, `db-migrate.js`, `preflight.sh`, `mypy-per-package.py`, `gen_service_keys.py`, `codegen/generate-ts-contracts.ts` (contract drift checker).

## Common commands

```bash
pnpm winit        # full init: install, validate, build, python deps, migrations
pnpm dev          # apply migrations (if DATABASE_URL set) + all dev servers
pnpm check        # lint + typecheck + test (turbo)
pnpm verify       # full gate incl. python lint/typecheck, db + session tests, builds
pnpm lint:python  # ruff
pnpm db:migrate   # apply Alembic migrations (needs DATABASE_URL)
pnpm db:test      # model + migration tests (TEST_DATABASE_URL for integration)
pnpm test:evals   # bff-customer LLM evals
pnpm test:int     # integration tests of every project (itests/)
pnpm check:test-layout  # test layout check (docs/testing-standard.md)
```

## Key conventions (from CLAUDE.md)

- TanStack Query for server state (no raw `fetch` in components); TanStack Router file-based routes; TanStack Form.
- Zod schemas in `@mckesson/api-types`, Pydantic in `mckesson-onboard-shared-api`; never hardcode strings that exist in shared schemas.
- TypeScript strict; Python 3.11+, ruff.
- Backend changes ship with logging in the same change (ADR-0005): `mckesson_logging.get_logger`, `snake_case` noun+past-tense events, no PII/secrets, no `print`, no frontend logging.
- Auth: Supabase OTP bridge on deployed, mock JWT locally (`ENVIRONMENT` + `MOCK_AUTH`); `DEMO_MODE` is a separate flag. Sessions per ADR-0006 when `SESSION_BACKEND=db`.
- Customer archetypes: `healthcare_network`, `gpo`, `independent_pharmacy`, `ltc_facility`, `other`.

## Drift from CLAUDE.md

Things on disk that CLAUDE.md's structure section does not mention (or mentions differently):

- Not listed: `services/mckesson-onboard-user-service`, `services/mckesson-onboard-case-service`, `services/mckesson-onboard-invitation-service`, `packages/js/{auth,design-tokens,ui}`, `packages/python/{auth-core,okta-client}`, `docs/`.
- CLAUDE.md lists `knowledge/context/poc-scope.md`, `knowledge/implementation-plans/poc-task-breakdown.md`, and ADRs 0001/0004, but only ADRs 0005 and 0006 and `context/invitation-demo-gaps.md` exist in `knowledge/`.
- `bff-customer` has grown beyond the "onboarding" description: Okta IDX sign-in, activation/recovery, Okta event hook, legal pages, and a workflow engine (`workflows/`).
- `pnpm lint:python` does not cover `services/*` or `okta-client`.
