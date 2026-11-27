# McKesson -- Customer Onboarding Transformation

## Project Overview

It demonstrates AI-assisted onboarding workflows for pharmaceutical distribution customers.

## Stack

| Layer      | Technology                                                                                       |
| ---------- | ------------------------------------------------------------------------------------------------ |
| Web        | React 19, TanStack Router + Query + Form, Tailwind CSS v4, Vite                                  |
| API        | FastAPI, Python 3.11+, poetry                                                                    |
| Monorepo   | pnpm 10 + turbo 2                                                                                |
| Auth (PoC) | Supabase Auth (email OTP) on deployed; mock JWT for local dev and tests. See ADR-0001 + ADR-0004 |
| Hosting    | Vercel (web); FastAPI on Vercel serverless (PoC)                                                 |
| Shared     | `@lasso/api-types` (Zod schemas), `lasso-schemas` (Pydantic)                                     |

## Auth

Deployed: **Supabase Auth** (email OTP) as a bridge to Okta at H1 — see ADR-0004. Local dev and tests: mock JWT (`/auth/mock-token`) gated on `ENVIRONMENT=local|development|dev` AND `MOCK_AUTH=true`. `DEMO_MODE` is a separate flag that (a) registers `/debug/controls` and (b) relaxes per-user ownership on the onboarding lane — `/save` and `/submit` coerce the ownership key to `user-demo`, while `/{id}/status` and `/{id}/action` skip the ownership check directly (same outcome, different mechanisms). Without DEMO_MODE, those routes 404 a request against a seeded session unless the caller's `sub` is `user-demo` (the mock-token route derives `sub` from the email's local-part, so `demo@example.com` maps to `user-demo` — the user that owns every seeded session in `apps/bff-customer/src/app/data/seed_sessions.json`). Backend verification is vendor-neutral JWKS (`OIDC_JWKS_URL`/`OIDC_ISSUER`/`OIDC_AUDIENCE`) in `apps/bff-customer/src/app/auth.py`. Claim reader prefers `app_metadata.{groups,org_id}` (Supabase shape) with top-level fallback (Okta/Auth0/WorkOS shape).

Sessions (ADR-0006): `packages/python/session-core` keeps server-side sessions in `onboard.user_session` for internal and external users (the browser holds only a cookie; only a hash of its secret is stored), mints short-lived signed service tokens that carry the user, the session and the user's tenants, and reads permissions on every call. A sign-in never activates an account. Delete dead sessions on a schedule with `python -m session_core.purge`. `bff-customer` uses it when `SESSION_BACKEND=db` (default `memory` keeps `auth-core`'s in-process login; `bff-internal` still uses that); `auth-core`'s `SessionBackend` is the seam, `SessionCoreBackend` in `apps/bff-customer/src/app/session_backend/` the database implementation, and `ServiceGuard` the service-side route guard (app-wide in `user-service`: every route declares `@public`, `@trusted_service` or `@requires`, and the service refuses to start otherwise). Authorization is deny-by-default in every backend (MPL-351): `bff-customer` routes declare `@public`, `@authenticated`, `@requires` or `@requires_any` (`app/authz.py`; permission codes are checked against the database on every call when `SESSION_BACKEND=db`, otherwise only the declaration and the sign-in are enforced), and `bff-internal` refuses to start with a route that has no `require_permission`/`require_role` (`app/route_audit.py`). The permission matrix (proposed, pending sign-off) is `mckesson_db.permission_matrix`, seeded by migration 0010.

## Archetypes

Customer archetypes drive requirements configuration:

- `healthcare_network`
- `gpo`
- `independent_pharmacy`
- `ltc_facility`
- `other`

## Hero Customer

Patel Ophthalmology / Dr. Amit Patel -- used for all demo scenarios and test data.

## Scope

Production system (graduated from the original PoC build). Known gaps carried over from the PoC phase, not yet resolved:

- **Storage**: customers (and the Okta-user → customer links in `customer_users`) live in PostgreSQL when `DATABASE_URL` is set (Alembic migrations in `packages/python/db-migrations`, load with `scripts/seed_customers.py`, link users with `scripts/link_user.py`); with it unset the API falls back to in-memory fixtures. Onboarding sessions/drafts/uploads are still in-memory Python dicts — state does not survive a restart or redeploy.
- **Auth bridges through Supabase rather than Okta directly** — this is a deliberate interim decision (see ADR-0004, planned swap at H1), not a leftover shortcut.

`DEMO_MODE` env var enables `/debug/controls` endpoint and relaxes onboarding-lane data ownership (see Auth section above) — this is a demo/debug utility flag, not inherently PoC-only, but confirm it stays off in real deployed environments.

## Lanes

| Lane | Owner    | Focus                                |
| ---- | -------- | ------------------------------------ |
| P0   | Chris    | Platform and DevX                    |
| B1   | Owen     | Backend API + L1 AI integration      |
| L1   | Owen     | AI-powered features (shared with B1) |
| U1   | Le'Rhone | UI components and pages              |
| F1   | Le'Rhone | Frontend flows (shared with U1)      |
| M1   | Manali   | Internal experience                  |
| I1   | Ranjani  | Integration layer                    |
| Q1   | shared   | Quality and testing                  |

## Conventions

- TanStack Query for all server state (no raw fetch in components)
- TanStack Router for file-based routing (`apps/web-customer/src/routes/`)
- TanStack Form for form state management
- Zod schemas live in `@lasso/api-types` (`packages/js/api-types/src/schemas/`)
- Pydantic v2 models in `lasso-schemas` (`packages/python/schemas/src/shared_api/`)
- Never hardcode strings that exist in shared schemas
- Mock JWT claim names must match real Okta exactly
- `DEMO_MODE` env enables `/debug/controls`
- All TypeScript is strict mode
- Python targets 3.11+, uses ruff for linting and formatting
- API path constants defined in `@lasso/api-types` `api.ts`


## Logging (ADR-0005) — apply to every new feature, route, service or integration

Standard: `knowledge/architecture-decisions/0005-application-logging.md`. Shared module: `packages/python/logging` (`onboard_logging`). When you add or change backend code, add logging **in the same change**, without being asked. Use the `add-logging` skill for the full checklist.

- Logger: `from onboard_logging import get_logger`; `log = get_logger(__name__)`. No `print`, no raw `logging.getLogger`, no new logging setup.
- New BFF/service: `configure_logging()` + `CorrelationMiddleware` (see `apps/bff-internal/src/app/main.py`). Every response then carries `x-request-id` and every log line the correlation ID.
- Events are `snake_case` noun + past-tense verb (`onboarding_submitted`); context goes in fields, never in the event string.
- Levels: `INFO` lifecycle/business events and state transitions; `WARNING` recoverable/degraded; `ERROR` failures needing attention, with exception info; `DEBUG` never relied on in deployed envs.
- Log every state transition, every outbound call (DB, email, Claude API, other services) with `duration_ms` and outcome, and every handled exception. No silent `except`.
- Unhandled errors: do not catch `Exception` just to return 500. The middleware logs `unhandled_exception` and returns the standard envelope `{"error": {"code", "message", "reference"}}` (`ErrorEnvelope` in `lasso-schemas` / `@lasso/api-types`). Show the `reference` to users in the frontend. Denials (403) are the same: call `register_access_denied_handler(app)` once per BFF and raise `AccessDenied(reason=...)` (or a plain 403); the response keeps `detail` and adds the envelope, and one `access_denied` line is logged. `web-customer` sends any API 403 to `/access-denied` with the reference.
- Never log credentials, tokens, request/response bodies or PII/PHI (names, emails, phone, addresses, DEA/NPI/license numbers). Log ids. The logged user field is `idp_user_id` (Okta `uid`, else `sub`; never an email). Internal `user_id` (iam.user uuid) is logged only once resolved from the database.
- Frontend: UI logging is not implemented (deferred, ADR-0005 Phase 2). Do not add a frontend logger, `console.*` logging or error-reference UI unless asked.
- Log files: in a repo checkout backend logs are also appended to `logs/onboard_logs.txt` (git-ignored; `LOG_DIR` to move it, `LOG_TO_FILE=false` to disable; images and tests are stdout-only). UI logs have no file yet: they stay in the browser console.
- Tracing: `init_telemetry(app)` (OpenTelemetry, OTLP export only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set). Outbound httpx calls propagate `traceparent` automatically; do not hand-roll trace headers.
- Not yet built (deferred/placeholder in the ADR): event catalog (AC3, MPL-438), health-check alerting (AC4), all frontend/UI logging (ADR-0005 Phase 2).

## Deferred / Not Yet Built

These were PoC non-goals; now that this is production, treat them as open backlog items rather than permanent exclusions — scope/priority on each needs an explicit decision, not an assumption:

- Direct Okta JWKS verification — currently bridged via Supabase (see ADR-0004, planned for H1)
- Supabase Postgres / RLS / Edge Functions — only Supabase Auth is used today
- Temporal durable workflow engine — `packages/js/workflows` only has in-memory stubs today
- DocuSign integration
- BPMN / Camunda

## Monorepo Structure

```
apps/
  web-customer/   -- React 19 + Vite frontend (customer onboarding)
  web-internal/   -- React 19 + Vite frontend (internal experience; scaffold, no pages yet)
  bff-customer/   -- FastAPI backend (customer onboarding)
  bff-internal/   -- FastAPI backend (internal experience; scaffold, health route only)
services/
  example-service/ -- Reference scaffold for an internal-only backend behind a BFF (not wired up; see services/README.md)
packages/
  js/
    api-types/    -- Shared TypeScript schemas, auth, env, API paths
    workflows/    -- Temporal adapter interfaces (in-memory for PoC)
  python/
    schemas/      -- Shared Python Pydantic models
    db-migrations/ -- The database: SQLAlchemy models (`mckesson_db`) + Alembic migrations (belongs to no service)
    logging/      -- Shared structlog config, correlation middleware, error envelope, PII masking (ADR-0005)
    session-core/ -- Server-side sessions (Postgres), service tokens, Okta token reader, session purge (ADR-0006)
infra/
  pulumi/         -- Azure infrastructure (Pulumi TypeScript)
scripts/
  codegen/      -- Contract drift checker
  winit-validate.js  -- Import validation
  winit-python.js    -- Python package installer
  mypy-per-package.py -- Per-package mypy runner
```

## Key Files

- `knowledge/context/poc-scope.md` -- PoC scope and constraints
- `knowledge/implementation-plans/poc-task-breakdown.md` -- Full task breakdown
- `knowledge/architecture-decisions/0001-auth-provider-okta.md` -- Auth provider decision
- `knowledge/architecture-decisions/0005-application-logging.md` -- Logging, errors and telemetry standard

## Commands

```bash
pnpm dev          # Apply migrations (when DATABASE_URL is set), then start all dev servers
pnpm build        # Build everything: JS, Python packages (wheel + lock check), then migrations when DATABASE_URL is set
pnpm lint         # Lint TypeScript
pnpm lint:python  # Lint Python with ruff
pnpm typecheck    # TypeScript typecheck
pnpm test         # Run all tests
pnpm check        # Lint + typecheck + test
pnpm verify       # The full gate: lint, typecheck, tests, migration tests, JS + Python builds (no migrations run)
pnpm format       # Format with prettier
pnpm winit        # Full workspace init (install + validate + build + python + migrations when DATABASE_URL is set)
pnpm db:migrate   # Apply the database migrations (needs DATABASE_URL, env or apps/bff-customer/.env)
pnpm db:test      # Model + migration tests (integration ones need TEST_DATABASE_URL, a throwaway database)
pnpm build:python # Check poetry locks and build the Python packages
```
