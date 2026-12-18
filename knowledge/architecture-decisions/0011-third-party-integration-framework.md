# ADR-0011: A standard framework for third-party integrations in workflow steps

- **Status:** Proposed; partly built (section 4a says which decisions are built).
- **Date:** 2026-12-14
- **Scope:** how a workflow step calls a third-party API (LexisNexis, NPI registry, HIBCC, DocuSign,
  Salesforce and later ones), from the step declaration to the answer the next step reads.
  **Out of scope:** Okta (sign-in and user provisioning are a separate integration that is not part
  of the workflow; `okta-client` is not changed and not moved onto this framework); the
  choice of vendors and their contracts; inbound webhook routes beyond the pattern in D9; frontend
  changes; the event catalog (ADR-0005 AC3) and health-check alerting (AC4).

## 1. Context

The workflow runner (`services/mckesson-onboard-workflow-runner`) already holds the start of an
adapter framework:

- A step declares `call_adapter` with an operation key and inputs (`wf_engine`, seeded by SQL).
- The engine is a pure function and does no I/O (`test_purity.py` forbids an HTTP client import).
- A transactional outbox (`runtime.outbox_action`) gives each action a unique idempotency key,
  `SKIP LOCKED` claiming, exponential backoff, dead-letter and replay.
- `adapters/base.py` defines `AdapterOperation`, `AdapterResult`, `AdapterContext`, `AdapterError` and
  `HumanTask`; `AdapterFactory` registers operations; `CallAdapterSender` raises the response event.
- `config.adapter` and `config.adapter_operation` list the vendors and operations.

All of it runs on a simulated client. Nothing calls a real vendor, and these are missing:

- `live` mode (`default_adapters` has a TODO).
- Enforcement of `default_timeout` and of the `idempotent` flag; the `error` outcome is never returned.
- A shared HTTP layer. Retry, redaction and the exchange archive exist only inside `okta-client`
  and are Okta-specific.
- A record of each exchange, a standard for vendor credentials, rate limiting, a circuit breaker.
- A standard path for a failed call, a webhook or poll pattern, and a conformance test suite.
- Some catalog rows have no class, so they stay `pending` without any error.

Each new integration written without a framework would repeat these decisions. This ADR fixes them
once so that adding a vendor is a configuration row, one connector and tests.

## 2. Decision

1. **D1: build on the runner's adapter model, do not replace it.** The step keeps declaring
   `call_adapter`. The engine does not change and stays pure. A step names an operation
   (`vendor.verb_noun`) and never knows the vendor. The answer reaches the step as a response event, a
   normalized data field and facts (`<vendor>_looked_up`, `<vendor>_failed`).
2. **D2: a shared package `packages/python/mckesson-onboard-3party-integration-core`** holds everything
   that is not specific to one vendor: the HTTP transport, the error classes, the policies (D5), the
   credential and config loading (D7) and the exchange archive (D8). Vendor code lives in the runner
   (`adapters/<vendor>/`) as a connector and its operations. The package is registered in
   `lint:python`, a typecheck script, `test:*`, `verify` and the runner Dockerfile.
3. **D3: layers.**
   - *Transport* (package): async HTTP with retry (jitter, `Retry-After`, a total time cap, injectable
     clock and sleep), per-integration timeouts (connect, read, total), `X-Request-ID` and `traceparent`
     propagation, and a split of errors into "never sent" and "may have been sent".
   - *Connector* (per vendor): base URL, auth scheme, request builders, response parsers, mapping of
     vendor errors to the D4 classes. It knows nothing about workflows.
   - *Operation* (per business action): extends `AdapterOperation` with an input model, a normalized
     result model (vendor payload kept apart from normalized fields), `response_event`, the fact names it
     sets, `idempotent`, its timeout and rate-limit class, and its supported modes.
   - *Registry*: `AdapterFactory`, extended in D6.
4. **D4: one error taxonomy**, each class with one outcome:

   | Class | Meaning | Outcome |
   |---|---|---|
   | `Retryable` | 5xx, 429, network error | outbox backoff |
   | `Permanent` | 4xx or a bad input that will never succeed | D10 |
   | `OutcomeUnknown` | the vendor may have processed the request | retry only if the operation is `idempotent`; otherwise D10 |
   | `AuthError` | credentials rejected | D10, no retry, an `ERROR` log |
   | `NoMatch` | a valid business answer | a normal `AdapterResult`, never an error |

   An unexpected response shape is `Permanent`.
5. **D5: policies are applied by the framework, not by each connector.** The executor enforces
   `default_timeout` (capped by `executor_send_timeout_seconds`) and honours the `idempotent` flag. The
   idempotency key of the outbox row is passed to the vendor where it supports one. Each integration has a
   rate limit (token bucket) and a circuit breaker. Timeouts, rate limits and breaker thresholds are
   configuration, not code (`config.config_parameter` or the Helm values, per integration and per
   operation), with one standard default that applies until a vendor's real limits are known; an open breaker answers `Retryable` with a longer
   backoff so a vendor outage does not use up the outbox attempts. A pure lookup may opt in to a response
   cache.
6. **D6: registry, modes and start-up checks.** The mode (`simulated`, `live`, `manual`) is set per
   adapter, not once for the whole runner, so one vendor can go live while others stay simulated.
   `WORKER_ADAPTERS` stays as the default. At start-up the runner checks that every `adapter_operation`
   row has a registered class and the reverse, and refuses to start otherwise (this ends rows that stay
   `pending` without notice). An adapter in `live` mode must have its credentials and must pass a cheap
   health call, or the runner refuses to start.
7. **D7: credentials and config.** Secrets come from Azure Key Vault through the existing Helm
   `secrets: [{objectName, envName}]` mechanism, named `<VENDOR>_CLIENT_ID`, `<VENDOR>_CLIENT_SECRET` and
   so on. They are never stored in the database or in seed SQL, and never logged. Non-secret settings
   (base URL, timeouts, rate limits, mode) go in `services.<svc>.config` or `config.config_parameter`.
   OAuth vendors share one token cache with refresh and a single refresh in flight.
8. **D8: every exchange is archived to Azure Blob Storage, by the framework.** Each attempt,
   including retries, is one JSON record (`ExchangeRecord`: adapter, operation, method, URL, attempt,
   request headers and body, status, response body or the error class, duration, correlation id and
   idempotency key), written by an `ExchangeSink` in `integration-core`. It is written once, in the
   transport, for every vendor, so a connector does nothing for it. The pattern is the one
   `okta-client` already uses (`blob_archive.py`); the code is not shared with it. Rules:
   - **An archive, not the log stream.** Bodies go to the storage account only, never to the
     application logs (D13, ADR-0005). The archive is the one place where full request and response
     bodies, with the PII and PHI in them, are kept.
   - **Secrets are never stored:** authorization and other credential headers, tokens, and secret
     query values are removed before the record reaches the sink (built, in `exchange.py`).
   - **Findable without opening the bodies.** The blob name and blob metadata carry the adapter, the
     operation, the date, the correlation id, and the case and outbox ids, so one call can be found
     from a case or a log line.
   - **Access, retention and encryption are Azure's.** Read access is an Azure RBAC role on the storage
     account, given to named people; the runner's workload identity may only write. Retention is a blob
     lifecycle policy (Terraform `lifecycle_rules` on the storage account: written hot, cold after
   30 days, deleted after 7 years), and encryption is the platform's. Nothing in the application scopes the records
     by tenant or by the `portal.admin` permission. (An earlier version of this ADR stored the records
     in a database table with an admin-only read route; that was dropped.)
   - **Best-effort, not guaranteed.** A record is lost when the queue (1000) is full, when an upload
     fails, when shutdown takes more than 10 s, and when a pod restarts with records queued. That
     protects the vendor call. Where an audit needs completeness, alert on `integration_archive_dropped`
     and `integration_archive_write_failed`; who watches them is open.
   - **Bodies are kept per adapter.** `HttpTransport(store_bodies=...)` is false unless the adapter sets
     it, and `INTEGRATION_AUDIT_STORE_BODIES` can switch every adapter off. An adapter whose bodies hold
     personal data (identity, DEA, licence) may set it only after a data-classification decision.
   - **It cannot fail a call.** The sink uses a bounded queue, drops and counts on overflow, never
     raises, and logs a failed write as `exchange_archive_failed` with the error class only. It is off
     unless configured (`INTEGRATION_AUDIT_ENABLED`, `INTEGRATION_AUDIT_ACCOUNT_URL`, `INTEGRATION_AUDIT_CONTAINER`),
     per environment, and bodies are size-capped.
9. **D9: sync, poll and webhook answers.** The operation declares which one it is. *Sync*: the answer
   becomes the response event at once. *Poll*: the operation answers `Pending` and uses `schedule_event`
   to check again; the timer is cancelled when the step is done (already built). *Webhook*: a route
   verifies the vendor's signature and calls `accept_event` with a `dedupe_key`; it is declared
   `@public` with signature verification under ADR-0007 and never trusts a token it did not verify.
10. **D10: a failed lookup falls back to a human task, through the workflow.** When a call ends as
    `Permanent`, `AuthError`, `UnexpectedResponse`, a timeout or `OutcomeUnknown` on a non-idempotent
    operation, or after the retries run out, the runner dead-letters the outbox row (visible and
    replayable) and answers the lookup `error` with its failure field set (`npi_failed`), through the
    same event door as a real answer (`outbox._raise_failure_answer`). The workflow's own rules then
    raise the task: for the three lookups of step S02 a task for `onboarding.team_lead` with Retry or
    Ignore (action 22 of the v2 workflow). So who handles a failure is a step's definition, not the
    framework's, and the case is not stopped. Only a failure of the outside system answers: a mistake
    in our own configuration (inputs that do not fit, a refused answer) is dead-lettered without an
    answer. An operation with no failure field (no `*_result` field) answers nothing. A `NoMatch`
    answer is not a failure. Known gap: a dead letter also raises `executor.call.failed`, which the
    `invitation_failed` fact reads without saying which call (a TODO in the v2 workflow).
11. **D11: simulated in dev and qa by default; live where the vendor is public.** Live mode is not
    required in dev or qa; there adapters run `simulated`, except an integration that is public and needs
    no credentials (the NPI registry), which runs `live` in dev and qa too, so the live path is proved
    before production. For a vendor that needs credentials, the live path is first run in production,
    which D6 (start-up check, one vendor at a time) and D12 reduce. Every operation ships a simulated
    implementation that uses the same normalized result model and includes no-match and failure cases.
12. **D12: a conformance suite and a developer path.**
    - Every operation must pass one shared test set: the idempotency key is sent, the timeout is
      enforced, errors map to D4, no secret reaches an exchange record, no input or answer reaches a
      log line, and the simulated and live implementations return the same result model.
    - Connectors are tested with `httpx.MockTransport` (or respx) and recorded, sanitized vendor
      responses (success, no match, 4xx, 5xx, timeout, malformed). Opt-in sandbox smoke tests are run
      by hand and are not part of the CI gate. Integration tests (`itests/`) cover outbox, sender, event
      and fact on a throwaway database, including dead-letter and replay.
    - A `new-integration` skill and a template folder describe the steps to add a vendor: a spec,
      secrets and Helm values, a migration for the catalog rows, the connector and operations, the
      simulated implementation, the tests, the step rows, then a per-adapter switch to `live`.
13. **D13: logging (ADR-0005).** Events: `adapter_called` (exists), `adapter_succeeded`,
    `adapter_failed`, `adapter_retry_scheduled`, `adapter_circuit_opened`, `adapter_rate_limited`.
    Fields are ids and counts only: `adapter`, `operation`, `outcome`, `duration_ms`, `attempt`,
    `outbox_id`, `case_id`. Inputs and answers are never logged; they hold PII and PHI.

14. **D14: a vendor may change its URL or its payload; the framework expects it.**
    - *URL:* the base URL, the path and the API version are configuration per integration and per
      operation (D7), never constants in code. Pointing at a new URL or version is a config change.
    - *Payload:* the connector reads the vendor's answer through a parser chosen by the configured
      API version, and maps it to the operation's normalized result model. That model is the contract
      the workflow rules read; the vendor's shape is never exposed to a step. A new vendor version is a
      new parser, with the normalized model unchanged, and both parsers can exist while a version is
      rolled out.
    - *Tolerant reader:* unknown fields are ignored and optional fields that go missing become null.
      Only the few fields an operation cannot work without are required. If one of them is missing or
      the shape is wrong, the call ends as `Permanent` (an unexpected response, D4), takes the D10
      path, and logs `adapter_response_unexpected` with field names only, never values.
    - *Quirks stay in the connector:* for example a vendor that answers an error with HTTP 200 and an
      `Errors` body. The framework looks only at the classes in D4.
    - *The raw answer is kept* in the Azure archive (D8), so an answer can be read again when a parser
      is fixed. The normalized result carries the source API version.
    - *Contract tests* hold one recorded, sanitized sample per vendor version; a new version adds one.

## 3. Consequences

- A new vendor is a migration row, a connector, operations, a simulated implementation and tests.
  The executor, the engine and the outbox are not touched.
- Steps see the same facts and events for every vendor, so a workflow does not change when a vendor does.
- The runner gains a new package dependency and a start-up check that can stop it from starting; a
  catalog row with no class or a live adapter with no credentials is now an error, not a silent state.
- For a vendor that needs credentials, production is the first place the live path runs (D11). The
  risk is accepted and reduced by the contract tests, the health call and the one-vendor-at-a-time
  switch. Public vendors such as NPI also run live in dev and qa.
- A vendor URL or payload change is handled by configuration or a new parser, not by changes to
  steps or to the executor (D14).
- `okta-client` is left alone, so retry and redaction logic exists in two places by design: Okta is a
  separate integration outside the workflow.
- The archive holds PII and PHI in a storage account. Who can read it (Azure RBAC), how long it is kept
  (the lifecycle policy) and its network rules matter as much as for the case data, and the application
  does not enforce tenant scoping on it. Each environment needs a storage account and a write role for
  the runner's workload identity.
- Failed lookups create manual work. Task volume has to be watched once a vendor is live.

## 4. Alternatives considered

- **One client library per vendor with no shared layer:** fastest for the first vendor, but each one
  would decide retry, redaction and failure handling again.
- **Call vendors from the BFFs:** puts vendor I/O in request paths and bypasses the outbox, so calls
  would lose retry, idempotency and replay.
- **Put the framework inside `okta-client`:** it already holds the code, but the package name, env vars
  and PII list are Okta-specific and it is used by the sign-in path, so a change there is riskier.
- **A database table of exchanges, readable only by `portal.admin`** (an earlier decision here): it would
  keep the records with the case and under its tenant scope, but it needs a migration, a permission and
  a staff route, and it puts bodies in the main database. Dropped in favour of the archive in D8.
- **Request and response bodies in the application logs:** simplest, but it breaks ADR-0005 and puts
  PII in a widely readable log stream.
- **Route through MuleSoft:** the architecture diagram shows it, but the decision is direct calls to
  each vendor. The framework would not change if this is reversed; only the connector base URL and auth.

## 4a. Implementation status

Built means in the code and tested; deferred means decided here but not written. This was written when the
framework and the NPI registry lookup were added (MPL-1237) and is to be updated with each change.

| Decision | State |
| --- | --- |
| D1 adapter model kept | Built. |
| D2 shared package | Built: `integration-core`, and `integration-storage` for the Blob sink. |
| D3 layers, D4 error taxonomy | Built (transport, errors, the executor's reading of them). |
| D5 policies | Built: timeouts (connect, request, response, total), retry, `idempotent`, rate limit, start-up check that one call fits its time budget. **Deferred:** circuit breaker, response cache. |
| D6 modes and start-up checks | Built: `NPI_MODE` per adapter. **Deferred:** the check that every `adapter_operation` row has a class, and the health call before going live. |
| D7 credentials | Built: Key Vault through Helm `secrets`; OAuth 2.0 client credentials with a token cache and one refresh in flight (`auth.py`, `<VENDOR>_OAUTH_*`). No vendor uses it yet. |
| D8 archive | Built: the Blob sink, header, query and body redaction, per-adapter body switch, retention by Terraform. **Deferred:** case and outbox ids in the blob name or metadata. The archive is best-effort. |
| D9 sync, poll, webhook | Sync only. **Deferred:** poll and webhook patterns. |
| D10 failure falls back to a task | Built (`vendor_failure` answer). |
| D11 simulated by default | Built. |
| D12 conformance suite and developer path | **Deferred:** the shared conformance suite and the `new-integration` skill. Connector tests with `httpx.MockTransport` are built. |
| D13 logging | Partly built: `integration_*` events for the transport, the archive and OAuth. **Deferred:** `adapter_circuit_opened` and the rest of the D13 list that depends on the breaker. |
| D14 URL and payload may change | Built for NPI: base URL and API version are settings, and the parser is chosen by version. |

## 5. Open items

- The standard default values for timeout, rate limit and breaker thresholds (to be set when the first
  integration is built; vendor-specific values are then configuration).
- The proposed order of the first operations: NPI, then LexisNexis.
- The archive: the storage account and container per environment, who gets the read role, and the
  retention period of the lifecycle policy (needs a compliance decision), and whether it may share the
  account `okta-client` archives to.
- Task volume and ownership for failed lookups (who works the human tasks).
- Whether any vendor offers a sandbox that can be used from dev or qa later.

## 6. Build order

1. Error classes and result types. 2. Transport, taken from `okta-client`. 3. Executor gaps (timeout,
`idempotent`, `error` outcome) and the D10 failure path. 4. Registry check and per-adapter mode.
5. Secret stripping (built) and the Azure Blob archive sink. 6. The conformance suite. 7. NPI as the reference integration,
then LexisNexis.
