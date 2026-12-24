# Codebase review — December 2026

Branch reviewed: `WF_V2.3_Sree` (at `b3efe46e`). Read-only: nothing was run, no database or cluster was touched.

**How it was made.** Seven reviewers each read one area (workflow engine and runner; BFFs, auth and services; database and migrations; frontends; infra and CI; overall design; pipeline and deployment in depth). Each claim was checked in the code by the reviewer that made it. The lead spot-checked four of them again (see "Confidence"). Line numbers are approximate where a reviewer only grepped.

---

## 1. Summary

The structure is sound. The design rules that matter are mostly enforced: the runner writes only `runtime.*`, reads `config` only through the configurator-service, reads no `onboard.*` table, and authorization is deny-by-default through one interceptor. **No new microservice is needed.** The system is a modular monolith in microservice packaging, and more services would add operating cost with no scale reason.

What needs work falls into five themes:

1. **Authorization gaps that opened when `TASK_0001` gave every department role permissions in production.** Several routes check only tenant scope, not who may see the case.
2. **Free-text `for_role` and drift between the database models and the migrations.**
3. **A pipeline that can ship an untested or unreversible build** (no CI gate on manual deploys, migrations before rollout with no safety net, rebuild-per-environment).
4. **No alerting, thin resilience, and Temporal sharing the app's small Postgres server.**
5. **Surplus and stale code and docs** (an old workflow engine in a BFF, empty service folders, a documented test-layout gate that does not exist).

---

## 2. Fix first (high impact)

| # | Finding | Where | Fix |
|---|---|---|---|
| 1 | **Staff routes in bff-customer have no tenant scope.** `is_internal()` skips the customer and ownership checks and nothing calls `tenant_scope`. With `TASK_0001` any department specialist (holding `signoff.business_unit`) can approve or read the status of any customer's onboarding in any tenant. | `apps/mckesson-onboard-bff-customer/src/app/access.py:136`, `routes/onboarding.py:864-889,919-950`, `routes/customer.py:180-188` | Resolve `tenant_scope` for staff and apply the `visibility.py` rules, or retire these routes. |
| 2 | **Document upload skips case visibility and its virus scan is a mock.** Any specialist can upload to any case in the tenant, which closes that case's "upload document" tasks. A file is marked `clean` unless its name contains certain words. | `services/mckesson-onboard-workflow-runner/src/app/routes/documents.py:72-130` | Call `build_viewer` and `case_visible`; require a real scan result outside local/dev. The same gap exists on the events routes. |
| 3 | **Temporal UI proxy and runner console have no environment guard.** Only `TEMPORAL_UI_PROXY` / `WF_RUNNER_UI` turn them on; production does not refuse to boot as it does for `PASSWORD_LOGIN`. In production this shows every tenant's workflow history (PHI/PII) to `roles.manage` holders and lets them raise events and move case clocks. | `apps/mckesson-onboard-bff-internal/src/app/main.py:129-132`, `routes/temporal_ui.py:40-62`, `routes/wf_runner.py:77-108` | Refuse to boot unless `ENVIRONMENT` is local, dev or qa; tenant-filter or drop the Temporal proxy. |
| 4 | **Scheduled events are dropped for good on any transient error.** `deliver_one` catches every `Exception`, marks the event `failed` and never retries. A database blip or user-service outage loses an SLA or escalation timer. | `services/.../runtime/scheduled.py:128-140` | Re-raise transient errors so the Temporal activity retries; set aside only permanent errors. |
| 5 | **`for_role` is free text with no FK or check.** A typo in a release makes a task nobody can see; `RENAMED_ROLES` and migration `ROLE_0004` exist to patch this class of problem. | `runtime.task` (`WFE_0003:37`), `models/runtime.py:98`, `workflow_engine/actions.py:106` | FK (or validating trigger) to `onboard.auth_group`; validate every `params->>'role'` at publish; add an indexed `department` column. |
| 6 | **The `Task` model is missing seven columns that migrations added** (`for_user_uid`, `task_type`, `unassigned_alert_at/_count`, `unassigned_since`, `lead_assigned`, `clock_name`). Only raw SQL touches them, so the drift is invisible. | `packages/python/mckesson-onboard-db/src/mckesson_db/models/runtime.py:65-110` | Add the columns, FKs and indexes; add a `compare_metadata` test to `db:test`. |
| 7 | **`runtime.task` has two assignee columns** (`assigned_to`, never written; `for_user_uid`, the real one). The index `task_assigned` covers the unused one. | `WFE_0001`, `WFE_0010`, `repository/tasks.py:78,187,209` | Keep one; backfill and drop the other. |
| 8 | **A manual deploy to dev/QA skips the CI gate.** `deploy.yml` never calls `ci.yml`; its only guard is a branch name. A rollback with `image_tag` can deploy an image that was never tested. | `.github/workflows/deploy.yml:21-56,127` | In `prepare`, require a green `pnpm verify` check run for the commit. |
| 9 | **Migrations run before the rollout with no safety net.** The Helm step runs without `--atomic`; after a failed rollout the schema is ahead of the code. | `deploy.yml:392-412`, `charts/onboarding/templates/migrate-job.yaml:8-12` | Snapshot before migrating; an automatic `helm rollback` on failure; a CI job that runs the previous release's tests against the new schema; an expand/contract rule. |
| 10 | **No alerting; Temporal shares the app's B1ms Postgres server (50 connections).** One node, no HA, no documented restore. A Temporal history spike can starve the app database and nobody is paged. | `infra/terraform/modules/monitoring/main.tf`, `envs/*/data.tfvars`, `values-temporal-server-dev.yaml:34` | Alerts (restarts, 5xx, Postgres CPU/connections/storage, failed Jobs); own server or SKU for Temporal in QA/prod; PITR; a restore runbook run once. |
| 11 | **The test-layout gate in the docs does not exist.** CLAUDE.md, README and the reviewer agents cite `pnpm check:test-layout` and `scripts/test-layout-exceptions.json`; neither is in the repo. | `package.json`, `scripts/` | Write the checker, exceptions file and CI job, or delete the claim. |
| 12 | **No prod path and no Terraform apply pipeline.** `deploy.yml` offers dev and QA only; `values-prod.yaml` is a skeleton; applies run from a laptop; dev state sits in QA's resource group. | `deploy.yml`, `infra/terraform/envs`, `envs/dev/backend.hcl:5-9` | A gated apply workflow, a prod env and conf, a dedicated state account. |

---

## 3. Findings by area (medium and lower)

### Workflow engine and runner
- **One slow action blocks the whole case.** `asyncio.gather` on all actions must finish before the loop evaluates again; a failing adapter with 30s back-off and 5 tries holds the case about 7 minutes (`temporal/workflows.py:155-178`).
- **`assign_task` calls other services while holding the row lock** (`routes/tasks.py:457-492`); `approve_task` was written to avoid this.
- **Approve checks go stale before the lock**: only `status` is re-checked, so a reassign racing an approve can let the old assignee through (`routes/tasks.py:292-347`).
- **The team-lead queue is silently cut at 100 tasks**, with no paging or total (`repository/tasks.py:331-362`).
- **The assignment sweep locks every candidate and filters in Python** (`task_types.py:86-126`); lead `assign`/`approve` wait on those rows.
- **Visibility SQL is not index-friendly and every request makes two uncached user-service calls**; `milestones.py:72,79` declares `needs_any(*VIEW)` twice so it runs twice (`visibility.py:126-143`, `deps.py:139`).
- `/staff?role=` lists members of any role (including `portal.admin`) to anyone with `VIEW` (`routes/staff.py:35-49`).
- The missing-staff-task sweep is unguarded across replicas and logs an ERROR each minute (`executor/outbox.py:343-385`).
- Six engine files hold only a docstring and are imported nowhere: `expiry.py`, `reminders.py`, `staleness.py`, `stuck.py`, `wakeup.py`, `workflow_choice.py`.

### BFFs, auth and services
- **Bearer path accepts tokens without a pinned audience or client**; `OIDC_AUDIENCE` and `OIDC_CLIENT_ID` are optional and a missing `email_verified` counts as verified (`bff-customer/src/app/auth.py:43-56`, `auth_core/oidc.py:101-104`). Fail the boot in production unless `OIDC_AUDIENCE` is set.
- **Sign-in transactions, onboarding sessions, uploads and rate-limit buckets live in process memory** (`signin/transactions.py`, `workflow/state_machine.py:139`, `limiter.py`); lost on deploy, unbounded growth, and the reason the customer app cannot run more than one replica.
- **`access.send_invitation` guards unrelated customer routes** (onboarding save/submit, uploads, intake, brokers). Split it into `onboarding.edit`, `onboarding.submit`, `document.upload`.
- **`invitation-service` uses one shared `INTERNAL_API_KEY`**; the other services use per-caller keys. It also returns the `X-Address-Had-Account` header (enumeration) to any holder.
- **`user-service` logging breaks ADR-0005**: stdlib `logging`, no stack traces, no `reference` in 500 responses (`errors.py:120,155,180`).
- bff-customer marks whole prefixes public (`/auth/signin`, `/auth/activation`, `/auth/recovery`), so `assert_routes_declared` cannot flag a new unauthenticated route there (`main.py:~178-183`).
- The password-login limiter evicts the oldest key at `MAX_CLIENTS` and is per replica, so a botnet can flush a target's counter (`session_login/rate_limit.py:58-59`).
- About 1,500 lines of the gateway sign-in transport look dead (`signin/router.py`, `gateway.py`, `okta_idx_gateway.py`); confirm production uses `okta_js`.
- `routes/brokers.py:172-190` returns canned DEA results for magic license numbers ("demo" remnants despite "no demo mode").
- CLAUDE.md says the claim reader prefers `app_metadata.*`; the code reads top-level claims only.

### Database and migrations
- Two overlapping indexes on `for_role` (`task_open`, `task_for_role_open_idx`) and department filters via `split_part(for_role,'.',1)` that no index can serve (`repository/case_views.py:47`).
- **Downgrades that do nothing still move the Alembic revision** (`WFR_0005:202-206`, `PWLOGIN_0002:257`), so history and data diverge.
- Data migrations interpolate values into SQL and abort on existing rows (`ROLE_0004:78-98`).
- 24 of 50 revisions use no `IF [NOT] EXISTS`; add a lint for bare `ADD COLUMN` / `CREATE INDEX`.
- **Release SQL is large (about 373 KB across four releases) with unvalidated JSONB `params`**; a typo surfaces only at run time. Add a JSON Schema per `action_type` enforced at publish.
- The timeline view extracts titles through a long `coalesce(payload->>…)` chain over an unindexed table (`repository/view.py:624-664`).
- `models/runtime.py` declares no `ForeignKey`; `task.tenant_uid` has no composite `(case, tenant)` FK.
- `retention_days` is NULL by default everywhere, so nothing is ever purged; `task.completed_by` is free text.
- Add a CI check that `alembic heads` prints exactly one line (re-chaining by hand has already been needed).

### Frontends
- **web-internal has no 403 handling** (only 401), so a staff member without a permission sees a raw error with no reference (`apps/web-internal/src/lib/queryClient.ts`); web-customer routes every 403 to `/access-denied`.
- **Unsanitized HTML** in the shared legal page (`packages/js/ui/src/LegalPage.tsx:95`, `dangerouslySetInnerHTML`); no sanitizer anywhere in the repo.
- About 14 hand-rolled `fetch` wrappers re-implement `ErrorEnvelope` parsing; web-customer's `apiFetch` casts without a Zod parse. One shared `createApiClient` fixes both.
- No route-level code splitting (the dev gallery, Okta IDX transport and admin editors ship to everyone).
- TanStack Form is used in only 2 files; the activation page has about 9 `useState` hooks.
- Two Edit buttons do nothing (`console.log` handlers in `step1/BusinessInfoSection.tsx:41`, `RegulatoryVerificationSection.tsx:78`); duplicated `InternalTopNav`, `SessionTimeoutWarning` and `passwordLoginApi.ts` across the two apps.
- Token storage is acceptable (HttpOnly cookies, `sessionStorage` only).

### Pipeline, deployment and infra
- **Images are rebuilt on every PR, on the dev push and again for QA, deployed by a 7-character mutable tag.** Build once and promote by digest; rebuild only the web images per environment (or load config at runtime).
- **No image scanning, SBOM or provenance; CodeQL and dependency review are off** unless `SECURITY_SCAN_ENABLED`; no `dependabot.yml`; `CODEOWNERS` is entirely commented out.
- **`pnpm verify` omits `releases`, `password-login-guard` and `images`** (`ci.yml:294-341,387`); whether they block depends on branch-protection settings not visible in the repo.
- `timer-listener` is tested but never built or deployed; stale `services/{user-service,invitation-service,workflow-worker}` folders hold no tracked files.
- **No PodDisruptionBudgets, HPA or topology spread; NetworkPolicies exist only for Temporal**; the readiness probe is `/health` (no database check); `readOnlyRootFilesystem` is not set on app pods.
- **Temporal in dev**: one replica of each service, 7-day retention, `numHistoryShards: 512` (cannot change later), TLS off, DB password only in a Kubernetes Secret, chart added at deploy time (not mirrored), `temporal-operations.md` still says "not run in a cluster", local kind uses `temporalio/temporal:latest`.
- **CI cost**: every job reinstalls `pnpm` and the Python packages, no turbo cache, no path filtering, nine integration jobs each start Postgres, and `dev-pipeline` reruns full CI after the PR already ran it.
- Parity gaps: Postgres 17 in CI vs 16 locally; poetry 2.3.4 in images vs 2.5.1 in CI; kind runs only part of the service set.
- The deploy is one 14-step serial job whose smoke test only hits `/api/health` and `/`, with no rollback or failure notice.
- Floating base images (`python:3.11-slim`, `alpine:3.20`); values-prod.yaml says "sessions are held in memory" although the default is `SESSION_BACKEND=db`; `lint:python` omits user-service, invitation-service, rules, mcp and okta-client.

---

## 4. Service design

**Verdict: keep the services, add none, trim a few.**

**Boundary leaks to close**
- bff-internal reads `runtime.onboarding_case` directly (`cases/db_source.py`, 324 lines), bypassing the runner's `visibility.py`. Two places now encode case visibility. Have it call runner read routes or a read model. (bff-customer's `routes/onboarding.py` also references `runtime.`; not traced.)
- bff-customer still imports an older custom workflow engine (`workflow/` and `workflows/`, about 1.7k lines) from `routes/onboarding.py`, `intake.py` and `customer.py`. That is a second source of truth for onboarding state, with in-memory sessions. Retire it and move session state to the runner or the database.
- `config.*` has two writers: the configurator-service and the `rules` service. Pick one owner.

**Surplus or mergeable**
- `rules` (about 3.6k lines) overlaps the configurator-service on the `config` schema and no runtime service calls it; only `onboard-mcp` does. Merge it into the configurator first.
- `onboard-mcp` is a thin proxy; keep it only if the Claude plugin is a live use, otherwise take it out of the default deploy.
- `timer-listener` and the Service Bus carrier are superseded by Temporal timers (ADR-0010); retire them if `WORKER_ENGINE=temporal` is the only path.
- `invitation-service` (about 2.2k lines, no database) is one more hop on a path that must be exactly-once; fold it into `user-service` as an `/invitations` module (medium priority).
- `example-service` stays only if it stays in CI.
- Keep `web-internal` and `web-customer` separate (different audiences and auth); the docs call `web-internal` a scaffold, but it is a real app.

**New components: none justified now**
- A case/task service would only formalise what the runner already owns; keep it a module boundary and stop other services reading `runtime.*`.
- Notification, document, audit and integration-gateway services, and an API gateway, are not justified (ADR-0011 already puts vendors in `adapters/<vendor>/`; the Helm chart already has ingress and policies).
- Consolidate email into one module in the runner and move bounce handling there.

**Cross-cutting**
- One Postgres instance is the integration point; add per-service database roles limited to the owned schema, plus one read-only role for read models.
- Timeouts exist, but BFF clients have no retry or circuit breaker; add a small shared client wrapper.
- The outbox is at-least-once; confirm every sender is idempotent (task creation is; check the invitation path).
- Keep expand-then-contract migration discipline, since every service shares one migrations package.

**Suggested order**
1. Delete the empty service folders; refresh the stale CLAUDE.md entries.
2. Stop bff-internal reading `runtime.*`.
3. Merge `rules` into the configurator; re-point or drop `mcp`.
4. Retire the old engine in bff-customer, `timer-listener` and the Service Bus carrier.
5. Fold `invitation-service` into `user-service`.
6. Add per-service database roles and the shared resilient HTTP client.

---

## 5. Quick wins vs bigger projects

**Quick wins (hours to a day)**
- Add `releases`, `password-login-guard` and `images` to the `verify` job's `needs:`.
- Add a "commit passed CI" check to `deploy.yml` `prepare`.
- Add `dependabot.yml`, `sbom`/`provenance` flags; turn on `SECURITY_SCAN_ENABLED`; activate `CODEOWNERS` for `/.github/` and `/infra/`.
- Boot guard for the Temporal UI proxy and runner console outside local/dev/qa.
- Fix the `Task` model columns and add the `compare_metadata` test; add the `alembic heads` check.
- `--atomic` or an automatic `helm rollback`; an authenticated post-deploy check and a failure notice.
- One Postgres major version and one poetry version everywhere; pin `temporalio/temporal`.
- Delete the six docstring-only engine files and the empty service folders; decide on `timer-listener`.
- Correct the stale claims in CLAUDE.md, `values-prod.yaml` and `temporal-operations.md`; write the `check:test-layout` checker or remove the claim.
- Sanitize the legal HTML; add a 403 branch to web-internal's query client; remove the dead Edit buttons.

**Bigger projects**
- Tenant scope and visibility for the staff routes in bff-customer, and for the document upload and events routes.
- `for_role` FK plus `department` column; resolve the two assignee columns.
- Scheduled-event retry semantics (finding 4 above).
- Build once, promote by digest; expand/contract migration policy with a cross-version test.
- Alerting, PITR, restore runbook, separate Temporal database.
- Session state out of process memory (the prerequisite for 2+ replicas, PDBs and HPA); default-deny NetworkPolicies.
- Terraform apply pipeline with drift detection and a prod environment.
- Turbo remote cache and affected-only CI.
- The service trims in section 4.

---

## 6. Confidence

- Reviewers read the code and did not run it; some also only grepped. Items marked "not traced" or "confirm" were not verified end to end.
- Spot-checked again by the lead: `pnpm check:test-layout` is absent from `package.json` and there is no layout checker in `scripts/`; `services/user-service`, `services/invitation-service` and `services/workflow-worker` have no tracked files; there is no `.github/dependabot.yml`.
- Not verified at all: whether branch protection requires `pnpm verify` only (finding on the CI gate); whether anything in CI compares the Zod schemas with the Pydantic models beyond `scripts/codegen`; whether `lint:python` really omits the listed services in every workflow.
- Several findings sit on code added by open work (task assignment, case views, PR 102 and `TASK_0001`); recheck them after those merge.
