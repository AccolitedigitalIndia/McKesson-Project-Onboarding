# McKesson -- Customer Onboarding Transformation

## Project Overview

It demonstrates AI-assisted onboarding workflows for pharmaceutical distribution customers.

## Stack

| Layer      | Technology                                                                                     |
| ---------- | ---------------------------------------------------------------------------------------------- |
| Web        | React 19, TanStack Router + Query + Form, Tailwind CSS v4, Vite                                |
| API        | FastAPI, Python 3.11+, poetry                                                                  |
| Monorepo   | pnpm 10 + turbo 2                                                                              |
| Auth (PoC) | Supabase Auth (email OTP) on deployed; in-process login for local dev. See ADR-0001 + ADR-0004 |
| Hosting    | Vercel (web); FastAPI on Vercel serverless (PoC)                                               |
| Shared     | `@mckesson/api-types` (Zod schemas), `mckesson-onboard-shared-api` (Pydantic)                  |

## Auth

Local profiles (`python .claude/skills/start-wfc/start_wfc.py [--profile local|local_mock]`, README "Running the Workflow Test Console locally"): `local` (default) is the same as dev and QA (password sign-in on `/login/ba`, `SESSION_BACKEND=db`, cases from the database; run the `reset-local-db` skill first) and `local_mock` uses the mock sign-in (`SIGNIN_GATEWAY=mock`, in-memory sessions, mock cases). Both run with `ENVIRONMENT=local`, refuse a database host that is not this machine, and need `reset-local-db` first (an existing local database must be recreated: the `PWLOGIN_*` and `WFRUNNER_0001` revisions were edited to run locally too, so one already at head never gets them; `reset-local-db` drops only `mckasson_dev`, or a name repeated with `--confirm-name`).

Deployed: **Supabase Auth** (email OTP) as a bridge to Okta at H1 — see ADR-0004. Local dev: the in-process session login (`SESSION_BACKEND=memory`, `ENVIRONMENT=local` only); there is no mock token, and the mock staff sign-in (`SIGNIN_GATEWAY=mock`) exists only with `ENVIRONMENT=local` (profile `local_mock`; `dev` is a deployed environment: no `/docs` there). Tests read the claims of their own test tokens through a stand-in for the signature check (`apps/mckesson-onboard-bff-customer/tests/conftest.py`). Dev, QA and a developer's own machine (`ENVIRONMENT=local`) only (ADR-0009): an email + password sign-in, `POST /auth/password/login` with `/auth/password/status` and `/auth/password/set-password` (`PASSWORD_LOGIN`, page `/login/ba`, `onboard.user_credential`, a per-client request limit on all three, and an admin CSV import at `POST /api/admin/password-users/import`), refused by the app, the chart and the migration anywhere else; it signs in only users who already exist (created by the dev/QA/local-only migration `PWLOGIN_0002`, which also gives `portal.admin` its permissions in dev, QA and local only (production still maps nothing to it); each user chooses a password once on `/login/ba` with a date of birth and two security answers, stored as hashes), through the same session path as Okta. There is no demo mode: the debug controls, the demo seed and the `DEMO_MODE` ownership relaxation were removed, and onboarding sessions are always scoped to their owner. Backend verification is vendor-neutral JWKS (`OIDC_JWKS_URL`/`OIDC_ISSUER`/`OIDC_AUDIENCE`) in `apps/mckesson-onboard-bff-customer/src/app/auth.py`. The claim reader (`auth_core.oidc`) reads `groups` and `org_id` at the top level of the token (Okta shape); it does not read Supabase's `app_metadata.*`, so the Supabase bridge needs those claims copied to the top level.

Sessions (ADR-0006): `packages/python/mckesson-onboard-session-core` keeps server-side sessions in `onboard.user_session` for internal and external users (the browser holds only a cookie; only a hash of its secret is stored), mints short-lived signed service tokens that carry the user, the session and the user's tenants, and reads permissions on every call. A sign-in never activates an account. Delete dead sessions on a schedule with `python -m session_core.purge`. `bff-customer` and `bff-internal` both sign in through the database backend in `packages/python/mckesson-onboard-session-login` (`SessionCoreBackend`, the implementation of `auth-core`'s `SessionBackend` seam). `bff-customer` defaults to `SESSION_BACKEND=db`; `memory` (`auth-core`'s in-process login) is allowed only with `ENVIRONMENT=local`. Staff are pre-provisioned in the database: `bff-internal` never creates a staff row at sign-in, and a staff member with no role gets no session and is refused like any other failure (the failure page with a reference `MCK-AUTH-R01-nnnnn`; `STAFF_PENDING_URL` is no longer used for it).

Authorization (ADR-0007, MPL-351) is deny-by-default and mandatory in every service and environment, through one interceptor in `packages/python/mckesson-onboard-authz-core`: every route declares `@public`, `@authenticated`, `@requires`, `@requires_any` or `@trusted_service`, `assert_routes_declared` refuses to start an app with an undeclared route (a forgotten one at run time is a 403), a service caller is refused on user routes, and permission codes are read from the database on every call (`mckesson_db.access.load_permission_codes`), never from a token; a store error is a 503, never an allow. `bff-customer` (`app/authz.py`), `bff-internal`, `user-service` and `invitation-service` all use it. `user-service` and `invitation-service` refuse trusted calls when `USER_SERVICE_TOKENS` / `INTERNAL_API_KEY` is not set (`user-service` has one key per calling service and each route names the services it admits, `@trusted_service_for`), and an unset `ENVIRONMENT` counts as production. `POST /onboarding/{id}/action` needs the permission of the submitted action type (`ACTION_PERMISSION` in code; pairings pending product confirmation). The customer API refuses to boot in production without `DATABASE_URL`. Mock/Bearer callers must match an existing `onboard.user` row by email (`scripts/link_user.py`). The `wf_runner.access` permission (role `system.wf_runner`, migration `WFRUNNER_0001`, dev, QA and a local database host only) lets staff use the Workflow Test Console through `bff-internal`'s `/wfr` proxy. The `configurator.access` permission gates the configurator-service (read from `user-service` on every call; one permission covers read, edit, approve and publish, and the approver can never be an editor of the draft). `user-service` refuses to give a staff member an internal role (422 `role_has_no_permissions`) unless the role carries at least one active permission, switching a revoked assignment back on included (a removed mapping or an inactive permission counts as none; an external role is exempt); the check reads those rows `FOR SHARE` in the saving transaction, so an edit made at the same moment is waited for, not missed.

Tenancy (ADR-0008): a user belongs to tenants of its own type. Internal tenants are McKesson (`INTERNAL_TENANT_UID`, the super tenant: its members see every tenant's data), Provider Solutions (`PS`, owns the cases of phase 1 and holds new staff) and SES (reserved); all three are reserved uids (`MTIS_0001` creates Provider Solutions and SES and moves McKesson to its uid `…010000`; McKesson was first seeded by 0003 as `…0001`). Any external user can belong to several customer tenants (a contact adding another site; the `user_tenant_primary_only` rule was dropped by migration `MPL971_0001`). `is_primary` (on `user_addon_info`) is per user, not per tenant: a contact has the same role at every site, the database does not limit primaries per tenant (the services do: user-service `PUT /tenants/{uid}/primary-contact` records the first contact of a tenant as its primary, and the runner's `ValidateRecords` check reports `primary_user_conflict` when a tenant with members does not have exactly one primary, from user-service `GET /tenants/{uid}/primary-users`; case-service `validate_records` reports only the data checks), and an external user with no `user_addon_info` row holds no permissions. A staff member's roles are added together over every internal tenant they belong to, and being in the super tenant is visibility only. Who a Team Lead may assign a case to is decided by the assigner's tenant (`mckesson_db.access.owner_pool_tenants`, the same in every environment): a Provider Solutions or SES lead picks an Onboarding Specialist of that tenant, a McKesson lead one of the case's tenant or of the McKesson tenant (the runner asks user-service about each tenant of that pool, `staff_in_pool`); `ASSIGN_0001` seeds `ps_onb_*` and `ses_onb_*` test users (dev, QA, local) for it. `mckesson_db.access.tenant_scope` decides what a caller may see; no tenants means nothing. Only an administrator (`roles.manage`, through the `bff-internal` admin proxy) adds a user to a tenant. `invitation-service` gives an address that already has an account (pending or active) the tenant it is invited to, through `user-service` `POST /users/{uid}/tenants` (a tenant code no tenant has yet creates the customer tenant), and sends no email; asking for a tenant the user already has is a 409 `already_member`, and a disabled user is left alone. It answers 202 `accepted` for a new address and for a linked one; only the calling service learns, from the `X-Address-Had-Account` header, whether the address had an account. The permission matrix (proposed, pending sign-off) is `mckesson_db.permission_matrix`; migration 0011 seeded an earlier version, `ROLE_0001` then removed every role-permission mapping, and `ROLE_0002` mapped only the three roles it created and `ROLE_0003` gave `primary` and `secondary` back `access.send_invitation` and took back what `ROLE_0002` mapped, and `CCD_0002` gave `sales.account_manager` `case.release` (that role is `bd.sales_ae` since `ROLE_0004`, which also renames the key in workflow tasks, outbox rows, queues and draft workflow versions; the engine makes a published version's tasks for the current key, `RENAMED_ROLES` in `workflow_engine.actions`), and `TASK_0001` (in every environment, production included) mapped `queue.view_own`, `queue.view_team`, `task.reassign` and `signoff.business_unit` to the five `<dept>.team_lead` roles (`credit`, `mdm`, `gpo`, `technology`, `customer_success`) and `queue.view_own` and `signoff.business_unit` to the five `<dept>.specialist` roles, and `SALES_0001` gave `bd.sales_ae` `queue.view_own` and `signoff.business_unit`, and `ROLE_0005` (MPL-1265, from the Release 1 permissions sheet; in every environment, production included) mapped `onboarding.specialist` (`queue.view_own`, `document.review`, `envelope.void_request`, `invitation.resend`) and `onboarding.team_lead` (those four plus `queue.view_team`, `task.reassign`, `envelope.void_approve`, `validation.override`, `case.view_cross_team`, and `case.view_all_in_tenant`, which `VIS_0001` skipped because the role held nothing then) and gave `credit.team_lead` `validation.override` and `case.view_cross_team`, and `PERM_0002` gave `onboarding.team_lead` `case.hold` and `case.cancel` (codes `PERM_0001` created; it holds no other mapping the sheet leaves out) (`document.review` for the credit and GPO specialists is deliberately not mapped: the sheet says "not in dev seed"), so only the customer roles, the two onboarding roles, `bd.sales_ae` and those ten department roles hold a permission and every other role holds nothing in the database until a mapping is applied (a role that holds nothing gets no session; `portal.admin` and `system.wf_runner` hold theirs in dev, QA and local only). `packages/python/mckesson-onboard-db/itests/test_roles_at_head.py` lists every role's permissions at head, so a change to a mapping changes that list too, and `docs/Roles_Permissions/` holds the same list as an HTML table for review. Roles carry a `role_type` (`internal` or `external`, required): `user_group` requires the user's type to equal the role's type (`user_group_type_role_match_ck`, migration `WFV22_0001`), so a customer contact can hold an external role there (`external.licensing_compliance`, `external.accounts_payable`) while an external role (`primary`, `secondary` and these) still cannot be given to staff (`user_group_role_fk`). Migration `WF24_0001` (Flow v2.4 external personas, proposed, pending product sign-off) adds the external roles `external.business_operations`, `external.credit_signatory` and `external.gpo_signatory` (the people who may sign a packet) and the permissions `task.complete_own` and `document.sign`, and maps `onboarding.view`, `document.upload`, `task.complete_own` and `document.sign` to the seven customer roles (`itests/test_roles_at_head.py` has the list); only the `primary` and `secondary` mappings take effect today, because `mckesson_db.access.load_permission_codes` gives an external user the permissions of the `primary` or `secondary` group only and does not read `user_group` roles (the mappings of the other five customer roles are stored, and their members still get no session until the loader reads them), and no route checks `task.complete_own` or `document.sign` yet.

Staff tasks and case views (`services/mckesson-onboard-workflow-runner`, `app/visibility.py`, `app/task_types.py`): every department (`credit`, `mdm`, `gpo`, `technology`, `customer_success`) has a `<dept>.team_lead` role (`TASK_0001`, mapped in every environment) and a `<dept>.specialist` role (`TASK_0001` also gives each specialist `queue.view_own` and `signoff.business_unit`, so an assignee can sign in, see their tasks and approve them). A department task goes first to the department's team lead, who assigns it by hand (`POST /tasks/{id}/assign`, only the lead of that department, only to a specialist of that department in the case's tenant). Who sees what is decided in one place, `app/visibility.py`: a person holding `case.view_all_in_tenant` (migration `VIS_0001`: mapped to `onboarding.team_lead` and `portal.admin`, only where the role already holds a permission) and the super tenant see every case and task of their tenants (the permission is read from the database on every call, not the role name); a case owner sees every task of the cases they own; a department lead sees every task of the department; a department specialist sees only the tasks assigned to them; a task assigned to a person is seen only by that person, the department lead, the case owner and the full-view roles; any other role sees its own unassigned tasks. The task routes, the outbox retry, the case view and handoff readiness apply these rules; the document upload applies the same case rule after its tenant scope (a department specialist with no task on the case gets a 404), and the events routes still check only the tenant scope and their permission. A department user may open a case only if it has, or once had, a task for their department. `GET /cases/{id}/view` returns the department view: a template (`config.case_view_template` / `case_view_field` / `case_view_role`, `TASK_0002`; defaults seeded by `TASK_0004` only where `APPLY_WORKFLOW_RELEASES` is true) that `portal.admin` edits in the staff app at `/internal/admin/case-views` (draft, then publish, no second approval; needs `roles.manage`, the administrator's permission). A field can be shown to a department only if it is not personal data and is classified `public` or `internal`. Task types (`config.task_type`, `TASK_0003`, edited at `/configurator/task-types`) are found from the role and title of a new task; a department task that stays unassigned longer than its type allows raises an alert to the lead (`unassigned_alert_count` on the task, log `task_unassigned_alert_raised`, repeated each business day), and a task whose assignee is disabled or loses the role goes back to the lead's queue (`ASSIGNMENT_ALERT_SECONDS`, default 300; `ASSIGNMENT_ALERTS=false` turns the timer off).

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

- **Storage**: customers (and the Okta-user → customer links in `customer_users`) live in PostgreSQL when `DATABASE_URL` is set (Alembic migrations in `packages/python/mckesson-onboard-db`, load with `scripts/seed_customers.py`, link users with `scripts/link_user.py`); with it unset the API falls back to in-memory fixtures. Onboarding sessions/drafts/uploads are still in-memory Python dicts — state does not survive a restart or redeploy.
- **Auth bridges through Supabase rather than Okta directly** — this is a deliberate interim decision (see ADR-0004, planned swap at H1), not a leftover shortcut.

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
- Zod schemas live in `@mckesson/api-types` (`packages/js/api-types/src/schemas/`)
- Pydantic v2 models in `mckesson-onboard-shared-api` (`packages/python/mckesson-onboard-shared-api/src/shared_api/`)
- Never hardcode strings that exist in shared schemas
- Test JWT claim names must match real Okta exactly
- All TypeScript is strict mode
- Tests follow `docs/testing-standard.md` in every project, and `pnpm check:test-layout` checks it on every PR: unit tests in `<project>/tests/` (no database, no network, no running service), integration tests in `<project>/itests/`, shared helpers in an importable `<project>/testing/` package, fixtures in the project-root `conftest.py`, scripts `test` and `test:int`. No `unit`/`integration` subfolders of `tests/`, no `int-test(s)` folder, no `__tests__` folder. A test that opens a database goes in `itests/`; a new project gets this layout from the start
- Python targets 3.11+, uses ruff for linting and formatting
- API path constants defined in `@mckesson/api-types` `api.ts`
- A new route that changes a value or a status carries `@audited(...)` (`audit_core`, ADR-0012): it records what changed, who changed it and when in the append-only `audit.audit_log`. Add it in the same change as the route (ADR-0012 section 4 lists the routes that have it; the others are not yet audited)

## Logging (ADR-0005) — apply to every new feature, route, service or integration

Standard: `knowledge/architecture-decisions/0005-application-logging.md`. Shared module: `packages/python/mckesson-onboard-logging` (`mckesson_logging`). When you add or change backend code, add logging **in the same change**, without being asked. Use the `add-logging` skill for the full checklist.

- Logger: `from mckesson_logging import get_logger`; `log = get_logger(__name__)`. No `print`, no raw `logging.getLogger`, no new logging setup.
- New BFF/service: `configure_logging()` + `CorrelationMiddleware` (see `apps/mckesson-onboard-bff-internal/src/app/main.py`). Every response then carries `x-request-id` and every log line the correlation ID.
- Events are `snake_case` noun + past-tense verb (`onboarding_submitted`); context goes in fields, never in the event string.
- Levels: `WARNING` vs `ERROR` is one question, *can processing carry on?* Yes: `WARNING` (failed or degraded, e.g. a call that will be retried). No: `ERROR` (failed and cannot go further, with exception info). `INFO` lifecycle/business events, state transitions, completed calls and refused requests (`access_denied` is `INFO`); `DEBUG` never relied on in deployed envs.
- Log contract (MPL-1183, ADR-0005 "Log contract"): a fixed envelope on every line (`event`, `category`, `outcome`, `onboarding_id` the case reference, `tenant_id`, `client_ip` (where the request came from, bound by `CorrelationMiddleware`), `duration_ms`, `retry_count`, `target_system`, ...) plus one open `attributes` object; any field not in the envelope is written under `attributes`. Pass `category=` and `outcome=` from the closed lists (`mckesson_logging.Category` / `Outcome`) on new lines; do not reuse them for your own words. Bind the case outside a request with `log_context(onboarding_id=...)`; log an outbound call with `timed_call(...)`. An event the system receives or sends must be on `config.event_definition`.
- Log every state transition, every outbound call (DB, email, Claude API, other services) with `duration_ms` and outcome, and every handled exception. No silent `except`.
- Unhandled errors: do not catch `Exception` just to return 500. The middleware logs `unhandled_exception` and returns the standard envelope `{"error": {"code", "message", "reference"}}` (`ErrorEnvelope` in `mckesson-onboard-shared-api` / `@mckesson/api-types`). Show the `reference` to users in the frontend. Denials (403) are the same: call `register_access_denied_handler(app)` once per BFF and raise `AccessDenied(reason=...)` (or a plain 403); the response keeps `detail` and adds the envelope, and one `access_denied` line is logged. `web-customer` sends any API 403 to `/access-denied` with the reference.
- Never log credentials, tokens, request/response bodies or PII/PHI (names, emails, phone, addresses, DEA/NPI/license numbers). Log ids. The logged user field is `idp_user_id` (Okta `uid`, else `sub`; never an email). Internal `user_id` (iam.user uuid) is logged only once resolved from the database.
- `client_ip`: `CorrelationMiddleware` puts the caller's address on every request line (`mckesson_logging.client_ip`: the Nth `X-Forwarded-For` entry from the right over all header lines, N = `TRUSTED_PROXY_COUNT`, default 1, else the connection peer; only a valid IP is ever logged), so a refusal before sign-in says where it came from. It is unverified when no proxy is in front, and the rate limiter uses the same function. Whether an address counts as PII under this ADR is pending an Identity & Security decision (PR 120): until then do not log it anywhere else.
- Frontend: UI logging is not implemented (deferred, ADR-0005 Phase 2). Do not add a frontend logger, `console.*` logging or error-reference UI unless asked.
- Log files: in a repo checkout backend logs are also appended to `logs/onboard_logs.txt` (git-ignored; `LOG_DIR` to move it, `LOG_TO_FILE=false` to disable; images and tests are stdout-only). UI logs have no file yet: they stay in the browser console.
- Tracing: `init_telemetry(app)` (OpenTelemetry, OTLP export only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set). Outbound httpx calls propagate `traceparent` automatically; do not hand-roll trace headers.
- Not yet built (deferred/placeholder in the ADR): event catalog (AC3, MPL-438), health-check alerting (AC4), all frontend/UI logging (ADR-0005 Phase 2).

## Third-party integrations (ADR-0011) — apply to every new lookup or outside call from a workflow step

Standard: `knowledge/architecture-decisions/0011-third-party-integration-framework.md`. Shared package: `packages/python/mckesson-onboard-3party-integration-core` (`integration_core`). Step-by-step guide, where each setting goes, and the NPI registry as the worked example: its `README.md`. When you add or change a lookup, follow it in the same change, without being asked.

- All calls go through `HttpTransport` (retry, timeouts, rate limit, correlation id). No `requests`, no raw `httpx` in an operation.
- One connector and one response parser per vendor API version, in `services/mckesson-onboard-workflow-runner/src/app/adapters/<vendor>/`. The parser maps the vendor payload to a small normalized `<x>_result`; steps and rules never see the vendor's shape. The reader is tolerant: unknown fields ignored, optional fields become `None`.
- Raise only `IntegrationError` classes (`RetryableError`, `PermanentError`, `AuthError`, `UnexpectedResponseError`, `OutcomeUnknownError`). "Not found" is a result (`not_found`), never an error.
- The operation has a `config.adapter_operation` row (`idempotent`, `default_timeout`); the executor enforces both. Keep the simulated operation's key, inputs and result field when going live.
- Address, API version, timeouts and rate limit are configuration (`<VENDOR>_MODE`, `_BASE_URL`, `_API_VERSION`, `_TIMEOUT_*_SECONDS`, `_RATE_LIMIT_*`), validated at start-up. Secrets only from Key Vault/environment, never in the repo, a log or a database row.
- Failure is modelled in the workflow, not in code: a call that fails for good answers `adapters.lookup.responded` with status `error` and `<x>_failed`; the step's rules raise the task (team lead: Retry / Ignore).
- Never log or show inputs, answers, bodies, vendor error text or NPI/DEA/licence numbers. A note shown in the Inbox is our own wording.
- Tests with no network: parser, connector through `httpx.MockTransport`, factory registration, failure answer. Dev and QA stay simulated unless the vendor is public and needs no credentials (the NPI registry).
- Nothing vendor-specific in the engine, the executor or the outbox.

## Deferred / Not Yet Built

These were PoC non-goals; now that this is production, treat them as open backlog items rather than permanent exclusions — scope/priority on each needs an explicit decision, not an assumption:

- Direct Okta JWKS verification — currently bridged via Supabase (see ADR-0004, planned for H1)
- Supabase Postgres / RLS / Edge Functions — only Supabase Auth is used today
- Workflow orchestration is Temporal (ADR-0010, `services/mckesson-onboard-workflow-runner/src/app/temporal/`, `WORKER_ENGINE=temporal`): one workflow per case; the inbox consumer, action executor and scheduler were removed. The older custom engine in `apps/mckesson-onboard-bff-customer/src/app/workflow/` and `workflows/` is separate and unchanged; Okta events and email bounces are still handled in the BFF
- DocuSign integration
- BPMN / Camunda

## Monorepo Structure

Full map with per-area detail: `PROJECT_STRUCTURE.md`.

```
apps/
  web-customer/   -- React 19 + Vite frontend (sign-in, onboarding, chat, execution hub, /internal views, /dev previews)
  web-internal/   -- React 19 + Vite frontend (internal experience; scaffold, no pages yet)
  mckesson-onboard-bff-customer/ -- FastAPI backend (onboarding, Okta IDX sign-in/activation/recovery, Okta event hook, legal, LLM tool loop, workflow engine in `workflows/`)
  mckesson-onboard-bff-internal/ -- FastAPI backend (internal experience; admin and `me` routes, staff access, health; `/public-docs`, the `docs/public` folder browsable without a sign-in, dev and QA only: `PUBLIC_DOCS`)
services/
  mckesson-onboard-timer-listener/ -- Internal service: receives the timer messages the workflow runner scheduled on Azure Service Bus and posts each, when due, to the runner's `POST /timer-events` (no database; Service Bus carrier only, not the Temporal path)
  mckesson-onboard-user-service/ -- Internal service: users, tenants, roles/permissions in the `onboard` schema (port 8003; runs no migrations)
  mckesson-onboard-invitation-service/ -- Internal service: invites a user via user-service and Okta (no database of its own)
  mckesson-onboard-workflow-runner/ -- Internal service: runs the workflow controller for each onboarding on Temporal (one workflow per case) and sends the actions it decides on; touches the `runtime` schema only (identity from user-service, the workflow definition from configurator-service); its console APIs serve the Workflow Test Console (WFC) in web-internal
  mckesson-onboard-case-service/ -- Internal service: the case and its records (accounts, start values, identifiers, external refs), REST, port 8006; its callers are the workflow runner (cases, and a read of the onboarding settings) and the staff API `bff-internal` (the onboarding settings only, `/onboarding-settings`). It also owns the onboarding settings and writes three `config` tables for them (ADR-0013). Tenants and the primary contact are made by user-service (`POST /tenant`, `PUT /tenants/{uid}/primary-contact`), not by the runner
  mckesson-onboard-rules/ -- Internal service: the rule definitions (config.* tables) behind the rule editor
  mckesson-onboard-configurator-service/ -- Internal service: owns the `config` schema, except the three tables case-service writes for the onboarding settings (ADR-0013) (the Configurator and the read API of the workflow runner; port 8010)
  mckesson-onboard-mcp/ -- MCP server that gives Claude the rule and engine tools; holds no rules or business logic (port 8005)
packages/
  js/
    api-types/    -- Shared TypeScript schemas, auth, env, API paths
    auth/         -- Frontend auth helpers
    design-tokens/ -- Design system tokens
    ui/           -- Shared React components (Button, TextField, CodeInput, Modal, LegalPage, StatusPage, ...)
  python/
    mckesson-onboard-shared-api/ -- Shared Python Pydantic models
    mckesson-onboard-db/ -- The database: SQLAlchemy models (`mckesson_db`) + Alembic migrations: a baseline (`migrations/baseline/` tables and indexes SQL, revisions `BASE_0001` and `BASE_0002`) and the environment-gated data revisions after it; the 72 revisions before it are in `migrations/archive/` (belongs to no service)
    mckesson-onboard-logging/ -- Shared structlog config, correlation middleware, error envelope, PII masking (ADR-0005)
    mckesson-onboard-session-core/ -- Server-side sessions (Postgres), service tokens, Okta token reader, session purge (ADR-0006)
    mckesson-onboard-auth-core/ -- OIDC/JWKS verification, routing, in-process `session_login` (memory backend, DPoP, cookies)
    mckesson-onboard-okta-client/ -- Okta Users API client: retry/back-off, redaction, exchange archive
    mckesson-onboard-workflow-engine/ -- `workflow_engine`: the workflow controller as a pure library (no I/O): snapshot in, state in, Decision out (structure only so far)
    mckesson-onboard-session-login/ -- Database sign-in backend and cookie resolver shared by both BFFs (ADR-0007)
    mckesson-onboard-authz-core/ -- The shared authorization interceptor: route declarations, start-up audit, DB permission source (ADR-0007)
    mckesson-onboard-audit-core/ -- The audit store: the `@audited` route decorator and the append-only `audit.audit_log` writer (ADR-0012, MPL-1184)
    mckesson-onboard-3party-integration-core/ -- `integration_core`: calls to third-party systems from workflow steps: errors, retry, rate limit, HTTP transport, exchange record (ADR-0011; archived by `packages/python/blob-storage/mckesson-onboard-3party-integration-storage` to Azure Blob when `INTEGRATION_AUDIT_ENABLED` is true, best-effort, bodies only for an adapter that sets `store_bodies`)
infra/
  docker/         -- Web Dockerfile + nginx SPA config (BFF/service Dockerfiles sit beside each app)
  k8s/local/      -- kind cluster, kustomize manifests, db-migrate and seed jobs, local-cluster script
scripts/
  codegen/      -- Contract drift checker
  winit-validate.js  -- Import validation
  winit-python.js    -- Python package installer
  build-python.js    -- Poetry lock check + wheel build
  db-migrate.js      -- Migration runner
  preflight.sh       -- Preflight checks
  mypy-per-package.py -- Per-package mypy runner
docs/             -- Okta setup, change requests, email templates, audit, traceability, CI notes; `docs/public/` is the published set (designs, component diagram), served at `/public-docs` in dev and QA
knowledge/        -- ADRs, context notes, ER diagram
```

## Key Files

- `PROJECT_STRUCTURE.md` -- Map of the repo, services and packages
- `knowledge/architecture-decisions/0005-application-logging.md` -- Logging, errors and telemetry standard
- `knowledge/architecture-decisions/0006-server-side-sessions.md` -- Server-side sessions
- `knowledge/context/invitation-demo-gaps.md` -- Invitation demo gaps
- `docs/okta-setup.md` and `docs/change-requests/` -- Okta configuration and change requests
- `knowledge/architecture-decisions/0007-shared-authorization-interceptor.md` -- Authorization, deny by default
- `knowledge/architecture-decisions/0011-third-party-integration-framework.md` -- Third-party integrations: errors, retry, timeouts, failure answer, configuration
- `packages/python/mckesson-onboard-3party-integration-core/README.md` -- How to add a lookup that follows the framework, where each setting goes, the NPI registry as the example
- `services/mckesson-onboard-workflow-runner/itests/db/README.md` -- Workflow releases as Alembic revisions (`WFR_*`): generator, same-sprint vs new-sprint, approver, `APPLY_WORKFLOW_RELEASES`, and the retry Job (`infra/devops/jobs/workflow-release-retry.yaml`) when no admin existed at deploy time
- `docs/testing-standard.md` -- Where tests live (`tests/`, `itests/`, `testing/`) and how it is enforced

## Testing layout

See `docs/testing-standard.md`. Summary: `tests/` unit, `itests/` integration, `testing/` helpers, root `conftest.py`; `apps/mckesson-onboard-bff-customer/tests/evals/` and the repo-root `tests/` (rule-engine/live) are the only listed exceptions (`scripts/test-layout-exceptions.json`).

## Commands

```bash
pnpm dev          # Apply migrations (when DATABASE_URL is set), then start all dev servers
pnpm build        # Build everything: JS, Python packages (wheel + lock check), then migrations when DATABASE_URL is set
pnpm lint         # Lint TypeScript
pnpm lint:python  # Lint Python with ruff (covers the BFFs, the shared packages, the workflow runner and the configurator-service; not the other services/* or okta-client)
pnpm typecheck    # TypeScript typecheck
pnpm test         # Run the unit tests of every project (tests/)
pnpm test:int     # Run the integration tests (itests/; need a throwaway database, see docs/testing-standard.md)
pnpm check:test-layout  # Every test is where docs/testing-standard.md puts it
pnpm check        # Lint + typecheck + test
pnpm verify       # The full gate: lint, typecheck, tests, migration tests, JS + Python builds (no migrations run)
pnpm format       # Format with prettier
pnpm winit        # Full workspace init (install + validate + build + python + migrations when DATABASE_URL is set)
pnpm db:migrate   # Apply the database migrations (needs DATABASE_URL, env or apps/mckesson-onboard-bff-customer/.env)
pnpm typecheck:authz / typecheck:login / typecheck:audit   # mypy for authz-core / session-login / audit-core
pnpm test:authz / test:login / test:audit             # pytest for authz-core / session-login / audit-core
pnpm db:test      # Model + migration tests (integration ones need TEST_DATABASE_URL, a throwaway database)
pnpm build:python # Check poetry locks and build the Python packages
```
