# ADR-0005: Application Logging and Telemetry

- **Status:** Accepted for application-level implementation (v2). Infrastructure parts (AC4) and AC3 (MPL-438) deferred.
- **Jira:** MPL-342 (PLT-03); sub-tasks MPL-436, 437, 438, 439, 440, 844; MPL-1183 (log contract, event list)
- **Date:** 2026-11-19 (v2; supersedes the 2026-11-18 draft)
- **Deciders:** Solution Architect, Platform/DevX lane (P0)
- **Scope:** Application logging for all deployables: the BFFs (`bff-customer`, `bff-internal`), the frontends
  (`web-customer`, `web-internal`) and the internal backend **services** under `services/` (behind the BFFs).
  **Out of scope:** AI-call audit trail (solution architect document, sections 8.3 / 9.6). That is a
  compliance record with different retention and immutability needs and will be a separate ADR.

## Acceptance criteria traceability (MPL-342 / PLT-03)

Current focus is **application level**. Infrastructure and operations items are placeholders to be designed later.

| AC          | Criterion (short)                                                                    | Where addressed                             | Status                                   |
| ----------- | ------------------------------------------------------------------------------------ | ------------------------------------------- | ---------------------------------------- |
| 1           | Correlation ID in every log line and in responses                                    | §2, §4 Correlation, Phase 1                 | In scope                                 |
| 2           | Unhandled error logged with context; user sees plain-language message with reference | §4 Error handling, Phase 1, Phase 2         | In scope                                 |
| 3           | Events follow naming standard and are registered in event catalog                    | §4 Event standard and catalog (placeholder) | **Placeholder: needs clarity, deferred** |
| 4           | Health-check failure alerts the named on-call contact                                | §4 Health monitoring (placeholder)          | **Placeholder: infra, deferred**         |
| 5           | Personal information masked when logged                                              | §4 Never log, §4 Masking, Phase 1, Phase 4  | In scope                                 |
| 6 (MPL-844) | Application logging framework implemented for all requests                           | §2 Decision, §5 Phases 0-2                  | In scope                                 |

## 1. Context

The customer's enterprise observability platform is understood to be **Dynatrace** (to be confirmed).
The solution should use it if available, without coupling application code to it.

### Current state (verified in repo)

| Area            | State                                                                                                                                                                                                                                                                                          |
| --------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Backend logging | `structlog` on stdlib `logging`, JSON to stdout. `apps/mckesson-onboard-bff-customer/src/app/logging.py`, configured in `main.py`, used in ~19 modules.                                                                                                                                        |
| Request context | `StructlogContextMiddleware` binds `request_id`, `method`, `path`; honours validated `X-Request-ID`; logs `request_completed` with duration. `/health` and `/healthz` are skipped.                                                                                                             |
| Redaction       | Key-name based only (`_REDACT_KEYS`). Known gap, documented in `logging.py`: tracebacks may contain secret values.                                                                                                                                                                             |
| Tracing         | **None.** OpenTelemetry is not a project dependency (appears only transitively via Pulumi and as an optional FastAPI extra).                                                                                                                                                                   |
| `bff-internal`  | Scaffold, no logging configuration.                                                                                                                                                                                                                                                            |
| `services/`     | `example-service` (the only service tracked on `main`) has no logging config and no `structlog` dependency; it is the template new services copy. Other services (fact-catalog, onboard-decision, onboard-rules) exist only on feature branches and must be reviewed for logging before merge. |
| Frontend        | No logging layer. A few `console.*` calls (`App.tsx`, step-1 sections). `fetch` in `onboardingApi.ts` sends no correlation header. No error boundary or global error capture.                                                                                                                  |
| Export / sink   | None. stdout only.                                                                                                                                                                                                                                                                             |
| Deployment      | `apps/mckesson-onboard-bff-customer/Dockerfile` indicates **Azure Container Apps** (CLAUDE.md says Vercel serverless; to be reconciled).                                                                                                                                                       |

### Problems to solve

1. Browser and server activity cannot be correlated.
2. Logs have no trace or span identity and no path to the enterprise platform.
3. Redaction is incomplete (values, tracebacks).
4. Logging is inconsistent across BFFs and absent on the frontend.
5. No documented conventions or automated enforcement.

## 2. Decision

Use **open standards in application code** and **export to the customer's platform by configuration**.

| Layer                           | Decision                                                                                                                                                                                                                                                    |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Python logging API              | **Keep `structlog`** (stdlib-backed, JSON).                                                                                                                                                                                                                 |
| Instrumentation and correlation | **Add OpenTelemetry** (API/SDK, FastAPI, httpx, SQLAlchemy instrumentation, logging bridge) with **W3C Trace Context** (`traceparent`). `trace_id` becomes the correlation ID; `x-request-id` is still returned for compatibility.                          |
| Log transport                   | JSON to stdout (12-factor); the platform agent or an OTel Collector picks it up. Application code never ships logs itself. In a repo checkout it also appends JSON lines to `logs/onboard_logs.txt` (local convenience; container images stay stdout-only). |
| Export protocol                 | **OTLP** (logs, traces, metrics). Endpoint and headers are environment configuration.                                                                                                                                                                       |
| Sink (preferred)                | **Dynatrace**, via OTLP ingest or the Dynatrace extension for Azure Container Apps.                                                                                                                                                                         |
| Sink (optional/alternative)     | Any OTLP-compatible backend (Azure Monitor, Datadog, Splunk, Grafana). Changing sink is a configuration change, not a code change.                                                                                                                          |
| Frontend                        | A `logger` wrapper (no raw `console.*`), a React error boundary, global `error` / `unhandledrejection` capture, and `traceparent` injected on API calls. Browser agent is **Dynatrace RUM** if licensed, otherwise **OpenTelemetry Web SDK**.               |
| Standards                       | Defined field schema, level policy and a "never log" list (section 4), enforced by lint and tests.                                                                                                                                                          |

### Dynatrace is optional by design

- Application code depends only on `structlog` and the OpenTelemetry API.
- With no OTLP endpoint configured, the app logs JSON to stdout and runs normally (local dev, CI).
- No Dynatrace SDK is imported in application code. Dynatrace-specific pieces live in infra/config only
  (OneAgent/Operator or Collector exporter, RUM snippet injection).

## 3. Alternatives considered

| Option                                           | Verdict                                                                                                                          |
| ------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------- |
| Replace `structlog` with `loguru`                | Rejected: weaker stdlib/OTel integration, no benefit over existing adoption.                                                     |
| Dynatrace OneAgent / SDK only, no OTel           | Rejected as the primary path: vendor lock-in, and OneAgent is unavailable on some hosting models. Remains usable alongside OTel. |
| Azure Monitor / Application Insights as the sink | Viable fallback via OTLP. Not preferred if Dynatrace is the customer standard.                                                   |
| ELK / Loki self-hosted                           | Rejected: adds infrastructure to operate with no requirement for it.                                                             |
| Sentry for frontend errors                       | Acceptable alternative if Dynatrace RUM is not licensed; sends data to a third party, needs approval.                            |
| Do nothing beyond current `structlog`            | Rejected: leaves problems 1, 2 and 4 unresolved.                                                                                 |

## 4. Standards

### Field schema (every log event)

`timestamp` (UTC ISO-8601), `level`, `service`, `env`, `version`, `logger`, `event`,
`trace_id`, `span_id`, `request_id`, `idp_user_id` (the immutable IdP user id: Okta `uid`, else `sub`; the value `iam.user.idp_user_id` stores), `user_id` (internal `iam.user.user_id` uuid, only once the user is resolved from the database; not yet bound), `tenant_id` (the tenant the work is for, where relevant; always a tenant uid, never a customer slug: a `customer_id` stays a plain field under `attributes`; `tenant_code` for external users is planned once the customer-to-tenant mapping exists),
`duration_ms` (where relevant), plus caller-supplied fields.

### Log contract (MPL-1183)

Code: `packages/python/mckesson-onboard-logging/src/mckesson_logging/contract.py`. Every line is a flat JSON
object with a **fixed envelope** and at most one open object, `attributes`. A service never changes the
package to log a new field: any field that is not in the envelope is written under `attributes`, so the
top level stays the same for the SIEM and the dashboards.

| Group           | Envelope fields                                                                                                                                            |
| --------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Identity        | `timestamp`, `level`, `service`, `env`, `version`, `logger`                                                                                                |
| What happened   | `event`, `category`, `outcome`                                                                                                                             |
| Correlation     | `trace_id`, `span_id`, `request_id`, `client_ip` (where the request came from), `onboarding_id` (the case reference), `tenant_id` (a customer is a tenant) |
| Actor           | `idp_user_id`, `user_id`, `actor_type` (`user`, `service`, `system`)                                                                                       |
| Call and result | `duration_ms`, `retry_count`, `target_system`, `error_code`, `error_type`, `exception`, `stack`                                                            |
| Call site       | `filename`, `lineno`, `func_name` (added by structlog)                                                                                                     |
| Contract        | `log_schema_version` (now `1`), `attributes`                                                                                                               |

- **`category`** (closed list): `request`, `security`, `business`, `domain_event`, `integration`, `data`, `job`,
  `system`, `error` (unhandled exceptions only; a failed call is its own category at level `error`).
- **`outcome`** (closed list): `success`, `failure` (cannot go further, level `error`), `denied` (an access
  decision), `rejected` (input not valid or not on a list), `retry` (will be tried again, level `warning`), `skipped`.
  `failure` is level `error`, except a cancelled call (a `warning`). A degraded success is `success` at
  `warning`: an adapter whose answer is `error` (the call worked, the system could not look the subject up, and the
  answer is still raised as an event). A failure that is expected and recovered (the invitation service answering
  409 `already_member` on a retry) is `skipped` at `warning`.
  A value outside a closed list is not indexed: it is kept as `attributes.<field>_invalid` (cut to 64 characters),
  so a typo is visible.
- **`attributes`**: a JSON object, nested values allowed, masked like every field, capped (depth 4, 8 KB). The
  cap bounds the work as well as the output: measuring stops at the first overrun and only the key names are kept,
  with `original_bytes` as a lower bound. Keys are coerced to strings (two keys that collide, `1` and `"1"`, are
  written as `"1"` and `"1_2"`). `NaN` and `inf` are written as strings, an int of more than about 3,600 digits as
  `"<int of N digits>"`, any other object as its `str()` cut at 256 characters, a set as a list sorted by the
  `str()` of its members. Logging never raises: a value that cannot be rendered becomes `"<TypeName>"`; a mapping
  that cannot be copied is written as `{"value": "<str cut at 256>"}` (under `attributes.http` the request fields
  then go to `attributes.http_request`); a failed measurement gives the summary `truncated`, `original_bytes` (a
  lower bound), `keys` (the first 50) and `error` (the exception type name). Keep the type of a key stable, namespace
  domain data (`workflow.step`), never put bodies, tokens or personal data in it. `method`, `path` and `status_code`
  go under `attributes.http` (a caller's own non-dict `http` stays as it is and these go under
  `attributes.http_request`). A key used by several services or needed for an alert is promoted into the envelope
  and `log_schema_version` goes up.
- **Aliases:** `onboarding_case_uid` is written as `onboarding_id`, and `tenant_uid` as `tenant_id`,
  so one thing has one name in every service (`customer_id` is not an alias: the BFF's value is a client-supplied
  slug, not a tenant uid, and is written under `attributes.customer_id`). An alias passed on the call is as
  strong as the canonical kwarg and beats a value bound with `log_context`; if the call passes both, the canonical
  field wins; an alias that arrives from the bound context is resolved afterwards, canonical first. An alias value that is not used is kept under
  `attributes.<alias name>` when it differs from the canonical value, and dropped when it is the same value.
- **Open point:** in bff-customer the value bound is the route's `customer_id` path parameter (a customer slug
  supplied by the client), not a tenant uid. It is bound in `app/auth.py` (the Bearer and the cookie path) and
  `app/authz_wiring.py` from the path parameter, and in `routes/onboarding.py` (a `bound_contextvars`) from the
  request body. It is logged as `attributes.customer_id`, never as `tenant_id`, so a join on `tenant_id` with the
  runner's lines (a uid) never matches a slug by accident. The BFF binds a real `tenant_id` when the resolved tenant
  is available (the customer-to-tenant mapping is planned).
- **Reserved fields:** `service`, `env`, `filename`, `lineno` and `func_name` passed as keyword arguments would
  overwrite what describes the emitting service and call site, so `reserve_identity_fields` (first in the processor
  chain) writes them under `attributes` with the same name: an MCP outbound-call line passing
  `service=<downstream>` no longer claims to be that service, and the authz-core `service_not_allowed` line
  carries the caller's name under `attributes.service`. `version` stays settable by a startup line.
- **Helpers:** `log_context(onboarding_id=..., tenant_id=...)` binds the case to every line of a unit of work that
  is not an HTTP request: the runner's outbox and scheduler bind the case and the tenant, the inbox binds the case
  only (its claim carries no tenant), and `evaluate_case` binds nothing. `timed_call(log, event,
target_system=..., retry_count=..., will_retry=...)` writes one outbound-call line with outcome, `duration_ms`
  and `retry_count` at the right level and re-raises; its own keys override the caller's, a cancelled call
  logs a `warning` with `outcome=failure`, and a failure of the logger itself never replaces the caller's
  exception: it is reported once per process on stderr (the exception type name only) and then ignored. **Deferred:** no call site uses it yet (the runner's outbound lines set the same fields by hand, and the
  Okta, email and Claude calls keep their own timing). It was added with its tests so the shape is fixed; each
  outbound call moves to it when that code is next changed, not in this change, to keep the change to
  existing call sites small. A new outbound call uses it from the start.
- **Not in this contract:** the audit trail (a separate task), the AI-call record (a separate ADR), and the SIEM
  feed (AC6 of MPL-1183: deferred until the log format is agreed).
- **Known follow-up:** about 33 older call sites (21 in the bff-customer sign-in and Okta code, about 8 in the
  invitation-service, 2 in session-core, 2 in user-service) log their own `outcome=` words (`ok`, `not_found`, `sent`, ...) and
  `signin/audit.py` logs `category="auth"`. Those values are kept as `attributes.outcome_invalid` / `category_invalid` until each site is
  moved to the vocabulary above (put the old word in a field such as `result`).

### Correlation (AC1)

- The correlation ID is the OpenTelemetry `trace_id`. `request_id` carries the same value when the request has a
  `traceparent`, otherwise the validated `X-Request-ID` or a generated UUID. Both are bound at the ASGI layer
  before any handler runs.
- Every log line carries it, including foreign stdlib logs (uvicorn and libraries) and lines emitted while an
  error response is built. Context is cleared only after the response is fully sent.
- Every response carries `x-request-id` (and `traceresponse` when tracing is active): success, 4xx, 5xx, and
  `/health`. CORS must expose these headers (`Access-Control-Expose-Headers`) so browser code can read them.
- `request_id` is the user-facing "reference" quoted in error messages (see Error handling).

### Error handling (AC2)

- Each backend registers a **catch-all exception handler** (via the shared module) in addition to specific handlers.
  It logs `unhandled_exception` at `ERROR` with exception info, route, method, `idp_user_id`, `tenant_id` and
  the correlation ID, then returns a standard envelope:
  `{"error": {"code": "internal_error", "message": "<plain-language text>", "reference": "<request_id>"}}`
  with HTTP 500 and the `x-request-id` header.
- Messages are plain language, fixed per error code, and never contain stack traces, SQL, paths or exception text.
  The message catalog is owned by the shared module so all services use the same wording.
- Errors from `services/*` are passed through the BFF using the same envelope with the **service's reference
  preserved** (same trace), so support can follow one ID.
- The frontend error boundary and the shared API error handler display the `message` and `reference` and log
  `ui_error_captured` with the reference. The `error` envelope shape is defined in `@mckesson/api-types` (Zod) and
  `mckesson-onboard-shared-api` (Pydantic), not hardcoded.

### Event standard and catalog (AC3, MPL-438) — placeholder

**MPL-1183 settles the list of known events:** it is `config.event_definition` (seeded by the release SQL
under `packages/python/mckesson-onboard-db/migrations/releases/`, 104 definitions in the latest release folder), not a second
catalog of log event names. An event the system receives or sends must be on it: the runner's door
(`POST /events`, `accept_event`) refuses an unlisted type with a 422 and logs `event_rejected`. The executor,
for the events it raises itself (`executor.call.failed`, `executor.replay.succeeded`), flags an unlisted type with
a `warning` `executor_event_not_listed` and still writes it, so a dead-letter alarm is never lost. And `services/mckesson-onboard-workflow-runner/tests/test_event_list.py`
fails when the workflow runner's code names an event type (a `response_event` or an `*_EVENT` constant) that no release defines; other services' event types are not checked. The rest of the placeholder (KPI events,
a catalog of log event names, CI enforcement of it) is still deferred. Questions to resolve first:

- What counts as an "event": log events only, or also business/KPI events (MPL-372 clocks, MPL-377 success measures)?
- Who defines the final KPI set and clock definitions (ticket open item), and who owns the catalog?
- Naming pattern, catalog location and format, and whether CI enforcement is wanted.

Interim: the naming convention under Naming below applies as guidance only, with no catalog or CI enforcement.
MPL-372 and MPL-377 depend on MPL-342, so this must be settled before they start.

### Masking (AC5)

- Default is **do not log** PII/PHI. Where an identifier must appear, it is masked with a fixed format:
  `[REDACTED]` for secrets and free text; partial mask for identifiers needed for support (email `j***@d***.com`,
  phone and license/NPI/DEA last 4 only).
- Masking applies to **all telemetry paths, not only structlog processors**: the OTel logging bridge, span
  attributes (SQL statements without bound values, URLs without query strings, no request/response header
  capture), exception tracebacks, and frontend telemetry (no form values, no session replay of inputs).
- Detection covers both key names and value patterns (email, phone, SSN, NPI/DEA formats).
- `idp_user_id` is the IdP user id, never an email (`sub` alone can be email-shaped in Okta, so Okta `uid` is preferred). A `sub` derived from an email local-part (the in-process local login) exists in
  `local` only.
- Open question 4 (PHI) must be answered before AC5 is signed off.

### Health monitoring (AC4) — placeholder

Deferred; infrastructure level and out of scope for the current application-level work. To be designed in Phase 3:

- Probe of `/health` (what probes it, interval, failure threshold).
- Alert routing to the **named on-call contact** and ownership of that contact list.
- Application-level hook retained now: `/health` returns the correlation headers and logs failures at `ERROR`
  (successful probes are sampled, not skipped).

### Levels

The test between `WARNING` and `ERROR` is one question: **can processing carry on?** If yes it is a
`WARNING`; if not it is an `ERROR`.

- `DEBUG`: disabled in deployed environments.
- `INFO`: normal operation: lifecycle and business events, state transitions, completed calls, and
  refused requests (`access_denied`, and `auth_refused` for a 401: the system working as designed; both are
  `category=security`, `outcome=denied`). **Change for operators:** `access_denied` was `WARNING` before
  MPL-1183 and is now `INFO`, and `auth_refused` 401 lines moved from `WARNING` to `INFO` too: an alert or
  dashboard that filters on `level=warning` for refusals no longer sees them. Filter on `event` or on
  `outcome=denied` instead, and update the runbooks.
- `WARNING`: something failed or is degraded, but processing continues: a call failed and will be
  retried, a fallback was used, an input was rejected.
- `ERROR`: an operation failed and cannot go further; needs attention; always with exception info or an
  `error_code`. Never a condition you expect daily and handle.

One failing call can write both: `WARNING` with `outcome=retry` while it is retried, then one `ERROR`
with `outcome=failure` when the retries run out (the outbox does this: `failed`, then `dead_letter`; so does
the inbox evaluation: `retry` until `record_failure` gives up; the outage lines `action_outage_gave_up` and
`inbox_outage_gave_up` are `retry` at `WARNING` and become `ERROR`/`failure` only when the row is dead-lettered
or the events are failed for good). A crash while deciding access (the permission
store down, a trusted-service check raising) is an `ERROR` with `outcome=failure`, not an `access_denied` at `INFO`:
`access_denied` at `INFO` means a known caller was refused. The misconfiguration lines (`route_undeclared`,
`invalid_declaration`, `trusted_service_unconfigured`, `trusted_check_failed`, `user_route_not_supported`,
`service_token_unconfigured` and the invitation-service `api_key_unconfigured`) are `ERROR` with category `security` and
`outcome=failure`. In session-login any 5xx from the session store or the bearer check is `ERROR`/`failure` (event
`auth_refused`, or `access_denied` for a 403); only 401 and 403 are denials.
`CRITICAL` is not used.

### Naming

Event names are `snake_case`, noun_verb past tense where possible (`request_completed`, `claude_api_error`).
Context goes in fields, never interpolated into the event string.

### Never log

Credentials, tokens, API keys, full request or response bodies, PHI/PII (names, emails, addresses,
license numbers, DEA/NPI values). Use identifiers and references. Prefer an **allowlist** of loggable
fields over blocklist redaction for request data.

**One deliberate exception: `client_ip`.** To know where a request came from, `CorrelationMiddleware` binds the
client's IP address once per request, so every line of that request carries it (including `access_denied`,
`request_completed` and `unhandled_exception`). It is the entry the trusted proxy appended to `X-Forwarded-For`
(`TRUSTED_PROXY_COUNT`, default 1, the rule the rate limiters use), else the TCP peer; it is parsed as an IP
address and written in canonical form, so a client cannot put other text into a log line, and nothing is logged
when there is no valid address. An IP address is personal data in many regimes: treat the logs as holding it
(retention and access: open question 5). It is not masked, and the trace spans carry the peer address as well
(`net.peer.ip`) once span export is switched on.

### Frontend

No raw `console.*` (ESLint `no-console`). Use the `logger` wrapper. Do not log user-entered form values.

## 5. Implementation plan

**Phase 0: Shared module.** Move the logging configuration into a shared Python package (for example
under `packages/python/`) so `bff-customer`, `bff-internal` and every service under `services/` use one
implementation. Adopting it in `services/example-service` (the template new services copy) is deferred: the service is not in use, and new services should copy the setup in `apps/mckesson-onboard-bff-internal`.

**Phase 1: Backend hardening (`bff-customer`, then `bff-internal` and `services/*`).**

- Add OpenTelemetry dependencies; initialise from env (`OTEL_EXPORTER_OTLP_*`, `OTEL_SERVICE_NAME`); no-op when unset.
- Auto-instrument FastAPI, httpx, SQLAlchemy. Add `trace_id`/`span_id` processor to structlog.
- Accept and propagate `traceparent`; keep `x-request-id` behaviour and validation.
- **BFF-to-service calls:** the BFF's httpx client injects `traceparent`; each service's middleware extracts it, so a
  single trace spans the BFF and services. Services must not start a new trace when one is supplied.
- Replace key-only redaction with allowlist handling for request data and a traceback-aware scrubber
  (closes the gap noted in `logging.py`).
- Sample rather than fully skip health-check logging; always log failures.
- Shared catch-all exception handler and error envelope (AC2); correlation headers on every response (AC1).
- Event catalog and CI check (AC3): deferred, see §4 placeholder.
- Add structured logging around outbound calls that currently have none (DB, email).

**Phase 2: Frontend (`web-customer`, `web-internal`).**

- `logger` wrapper, error boundary, global error capture.
- Inject `traceparent` in the shared fetch layer used by TanStack Query.
- Add RUM or OTel Web agent per licensing decision.
- ESLint `no-console`; replace existing `console.*` calls.

**Phase 3: Infra and operations.**

- Dynatrace ingestion configuration (token handling via secrets, OTLP endpoint) in Pulumi / Container Apps config.
- Environment-specific log level and format settings.
- Dashboards, error-rate alerts and a short runbook.
- **AC4 placeholder:** health-check monitoring and alert routing to the named on-call contact (see §4 Health monitoring).

**Phase 4: Verification.**

- Unit tests: redaction (keys, values, tracebacks), field schema.
- Integration test: one trace ID visible in the browser request, backend log lines and DB span.
- Test that the app runs with no OTLP endpoint configured.
- AC1: every log line and every response (200, 4xx, 500, `/health`) carries the correlation ID.
- AC2: forced unhandled exception returns the envelope with a reference that matches the logged `ERROR` line.
- AC5: PII in keys, values, tracebacks and span attributes is masked in log and OTLP output.

## 6. Consequences

**Positive**

- One correlation ID from browser to database.
- Vendor-neutral code; Dynatrace adoption and any later change is configuration.
- Existing `structlog` investment is kept; migration risk is low.

**Negative / costs**

- New dependency set (OpenTelemetry) to keep updated.
- Added per-request overhead from instrumentation (to be measured; sampling configurable).
- Frontend telemetry needs privacy review before enabling.
- Log ingest volume has licensing cost in Dynatrace.

## 7. Risks and open questions

1. **Platform:** is Dynatrace confirmed as the customer standard, and is there another mandate?
2. **Licensing:** log ingest volume/retention limits, and whether RUM is licensed for this application.
3. **Delivery path:** OneAgent/Operator vs OTLP-only on Azure Container Apps. CLAUDE.md states Vercel
   serverless; the Dockerfile indicates Container Apps. Which is current?
4. **PHI:** can any logged field contain PHI? A SaaS tenant may require stricter masking and a BAA review.
5. **Retention and access:** required application-log retention period and who may query logs.
6. **Frontend telemetry:** is browser telemetry to a third party (RUM or Sentry) acceptable?
7. **Services in flight:** several services live on feature branches. Should adopting the shared logging module be a
   merge requirement for them?
8. **Event standard and catalog (AC3):** scope, ownership, pattern and catalog location need clarification; deferred (see §4).
9. **Health monitoring and on-call (AC4):** infra-level; named contact and alert channel not yet defined.
10. **Sessions are in-memory:** correlation IDs are per request, so this does not block logging, but it limits
    the later audit work.

## 8. Related

- ADR-0001 (auth provider), ADR-0004 (Supabase auth bridge): not present in this repo checkout.
- Future ADR: AI-call audit logging (solution architect document sections 8.3 / 9.6).

## 9. Implementation status

| Item                                                                                                                                                                                                                                                                                                                | Status                                                                                                                                                                                                    |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Phase 0: shared module `packages/python/mckesson-onboard-logging` (`mckesson_logging`) used by bff-customer and bff-internal                                                                                                                                                                                        | Done                                                                                                                                                                                                      |
| idp_user_id / tenant_id (written from `customer_id`) on error and completion log lines (scope state plus contextvar, bound in the auth dependency)                                                                                                                                                                  | Done                                                                                                                                                                                                      |
| Field names follow the new `iam` model (E5 user auth schema): `display_name` and `okta_login` are redacted keys; internal `user_id`, `user_type` and tenant fields are not bound yet                                                                                                                                | Partly done: they need code that resolves the user against `iam.user`. The repo `db` models still use `onboard`/`uid`/`tenant_uid` and must be moved to the new names by their owner                      |
| AC1: correlation ID on every log line and every response (incl. 500 and `/health`), `X-Request-ID` exposed via CORS, `traceparent` honoured                                                                                                                                                                         | Done (bff-customer, bff-internal)                                                                                                                                                                         |
| AC2 backend: unhandled error logged as `unhandled_exception`; standard error envelope with `reference`; `ErrorEnvelope` in mckesson-onboard-shared-api and `@mckesson/api-types`                                                                                                                                    | Done                                                                                                                                                                                                      |
| AC5 backend: key (exact, suffix, substring) and value-pattern masking: email, phone, SSN, DEA, DSN credentials, Bearer/JWT/`sk-` tokens, `password=` pairs; non-scalar objects (exceptions) are stringified and masked; strings over 64 KB truncated before scanning; applied to tracebacks and foreign stdlib logs | Done. Known gaps: bare 9/10-digit numbers, names and free-form PII in exception text. PHI question (open question 4) still gates sign-off                                                                 |
| uvicorn startup/error/access lines routed through the JSON + masking pipeline; `--no-access-log` respected and set on the bff-customer and bff-internal images                                                                                                                                                      | Done                                                                                                                                                                                                      |
| Backend file log: `logs/onboard_logs.txt` at the repo root, JSON lines, masked, shared by bff-customer and bff-internal (tell them apart by `service`); on by default in a repo checkout, off in images and tests; `LOG_DIR` / `LOG_TO_FILE=false` override; no rotation (plain append, Windows-safe)               | Done                                                                                                                                                                                                      |
| UI log file (`logs/onboard_ui_logs.txt`)                                                                                                                                                                                                                                                                            | Deferred with the rest of UI logging (a browser cannot write files; it would need a dev-server plugin or a backend endpoint)                                                                              |
| Claude guidance: CLAUDE.md Logging section, `add-logging` skill, python-reviewer checks                                                                                                                                                                                                                             | Done                                                                                                                                                                                                      |
| OpenTelemetry: W3C Trace Context, `trace_id`/`span_id` on every log line, `traceresponse` header, FastAPI + httpx + SQLAlchemy instrumentation, OTLP/HTTP export only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, span masking (URL query strings dropped, PII masked), `/health` not traced                         | Done (bff-customer and bff-internal). Not yet verified against a real Dynatrace/OTLP backend; OTel logs bridge not used (logs go via stdout)                                                              |
| Phase 2 frontend (logger, error boundary, `traceparent` on API calls, error reference shown to users, `no-console` lint)                                                                                                                                                                                            | Deferred: built and then removed from this change; UI logging is out of scope for now. The error envelope (`ErrorEnvelope` in `@mckesson/api-types`) stays, as the backend contract                       |
| Browser agent (Dynatrace RUM or OTel Web SDK)                                                                                                                                                                                                                                                                       | Deferred with Phase 2; also needs the licensing and third-party-telemetry decisions (open questions 2 and 6)                                                                                              |
| Container build for bff-internal includes the shared package (repo-root context, `Dockerfile.dockerignore`); built and `/health` verified locally                                                                                                                                                                   | Done. Not wired into CI (the pipeline only builds bff-customer)                                                                                                                                           |
| `services/example-service` adopting the shared logging module and Dockerfile changes                                                                                                                                                                                                                                | Deferred (service not in use; left unchanged)                                                                                                                                                             |
| MPL-1183 log contract: envelope + `attributes`, closed `category` / `outcome` lists, level rule (warning: can carry on, error: cannot), `onboarding_id` and `tenant_id`, `log_context`, `timed_call`; `access_denied` is `info`; runner outbox, adapter call, intake, inbox and scheduler lines follow it           | Done (shared package, runner, and every genuine denial; the misconfiguration lines are ERROR with category and outcome). Not done: the older `outcome=` / `category="auth"` call sites (see Log contract) |
| MPL-1183 event list = `config.event_definition`: unlisted events refused at the door, flagged and still written for the executor's own events; test that every event type the runner names is defined                                                                                                               | Done. One known gap: `onboard.augmentation.scored` has no definition (no current workflow uses it; needs an Alembic revision)                                                                             |
| MPL-1183 AC4 (Salesforce events through Kafka or IBM MQ) and AC6 (SIEM)                                                                                                                                                                                                                                             | AC4: runner README and design docs say Kafka; no consumer exists (the listener is the only intake). AC6: deferred until the log format is agreed                                                          |
| AC3 event standard and catalog (MPL-438)                                                                                                                                                                                                                                                                            | Deferred                                                                                                                                                                                                  |
| AC4 health monitoring and on-call alerting                                                                                                                                                                                                                                                                          | Deferred (infra)                                                                                                                                                                                          |

## 10. Review and approval

| Reviewer | Role               | Decision | Date |
| -------- | ------------------ | -------- | ---- |
|          | Solution Architect |          |      |
|          | Platform/DevX (P0) |          |      |
|          | Security / Privacy |          |      |
