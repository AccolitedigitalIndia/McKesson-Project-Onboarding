# Case service and user-service routes: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline) to implement this plan task-by-task.

**Goal:** the runner stops writing case and user data for the start event; user-service owns tenants and the primary contact, a new case-service owns the case, and the runner calls both over HTTP.

**Architecture:** `services/mckesson-onboard-case-service` copies the layering of `services/mckesson-onboard-user-service` (routes -> service -> repository, `deps`, `callers`, `guard`, `errors`, `config`, `db`). The runner gets two HTTP clients behind the existing `OnboardServiceClient` seam and its intake actions; the in-process implementation is deleted.

**Tech Stack:** FastAPI, SQLAlchemy async (text SQL in repositories, `mckesson_db` models where they exist), httpx, authz-core interceptor, pytest, ruff, mypy.

**Spec:** `docs/superpowers/specs/2026-12-16-case-service-design.md` (approved). Read it first; this plan says where the code comes from, not what the rules are.

## Global Constraints

- Layering, names and conventions as user-service: routes call the service, the service logs and calls the repository, the repository is the only SQL. Every route declares `@trusted_service_for(...)`; the app refuses to start with an undeclared route (`assert_routes_declared`); service keys come from `<SERVICE>_TOKENS`; an unset `ENVIRONMENT` counts as production.
- ADR-0005 logging: `get_logger`, `snake_case` noun + past-tense events, ids and codes only, never emails, values, names; `duration_ms` on every database write and outbound call; `CorrelationMiddleware` + `configure_logging()`.
- Tests per `docs/testing-standard.md`: unit in `tests/` (no database), integration in `itests/`, helpers in `testing/`, fixtures in the root `conftest.py`. Python 3.11, ruff line length 100, mypy clean.
- Every new route is **idempotent** (same request twice, same result, no duplicates).
- Never write a database password to a file or a message; build URLs in the shell from the container `mck-wf-pg`. Throwaway DBs only (name contains `test`).
- Commit messages start `MPL-1061:`? No: this is follow-on work on the same branch; start `CASE-SVC:` and end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Moving code: copy the rule and its tests, then delete the runner's copy in Task 8. Do not change a rule while moving it.

## Review Focus

1. A retry after a half-done intake (tenant made, case not): same tenant, same case, no 500 (Tasks 1, 4, 8).
2. Two callers of `PUT /tenants/{uid}/primary-contact` at once: one primary (Task 2, two real transactions).
3. A service 4xx vs 5xx/timeout in the runner: 4xx is the sender's 4xx or a dead letter, 5xx/timeout is a retry, never a dead letter (Tasks 7, 8).
4. A caller with another service's key, or none: refused on every new route (Tasks 1-6, route-guard test in each service).
5. No email, value or name in any new log line or error body (all tasks; a grep test per service).

---

## Task 1: user-service `POST /tenants`

**Files:** Modify `callers.py` (add `WORKFLOW_RUNNER`, add to `KNOWN_CALLERS`), `schemas.py` (`TenantCreate`, `TenantOut`), `repository.py`, `service.py`, `routes/` (new `routes/tenants.py`), `main.py` (include router), README. Test: `tests/test_tenants_route.py`, `tests/test_tenant_service.py`, `itests/test_tenants_create.py`.

**Interfaces:**
- Produces: `POST /tenants` `{tenant_code, name, salesforce_account_id}` -> `{tenant_uid, created}` (201 created, 200 existing), `@trusted_service_for(WORKFLOW_RUNNER)`. `UserRepository.tenant_for_salesforce_account(account_id) -> uuid | None`; `create_customer_tenant(code, name, account_id, actor) -> tuple[uuid, bool]` raising `ApiError(409,"tenant_code_taken")` / `ApiError(409,"salesforce_account_taken")`.
- Source of the rules: `services/mckesson-onboard-workflow-runner/src/app/runtime/actions/tenant.py` (`CreateTenant`) and `src/app/repository/identifiers.py` (`TenantIdRepository`, SQL on `runtime.tenant_id`, type `salesforce_account`).

- [ ] Write failing tests: new tenant (201, row and number created); same account again (200, same uid, `created` false); same code under a different account (409 `tenant_code_taken`); account held by another tenant at the same moment (409 `salesforce_account_taken`, two real transactions); 422 for missing fields; caller other than `WORKFLOW_RUNNER` refused; no code or name in logs.
- [ ] Run: FAIL. Implement. Run unit + itests: PASS. Commit.

## Task 2: user-service `PUT /tenants/{uid}/primary-contact`

**Files:** same files; Test: `tests/test_primary_contact_rule.py` (fake repository), `itests/test_primary_contact.py`.

**Interfaces:**
- Produces: `PUT /tenants/{uid}/primary-contact` `{email, first_name?, last_name?, current_user_uid?}` -> `{user_uid, outcome, is_primary}`, outcome in `created|member_added|corrected|unchanged`. Rules exactly as the spec 4.1.
- Source of the rules: `CreateUser.execute` in the runner's `runtime/actions/tenant.py` and the repository methods `lock_tenant_users`, `primary_user_of_tenant`, `external_user_is_primary`, `user_state`, `correct_user_email`, `create_user` in `repository/intake.py`; the cases are the tests `tests/test_primary_user_rule.py` and `itests/test_primary_user.py` and the two review-fix itests.

- [ ] Port the unit table and the integration cases (new primary; existing primary kept; returning primary elsewhere 409 `primary_user_conflict`; same email unchanged; corrected email; invited or multi-tenant user 409 `primary_user_already_invited`; `email_in_use`), plus a two-transaction test proving the lock (second request waits). Mutation check: remove the lock, the test fails.
- [ ] Run FAIL, implement, PASS, commit.

## Task 3: case-service skeleton

**Files:** Create `services/mckesson-onboard-case-service/` with `pyproject.toml` (copy user-service's, name changed), `src/app/{__init__,main,config,db,deps,errors,guard,callers,audit}.py`, `src/app/routes/__init__.py`, `Dockerfile`, `Dockerfile.dockerignore`, `package.json` (scripts `test`, `test:int` like user-service), `README.md`, `conftest.py`, `testing/helpers.py`, `tests/test_health.py`, `tests/test_route_guard.py`, `tests/test_config.py`, `tests/test_errors.py`. Modify repo files that list services (`PROJECT_STRUCTURE.md`, `scripts/test-layout-exceptions.json` only if the layout check needs it, root `package.json`/`turbo` if services are listed, CI service lists: grep for `mckesson-onboard-user-service` to find every place).

**Interfaces:**
- Produces: `create_app(settings) -> FastAPI` with `/health`, `/ready`, `app.state.service_tokens`, caller constant `WORKFLOW_RUNNER = "workflow-runner"`, `KNOWN_CALLERS`; settings `DATABASE_URL`, `CASE_SERVICE_TOKENS` (JSON `{"workflow-runner": "..."}`), `ENVIRONMENT`, `ENABLE_DOCS`; port 8006.

- [ ] Tests first: health, ready 503 without a database, a route with no declaration refuses to start, no key configured refuses every call, wrong key 401, correct key of another service 403. Implement by copying user-service and renaming. `pnpm check:test-layout` passes. Commit.

## Task 4: case-service cases

**Files:** `schemas.py`, `repository.py`, `service.py`, `routes/cases.py`; Test: `tests/test_cases_service.py`, `tests/test_cases_routes.py`, `itests/test_cases.py`.

**Interfaces:**
- Produces: `POST /cases` `{tenant_uid, opportunity_id, customer_type}` -> `{case_uid, tenant_uid, created}`; `GET /cases/by-opportunity/{opportunity_id}`; `GET /cases/{uid}` (`case_uid, tenant_uid, primary_user_uid, status`); `PUT /cases/{uid}/primary-user` `{user_uid}`. Errors `422 unknown_customer_type`, `409 no_workflow`, `404 case_not_found`.
- Source: `CreateOnboarding.execute`, `IntakeRepository.customer_type_uid`, `current_version_uid`, `create_case` (status history row and owning tenant included), `case_by_opportunity`, `set_case_primary_user`, `case_primary_user`.

- [ ] Port the existing behaviour tests (same opportunity again -> same case, `created` false; pins the version; refusals). FAIL, implement, PASS, commit.

## Task 5: case-service accounts, values, identifiers, external refs

**Files:** same layers; Test: `itests/test_accounts.py`, `test_start_values.py`, `test_identifiers.py`, `test_external_refs.py` and unit tests.

**Interfaces:**
- Produces: `PUT /cases/{uid}/accounts`, `PUT /cases/{uid}/start-values`, `PUT /cases/{uid}/identifiers`, `PUT /cases/{uid}/external-refs` as in the spec table. Values body `{values, source, source_system}`; accounts body is the `AccountIn` list the runner schema defines (`key,name,parent,salesforce_id,address,dea_number,license_state,license_type`).
- Source: `CreateAccount`, `RecordValues` (with `baseline`), `RecordIdentifier` (npi only on this route), `AddExternalRef`; repository `create_account`, `add_external_ref`, `salesforce_id_owner`, `data_fields`, `record_value(only_if_absent)`, `coerce`, `TenantIdRepository.record`.

- [ ] Port the behaviour tests of `itests/test_accounts.py`, `test_identifiers.py`, `test_s01_idempotent.py` (counts after a repeat), the baseline test, invalid values (keys only in the message), taken site id 409. FAIL, implement, PASS, commit.

## Task 6: case-service workflow init/start and validate

**Interfaces:**
- Produces: `POST /cases/{uid}/workflow/init`, `POST /cases/{uid}/workflow/start` (204, idempotent), `POST /cases/{uid}/records/validate` -> `{problems: [codes]}`.
- Source: `InProcessOnboardService.init_workflow` (uses `DecisionWriter.parent_account` in `repository/writes.py`), `start_workflow`, `validate_records` incl. `primary_user_conflict`.

- [ ] Port tests, including the three primary-user validation cases of `itests/test_primary_user.py`. Commit.

## Task 7: runner HTTP clients and settings

**Files:** Create `src/app/clients/{__init__,case_service,user_service,errors}.py`; Modify `config.py`; Test `tests/test_case_client.py`, `tests/test_user_client.py`, `tests/test_client_errors.py` (httpx `MockTransport`).

**Interfaces:**
- Produces: `CaseServiceClient(base_url, token, http)` with one async method per case route returning typed results; `UserServiceClient.create_tenant(...)`, `.primary_contact(...)`. Error mapping `to_api_error(response) -> ApiError` for 4xx (same status and code), and `ServiceUnavailable` (maps to `ApiError(503, "service_unavailable")` at intake and to a retryable failure in S01) for 5xx, timeouts and connection errors. Settings `CASE_SERVICE_URL`, `CASE_SERVICE_TOKEN`, `USER_SERVICE_URL`, `USER_SERVICE_TOKEN`; production refuses to boot without them. Calls send `X-Service-Token`, `x-request-id`, `X-Actor-Uid`, and log `service_call_done` with service, route name, status, `duration_ms` (no bodies).

- [ ] Tests first: each route's request shape, 409 passes through with its code, 5xx and timeout become `ServiceUnavailable`, a body is never logged. Commit.

## Task 8: runner switch-over

**Files:** Modify `runtime/actions/tenant.py` (`CreateTenant` calls user-service), `runtime/actions/onboarding.py` (`CreateOnboarding` calls case-service), `runtime/actions/start_check.py` (lookup by HTTP; the opportunity lock stays), `adapters/onboarding.py` (the operations call the clients, `InProcessOnboardService` deleted), `adapters/factory.py`/`main.py` wiring; delete the S01 entity SQL from `repository/intake.py` (keep what later events use); Test: update `tests/`.

- [ ] Unit tests with fake clients for: intake happy path, each service refusal at intake, `ServiceUnavailable` at intake (503, inbox rolled back), S01 operation refusal (PermanentFailure), unavailable (retry). Delete tests of the deleted classes. Run `pytest tests`, `mypy src`, ruff. Commit.

## Task 9: runner integration tests against real services

**Files:** `itests/conftest.py` (+ `testing/services.py`): a session fixture that creates the committed throwaway database (migrations, the seed scripts and the V2 workflow **committed**), starts user-service and case-service as `uvicorn` processes on free ports with generated keys, waits for `/ready`, builds the runner app with their URLs, and stops the processes at the end (only the ones it started). A `clean` fixture removes what a module created. Migrate `itests/` to it; tests keep unique opportunity ids.

- [ ] Port every integration test that creates a case; the savepoint-based `db` fixture is replaced for these. Run the whole suite. Mutation check on one idempotent route. Commit.

## Task 10: docs, chart values, review

- [ ] Update runner `README.md`/`PROGRESS.md`, add case-service `README.md`, `PROJECT_STRUCTURE.md`, `CLAUDE.md` monorepo map, `infra/devops` values block and image entry for `case-service` (enabled false until infrastructure exists), CHANGELOG-style notes in the design doc.
- [ ] Gates: ruff, format, mypy per service, unit, itests, `pnpm check:test-layout`, db package tests.
- [ ] Whole-branch fresh review (Review Focus above), one fix pass, final summary with rulings and deferred minors.
