# Case service and the user-service routes the start event needs: design

Status: **draft for approval** (v1, 2026-12-16). Follows the MPL-1061 branch
(`feature/MPL-1061-case-and-primary-user`), which this builds on.

## 1. Intent

MPL-1061 made the start event create a case and a primary user, but every write is a direct
database write inside the workflow runner (the in-process `OnboardServiceClient`,
`TODO(service)`). The decision now: **the runner stops writing case and user data.** It calls
services over HTTP instead.

| Service | Owns | New |
|---|---|---|
| `user-service` (exists) | tenants, users, memberships, primary user | `POST /tenants`, `PUT /tenants/{uid}/primary-contact` |
| `case-service` | the onboarding case and what hangs off it | **new service**, same layering as user-service |
| `workflow-runner` (exists) | inbox, outbox, controller, tasks, the opportunity lock | calls both services; no case/user SQL for the start event |

Why: other apps (BFFs, the future rule and review screens) need to read and change cases through
one owner with REST routes, and the user rules (one primary per tenant) belong with the user data.

Goals: one implementation of each rule; the same step S01 behaviour as today; production-grade
layering, auth, logging and tests; a build order where every commit is green.

Non-goals: moving the runner's own state (inbox, outbox, step instances, tasks, evaluation log);
moving the **later-event** actions (`record_values` for E02 and others, decisions, documents) --
they keep their runner code and are a follow-up (see 8); AC6-AC9 (held case); Salesforce mapping;
the Helm chart entry beyond a values block (8).

Anti-goals: two copies of the creation rules; a runner that still reads or writes case tables for
the start event; a service call that is not safe to repeat.

## 2. Decisions already made (by the user)

1. `create_tenant` and `create_user` go to **user-service**; everything else S01 creates goes to a
   new **case-service**. (`create_tenant` was a runner database write; it moves too.)
2. Atomicity across the services is **not** a requirement (confirmed with Sree). A failure is a
   retry (service down) or a staff task (a refusal), as for S01 today.
3. The in-process implementation is **deleted**, not kept as a fallback. The runner tests run
   against the real services (option 2 of the discussion).

## 3. Approaches considered (summary)

- **Keep the in-process client as a local/test fallback**: rejected (two copies, drift).
- **Put the primary-user rule in the case service**: rejected (user data in the case service).
- **Chosen**: user-service for tenants and users, case-service for cases, real HTTP everywhere,
  runner tests against both real services.

## 4. The new routes

All routes are idempotent: the same request twice gives the same result. Each route declares its
callers (`@trusted_service_for(WORKFLOW_RUNNER)` in both services). Errors use each service's
existing envelope. `X-Actor-Uid` is attribution, as in user-service.

### 4.1 user-service

**`POST /tenants`** `{tenant_code, name, salesforce_account_id}` -> `200|201 {tenant_uid, created}`

- A tenant with this `salesforce_account_id` (the number `runtime.tenant_id` keeps) exists:
  return it, `created=false` (a returning customer).
- Else create the external customer tenant with the code and name. A code that belongs to a tenant
  that does not hold this account: **409 `tenant_code_taken`**. Another tenant took the account
  while this request was creating: **409 `salesforce_account_taken`** (the caller retries; the
  retry finds the first one's tenant).
- 422 for a missing code, name or account id. Same rules as `CreateTenant` today.
- The account number is written to `runtime.tenant_id` by this route (SQL, the `salesforce_account`
  type only); the table stays in the `runtime` schema.

**`PUT /tenants/{uid}/primary-contact`**
`{email, first_name, last_name, current_user_uid?}` ->
`{user_uid, outcome, is_primary}` with `outcome` one of `created`, `member_added`, `corrected`,
`unchanged`.

The rule (a tenant has one primary user, chosen by its first onboarding), all under
`pg_advisory_xact_lock(hashtextextended(tenant_uid, 0))`:

- `current_user_uid` is the user the caller already linked (a restart): same email -> `unchanged`;
  a different email and the user never invited, never signed in, and in one tenant only ->
  `corrected` (email and Okta login changed in place; 409 `email_in_use` if another user has it);
  otherwise **409 `primary_user_already_invited`**.
- No primary in the tenant: the contact becomes it (`created`, or the existing user is added, who
  stays what they are: `member_added`, `is_primary` false, which the caller's validation reports).
- The tenant has a primary: it is kept; the contact is added as a member (`member_added`).
  A contact who is already the primary of **another** customer: **409 `primary_user_conflict`**.
- Emails are trimmed and compared case-insensitively; the new user is `pending_approval`, never
  invited.

### 4.2 case-service (new)

Layers as user-service: `main.py`, `routes/cases.py`, `service.py` (logic and logging),
`repository.py` (all SQL), `schemas.py`, `deps.py`, `callers.py`, `guard.py`, `errors.py`,
`config.py`, `db.py`. Port 8006. Settings: `DATABASE_URL`, `CASE_SERVICE_TOKENS`, `ENVIRONMENT`
(unset counts as production; refuses calls with no key), like user-service.

| Route | Body -> result | Replaces |
|---|---|---|
| `POST /cases` | `{tenant_uid, opportunity_id, customer_type}` -> `{case_uid, tenant_uid, created}` | `create_onboarding`: pins the published workflow version; 409 `no_workflow`, 422 `unknown_customer_type`; same opportunity -> the same case |
| `GET /cases/by-opportunity/{id}` | -> `{case_uid, tenant_uid}` or 404 | the repeat-start check |
| `GET /cases/{uid}` | -> case summary incl. `primary_user_uid` | restart lookup |
| `PUT /cases/{uid}/primary-user` | `{user_uid}` | link |
| `PUT /cases/{uid}/accounts` | `{accounts: [...]}` | `create_account`; 409 `salesforce_id_in_use` |
| `PUT /cases/{uid}/start-values` | `{values: {...}, source}` | `record_start_values` (baseline: never supersedes a newer value; 422 `invalid_values` with keys only) |
| `PUT /cases/{uid}/identifiers` | `{identifiers: {...}}` | `record_start_identifiers` (npi only; 422 otherwise) |
| `PUT /cases/{uid}/external-refs` | `{system, id}` | `add_external_ref` |
| `POST /cases/{uid}/workflow/init` / `.../start` | -> 204 | `init_wf`, `start_wf` |
| `POST /cases/{uid}/records/validate` | `{required_values, required_identifiers}` -> `{problems: [codes]}` | `validate_records` (read-only; includes the primary-user check) |

The runner passes the start event's data in each body; the case service never reads the runner's
inbox.

## 5. The runner after the change

- `accept_event`, one transaction for the inbox row only: `check_start_event` (shape, opportunity
  lock in the runner's own transaction, then `GET /cases/by-opportunity`), `create_tenant`
  (`POST /tenants` to user-service), `create_onboarding` (`POST /cases`), attach the case, notify.
  A service 4xx becomes the same 4xx to the sender; a 5xx, timeout or no connection becomes **503**
  (the sender and the Kafka ingest retry). Because every route is idempotent a retry never makes a
  second tenant or case.
- S01 operations call the case-service routes (and `PUT /tenants/{uid}/primary-contact`, then
  `PUT /cases/{uid}/primary-user`). The adapter failure types stay: a 4xx is a `PermanentFailure`
  (dead letter + staff task), a 5xx or timeout is retried by the outbox.
- New runner settings `CASE_SERVICE_URL`, `CASE_SERVICE_TOKEN`, `USER_SERVICE_URL`,
  `USER_SERVICE_TOKEN`. In production the runner refuses to start without them. Outbound calls carry
  `traceparent` and `x-request-id` (shared logging module) and log `duration_ms` and the outcome.
- `InProcessOnboardService`, `CreateTenant`, `CreateOnboarding`, `CreateUser`, `CreateAccount`,
  `AddExternalRef` and the S01 entity repository methods are **deleted** from the runner. The
  prerequisite action classes that later events still use stay.

## 6. Failures (what each looks like)

| Case | Result |
|---|---|
| service down or slow at intake | 503 to the sender; nothing stored in the runner (the inbox row rolls back); retried |
| refusal at intake (no workflow, taken code or account, bad shape) | the same 409/422 to the sender |
| `POST /tenants` succeeded, `POST /cases` failed | a tenant without a case remains; the retry finds the tenant (same code and account) and makes the case. Accepted |
| refusal inside S01 (taken site id, bad value, primary conflict) | dead letter + staff task, case stays in S01; siblings stay |
| service down inside S01 | the outbox retries with back-off, then dead-letters |
| restart after the cause is fixed | S01 runs again; every route is idempotent |

## 7. Tests

- **Each service** has `tests/` (unit: schemas, service rules with a fake repository, route guard
  and caller tests) and `itests/` (real database: each route, idempotence, each error, the
  primary-user rule and the lock with two real transactions, baseline values), per
  `docs/testing-standard.md`, plus `testing/` helpers.
- **The runner's integration tests** run against the real services: the test database is created
  committed (migrations, the seed and the **published** workflow are committed once per session,
  in a throwaway database whose name contains `test`), the two services start as real processes
  (`uvicorn`, ports chosen at random) on it, and the runner app is built with their URLs. Because
  data is now committed, each module cleans up what it made (a `clean` fixture, like the existing
  committed-data tests), and tests keep unique opportunity ids. This is slower than today and is
  the price of one implementation.
- **A start-to-S02 end-to-end test** per path in 6 (service down, refusal, restart), and the
  existing MPL-1061 cases (atomicity, concurrency, primary user, ignored events) re-pointed at the
  services.

## 8. Build order (each commit green)

1. user-service: `POST /tenants`, `PUT /tenants/{uid}/primary-contact` + tests, caller
   `WORKFLOW_RUNNER`.
2. case-service: skeleton (layers, auth, health, errors, logging) + routes + tests.
3. Runner: HTTP clients and settings, the integration-test harness (real services), S01 operations
   and intake actions switched over, in-process code deleted, tests migrated.
4. Docs, Helm values block and image entry for case-service, review and fixes.

Out of scope here, ticket after: moving the later-event actions to case-service; the Helm
workload identity and Key Vault for the new service (needs infrastructure the repo cannot create);
a user-service route for tenant lookups beyond this.

## 9. Risks and open points

- **Duplicated code during the transition.** The later-event actions keep their runner SQL
  (`record_value` and friends); the case service has its own for S01. Mitigation: the follow-up
  ticket in 8; both are covered by tests.
- **Test time.** Real services make the runner suite slower. Mitigation: services start once per
  session; cleanup per module, not per test.
- **`runtime.tenant_id` is written by user-service.** The table is in the runtime schema (the
  runner and, later, the case service read it). Alternative if you prefer: a tenant-numbers route
  in the case service; I chose user-service because tenant and account number are created together.
- **The case service reads `config.*` tables** (workflow versions, data fields) as the runner does
  today; they are shared database tables, as `onboard.*` already is.

## 10. Builder-check rulings (v1.1)

An independent read of v1 found these; each is now part of the design.

1. **A retry after a half-done intake must not be ignored.** `POST /cases` commits in the case
   service, so the runner's inbox transaction can roll back after the case exists. The gate
   therefore ignores a start event only when the opportunity's case **already has a start event
   attached in the runner's inbox** (the runner's own table). A case with none is picked up: the
   same `POST /cases` returns it (`created=false`) and the event is attached.
2. **`primary-contact` returns the link the caller needs.** When the contact already is the
   tenant's primary the outcome is `unchanged` with `is_primary=true` and the primary's `user_uid`
   (not `member_added`). The runner links the case whenever the answer has `is_primary=true`; a
   crash between the two calls is then repaired by the retry.
3. **`POST /tenants` is one transaction** (tenant row and its `salesforce_account` number commit
   together). A tenant that has the code but **no** Salesforce number (made by the invitation
   service) gets the number attached; one that holds a different number is 409
   `tenant_code_taken`. The old "code belongs to another opportunity's case" check is dropped: user-service
   cannot read cases, and the number comparison replaces it.
4. **`validate_records` is split by owner.** The case service returns the case's own problems
   (accounts, site ids, values, identifiers). user-service gets
   `GET /tenants/{uid}/primary-users` -> `{user_uids: [...], member_count}`; the runner's
   `validate_records` operation merges both and adds `contact_user_missing` and
   `primary_user_conflict` (not exactly one primary, or the case's link not among them).
5. **`PUT /cases/{uid}/accounts` also writes the sites' own values** (kept as account values, 422
   `invalid_site_value`) and the accounts' Salesforce refs; `PUT /cases/{uid}/external-refs` only
   takes the opportunity-style ref `{system, id}`. Re-sending an account list creates no new
   versions for an unchanged value.
6. `CreateUserParams.is_primary` is dropped: the rule decides.
7. `runtime.tenant_id` has two writers besides the runner's later events: user-service
   (`salesforce_account`) and case-service (`npi`). Each writes only its own type; recorded as a
   known cross-schema write.
8. `init_wf` needs `DecisionWriter.parent_account`; the case service gets its own copy for S01
   (consolidation is the follow-up ticket in 8).
9. **Test harness** (7): `published` becomes session-scoped and **committed**, in a throwaway
   database; the cleanup must also delete `onboard.user_addon_info`, `user_tenant`, `user` and
   `tenant` made by the tests; each service starts with its own virtualenv
   (`poetry -C <service> run uvicorn ...`); the harness depends on the `WORKFLOW_RUNNER` caller
   (build step 1). The rewrite touches most of the ~30 integration files and is the largest task.
