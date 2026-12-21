# mckesson-onboard-3party-integration-core

The shared layer for calling **third-party systems** (NPI registry, LexisNexis, HIBCC, DocuSign, ...) from
workflow steps. Decision record: `knowledge/architecture-decisions/0011-third-party-integration-framework.md`.

Every new lookup or outside call follows this guide, so that adding a vendor means adding **configuration, one
connector and its tests**, and changes nothing in the workflow engine, the executor or the outbox.

- [How a call runs](#how-a-call-runs)
- [What is where](#what-is-where)
- [The rules](#the-rules)
- [Add the next lookup, step by step](#add-the-next-lookup-step-by-step)
- [Where the configuration goes](#where-the-configuration-goes)
- [What happens when a call fails](#what-happens-when-a-call-fails)
- [Worked example: the NPI registry](#worked-example-the-npi-registry)
- [Test it locally](#test-it-locally)
- [Not built yet](#not-built-yet)

## How a call runs

```
Step (config rows)        Engine (pure, no I/O)        Runner (all I/O)
  call_adapter     --->    plans the action   --->    outbox row (idempotency key)
  npi.lookup                                                  |
  inputs                                            CallAdapterSender
                                                              |  reads config.adapter_operation:
                                                              |  idempotent, default_timeout
                                                      Operation.call()      (adapters/<vendor>/operation.py)
                                                              |
                                                          Connector         (adapters/<vendor>/connector.py)
                                                              |
                                                      HttpTransport         (this package: retry, timeout,
                                                              |              rate limit, correlation id)
                                                         the vendor
   ok  -> answer event adapters.lookup.responded (found / not_found) -> <x>_result -> facts -> next step
   fail-> row dead-lettered + the same event with status "error" and <x>_failed = true
          -> the workflow's own rule raises a task (team lead: Retry / Ignore)
```

A step never knows the vendor. It names an operation (`npi.lookup`) and reads facts (`npi_looked_up`,
`npi_failed`). Replacing a vendor's payload, URL or version never changes a step.

## What is where

| Piece | Where |
|---|---|
| Errors, retry policy, rate limiter, HTTP transport, exchange record (the Azure Blob sink is planned) | this package, `src/integration_core/` |
| Operation class, connector, response parser, one folder per vendor | `services/mckesson-onboard-workflow-runner/src/app/adapters/<vendor>/` |
| Simulated lookups (dev, tests) and the lookup base class | `.../adapters/lookups.py`, `.../adapters/simulated.py` |
| Registry of operations, live switch, failure-answer lookup | `.../adapters/factory.py`, `.../adapters/live.py` |
| Timeout and idempotency from the catalog | `.../adapters/catalog.py` |
| Error mapping to retry / give up | `.../adapters/failures.py` |
| Dead letter answers the lookup with `error` | `.../executor/outbox.py` (`_raise_failure_answer`) |
| Settings (`<VENDOR>_*` environment variables) | `.../config.py` |
| Catalog and workflow rows (adapter, operation, fields, facts, tasks) | `.../itests/db/*.sql` (drafts), frozen into `packages/python/mckesson-onboard-db/migrations/releases/` |

## The rules

Every third-party lookup or call must:

1. **Go through `HttpTransport`.** No `requests`, no raw `httpx` calls in an operation or connector.
2. **Have one connector and one parser per vendor API version.** The parser maps the vendor's payload to a small
   **normalized answer**; that answer (`<x>_result`) is the contract the rules read. The vendor's shape never
   reaches a step. A new vendor version is a new parser, chosen by `<VENDOR>_API_VERSION`.
3. **Read tolerantly.** Ignore unknown fields; an optional field that is missing becomes `None`; require only
   what the answer cannot be used without. A wrong shape raises `UnexpectedResponseError` (field *names* only).
4. **Raise only `IntegrationError` classes.** `RetryableError` (5xx, 429, network), `PermanentError` (refused),
   `AuthError` (401, 403), `UnexpectedResponseError`, `OutcomeUnknownError`. "The vendor does not know the
   subject" is **not** an error: return `AdapterResult("not_found", ...)`.
5. **Be in the catalog.** A `config.adapter_operation` row with `idempotent` (true only if calling twice is
   harmless) and `default_timeout`. The executor enforces both.
6. **Keep every address, version, timeout and limit in configuration**, never in code. Secrets only from Key
   Vault (Helm `secrets`) or the environment, never in the repo, a log or a database row.
7. **Reuse the lookup shapes.** Operation key `vendor.verb`; answer event `adapters.lookup.responded`; fields
   `<x>_result` and `<x>_failed`; facts `<x>_looked_up` and `<x>_failed`. Keep the same key, inputs and result
   field as the simulated operation, so steps and rules do not change when it goes live.
8. **Model the failure in the workflow**, not in code: the `<x>_failed` field in the event's allow-list, the fact,
   and a task row for the team lead (Retry / Ignore). The framework only raises the `error` answer.
9. **Never log or echo values.** No inputs, answers, request or response bodies, vendor error text, NPI/DEA/licence
   numbers, names or addresses (ADR-0005). Use ids, status codes, error classes and timings. A note shown in the
   Inbox is **our own wording** (`AdapterResult.note`), never the vendor's text or the input.
10. **Have tests with no network**: the parser (found, not found, refused, unexpected shape, unknown and missing
    fields), the connector through `httpx.MockTransport`, the factory registration, and the failure answer.
11. **Stay simulated in dev and QA** unless the vendor is public and needs no credentials (the NPI registry).
    A credentialed vendor goes live one environment at a time, after its credentials are in Key Vault.
12. **Put nothing vendor-specific in the engine, the executor or the outbox.**

## Add the next lookup, step by step

Say the vendor is `acme` and the operation is `acme.lookup`, answering into `acme_result`.

1. **Catalog.** Add the adapter and operation rows in `itests/db/052_adapters.sql` (`adapter_key`, operation
   `lookup`, `param_schema`, `idempotent`, `default_timeout`). Reference data is insert-only in a release.
2. **Data fields.** `acme_result` and `acme_failed` in `itests/db/040_data_fields.sql`.
3. **Event allow-list.** Add both fields to the `record_values` list of `adapters.lookup.responded`
   (`056_events.sql`, and the `UPDATE` in `v2/100_workflow_v2.sql`). Without this the answer is refused.
4. **Workflow.** In `v2/100_workflow_v2.sql`: the `call_adapter` action with its inputs, the facts
   `acme_looked_up` / `acme_failed`, the failure task for the team lead, and the step's done condition.
5. **Settings.** An `AcmeSettings` dataclass in `config.py` with the `ACME_*` variables (see below), parsed and
   validated at start-up. Refuse to start on a bad value.
6. **Code**, in `adapters/acme/`:
   - `parsers.py`: one function per API version, a `PARSERS` dict, raising the shared errors.
   - `connector.py`: builds the request, calls `HttpTransport.request(...)`, then `check_status` and the parser.
     A `build_acme_connector(settings, http)` creates the transport with the timeouts, retry policy and
     `RateLimiter` from the settings.
   - `operation.py`: first the simulated `AcmeLookup` in `lookups.py` if there is none (a `_Lookup` subclass: `key`,
     `inputs_model`, `result_field`), then the live subclass with `mock = False` and `human_task()` returning
     `None`; its `call()` uses the connector.
7. **Register.** Add `acme` to `LiveAdapters` (`adapters/live.py`), register the live operation in
   `default_adapters` (it replaces the simulated one), and build it in `main.py` when `ACME_MODE=live`.
8. **Failure naming.** If the result field ends in `_result`, `failed_field()` derives `acme_failed`
   automatically. Otherwise override it.
9. **Tests.** Copy `tests/test_npi.py` (parser, connector, operation, factory) and the failure test in
   `itests/test_adapter_failure_answer.py`.
10. **Release.** Freeze the workflow with `python -m mckesson_db.workflow_release` (see
    `services/mckesson-onboard-workflow-runner/itests/db/README.md`), then add the Helm values.

## Where the configuration goes

| What | Where | Example |
|---|---|---|
| Is the operation known, may it be repeated, how long may it take | `config.adapter`, `config.adapter_operation` (`idempotent`, `default_timeout`) | `npi` / `lookup`, true, 30 s |
| Mode (live or follow `WORKER_ADAPTERS`) | `<VENDOR>_MODE` | `NPI_MODE=live` |
| Address and API version | `<VENDOR>_BASE_URL`, `<VENDOR>_API_VERSION` | `https://npiregistry.cms.hhs.gov/api/`, `2.1` |
| Timeouts: connect, request (sending), response (waiting for the answer), whole attempt | `<VENDOR>_TIMEOUT_CONNECT_SECONDS`, `_REQUEST_`, `_RESPONSE_`, `_TOTAL_`, falling back to the framework-wide `INTEGRATION_TIMEOUT_<PART>_SECONDS`, then to 3, 10, 10, 30 (`Timeouts.from_env("<VENDOR>")`; the runner reads them for NPI, and `NPI_TIMEOUT_READ_SECONDS` still works as the response timeout) | 3, 10, 10, 30 |
| Audit of every request and response (off by default) | `INTEGRATION_AUDIT_ENABLED`, `_ACCOUNT_URL` (https, required when enabled), `_STORE_BODIES`, `_MAX_BODY_BYTES`, `_CONTAINER`, `_PATH_PREFIX` (`AuditConfig.from_env()`). Retention is not an app setting: records are written hot and the Terraform storage `lifecycle_rules` (`infra/terraform/envs/*/data.tfvars`) move them to cold and delete them. Bodies are kept only for an adapter that passes `HttpTransport(store_bodies=True)` (NPI does only with `NPI_ARCHIVE_BODIES=true`); the default is off | false, true, 65536, `3-party-api-logs`, `exchanges` |
| Rate limit (per runner process) | `<VENDOR>_RATE_LIMIT_PER_SECOND`, `<VENDOR>_RATE_LIMIT_BURST` | 5, 10 |
| Short in-call retries | `<VENDOR>_MAX_RETRIES` | 2 |
| Retries over minutes (the outbox) | `config.config_parameter`: `outbox_max_attempts`, `outbox_retry_base_seconds` | 5, 30 |
| Request and response archive (ADR-0011 D8) | `INTEGRATION_AUDIT_*` above; best-effort (a full queue, a failed upload or a restart loses records: alert on `integration_archive_dropped` and `integration_archive_write_failed`); read access in Azure RBAC | off until configured |
| Credentials | Azure Key Vault, mapped in Helm `secrets: [{objectName, envName}]`, e.g. `ACME_CLIENT_ID`, `ACME_CLIENT_SECRET` | none for NPI |
| Non-secret deployment values | `infra/devops/values/values-workflow-<env>.yaml`, `services.workflow-runner.config` | `NPI_MODE: "live"` |

All settings are read when the runner starts and validated: a bad URL (not `https://`, except locally), an unknown
API version or a non-positive timeout stops the start. The rate limit is **per process**: with several replicas the
vendor sees the sum.

**Deployment note.** `values-workflow-dev.yaml` says "nothing leaves the cluster". With `NPI_MODE=live` the runner
calls `npiregistry.cms.hhs.gov` on port 443, so the cluster's egress must allow it. Check it from the pod first.

### Authentication: OAuth client credentials

Every vendor that needs a token uses `OAuthClientCredentials` (`auth.py`) through the transport, so a connector never
touches a token: `HttpTransport(..., auth=OAuthClientCredentials.from_env("ACME", http))`. It is None when
`ACME_OAUTH_TOKEN_URL` is unset (the NPI registry is public).

| Variable (`<VENDOR>_OAUTH_`) | Meaning |
| --- | --- |
| `TOKEN_URL`, `CLIENT_ID`, `CLIENT_SECRET` | Required together; the URL must be https. The id and secret come from Key Vault. |
| `SCOPE`, `AUDIENCE` | Optional, sent when set. |
| `CLIENT_AUTH` | `basic` (default) or `body` (id and secret in the form). |
| `REFRESH_MARGIN_SECONDS` | Renew this long before expiry (default 60). |

The token is cached and renewed before it expires; one token request at a time. A 401 from the vendor drops the token,
gets a new one and repeats the call once, then fails as `AuthError`. A token endpoint that refuses the credentials is an
`AuthError`; one that is down is a `RetryableError`. The token request is not archived and nothing logs a token or secret.

## What happens when a call fails

| What the vendor does | Error | The runner |
|---|---|---|
| Does not know the subject | none, a `not_found` result | records `{"found": false}`, the case goes on |
| 5xx, 429, no connection | `RetryableError` | short retries in the call, then the outbox retries with backoff |
| Answer lost (timeout, dropped) | `OutcomeUnknownError` or a timeout | repeated only if the catalog says `idempotent`; otherwise given up |
| 400, refused | `PermanentError` | dead letter at once |
| 401, 403 | `AuthError` | dead letter at once, no retry |
| Unreadable answer | `UnexpectedResponseError` | dead letter at once |

When a call is **dead-lettered** (given up, or the retries ran out) the row stays visible and replayable, and the
lookup answers with the event's status `error` and `<x>_failed = true`. The workflow raises the task. A mistake in
**our own** configuration (inputs that do not fit, a refused answer) is dead-lettered **without** that answer.

Known gap: a dead letter also raises `executor.call.failed`, which the `invitation_failed` fact reads without saying
which call failed.

## Worked example: the NPI registry

| Piece | File |
|---|---|
| Parser (API 2.1), `Errors` and empty results handled | `adapters/npi/parsers.py` |
| Connector, `build_npi_connector` | `adapters/npi/connector.py` |
| Live operation `NpiRegistryLookup` | `adapters/npi/operation.py` |
| Settings `NpiSettings` | `config.py` |
| Tests | `tests/test_npi.py`, `tests/test_npi_config.py`, `tests/test_adapter_failures.py` |

The registry has quirks that stay inside its connector: it answers **HTTP 200 for everything** (a refused request has
an `Errors` list, an unknown number has `result_count` 0) and has no credentials. Any result counts as found, whatever
its status (the status is in the answer for the rules to read). A value
that cannot be an NPI (not 10 digits) is answered `not_found` with the message "NPI must be 10 digits" and no call.

The answer kept as `npi_result` is small and stable: `found`, `npi`, `enumeration_type`, `status`, `name`,
`primary_taxonomy`, `location`, `last_updated`, `source`, `api_version`.

## Test it locally

Unit tests (no database, no network): `pnpm test:integration` and, in `services/mckesson-onboard-workflow-runner`,
`poetry run pytest tests`. Type check: `pnpm typecheck:integration`, `pnpm typecheck:wf`.

To see a real lookup, start the runner (`services/mckesson-onboard-workflow-runner/START_RUNNER.md`) with a local
database and these settings:

```powershell
$env:NPI_MODE = 'live'; $env:WORKER_ADAPTERS = 'simulated'
.\scripts\dev-stop.ps1; .\scripts\dev-start.ps1
```

Open the Workflow Test Console (web-internal, `/internal/admin/console`, through bff-internal's `/wfr`; start the runner with `WORKER_CONSOLE_API=true`), start an onboarding with an NPI, and read the case's events: each lookup
shows "... lookup answered: found / not found" and the fields it recorded. `1467949560` is found, `1000000000` is
not found, `abc` is answered without a call. To force a failure, set `NPI_BASE_URL` to a path that answers
something other than the registry's JSON.

## What the archive redacts, and what it does not

Redaction goes by **name**, not by meaning. Removed from every record: credential headers (`Authorization`, `Cookie`,
anything whose name contains `key`, `token`, `secret`, `password`), secret-named URL query values, user-info in a URL
(`https://user:pass@host`), and secret-named fields of a JSON or form body. **Not removed:** a name, a phone or fax
number, an e-mail address (the registry's `endpoint`), a street address or a licence number in a body. So a body
is archived only for an adapter that sets `store_bodies=True`, and only after someone has decided that its data may
be kept for the retention period. NPI keeps it off unless `NPI_ARCHIVE_BODIES=true`.

## Not built yet

- Case and outbox ids in the blob name or metadata of an archived exchange (ADR-0011 D8). A record is found by its
  request id.
- A circuit breaker, a response cache and a start-up health call.
- The shared conformance suite and the `new-integration` skill (ADR-0011 D12).
- Real connectors for LexisNexis and HIBCC; they are still simulated.
- Answers that arrive later, by webhook or by polling (ADR-0011 D9).
