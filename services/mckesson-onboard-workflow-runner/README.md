# workflow-runner

Internal-only service. It runs the workflow controller (`packages/python/mckesson-onboard-workflow-engine`) for each
onboarding, and sends the actions the controller decides on. A BFF writes events to the inbox; a
browser never calls this service.

The library holds the decisions; this service holds everything around them:

| Part | Does |
|---|---|
| `runtime/inbox.py` | takes an inbox row (`FOR UPDATE SKIP LOCKED`) and locks the onboarding |
| `runtime/evaluation.py` | one evaluation: load the snapshot and the state, call `evaluate`, write the `Decision` in one transaction |
| `runtime/scheduled.py` | `deliver_due`: raise the scheduled events that are due through the event door (`accept_event`). **There is no poller**: whatever carries the event at its due time calls it |
| `runtime/sweep.py` | the daily sweep and stuck detection (not built) |
| `executor/outbox.py` | takes due outbox rows, claims each, sends it, marks it done or failed |
| `executor/dispatch.py` | by action type: `create_task`, `call_adapter`, `send_notice`, `flag_change` |
| `repository/` | reads and writes the `config` and `runtime` tables, and converts rows to and from `workflow_engine` models |
| `routes/events.py` | **`POST /events`**: the event listener (below) |
| `routes/invitation_bounces.py` | **`POST /invitation-bounces`**: a bounced invitation email, sent to the cases that wait on it (below) |
| `schemas.py` | the **input format** of the listener (`EventIn`) |
| `runtime/inbox_signal.py`, `runtime/inbox.py` | **the signal and the scan**: receive the API's signal and scan the inbox table (below) |
| `runtime/claim.py` | **the lock**: claims an onboarding with a row lock, so one evaluation runs at a time (below) |
| `runtime/actions/` | **the prerequisite actions**: one class for each kind, and the **`ActionFactory`** that builds one from a configured row (below) |
| `runtime/prerequisites.py` | the runner: reads an event type's rows, has the factory build every action, runs them in order |
| `runtime/intake.py` | accepting an event: find the definition, check the status, store it, start the onboarding or tie the event to one |
| `routes/health.py` | `/health` and `/ready` |

The database belongs to `packages/python/mckesson-onboard-db`. This service runs no migrations.

**To start it on a machine** (install, migrate, seed, start, stop, reset), read [`START_RUNNER.md`](START_RUNNER.md): it is written so that Claude can follow it step by step.

## The event listener: `POST /events`

One generic door for events, in **one defined input format**. The listener does not read source
messages: whatever sends an event (Salesforce through Kafka, the portal, DocuSign, Command Center,
an adapter) is first turned into this format by the integration layer, a transformer that is not
written yet. The listener only checks the envelope and stores it. It decides nothing about the
workflow: it **records the event** and, for a start event, **creates the onboarding**. The
controller, reading the inbox, decides what follows.

The format is also in the OpenAPI document (`/openapi.json`, schema `EventIn`).

```json
{
  "event_type": "salesforce.opportunity.secure_voc",
  "dedupe_key": "salesforce:salesforce.opportunity.secure_voc:006-4411",
  "occurred_at": "2026-11-28T09:30:00Z",
  "subject": {"opportunity_id": "006-4411"},
  "customer_type": "independent_pharmacy",
  "values": {"specialty": "ophthalmology", "est_drug_spend": 1250000},
  "data": {"anything": "else the source sent"}
}
```

| Field | | Meaning |
|---|---|---|
| `event_type` | required | the key of an event definition (`config.event_definition`), such as `portal.customer.signed_in` |
| `dedupe_key` | required | the sender's own id for the event. The same key is accepted **once**: a retry returns 200. An event type with a duplicate rule (below) ignores the sender's key: the runner builds it from the fields the rule names |
| `subject` | required | which onboarding the event is about: **exactly one** of `opportunity_id`, `onboarding_id` (uuid), `external_ref` (`{"system", "id"}`, an id recorded against the onboarding, such as a DocuSign envelope) |
| `occurred_at` | optional | when it happened at the source (ISO 8601) |
| `status` | by event type | required and one of the definition's `statuses` if the event type has statuses (for example `approved` or `denied` on `salesforce.credit.decided`); refused if it has none |
| `customer_type` | start events | the key of a customer type (`independent_pharmacy`) |
| `tenant` | start events | `{"name"}`: the customer's **new tenant**. Its code is made from the opportunity id (`OPP_006_4411_1F3A9C2B`), so one tenant for each onboarding, and the same one if the event is sent again |
| `contact` | start events | `{"email", "first_name"?, "last_name"?}`: the person on the request. Becomes the **primary user** of the tenant, recorded and **not invited** |
| `actor` | optional | who did it at the source (a staff member's key). Recorded as who made a decision; the source system if absent |
| `values` | optional | data field key to value. A start event writes them as version 1 of the onboarding's values (source `sales`, not yet validated). Every key must be a data field and every value of its type (number, flag, date as `YYYY-MM-DD`, text, JSON); nothing is converted. One bad key or value refuses the whole event |
| `data` | optional | anything else the source sent. Stored as it is, never read |

No other field is accepted. Keys are lower case with underscores.

What happens, in one transaction:

1. The definition is found by `event_type` (else **422** `unknown_event_type`) and the `status` is checked
   (**422** `invalid_status` or `status_not_allowed`).
2. The event goes into `runtime.event_inbox` (`status = new`) once, as the whole envelope. A repeated
   `dedupe_key` changes nothing. What makes a repeat is the event type's **duplicate rule** when it has one
   (`config.event_definition.dedupe_rule`, `app/runtime/dedupe.py`): `{"parts": [...], "on_duplicate": "ignore"}`.
   The runner builds the key as a hash of the `parts` (`event_type`, `status`, `subject.system`, `subject.ident`,
   `occurred_at`, `values.<data field key>` of a data field that is not personal data), so every sender gets the
   same answer and no business id sits in the `dedupe_key` column. A part the event lacks is **422**
   `dedupe_field_missing`; a rule the runner cannot apply (an unknown part, a personal-data field) is **500**
   `dedupe_rule_invalid`, logged at ERROR. `on_duplicate` is `ignore` (the first is kept, the repeat gets 200) or
   `accept_as_correction` (the repeat is stored as a new event under the key and `#2`, `#3`; only for an event
   type whose actions are safe to run again). Without a rule the sender's key is used. A rule applies to events
   received after it is set: an event stored under an earlier key is not matched against the new one. The rule is
   set in the release SQL with the rest of the event definition (`itests/db/056_events.sql`); no event type has
   one yet, so E01 keeps the key the ingest builds.
3. The event type's **prerequisite actions** run, in order (next section). **E01 runs three** (the cut-over, MPL-1061):
   `check_start_event` (the shape: **422** `tenant_required`, `salesforce_account_id_required`, `contact_required`;
   and the gate: an opportunity that already has an onboarding is an *existing customer*, so the event is kept in
   the inbox as `ignored` (`last_error = existing_customer`) and the answer is **202** `{"status": "ignored",
   "reason": "existing_customer"}` with no case uid; `TODO(salesforce-payload)` in `start_check.py`),
   `create_tenant` and `create_onboarding`, all in one transaction. Everything else about the customer (the
   contact's user, the accounts, the values, the numbers, the outside ids) is made by **S01's `onboard.*`
   operations**, which fail as a staff task, not as a 422 (the old rows stay at positions 13 to 17, disabled).
   A tenant has **one primary user**, the first onboarding's contact (`runtime.onboarding_case.primary_user_uid`);
   a restart corrects a never-invited user's email in place. For reference, the old E01 rows created the onboarding
   (`subject` must be an `opportunity_id`, **422** `subject_not_allowed`; `customer_type` is needed, **422**
   `customer_type_required`, `unknown_customer_type`; pinned to the current published workflow version of the
   customer type, **409** `no_workflow` if none), record `values` (**422** `invalid_values`, naming keys but never
   values) and record the opportunity id as an external ref. An opportunity that already has an onboarding does not
   start a second one.
4. An event type with **no** actions just has its onboarding looked up from the `subject`. **No match is not an
   error**: the event may have arrived before its start event, so it is **parked**: stored with
   `onboarding_case_uid: null`, and the bridge does not wake a case for it. The event that **creates** the case
   links every parked event of the same subject (`external_system`, `external_id`) to it in the same transaction
   (`parked_events_linked`), and the case is woken once; they are read in the order they were received. A parked
   event whose case never comes is expired after `pending_event_max_age_seconds` (`runtime/no_case.py`): `ignored`
   with `last_error = no_case_expired`, an ERROR line `pending_event_expired` (id and type only) and visible in the
   console inbox. A case with no start event is still logged (`onboarding_cases_without_start_event`); with
   `orphan_case_action = task` it also gets one task for `orphan_case_task_role` (default `onboarding.team_lead`).
   The four settings are foundation-scope `config.config_parameter` rows, read on every pass:
   `pending_event_max_age_seconds` (default 86400), `orphan_case_age_seconds` (default `ORPHAN_CASE_AGE_SECONDS`,
   3600), `orphan_case_action` (`log` or `task`, default `log`), `orphan_case_task_role`. (An event whose actions
   need an onboarding that is not there is refused with **409** `onboarding_not_found` instead, so the sender tries
   again.)
5. `pg_notify('workflow_inbox', <inbox uid>)` wakes the consumer when the transaction commits.

Responses: **202** accepted (`inbox_uid`, `status`, `onboarding_case_uid`, `started`), **200** duplicate,
**401** no or wrong token, **413** event over `MAX_PAYLOAD_BYTES`, **422**, **409**. Every error is the
standard envelope `{"error": {"code", "message", "reference"}}`; the reference is the `x-request-id`.
Messages never echo what was sent.

**Logging** (ADR-0005): `event_accepted`, `onboarding_started`, `event_duplicate_ignored` and a warning
`event_rejected` with its reason, with event type, ids, field keys and `duration_ms`. Never the envelope or a
value: it carries names and emails. There is a test for it.

**Not events:** E32 to E36 (reminder, SLA warning, signature expiry, recheck, daily sweep) are timers the
controller sets. They never arrive here.

### Configuration

| Variable | |
|---|---|
| `DATABASE_URL` | required |
| `USER_SERVICE_URL`, `USER_SERVICE_TOKEN` | required: the user-service and the runner's own key there (see "Identity goes through the user-service") |
| `CONFIGURATOR_SERVICE_URL`, `CONFIGURATOR_SERVICE_TOKEN` | required: the configurator-service and the runner's own key there (the `"workflow-runner"` entry of its `CONFIGURATOR_SERVICE_TOKENS`; see "Config goes through the configurator-service") |
| `CONFIGURATOR_SERVICE_TIMEOUT_SECONDS` | default 5 |
| `WORKFLOW_RUNNER_TOKENS` | required: a JSON object of calling service to its own key, each at least 24 characters and all different, for example `{"bff-internal": "...", "event-source": "...", "timer-listener": "...", "bff-customer": "..."}`. A caller sends its key as `X-Service-Token`; the key says who is calling and each route admits only the callers it names (`bff-internal` the staff routes, `timer-listener` only `POST /timer-events`; `event-source` only `POST /events`: Salesforce, Okta, adapters; `bff-customer` only `POST /invitation-bounces`; anything else is a 403). The service has no sign-in of its own and refuses to start without it. The old single `WORKFLOW_RUNNER_TOKEN` is no longer read here (the staff BFF still calls it that: it is its own key) |
| `CASE_SERVICE_URL`, `CASE_SERVICE_TOKEN` | required: where case-service is and the runner's key in its `CASE_SERVICE_TOKENS` (`{"workflow-runner": "<key>"}`). The runner no longer writes the case, accounts, values, identifiers or external refs itself: it calls case-service. A 5xx, a timeout, or a 401/403/404 without a service error body is a 503 at intake (and a retry in S01); a 409/422 is the sender's refusal (a dead letter in S01) |
| `USER_SERVICE_URL`, `USER_SERVICE_TOKEN` | required: where user-service is and the runner's key in its `USER_SERVICE_TOKENS` (the caller name is `workflow-runner`). The tenant (`POST /tenant`) and the primary contact are made there |
| `WORKER_ENABLE_DOCS` | `true` serves FastAPI's `/docs`, `/redoc` and `/openapi.json` (open to anyone, so off by default) |
| `DB_POOL_SIZE` | default 5 (plus 5 overflow) |
| `ORPHAN_CASE_AGE_SECONDS` | default 3600 (N): a case with no start event in the inbox after this long is logged as the warning `onboarding_cases_without_start_event` (count, age of the oldest, a sample of ids), on the scheduler's alert clock (`SCHEDULER_ALERT_SECONDS`, 15 minutes). Nothing is deleted: a corrected re-send of the start event completes the case. The scheduler must be on (`WORKER_SCHEDULER_ENABLED`, on in every deployed environment). Alert on that event name; whoever owns the runner's alerts decides what to do with the cases |
| `SERVICE_TIMEOUT_SECONDS` | default 5: how long one call to case-service or user-service may take. Intake makes the calls while it holds a database connection, so a service that never answers holds one for this long per call; the result is a 503 and nothing is kept |
| `INTAKE_CONCURRENCY`, `INTAKE_WAIT_SECONDS` | default the pool size, and 5: how many `POST /events` work at once, and how long one more waits for a slot before a 503 `runner_busy` (the sender and the Kafka ingest retry). Keeps `/ready`, the consumer and the executor from waiting for a connection behind slow services |
| `MAX_PAYLOAD_BYTES` | default 1000000 |

```bash
DATABASE_URL=... WORKFLOW_RUNNER_TOKENS=... USER_SERVICE_URL=... USER_SERVICE_TOKEN=... CASE_SERVICE_URL=... CASE_SERVICE_TOKEN=... poetry run uvicorn app.main:create_app --factory --port 8004
```

### What happens first is configuration: `config.event_prerequisite_action`

Which actions the worker takes before it passes an event on, in what order and with which parameters, is **rows of
`config.event_prerequisite_action`** (one per event type and position). **Changing it needs no deployment and no
restart**: the worker reads the rows for each event, so the next event follows the change. A row has `enabled` (the
kill switch, effective at once) and counts only when `status` is `approved` or `published`; a draft is not run. The
author and the approver differ, as for the other configuration.

What an action *can* do is code, a closed list (`EventActionType`). They are generic, so a new event rarely needs a new
one; a new **kind** of action is the one thing that needs a release.

**How an action is built (factory pattern)**, in `runtime/actions/`:

- **`ActionExecutor`** (`base.py`) is the interface. A subclass sets `action_type` (which `EventActionType` it is) and
  `params_model` (a pydantic model its parameters must fit) and implements `async execute(ctx)`.
- **`Context`** is what the actions of one event share: the event, the definition, and what the actions before found or
  made (`tenant_uid`, `case_uid`, and the counts the listener logs). `ctx.require_tenant()` and
  `ctx.require_onboarding()` give an action the tenant or onboarding it needs, or refuse.
- **`ActionFactory`** (`factory.py`) holds the registry, class by `action_type`. `factory.create(action_type, params, ...)`
  picks the class (none: **500** `action_not_implemented`), checks the row's `params` against its `params_model` (bad:
  **500** `definition_invalid`) and returns an instance holding the checked parameters. An action never sees raw
  configuration and never looks itself up.
- **`default_factory()`** (`__init__.py`) lists the classes that are written. The app owns one factory
  (`create_app(..., action_factory=...)`, default `default_factory()`), so a test can build its own.
- **The runner** (`prerequisites.py`) asks the factory for **every** row first, so one bad row refuses the event
  before the first action writes anything, then runs them in position order.

Files: `tenant.py` (`CreateTenant`, `CreateUser`), `onboarding.py` (`CreateOnboarding`, `AddExternalRef`), `records.py`
(`RecordValues`, `RecordDecision`).

**To add a kind of action:** (1) add it to `EventActionType` and to the table's CHECK (migration WFE_0001);
(2) write a class that sets `action_type` and `params_model` and implements `execute`; (3) list it in
`default_factory`. Nothing else changes: the runner, the listener and the table are untouched. A test shows it: a
stub `create_account` is refused by the default app and runs in one built with it registered.

| `action_type` | Does | `params` | |
|---|---|---|---|
| `check_start_event` | the start event's shape (**422**) and the existing-customer gate (the event is kept as `ignored`, nothing more happens) | none | written |
| `create_tenant` | the customer's **external tenant** (`onboard.tenant`), found or made by user-service (`POST /tenant`) from the event's Salesforce Account: a returning customer (the same Account) gets its existing tenant, whatever code is sent; a new customer gets the code the event names or one made from the opportunity id. Needs `tenant.name`. A code that belongs to a tenant with another Salesforce number is refused (**409** `tenant_code_taken`) | none | written |
| `create_onboarding` | the onboarding for the subject's opportunity, **in that tenant**, on the published workflow of the customer type. Needs `create_tenant` before it, or an onboarding that exists | none | written |
| `record_values` | the envelope's `values`, each a new **version** of the value (the old one stops being current). The same value again changes nothing | `{"source": "sales"}`: who it came from (`customer`, `sales`, `system`, `employee`, `lookup`, `document_ai`). Optional `"fields": [...]`: the only data fields the event type may set; any other refuses the event (**422** `values_not_allowed`) | written |
| `add_external_ref` | the subject's id against the onboarding, so later events find it | `{"system": "docusign"}`, optional: defaults to the event's source system | written |
| `create_user` | the `contact` as an **external user** of the tenant (`onboard.user`, its `user_addon_info` with `is_primary`, and its `user_tenant` membership), status **`pending_approval`**: no Okta account, no invitation. One external user per email: a person already known is added to this tenant, not made again, **but only by a system event** (Salesforce) or a member of the super tenant: an event a person with a limited scope posts is refused with 409 `contact_exists_elsewhere` before any action runs (see "Linking an existing contact"). Each link is logged as `tenant_member_linked` (ids only) | `{"is_primary": true}` | written |
| `record_decision` | a decision about the onboarding as a new **version**; the same outcome again changes nothing. Needs an onboarding | `{"kind": "contact_approval", "outcome_from": "status"}`, or a fixed `"outcome"` instead | written |
| `record_value_check` | the check of one value (S07): the event's status (`passed`, `failed`, `resolved`) becomes the validation status of the current value (`passed`, `discrepancy`, `resolved`); `data.field_key` names the field. A field with no value refuses the event (**409** `value_not_found`) | none | written |
| `record_document` | a document of the onboarding: `{"mode": "uploaded"}` keeps a new version, `"checked"` sets the scan or the check of the current version, `"signed"` marks the current version signed (E09: `data.document_type` names the form; a form never uploaded is made, scan clean and check passed, because DocuSign is its source), `"received"` keeps a document from an outside system as a new version, scan clean and check passed (E14: the config row names `document_type`, here `manufacturer_response`; the event status is kept in the file name) | `{"mode": ...}` (`"received"` also `document_type`) | written |
| `restart_step` | a new run of a step. Optional guards (default off): `only_status`, `only_document` (the event's `data.document_type`); `cancel_open_tasks` also cancels the step's open tasks | `{"step": "S09", "only_status": "failed"}` | no |
| `complete_tasks` | closes the onboarding's open tasks of `step` with the exact `title` (status `done`, outcome `auto`, by `workflow engine`), when the guards (`only_status`, `only_document`) pass and every document in `require_passed` (current version check passed) / `require_signed` (current version signed) is in order | `{"step": "S09", "title": "...", "require_signed": ["w_9"]}` | no |
| `create_account` | | | **planned**. A row for one is refused (**500** `action_not_implemented`), never skipped |

- **All or nothing.** They run in the transaction that stores the event, so if one fails (bad values, no workflow, no
  onboarding) the event is refused and nothing is kept.
- **Only facts about the world.** An action writes that an onboarding exists, a value changed. The step state, the
  status and the outbox are the controller's: it is the only writer of those. So hold, resume and cancel are not
  actions (B20).
- **Checked before anything is written.** An unknown type or bad `params` is a configuration error: **500**
  `definition_invalid`, logged with the event type and position, never with the event.
- **Seeded:** E01 (`check_start_event`, `create_tenant`, `create_onboarding`; the five creation rows are
  disabled, S01 makes those records) and `command_center.contact.decided` (`record_decision` of kind `contact_approval`, its outcome the
  status). Also `record_decision` for E17, E19, E20, E24, E25 and E26 (`master_data_unblock`, `launch`,
  `credit_decision`, `customer_center_activation`, `tech_setup`, `test_order`), and `record_values` for E04
  (`pricing_approved`) and E11 (the three lookup results), each limited to its `fields`. Others (E06 values, E07 and
  E09 documents) come with their action types.
- **Every runtime row carries the tenant of its onboarding** (`tenant_uid`, in the 16 `runtime` tables). The database
  refuses a child row whose tenant differs from its onboarding's, and an inbox event is matched to an onboarding and
  a tenant together or to neither. An event with no onboarding yet has no tenant.
- **The primary user and the invitation.** `create_user` only records the contact. The step S21 (a Sales Ops task)
  approves it, and S05 then calls the invitation-service. **The invitation-service does not take a user in the status
  `pending_approval` yet**: it answers 409 for a person who already exists. It has to move such a user to `invited`.

### What the transformer will do (not written)

For each source message it will build this envelope: choose the `event_type`, make the `dedupe_key`, put the
onboarding id in `subject`, the status in `status`, and the data fields in `values`. The columns of the config
tables that describe a source message are for it, not for the listener, and the listener does not read them:
`event_definition.correlation_path`, `status_path` and `topic`. The listener uses from the definition only
`event_type`, `source_system` and `statuses`. (The trigger table and its start map are gone: the envelope's `values`
are already keyed by data field, and what happens for an event is the prerequisite actions.)

### The ingest process: Kafka to `POST /events` (`app/ingest/`)

The transformer above. Salesforce calls MuleSoft, MuleSoft publishes to Kafka, and this **separate process**
(`python -m app.ingest`, the same image, no database) reads the topic, maps each message to the canonical envelope
and posts it to `POST /events` with the `event-source` key. Step 1 maps one event, E01
(`salesforce.opportunity.secure_voc`).

```
Salesforce -> MuleSoft -> Kafka topic -> ingest: parse -> map -> POST /events -> inbox -> controller
                                            \-> <topic>.dead-letter   (a message that can never be accepted)
```

**Kafka is not this service's.** Connection (TLS, SASL), consuming, commit, dead letters and replay are the shared
package `packages/python/mckesson-onboard-kafka` (`mckesson_kafka`), which any service that needs Kafka uses. What is
in `app/ingest/` is only what is the ingest's own:

| Part | |
|---|---|
| `contract.py` | the wrapper MuleSoft publishes (`type`, `schema_version`, `occurred_at`, `data`, and an optional `id` that nothing reads) and E01's `data`. **Provisional**: the Salesforce field names are not agreed yet. The five fields S01 requires (`legal_name`, `address`, contact email, `specialty`, `location_count`) are all in it, and so is the organization `npi` (sent on as the unverified `npi` identifier: step S02 looks the organization up by it and cannot finish without it) |
| `mapper.py` | message to `EventIn`, pure. `dedupe_key` is built per event type from business attributes (`Rule.key`; for E01 `salesforce:<type>:<opportunity id>`), never from a sender id or the Kafka offset: one onboarding starts for an opportunity, so a MuleSoft retry, a redelivery and a flow that fires again are one event. A new event type brings its own rule (a status change needs the new status and the source time in its key). A missing `legal_name` or `address` is **not** filled in from another field: S01 then asks Sales, which is what it is for. Add an event by adding a rule to `_RULES` |
| `forwarder.py` | the HTTP call and how the answer is read (below). Redirects are never followed |
| `processor.py` | one message: map, forward, retry, commit or dead-letter. The offset is committed only after the runner answered |
| `health.py` | `/health` and `/ready` on `INGEST_HEALTH_PORT` (8008): the loop's heartbeat, since the process has no API |
| `settings.py` | the environment, refusing anything missing or unsafe |
| `replay.py` | `python -m app.ingest.replay`: put dead letters back on the topic, on purpose |

The source reads **one message at a time** (`max_records=1`): one round trip to the runner per message, in order, with the offset committed after each. That is deliberate (the simplest commit and retry), and the throughput limit; batching comes only if the volume needs it.

What the runner's answer does: **200, 202** delivered, commit. **400, 413, 422**, and only these (the event itself
is refused): dead-letter as `runner_<status>_<code>`, commit. **409**, or **404 `onboarding_not_found`**: retry, then
dead-letter as `retries_exhausted_<code>` after `INGEST_MAX_CONFLICT_ATTEMPTS` (5 tries with delays of 1, 2, 4 and 8 s: up to about 15 s of waiting, plus the calls). That is enough for E01, which makes its own onboarding and so never gets `onboarding_not_found`; an event type that can arrive before its onboarding needs its own, longer budget when it is mapped. **Everything else** (401, 403, other
404, 3xx, 408, 429, 5xx, a timeout, no connection): the runner or our setup is the problem, not the message: retry
without limit, never dead-letter. A message that is not JSON, not the wrapper, has bad `data` or a type with no
mapper is dead-lettered (`invalid_message`, `invalid_data`, `unsupported_type`), and so is a message that breaks the
reader itself (`processing_error`, for example JSON nested far too deep), because a crash would restart and read it
again for ever.

A long wait does not lose the partition: while it retries, the process stays in the consumer group (`idle` pauses the
partitions and keeps polling). It also means **one message that keeps failing holds up the topic**: that is on
purpose (order, no loss), and it is why `ingest_message_stuck` is an ERROR.

| Variable | |
|---|---|
| `RUNNER_URL` | required: the runner. Plain `http` only for loopback or an in-cluster service name; anything else must be `https` |
| `INGEST_RUNNER_OAUTH_TOKEN_URL`, `INGEST_RUNNER_OAUTH_CLIENT_ID`, `INGEST_RUNNER_OAUTH_CLIENT_SECRET` | required (the token URL must be `https`): the OAuth 2.0 client-credentials client the ingest uses to call the runner. `INGEST_RUNNER_OAUTH_SCOPE`, `_AUDIENCE`, `_CLIENT_AUTH` (`basic` or `body`) and `_REFRESH_MARGIN_SECONDS` (60) are optional. The token is cached until shortly before it expires, sent as `Authorization: Bearer`, and on a 401 renewed once and the call repeated (`integration_core.OAuthClientCredentials`) |
| `EVENT_SOURCE_OIDC_JWKS_URL`, `_ISSUER`, `_AUDIENCE`, `_CLIENT_ID` | on the **runner**, all four or none: it then accepts that access token as the `event-source` caller (signature, issuer, audience, expiry, and the token's `cid`/`azp` is the client). The other callers keep their `X-Service-Token` |
| `INGEST_TOPIC` | required. `INGEST_DEAD_LETTER_TOPIC` defaults to `<topic>.dead-letter`, `INGEST_GROUP_ID` to `workflow-runner-ingest` |
| `KAFKA_*` | the connection, from `mckesson_kafka`: `KAFKA_BOOTSTRAP_SERVERS` (required), `KAFKA_SECURITY_PROTOCOL` (`SSL`, `SASL_SSL`; `PLAINTEXT` and `SASL_PLAINTEXT` only with `ENVIRONMENT=local`), `KAFKA_SASL_MECHANISM` (`PLAIN`, `SCRAM-SHA-256`, `SCRAM-SHA-512`), `KAFKA_SASL_USERNAME`, `KAFKA_SASL_PASSWORD`, `KAFKA_SSL_CAFILE`, `KAFKA_SSL_CERTFILE` + `KAFKA_SSL_KEYFILE` |
| `INGEST_REQUEST_TIMEOUT_SECONDS`, `INGEST_RETRY_BASE_SECONDS`, `INGEST_RETRY_CAP_SECONDS`, `INGEST_MAX_CONFLICT_ATTEMPTS`, `INGEST_ESCALATE_EVERY` | 10, 1, 60, 5, 10 |
| `INGEST_MAX_POLL_INTERVAL_SECONDS`, `INGEST_HEALTH_PORT`, `INGEST_LIVENESS_SECONDS` | 300, 8008, 180 |

```bash
# from this folder (the image sets PYTHONPATH itself)
PYTHONPATH=src ENVIRONMENT=local RUNNER_URL=http://localhost:8004 INGEST_RUNNER_OAUTH_TOKEN_URL=https://... \
  INGEST_RUNNER_OAUTH_CLIENT_ID=... INGEST_RUNNER_OAUTH_CLIENT_SECRET=... \
  KAFKA_BOOTSTRAP_SERVERS=localhost:9092 INGEST_TOPIC=salesforce.opportunity poetry run python -m app.ingest
```

**Dead letters.** A message set aside keeps its body as it came and gets the headers `dead_letter_reason`,
`dead_lettered_at`, `source_topic`, `source_partition`, `source_offset`. The body holds the same data as the source
topic (names, emails, addresses), unredacted, because a replay needs it: the dead-letter topic needs the same access
control as the source topic and a retention of days (7), not months. After the cause is fixed, replay them (counts
only without `--yes`; the `dedupe_key` stops a message that was already handled from being handled twice). Run it
with a **replay identity** of its own (DESCRIBE and READ on the dead-letter topic, WRITE on the source topic), from the
on-call group's machine, not from the pod: the ingest's identity cannot read dead letters, by design
(`infra/devops/docs/workflow-ingest-dev.md`):

```bash
PYTHONPATH=src poetry run python -m app.ingest.replay                                   # how many
PYTHONPATH=src poetry run python -m app.ingest.replay --reason invalid_data --limit 10 --yes
```

Logging (ADR-0005), with topic, partition, offset, the opportunity id (an id, not personal data) and `duration_ms`, never the message:
`ingest_message_received`, `ingest_event_forwarded`, `ingest_forward_failed`, `ingest_retry_scheduled`,
`ingest_message_unreadable`, `ingest_message_unmappable`, `ingest_started`, `ingest_stopped`, and at **ERROR**, the
ones to alert on: `ingest_message_dead_lettered`, `ingest_message_stuck`, `ingest_commit_failed`,
`ingest_dead_letter_failed`, `ingest_crashed`. The call to the runner carries `x-request-id` (a hash of the dedupe
key) so the runner's `event_accepted` line can be matched to the message.

**Local development and tests.** `docker compose -f infra/docker/docker-compose.kafka.yml up -d` starts one Kafka with
the topics (the dead-letter topic with 7-day retention). `scripts/dev_mulesoft.py` is a stand-in for MuleSoft (it
refuses to run outside `ENVIRONMENT=local`): `POST http://127.0.0.1:8081/api/salesforce/opportunities/secure-voc`
with the contract's `data` as the body. Tests: `tests/test_ingest_*.py` use a scripted source (`testing/ingest_fakes.py`)
because a broker cannot be made to fail a commit on demand; `itests/test_ingest_kafka.py` runs the real source and loop
against a real broker (`KAFKA_TEST_BOOTSTRAP=localhost:9092`, skipped without it); what Kafka itself does is tested in
`packages/python/mckesson-onboard-kafka/itests`. Deployment (disabled until a cluster exists):
`infra/devops/docs/workflow-ingest-dev.md`.

### Open points

- **Who may send.** One shared token for every caller. Per-source credentials (a DocuSign webhook signature)
  belong to the transformer's edge, not here.
- **Values after the start.** An event type records its `values` only if it has a `record_values` row (E01, E04
  and E11 do).
  For the others they are stored in the inbox only. Validation status of a recorded value is the controller's.
- **Which workflow a start event uses** comes from `customer_type`, through `workflow_for_customer_type`.
  `create_onboarding` names no workflow.
- **The unused columns** above could be dropped from the migration once the transformer's needs are known.
- **The account** (the site) is not created yet: `create_account` is planned, and needs the start event to say what
  the site is.

## Identity goes through the user-service

The runner reads and writes **no `onboard.*` table**: tenants, users, roles and permissions are the
user-service's (ADR-0008), and the runner asks its HTTP API (`app/identity.py`, one client, one place):

| The runner needs | The user-service route |
| --- | --- |
| the customer tenant of a case (repeat-safe) | `POST /tenants` |
| the contact: find, make, add to one more tenant | `GET /users?email=`, `POST /users`, `POST /users/{uid}/tenants` |
| does the tenant have a contact (S01 records check) | `GET /users?tenant_uid=&user_type=external` |
| the name and code of the tenants of a case (case view, invitation task, adapter calls, the parent account, the Salesforce id check, a task's "Customer" line) | `GET /tenants?uids=` (one call for many) |
| who holds a role (the owner picker `GET /staff`, who may do a team's work, who may own a case) | `GET /role-members?role=&tenant_uids=` |
| may this person own a case of the tenant (assign owner) | `GET /users/{uid}/staff-check?tenant_uid=` |
| the permissions of the signed-in staff member, on **every** call, never kept | `GET /users/{uid}/access` |

The calls are not part of the runner's database transaction; the writes are repeat-safe, so an event that
fails half-way and comes again finds what it made. A user-service that cannot be reached, answers 5xx or
refuses the runner's key is a 503 `identity_unavailable` (the event or the adapter action is tried again);
for a permission lookup it is a 503 `permission_lookup_failed`, **never an allow**. A tenant code the
user-service refuses is the same 409 `tenant_code_taken` / 422 `tenant_code_rejected` as before.

**Linking an existing contact (ADR-0008).** There is one external user per email, and only an administrator adds a user to a tenant,
with one exception: a **system event** (Salesforce, no `X-Tenant-Scope`) and a **member of the super tenant** (scope: everything; they see
every tenant anyway, and the Workflow Test Console starts the hero customer again and again) may add a contact who already has an account,
for another customer, to the new customer's tenant (a contact adding another site). An event a **person with a limited scope** posts through the BFF may not:
`POST /events` answers 409 `contact_exists_elsewhere` (no email and no other tenant in the message) before `create_tenant` has made
anything in the user-service, and `IntakeRepository.create_user(allow_link=False)` refuses again as a second line. Making a **new**
contact stays allowed for both. Every link is logged at INFO as `tenant_member_linked` (`user_uid`, `tenant_uid`, `caller_kind`,
`event_ref` = the dedupe key): never the email or the name. A disabled contact is never linked (422 `contact_disabled`).

**The user-service must be up** for: the case view, the owner picker, an owner change, every staff call
(the permission check), an invitation or adapter action, and an event whose evaluation reads the
customer's name (only a workflow whose pinned definition mentions `tenant_name`). The case list and the
inbox and outbox lists need no tenant name and do not call it.

`tests/test_no_onboard_access.py` fails if any SQL in the runner names an `onboard` table (a read too) or
if the runner imports a loader or a model that reads one.

| Variable | |
| --- | --- |
| `USER_SERVICE_URL` | required, for example `http://user-service:8003` |
| `USER_SERVICE_TOKEN` | required, 24+ characters: the runner's own key, the `"workflow-runner"` entry of the user-service's `USER_SERVICE_TOKENS` |
| `USER_SERVICE_TIMEOUT_SECONDS` | default 5 |

The integration tests bring a stand-in for the
user-service (`testing/fake_user_service.py`) that writes the same tables on the test's own connection.

## Config goes through the configurator-service

The runner touches **only its own `runtime` schema**. The `config` schema (workflow versions and their
steps, the event catalogue, parameters, the data dictionary, adapters, notification templates, SLA
milestones, reason codes, document types) belongs to `mckesson-onboard-configurator-service` (port 8010),
and the runner reads it through that service's read API with `app/config_client.py`
(`ConfigCatalog`, `ConfiguratorServiceClient`). Authoring (drafts, approval, publish, SLA rules, the
`/configurator` routes) is the configurator-service's too; the runner has none. The rules (`config.rule`)
stay in `mckesson-onboard-rules`.

Caching, so the service is not asked for the same thing on every event: a **published** workflow snapshot
is kept for good (it never changes); parameters, data fields, steps, milestones and the other catalogues
are kept 60 seconds and renewed with `If-None-Match` (a 304 extends them); the **event definitions and
their prerequisite actions** (what an administrator switches off to stop an intake) are kept only 15
seconds, so a switch-off takes effect within 15 seconds in every runner replica (the other catalogues
within 60); the **current workflow version** of a customer type and the permissions are never kept (a
publish moves the first; a removed role must stop working at once). A batch of ids or keys is cached for
each id or key (only the ones not kept are asked), in calls of at most 100; the cache is bounded (10,000
answers, the one used longest ago goes first), expired entries are swept, an answer "there is no such
row" is kept briefly too, and callers that ask the same thing at the same time share one call. A
configurator-service that cannot be reached, answers 5xx or refuses the runner's key is a 503
`config_unavailable` (the event is not lost: the sender sends it again), never a default.

**Outages and refusals.** Only an unreachable service, a timeout or a 502/503/504 of the user-service or the
configurator-service is an *outage*: the event or action is not counted as an attempt and goes again (an event
after 30 s, doubling for each outage in a row, at most 10 minutes: the same for an inbox event and an outbox
row; the count and the time of the FIRST outage are kept in `last_error`, for example `IdentityUnavailable
(outage 3 since 2026-12-20T10:00:00Z)`, and the wait is measured from the time of the last failure). An outage
that has lasted more than an hour since THE FIRST OUTAGE of the run (not since the event arrived or the action was
queued: a row that waited for hours is not out of time at its first blip) counts as an ordinary attempt, so it
ends in `failed` / `dead_letter` where a person sees it. Any failure that is not an outage overwrites
`last_error`, so the count, the wait and the hour start again. A 408, 425 or 429 is an outage too; a 404 of a list
lookup (`GET /users`) is a route the service does not have yet, an outage as well. A refused key (401, 403), a status the client does not know and any other
5xx are ordinary attempts from the start, and a 4xx for the request itself (404 `not_found`, 422) is a permanent
client error, never a 503.

**A tenant the runner made and lost.** `create_tenant` makes the tenant at the user-service, which commits at
once; the runner then marks it as the Salesforce Account's in a transaction of its own that commits at once
(`runtime.tenant_id`). A retry of the same event finds the marker. A tenant with the code and no marker is taken
only if its code is the one made from THIS opportunity, it has no case and no contact; a tenant marked for another
account is never taken, and a sender-chosen code in the shape of another opportunity's own code is refused (409
`tenant_code_reserved`). Not handled: a tenant made by an event that died before its marker was written, with a
code the sender chose, stays at the user-service with no case and no marker, and so does the extra tenant of two
events that race on one Salesforce Account under different codes (the second marker is refused,
409 `salesforce_account_taken`). There is no clean-up: an administrator removes such a tenant by hand.

**Who may act on a task.** The list of people who hold a role (`GET /role-members`, for who may be named the
owner of a case) is kept 15 seconds for each (role, tenants) and shared by callers who ask at the same time, so
a role an administrator removes may still count for up to 15 seconds when an owner is assigned by an action. The
approval of a task (`POST /tasks/{id}/approve`) always reads it fresh. `GET /staff` for a role of customer
contacts needs `tenant_uid` for a caller who may see every tenant (422 `tenant_required_for_external_role`).
`GET /staff?role=` lists only roles in `LISTABLE_ROLES` (`app/roles.py`: the onboarding, department, sales and customer roles); any other role (for
example `portal.admin` or a `system.*` role) is 422 `role_not_listable`, logged as `staff_role_not_listable`. A task created for a role
not in `KNOWN_TASK_ROLES` is still created, with a `task_role_unknown` warning.

**An outage is not an attempt.** A 503 `config_unavailable` or `identity_unavailable` says nothing about
the event or the action: the inbox event stays `new` and the outbox row waits (30 seconds, doubling), and neither
counts towards `inbox_max_attempts` / `outbox_max_attempts` (a long outage must not dead-letter good
work). Recording a real failure never needs the configurator-service: when it is down the default limits
apply. An onboarding whose state names a step or a data field the configurator did not return is the same
kind of 503 (the evaluation is tried again), never a state with the fact silently missing.

**Who sees which case (ADR-0008).** The console routes (`/cases`, `/inbox`, `/outbox`, `/salesforce-id`,
trash, restore, move-time) show only the cases the caller's tenants own (`X-Tenant-Scope` from the staff BFF,
read from the database on every call): a case of another tenant is a 404, no tenants means nothing. A call
without `X-Actor-Uid` is accepted only with `ENVIRONMENT=local` (the local Runner has no sign-in) and sees
everything; in dev and QA it is a 400.

**One deliberate exception to "another tenant's record looks absent" (ADR-0008).** `GET /salesforce-id`
answers `account` (taken) to a caller who may not see the case that holds the id. A Salesforce Account id
must not be used twice, and the person starting an onboarding needs to know that before they send it. The
answer is a bare "taken": no name, no opportunity, no count, and the same for an id held by a customer with no
onboarding the caller can see. Anything else about it is shown only to a caller whose tenants own the case.

**A second deliberate exception, the same kind (ADR-0008).** `GET /customer-name?name=` answers
`{"name", "taken"}`: whether any customer has that name (case and edge spaces ignored; a blank name is 422
`name_required`). The person starting an onboarding needs to know before they send the event. Only the bare
`taken` boolean leaves the tenant, and only for a NAME: there is no `code` parameter (it would let a caller probe
which codes exist), and no tenant, code or count is returned. The same rule is enforced on a person's start event
(not a system event such as Salesforce): a name another customer has is refused, 409 `customer_name_taken`, before
any tenant is made; the event's own customer (the tenant of its Salesforce Account, or the one with its code) is
not another. The names come from the user-service (`GET /tenants/by-name`, truncated at 5).

- **Best effort, not a guarantee.** Two simultaneous starts with the same new name can both pass the check:
  there is no unique index. OPEN DECISION: a partial unique index on `lower(btrim(name))` of the external tenants
  needs the existing duplicates (e.g. repeated "Patel Ophthalmology") cleaned up first.
- **Deploy order.** While a roll is under way, a new runner next to an old user-service gets 422 from
  `/tenants/by-name`, which it answers as 503 `identity_unavailable`, to a person's start event and to
  `/customer-name`, until the user-service is updated: retry. System (Salesforce) events do not call it. Roll the
  user-service back together with the runner.
- **Test data.** A start that reuses an existing customer name under a new opportunity is now refused, 409
  `customer_name_taken`: change the name (or use the same Salesforce Account id to add an onboarding to the same
  customer).

`GET /workflows` also returns each case's `customer_name` (one user-service call for the page; the list still
loads, without names, if the user-service cannot be reached), and `GET /inbox` returns, besides `actions`,
the `action_codes` (the action types) and the `steps` whose actions the controller decided on because of
the event (read from the evaluation log). The Workflow Test Console shows the Inbox and Outbox of the selected
case only.

A start event is checked against the caller's scope **before** any action runs: a new case is owned by
Provider Solutions, so a person who may not see that tenant gets a 404 and no tenant is made in the
user-service, because that call is not undone by a rollback (`routes/events.py`). Every reader of the console
data takes the scope as a required argument (`tests/test_scope_required.py`); the evaluator, which acts for the
system on a case it was handed, uses `ViewRepository.workflow_unscoped` by name.

Joins across the two schemas are gone: the runner reads its runtime rows and then asks for the names of
the steps, fields, versions and milestones in one batch each (`repository/view.py`, `writes.py`).

`tests/test_no_config_access.py` fails if any SQL in the runner names a `config` table or reads
`information_schema`. The integration tests bring a stand-in (`testing/fake_configurator_service.py`)
that answers the same questions from the test database; the client's caches are tested in
`tests/test_config_client.py`.

## How the API triggers the controller: signal, then scan

The API does not call the controller. It **sends a signal**, and the bridge **wakes the case's workflow**.

> **Temporal drives the cases (ADR-0010).** The inbox consumer (`run_consumer`), the action executor
> (`run_executor`) and the scheduler (`run_scheduler`), with `WORKER_CONSUMER_ENABLED`, `WORKER_EXECUTOR_ENABLED`
> and `WORKER_SCHEDULER_ENABLED`, were removed in phase 10 of the Temporal plan; setting one to `true` stops the
> start-up with an error. `WORKER_ENGINE=temporal` starts the workflows. What the old sections below call "the
> consumer" or "the executor" is now an activity of the case's workflow: `evaluate_and_apply` (the same
> `evaluate_onboarding`, in the same row-locked transaction), `execute_action` (the same `execute_one` and senders),
> `deliver_scheduled_event` (the same `accept_event`). `scan_inbox`, `scan_outbox` and `deliver_due` remain as
> one-shot drivers for tests and operations. Code: `app/temporal/`.

```
POST /events -> stores the event in runtime.event_inbox -> pg_notify('workflow_inbox')   (the signal)
                                                                  |
InboxSignal  (one dedicated LISTEN connection) --------------------+--> bridge.run_bridge
                                                                  |
bridge: cases with a new event --> wake_case (signal-with-start) --> OnboardingWorkflow
        --> evaluate_and_apply (row lock, handler, commit) --> execute_action per queued row, timers per scheduled event
```

| Part | |
|---|---|
| `channels.py` | the channel name, `workflow_inbox`, shared by the sender and the receiver |
| `runtime/inbox_signal.py` | `InboxSignal`: listens on its own connection (outside the pool) and turns any signal into one flag |
| `runtime/inbox.py` | `scan_inbox`: claims one due onboarding at a time, reads its new events, calls the handler, commits, repeats until nothing is due (a one-shot driver). `evaluate_case`: the same for one named onboarding, called by the `evaluate_and_apply` activity |
| `main.py` | starts the Temporal worker and the bridge in the same process when `WORKER_ENGINE=temporal` |

- **The signal carries no data.** The receiver ignores the message and reads the table, so a signal that is
  lost, duplicated or late costs a delay, never an event.
- **A timer backs it up.** Without a signal the inbox is scanned every `SCAN_FALLBACK_SECONDS` (30). That timer
  is what guarantees an event is found: a signal sent while the service was down, or while its connection was
  being rebuilt, is gone. A scan also runs at start-up.
- **Signals coalesce.** Five events in a burst are one wake-up and one scan.
- **The flag is cleared before the scan starts**, so a signal that arrives during the scan is not lost.
- **The connection is rebuilt** if it drops (a growing delay, up to 30 s) and a scan is asked for on every
  reconnect.
- **If an event arrives while an onboarding is being evaluated**, the controller sends the signal again when it
  finishes, so the event does not wait for the timer.
- **It can run in this process or in another.** The signal is a Postgres NOTIFY, so the API and the controller can
  be separate processes (or hosts). The lock is in the database, so several workers are safe.

### The handler (the evaluation) and what the scanner checks

The evaluation is `runtime/evaluation.py::evaluate_onboarding`, the default of `create_app(settings, handler=...)`
(a test can pass its own). It is described under "The controller slice" below.

The handler gets `(session holding the lock, onboarding uid, its new events oldest first)` and must:
- work in that session and **not commit** (the scanner commits);
- mark every event it was given processed (or ignored or failed);

If it raises, or leaves an event `new`, **everything it wrote is rolled back**, the
lock is released, and the failure is recorded: `attempts + 1` and `last_error` (the exception type, never its
message) on each event. After `inbox_max_attempts` attempts (a config parameter, seeded as 5; see below) the
event becomes `failed`, which no scan picks up: it is
for a person. A failed timer wake is moved on by 5 minutes. One onboarding failing does not stop the scan, and
each onboarding is tried once per scan.

Logged (ADR-0005): `onboarding_evaluated` (events, whether the timer woke it, `duration_ms`),
`onboarding_evaluation_failed` (error type, events given up on), `inbox_scanned`, `inbox_signal_listening`,
`inbox_signal_connection_lost`, `inbox_consumer_started` and `stopped`. Never an event or a value.

| Variable | |
|---|---|
| `WORKER_ADAPTERS` | `off` (default), `simulated` or `manual`: which adapters the executor can call (see "The adapters") |
| `INVITATION_SERVICE_URL`, `INVITATION_SERVICE_API_KEY` | Where the invitation service is and the key it admits this service with (its `INTERNAL_API_KEY`, from the secret store). Set together or not at all. Set: `invite_user` makes the real call. Unset: the mock, or in `manual` mode a task for a person. Outside `ENVIRONMENT=local`, the executor with `WORKER_ADAPTERS=off` refuses to start without them (the invitation would be a mock) |
| `INVITATION_SERVICE_TIMEOUT_SECONDS` | One call to the invitation service (default 20); must be less than `EXECUTOR_SEND_TIMEOUT_SECONDS` |
| `WORKER_RULES` | `off` (default: every fact that names a rule is false) or `mock`: `required_documents` answers from a table by customer type, `intake_requirements` is satisfied when every required document is verified, and these rules are always yes: `declarations_required`, `declaration_form_requirements`, `gpo_enrollment_needed`, `gpo_form_requirements`, `credit_requirements`, `sap_account_requirements`, `customer_center_requirements`, `tech_setup_requirements` (development only; `TODO(rules-engine)`), or `engine` (**`ENVIRONMENT=local` only**): the real rule engine (`rule-engine/live`) runs the seed rules. `GET /cases/{id}/rules` returns each rule, what it decided and by which statement, and `POST /cases/{id}/rules/simulate` tries other facts without writing anything (no console page calls them yet). A rule the engine lacks (`credit_requirements`...) still answers from the mock. Only status `decided` counts as an answer. |
| `WORKER_CONSOLE_API` | default `false`. `true` serves the console APIs (`/cases`, `/inbox` and so on, see below) for the Workflow Test Console in web-internal; the service refuses to start unless `ENVIRONMENT` is `local`, `dev` or `qa`. It replaces `WORKER_TEST_UI` (the page is gone; a leftover `WORKER_TEST_UI=true` stops the start-up with a message) |
| `WORKER_ENGINE` | `temporal` starts the workflows, the bridge and the activities in this process (unset: HTTP only; `WORKER_TEMPORAL_ENABLED=true` does the same). `legacy` and the old loop flags are refused. `TEMPORAL_ADDRESS` (`localhost:7233`), `TEMPORAL_NAMESPACE` (`default`), `TEMPORAL_TASK_QUEUE` (`onboarding`), `TEMPORAL_UI_URL` (link on the runner page), `TEMPORAL_TLS` with `TEMPORAL_TLS_CA_FILE`, `TEMPORAL_TLS_CERT_FILE`, `TEMPORAL_TLS_KEY_FILE` (mutual TLS) or `TEMPORAL_API_KEY` (Cloud), `TEMPORAL_ADOPT_ON_START` (default true: wake every open case at start). `EXECUTOR_SEND_TIMEOUT_SECONDS` (60) bounds one send. Retry limit and back-off come from `outbox_max_attempts` and `outbox_retry_base_seconds`. Local server: `temporal server start-dev`. See `infra/devops/docs/temporal-operations.md` |
| `LOOKUP_TIMEOUT_SECONDS` / `EXECUTOR_SEND_TIMEOUT_SECONDS` | default 60 / 150. One try of a lookup (LexisNexis, HIBCC, NPI) is cut off after the first; it is tried twice, and a lookup that still does not answer ends as `{"not_enriched": true}`: the case goes on to the Sales review, marked not enriched (flow v2.1, MPL-1061 AC12). The send timeout must be more than twice the lookup timeout (refused at start-up otherwise); the send timeout is also capped (see `EXECUTE_TIMEOUT_SECONDS` in `app/temporal/models.py`, 330 s: a send may take at most 150 s) |
| `BOUNCE_RECONCILE_SECONDS` | default `300`; `0` switches it off. Every this many seconds (and once at start-up) the runner passes on invitation bounces that are on record but never reached their case. The customer BFF records a bounce on the contact (`onboard.user_addon_info.invitation_bounced_at` and the Okta event id) and then calls `POST /invitation-bounces` with a few quick tries; if the runner was down for that moment the call is lost and Okta never sends the bounce again. The reconciler reads the record, finds the cases that still wait on that contact's invitation (Step 2 started, the run not newer than the bounce) and gives each the event with the same key as the route (`<Okta event id>:<case>`), so a bounce that was passed on is counted once. A contact who was sent a new invitation since (the record is cleared) is skipped (`runtime/bounces.py`) |
| `WORKER_TIMER_CARRIER` | `none` (default) or `servicebus`. What holds a scheduled event (`schedule_event`: the 48 and 72 hour timers of Step 2) until it is due. `none`: the row in `runtime.scheduled_event` is the only record and the Temporal workflow's timers deliver it (ADR-0010). `servicebus`: the sender also publishes one scheduled Azure Service Bus message per timer (`app/carriers/servicebus.py`; `message_id` is the dedupe key, body `{"event_type", "onboarding_id", "dedupe_key"}`, no names or emails), and the **timer-listener** service (`services/mckesson-onboard-timer-listener`) posts it to `POST /timer-events` when the message is due (that door delivers only a timer the runner recorded: 409 `timer_not_recorded` otherwise, and the listener tries again; the `timer-listener` key opens that route and no other). The queue should have duplicate detection on. With Temporal driving the runner the carrier is **optional and redundant**: its timers and the workflow's arrive as the same event with the same key, and the door counts it once. Needs `WORKER_SERVICEBUS_QUEUE` and `WORKER_SERVICEBUS_NAMESPACE` (the runner signs in with its managed identity); `WORKER_SERVICEBUS_CONNECTION_STRING` is accepted only with `ENVIRONMENT=local`. **Cut-over:** rows saved while the carrier was `none` were never published and nothing re-publishes them. Start once with `WORKER_TIMER_REPUBLISH_ON_START=true` (every row still `scheduled` is published; repeating is harmless: the key is the message id and the door counts it once), then switch it off again. A `due_at` without a timezone is refused. The Service Bus message of a cancelled timer is not cancelled (its sequence number is not kept): it still arrives and is answered `ignored` |
| `ONBOARDING_SETTINGS_CACHE_SECONDS` / `ONBOARDING_SETTINGS_SOURCE` | default 10 / `service`. The onboarding settings (below) are read from case-service and kept this long. `defaults`: no call is made, the built-in settings apply (local development and tests) |
| `SCAN_FALLBACK_SECONDS` | default 30 |

**The attempt limit is a config parameter, not an environment variable.** `inbox_max_attempts` in
`config.config_parameter` (seeded in `itests/db/047_config_parameters.sql`: scope `provider`, value `5`, unit
`attempts`). The consumer reads it **when an event fails**, so a change applies at once, without a restart
(`repository/parameters.py`). The onboarding's own scope (its workflow's) wins and `foundation` is the fallback. If
there is none, or the value is not a whole number of at least 1, the limit is 5 and a `config_parameter_invalid`
warning names the key (never the value): a bad setting must not stop the controller.

Not here: the daily sweep and the executor.

## The lock: one evaluation per onboarding

Decided (design page, Open questions, closed B01 and B02): a **row lock on `runtime.onboarding_case`**, held for
the transaction of one evaluation. `runtime/claim.py`:

| Function | |
|---|---|
| `claim_next(session)` | locks the onboarding that has waited longest and is due: it has a `new` inbox row (finished onboardings wake only on an event). `None` if nothing is due or every due onboarding is busy |
| `claim(session, case_uid)` | for a trigger that names the onboarding (a NOTIFY wake-up, an HTTP call). `False` if it is busy or unknown |
| `pending_events(session, case_uid)` | its `new` events, oldest first. Call inside the lock |
| `notify_pending(session, case_uid)` | after the evaluation's writes: wake a worker again if an event arrived while this one ran |

- **`FOR NO KEY UPDATE`, not `FOR UPDATE`.** `FOR UPDATE` conflicts with the key-share lock a child insert takes
  through its foreign key, so the listener would wait for a running evaluation. A test shows the listener's insert
  hitting a lock timeout under `FOR UPDATE` and going through under `NO KEY UPDATE`.
- **`SKIP LOCKED`.** A worker never waits for an onboarding another worker has. It takes another one, or finds nothing.
- **The onboarding is claimed, not the inbox row.** Its new events are read inside the lock, in `received_at` order.
- **Transaction scoped.** Released by the commit, the rollback or a crash (a test drops the connection). Nothing for
  code to forget.
- **Short.** The controller is pure. One evaluation is: claim, load the snapshot and state, `evaluate`, write the
  Decision, commit. Sending the actions is the executor's job, later, from the outbox.
- **Any trigger can call it**: NOTIFY, a scheduled sweep, an HTTP call, a broker consumer. The lock is in the
  database, so they all exclude each other. See the options discussed for B03.
- **Second line of defence:** every action has an idempotency key, so a repeat does no harm.
- **Open (B20):** staff hold, resume and cancel should reach the controller as events, so it is the only writer of
  onboarding state. A direct update of `onboarding_case` would wait for a running evaluation.

## Status

The event listener is written and tested. The rest is structure only: the modules are empty. Not yet decided (see the Open questions tab of
`designdocs/wf/Event_Driven_Workflow_Model.html`): whether this is one worker service with the
configuration service as a module of it (B17), the lock type and the poller design (B01, B02), and
who serves the step-state read model (B18). There is no Dockerfile or Kubernetes manifest yet.

## The controller slice

For each onboarding the consumer claims (row lock), `evaluate_onboarding` does this in the one transaction:

1. loads the pinned snapshot (cached by its hash; refused if it does not match the stored hash) and the saved state
   (values, decisions, events seen, the saved step instances, the onboarding's own facts);
2. calls `workflow_engine.evaluate` for the **Decision**: which steps to start, finish or flag, and which actions to queue;
3. **saves it** (`repository/writes.py`): `workflow_step_instance` rows, `outbox_action` rows (`pending`, with the
   queue, adapter operation, template and audience looked up by key; the idempotency key starts with the
   onboarding id, and an action queued before is not queued again) and one `evaluation_log` row (facts, where every
   step stood, which actions were queued or held; never a payload);
4. marks the events it was given `processed`.

A step is **started** when every dependency is true, **done** when its done condition is true as well (a step cannot
finish before it could have started), and left alone once done. A step whose action input has no value yet is
`needs_attention` (`waiting_on` names the inputs) and that action is held until the value arrives. An onboarding that
is not `active` records its events and starts nothing. The evaluation never sends an action: it signals the
executor, which sends them (see "The action executor").

**Time as an event** (design: `designdocs/wf/SLA_Timers_Proposal.html`). Nothing in the engine fires on a timer, and
nothing wakes an onboarding by itself. A step asks for an event to arrive later with a **`schedule_event`** action
(`params`: `event`, `after`, optional `calendar`, `when`, `only_if`). The executor's `ScheduleEventSender` saves it as a row
of `runtime.scheduled_event` (type, due time, a dedupe key, and who asked for it: the step instance, `source_kind` `sla_rule`, `sla_clock` or `step_action`, and `source_name`, the rule or the clock). When it is due, `runtime/scheduled.py` (`deliver_due`)
raises it through the event door (`accept_event`, the same path as an event from outside), and the controller responds to
it like to any event, through the `on_event` actions that watch for it. An event that arrives after what it was about has
ended finds no action to run, so nothing has to be cancelled. A repeat is harmless: the row's key is the event's dedupe key.
Example, seeded on S05 (draft durations): the invitation is sent (`okta.invitation.sent`) -> `schedule_event`
`workflow.invitation.reminder_due` after 48 hours -> that event arrives -> a reminder task, and `schedule_event`
`workflow.invitation.expiry_due` after 72 hours -> that event arrives -> an expiry task. The 72 hours count from the reminder
event arriving (the moment the reminder task is made). An SLA clock that a step starts schedules its own two events,
`workflow.sla.<clock>.warning` and `.breach` (a step can watch for them; none does yet). Event types are registered in
`config.event_definition` like any other.

**SLA rules (reminder and expiry on any step, no code change).** *(Authoring moved to the configurator-service; this
describes what it produces and the runner runs.)* An author does not write the actions by hand: the
Configurator takes one rule (`sla_rules.py` of the configurator-service) and expands it into the `schedule_event` and response actions of the

**Round-robin tasks (`assign_round_robin`).** A `create_task` action may carry `"assign_round_robin": "<role key>"`.
The task sender then gives the task to one person: the active internal user who holds that role, belongs to the internal
tenant that works the case, and was given a task least recently (someone never given one goes first; ties go to who holds
fewer tasks, then by name). The turn is read under an advisory lock held to the end of the transaction, so two tasks made
at once go to two people. The person is stored in `runtime.task.for_user_uid` (migration `WFE_0010`) and returned as
`assigned_to` and `assigned_to_name` (`GET /tasks?assigned_to=<user>` keeps one person's tasks). **A task given to a person is theirs to complete:** `POST /tasks/{id}/approve` answers 403 (`task_assigned_to_someone_else`) to anyone else; a task given to no one is for the people who hold its role (403 `task_role_not_held`). The lead of the task's department, or a person who sees every case of the tenant, may complete it for them if they hold `task.reassign`. An answer that releases the case also needs `case.release`, and one that assigns its owner `task.reassign` (403 `answer_permission_missing`). The owner of the case may complete a task of a customer role (`primary`, `secondary`, `external.*`). A task of a simulated system has no role holder. The local Runner (no person) and a Workflow Test Console operator (`roles.manage` or `wf_runner.access`, only while `WORKER_CONSOLE_API` is on) are not held to these rules. The role stays on the task as its fallback address, so if nobody holds the role the
task goes to the role as any other (`task_assignment_fell_back_to_role` is logged). Release `onboarding_v2` version 3
(`WFR_0003`) uses it for the four invitation tasks of Step 2 (48-hour reach-out, invitation failed, bounce, 72-hour
lock-out): round robin over `onboarding.specialist`, fallback `onboarding.team_lead`.

**The case owner, picked by the system (`auto_assign_owner`).** The task "Assign the case: pick the Onboarding Specialist
who owns it" carries `"auto_assign_owner": "onboarding.specialist"` (release version 4, `WFR_0004`). When its row runs, the
sender picks the owner instead of a person: the same people as above, the one who owns the fewest open cases (active, on
hold or postponed) first, ties to who was given a case longest ago, then by name (`StaffRepository.next_owner`, under a
lock). The owner is set through the event `command_center.case.assigned`, the event and checks a person's answer would
use, inside a savepoint; the task is kept in the history as done with the outcome `auto_assigned`. If nobody holds the
role, or the owner is refused, the task is made as before and the Team Lead picks (`case_owner_left_to_a_person` is
logged); a case that already has an owner gets no task. The shell account task is not round robin. Not built: skipping a person who is away, or weighting by open work.

**Step 2 settings (`app/step2_settings.py`, Configurator routes `/configurator/step2-settings`).** The reach-out
(48 hours) and lock-out (72 hours) timers of step S02 are `schedule_event` actions, so they are part of the workflow
version: `PUT .../timers` writes them into the open draft (one is made if there is none), approve and publish make them
live, a running onboarding keeps the times it started on. The activation link lifetime (`invitation_link_lifetime`,
hours, default 72, the same as the lock-out) and the sender (`invitation_sender`) are `config.config_parameter` rows saved at once through
`PUT .../link-lifetime` and `PUT .../sender`; every save writes a `config.config_change_log` row with the old value, the
person and an optional reason (`GET .../history`). A value is refused (422 `step2_setting_not_valid`, with the reason)
if a time is not above zero, the reach-out time is not earlier than the lock-out time, or the reach-out time is not
earlier than the link lifetime; the generic action editor, validate, approve and publish apply the same rules. The
`invite_user` sender reads the lifetime when it sends. Okta owns the link and sends the email, so the lifetime and sender
are recorded values: the Okta organisation's own activation-email lifetime has to be set to match. All routes need
`configurator.access`. The Configurator tab of the test page has a "Step 2 settings" view.

**SLA rules (reminder and expiry on any step, no code change).** An author does not write the actions by hand: the
Configurator takes one rule (`app/sla_rules.py`) and expands it into the `schedule_event` and response actions of the
step, and registers the event types (`workflow.timer.<step>_<name>.reminder_due` and `.expiry_due`).
The routes that make, read and remove a rule (`/configurator/steps/{id}/sla-rules/...`) are the configurator-service's:
see `services/mckesson-onboard-configurator-service/README.md`; this runner serves none of them. Publishing makes a rule
live. A rule says where it starts counting (the step starting, or
an event arriving: the completion event of a task or action is how a rule hangs on one action), a **reminder** (after,
calendar, and what responds: a task for a queue or a notice) and an **expiry** (the same, counted from the start or from
the reminder event arriving). Names that do not exist (queue, template, audience, calendar) are refused (422); a
published version is refused (409). The engine knows nothing of rules: the actions carry `rule` and `part` in their
params, which the controller ignores. S05's invitation flow is such a rule (seed `069_scheduled_events.sql`; a test reads
it back). Not built: a repeating reminder (a count and a gap), a start on "this action was sent" (the executor does not
signal the controller when it sends, so a rule starts on an event instead), and a screen for the rules.

**The carrier of a scheduled event is not built.** There is no poller. Locally the Workflow Test Console delivers what is due
on request (`+ days` buttons on the Scheduled events card: they pull the due times closer and call `deliver_due`). In Azure the
plan is Service Bus scheduled messages: `ScheduleEventSender` publishes one for the due time (`TODO(azure-service-bus)`) and
its consumer posts the event to `/events` with the same dedupe key.

**Not yet:** the onboarding status, steps of the account, document, value and form scopes,
the rule engine (`NoRules`: a step that depends on a rule stays waiting), the adapter and notice senders, the
signature expiry of S13, reminders on the internal queues (a queue has no target time), a step that responds to the SLA events, and a pause of an SLA clock.

## The action executor

The controller only *decides*: it saves the actions as `outbox_action` rows (`pending`). The **executor** sends them.
It is triggered the way the controller is:

1. **Signal.** When an evaluation queued actions, the controller sends `pg_notify('workflow_outbox')` in the same
   transaction (`notify_outbox`), so it is delivered when that transaction commits.
2. **Wake.** (Historical: `run_executor` is removed.) Now the workflow's `evaluate_and_apply` returns the ids of the
   rows to send and the workflow runs one `execute_action` per row; Temporal's retry back-off finds a *failed* row
   again (time passing is not an event).
3. **Claim and send.** `scan_outbox` (the one-shot driver for tests and local runs; the deployed runner uses `claim_one` from the Temporal activity) claims one row at a time (`FOR UPDATE SKIP LOCKED`, in its own short
   transaction: the row becomes `processing` with `claimed_at` and `claimed_by`, and the lock is released), sends it
   with the sender of its type, and repeats until nothing is due. Several executors are safe. A row left
   `processing` by a worker that died is claimed again after twice `EXECUTOR_SEND_TIMEOUT_SECONDS` (120).

**Factory of senders** (`executor/`): the same pattern as the prerequisite actions. A sender is a class that declares
its `action_type` and the `payload_model` its payload must fit, and does its work in `send`; the `SenderFactory` picks
the class by the row's type, checks the payload, and builds it. A new kind of action is a class plus one
`register` call. The executor owns what is the same for every kind (claiming, marking done, counting a failure, backing
off, giving up), so a sender only sends.

| Action type | Sender | State |
| --- | --- | --- |
| `create_task` | `CreateTaskSender`: makes the task in the queue, links the step instance (`task_ref`), and the row is marked `done` **in the same transaction**, so there is never a task with a pending row, or a done row without its task | written |
| `call_adapter` | `CallAdapterSender`: asks the outside system through the adapter factory (see "The adapters"), and raises the answer as an event | written; the operations are the S02 lookups, simulated |
| `send_notice` | `SendNoticeSender`: meant to render the template and send it to the audience | **mock** (`TODO(notice)`): sends nothing, answers `NOTICE_SENT`, the row is marked `done` |
| `invite_user` | `InviteUserSender`: asks the invitation service to invite the primary contact (the tenant's primary user, made at Step 1) | **real when `INVITATION_SERVICE_URL` is set** (the row's `idempotency_key` goes as `Idempotency-Key`; the event `okta.invitation.sent` is raised only when an invitation really went out; a temporary failure is retried, a refusal or an address that already had an account is a permanent failure and raises Step 2's "invitation failed" task). Otherwise the mock (`TODO(invitation)`): sends nothing, answers `INVITATION_SENT`. **Dependency** (`TODO(invitation-pending-approval)`): the contact is `pending_approval`; the invitation service must accept that status before the first invitation can go out |
| `create_credit_application` | `CreateCreditApplicationSender`: meant to create the Credit Application in Salesforce (S10 starts) | **mock** (`TODO(credit-application)`): creates nothing, answers `CREDIT_APPLICATION_CREATED`, the row is marked `done` |
| `send_credit_package` | `SendCreditPackageSender`: meant to build the credit package and send it to the credit team (S10 starts) | **mock** (`TODO(credit-package)`): builds and sends nothing, answers `CREDIT_PACKAGE_SENT`, the row is marked `done` |

A row whose type has no sender is **not claimed at all**: it stays `pending`, uses no attempt, and is found when its
sender is registered. A `call_adapter` row is claimed only if its **operation** has an adapter (Okta, DocuSign and
Salesforce have none yet, so their rows wait).

**Failures.** If `send` raises, its transaction is rolled back (nothing it wrote is kept), then in a new transaction
the attempt is counted (`retry_count`, `last_error` = the exception type, never its message). The row stores no time
for the next attempt (the column `next_attempt_at` was dropped, `WFEDB_0003`): in the deployed runner Temporal's retry
back-off decides, starting from `outbox_retry_base_seconds` (30); `scan_outbox` simply sends a failed row again at the
next scan. After `outbox_max_attempts` (5) attempts, or at once if the sender raises `PermanentFailure` (a payload that does not fit, a
queue that does not exist), the row is `dead_letter` and an **`executor.call.failed`** event is put in the inbox
(and signalled), so the controller sees it. Both numbers are in `config.config_parameter`; the limit is read when a row fails, the base by the Temporal activity.

Logged (ADR-0005): `action_sent`, `action_send_failed` (`outcome` is `retry` or `failure`; the row's result is `row_status`), `outbox_scanned`; ids, counts and the
exception type only.

**Not yet:** a real `send_notice` (it is a mock), `flag_change`, and a `failed` event that does more than
tell the controller (it just records it).

## Tenant identifiers (the HIN)

A **HIN** (Health Industry Number) belongs to the **customer**, not to one onboarding, so it is kept in
`runtime.tenant_id`, one row per identifier: the tenant, a **type** (`id_type`), a **value** (`id_value`), a **status**
(`verified` or `unverified`, below), the **source** (the event's source system) and the onboarding that learned it.
The types are a Python enum, `TenantIdType`
(`mckesson_db.workflow_constants`; `hin` and `npi`), with a CHECK in the table. A tenant may have several of a type, the
same value is kept once, and deleting the onboarding clears only the link (the customer keeps its HIN).

- **The canonical envelope** has an optional `identifiers` (`{"hin": "HIN0001"}`, type to value). A type that is not in the
  enum, or an empty or over-long value, is refused (422).
- **`record_identifier`** (a prerequisite action, `{"types": ["hin"]}`) records the event's identifiers for the tenant of
  the onboarding. An event type records them only if it has this row: `hibcc.hin.issued` and `adapters.lookup.responded`
  do. It needs the onboarding (an unknown one is a 409).
- **The status** (`TenantIdStatus`, a Python enum with a CHECK) says whether the party that issues the number has
  confirmed it. `record_identifier` takes it as a parameter (`{"types": ["hin"], "status": "verified"}`) and
  **defaults to `unverified`**. The seed sets `verified` on HIBCC's own event (`hibcc.hin.issued`) and on its lookup
  answer, because HIBCC is the issuer. A number from anyone else (a customer, Sales; not built) would be recorded
  `unverified`. Recording the same value again with `verified` upgrades an unverified row; a verified row is never
  made unverified again. **Only a verified identifier counts for the facts**: an unverified one is recorded and
  shown on the Workflow Test Console, but the controller does not read it (so an unverified HIN does not stop S09).
- **The facts** read it with the condition `identifier_present` (`hin_lookup_found`: the customer has a HIN;
  `hin_issued`: HIBCC issued it; `hin_present`: either).

**The NPI of the organization** is a tenant identifier too (`npi`). McKesson (Sales) provides it with E01, in the optional
`identifiers` of the start event (`{"npi": "1234567893"}`), and E01's `record_identifier` row (`{"types": ["npi"], "status":
"unverified"}`) records it for the tenant **unverified**. Without it nothing is recorded, and the NPI lookup is held. S02's NPI
lookup takes it from there (`{"identifier": "npi"}` is a payload source: the verified number, else the unverified one) and
asks the registry; when the registry knows it, the answer carries the same number as an identifier and it becomes
**verified**. When the registry does not, it stays unverified. The Workflow Test Console's start panel has an optional *Organization NPI*
box that sends it this way. (The data field `npi` is no longer used.)

**The HIN flow that is built (an assumption, open question B22 of the design page):**

1. S02 asks HIBCC (`hibcc.lookup`). **Found:** the answer carries the HIN, which is recorded for the customer, and S09
   never starts.
2. **Not found:** once HIBCC has answered, S09 starts (it now runs once for the onboarding, and the ship-to confirmation
   is no longer a condition). Its first action is **`hibcc.request_hin`** (a `call_adapter` row); the specialist task and
   the customer notice stay.
3. S09 then **waits**. HIBCC issues the HIN on its side and sends `hibcc.hin.issued` with the HIN as an identifier, which
   records it, and S09 is done.

A step that has started is not held back by a start condition that turns false afterwards (S09 starts because there is no
HIN, and finishes because there is one).

**Simulated HIBCC:** `hibcc.lookup` finds a HIN when the **tenant code ends in an odd digit** (1, 3, 5, 7, 9), and finds none
for any other ending (an even digit or a letter). `hibcc.request_hin` is always accepted; the HIN is not returned. To
finish S09 in development, fire `hibcc.hin.issued` from the Workflow Test Console (its form has a field for identifiers).

**Not built:** verifying an unverified number (asking HIBCC to confirm it), the customer declaring it has none (`hin_declared_none` is not recorded by any event), a HIN the customer
already knows, a mismatch with what Sales entered, HIBCC refusing or never answering, reminders, and matching HIBCC's
request id to the onboarding (the event needs `onboarding_id` for now).

## The adapters

An **adapter** is an outside system; an **operation** is one thing we ask it, named `<adapter>.<operation>` exactly as
the snapshot names it (`hibcc.lookup`). The same factory pattern as the senders and the prerequisite actions
(`app/adapters/`):

- **`AdapterOperation`** (a class): declares its `key`, the `inputs_model` its inputs must fit, and what its answer
  becomes: **`response_event`** (the event the answer is raised as) and **`result_field`** (the data field it is
  recorded in). It does its work in `call`, through a **client**, and returns an `AdapterResult` (`found`,
  `not_found` or `error`, and the data).
- **`AdapterFactory`**: `register(OperationClass, client)` and `create(key, inputs)`. A new operation is a class and
  one `register`; a real system is the same operation registered with another client, so nothing else changes.
- **The client** knows how to reach the system. Today the only one is `SimulatedLookupClient`.

**How it plugs into the executor.** `CallAdapterSender` (an ordinary sender) asks the adapter factory for the row's
operation and calls it. `AdapterError` (the system cannot answer now) is an ordinary failure, so the executor retries it
with a backoff. A missing operation or inputs that do not fit are a `PermanentFailure` (dead letter). Then it raises the
answer through `accept_event` with the operation's `response_event`, the outcome as the `status`, and the answer as the
value of `result_field`: the same door every event uses, so the answer is recorded, stored in the inbox and signalled,
and the controller reads it like any other event. The event is accepted **in the executor's transaction**
(`accept_event(..., commit=False)`) and the row is marked `done` in it, so the answer and the row are saved together.
The call itself cannot be part of a database transaction: a retry after a crash calls the system again, and the
event's `dedupe_key` (`adapter:{row id}:response`) makes the answer count once.

| Operation | Inputs | Records in | Event |
| --- | --- | --- | --- |
| `lexisnexis.lookup` | `legal_name`, `address` | `lexisnexis_result` | `adapters.lookup.responded` |
| `hibcc.lookup` | `legal_name`, `address` | `hibcc_result`, and the HIN as an identifier | `adapters.lookup.responded` |
| `hibcc.request_hin` | `legal_name`, `address` | nothing: HIBCC answers later | none (`hibcc.hin.issued` arrives on its own) |
| `npi.lookup` | `npi` | `npi_result` | `adapters.lookup.responded` |
| `docusign.check_signature` | `document_type` | nothing: the status is the answer (`passed` or `failed`; simulated: `failed` when the type contains `invalid`) | `docusign.signature.checked` (`data.document_type`) |

A lookup records its answer with a `found` flag. A subject the system does not know is `not_found` with
`{"found": false}`, which is still a result, so step S02 can be done with it. A failure to reach the system is not an
answer: it is retried.

**`WORKER_ADAPTERS`**: `off` (the default: no adapter, so every `call_adapter` row waits) or `simulated` (the three
lookups and the HIN request, answered by a simulation; `dev-start.ps1` sets it). No real system is called in either. The simulation marks
every answer `"simulated": true`, copies nothing from the query, and lets a legal name choose the outcome: containing
`[not-found]` (or an NPI of `0000000000`) is not found, containing `[outage]` (or `9999999999`) cannot answer, so it is
retried.

**`WORKER_ADAPTERS=manual`** (what `dev-start.ps1` sets): the same operations, but each one that **makes a decision** raises a
**human task** instead of letting the simulation answer, so a tester decides: the three lookups (found or not found; HIBCC also
asks for the HIN it holds), the document check (passed or failed) and the value check (passed or failed). The task goes to the
queue `simulated_systems` (made on first use: no seed, no migration and no workflow definition knows about it), and approving it
with an answer raises the adapter's normal response event
(`adapters.lookup.responded`, `document_ai.document.checked`, `value_sources.value.checked`), exactly as the system's answer
would have. **These tasks are hard-coded in each adapter** (`human_task` on the operation, `TODO(adapter)`: remove it when the
real system is connected). They are not part of any step or action of a workflow definition: the definition does not know they
exist. The operations that only accept a request (the account number, the finished request, the DocuSign sends, the HIN request)
decide nothing, so they raise no task; their answers are the stand-in tasks of the steps. `simulated` stays for automated tests.

**Not yet, marked `TODO(adapter)` in the code (`grep -rn "TODO(adapter)" src`):** the real clients (the contract of
LexisNexis, HIBCC and NPI is not known), comparing an answer with what Sales
entered (`lookup_mismatch`), a field for a HIN the customer already has, what `not_found` and `error` do, the
operation's timeout and idempotency, a guard against `simulated` in a deployed environment, and the Okta, DocuSign,
Salesforce, document AI and value-check operations. A row for any of them waits.

## Tasks

**Who sees a task (ADR-0008).** The caller's tenants come in the `X-Tenant-Scope` header (comma-separated
tenant ids), sent by the BFF that has already signed the person in. `GET /tasks` and
`POST /tasks/{id}/approve` use only the tasks of cases whose `owning_tenant_uid` is one of those tenants; a
member of the McKesson (super) tenant sees every case. **No header, or an empty one, means no tasks.** A task
outside the scope answers 404, like one that does not exist. `POST /events` checks the same scope for the staff BFF (a person's event about a case outside it is a
404) and **requires the header from it: a `bff-internal` call without it is a 400, never treated as a
system call**. Only the `event-source` key (Salesforce, Okta, adapters) sends an event with no scope. A header that is not a list of uuids is a 400. The console (through the BFF) is sent the super tenant.

A **task** is a work item a person does, in `runtime.task`. The `create_task` actions of a step are queued as outbox
rows; **the executor** (`CreateTaskSender`) turns each into a task, so a task appears moments after the
controller queued it.

| Column | Meaning |
| --- | --- |
| `tenant_uid`, `onboarding_case_uid`, `workflow_step_instance_uid` | whose task it is (the database refuses a tenant that differs from the onboarding's) |
| `outbox_action_uid` | the outbox row it came from; unique, so a retry makes no second task |
| `queue_uid`, `priority`, `due_at` | the work list it is in, its weight (the queue's), when it is due |
| `title`, `context` | what the person sees (the context holds personal data and is never logged) |
| `completion_event_type` | the event raised when the task is approved (the `on_complete` of the action) |
| `status` | `open`, `in_progress`, `done`, `cancelled` |
| `assigned_to`, `assigned_at` | who took it |
| `escalation_level`, `escalated_at` | for the escalation rules (not used yet) |
| `outcome`, `completed_by`, `completed_at`, `completion_note` | a done task has all three of the first; a task that is not done has none |
| `cancelled_at` | set exactly when the task is `cancelled` |

| API | What it does |
| --- | --- |
| `GET /tasks?onboarding_id=&status=&limit=&offset=` | tasks, highest priority first, one page: `limit` 1 to 500 (default 100), `offset` from 0; a full page means there may be more (log `task_list_page_full`); `status` is `open` (open or in progress, the default), `in_progress`, `done` or `cancelled` |
| `POST /tasks/{task_id}/approve` | body `{"actor": "...", "note": "..."}` (note optional). Completes the task with the outcome `approved`; if the task names a completion event, raises it through the same door as every event (`accept_event`): that event type, `status = approved`, the onboarding as subject, the person as `actor`, `dedupe_key = task:{id}:approved`. The task and the event are saved together or not at all |

Errors: **404** `task_not_found`; **409** `task_not_open` (it is already done or cancelled, so a second approval raises
no second event); **422** if the completion event refuses `approved` (the event type has no such status), in which case
nothing is kept. Both routes need the service token. The Workflow Test Console shows an onboarding's open tasks with an
**Approve** button.

For the contact-approval step (S21) the seed gives its `create_task` action `"on_complete": {"event":
"command_center.contact.decided"}`, so approving that task is what Command Center would send: the decision
`contact_approval = approved` is recorded and the controller finishes S21 on its next evaluation. Rejecting, claiming
and cancelling a task have no API yet.

## The Workflow Test Console (development only)

## Flow v2.1, Steps 4 to 7 (draft definition)

Built in `itests/db/v2/100_workflow_v2.sql` (a draft until it is frozen into a release) and tested in
`itests/test_step4_documents.py`, `test_step5_team_review.py` and `test_step6_7_first_order.py`.

* **Step 4, documents.** Each document of the intake set is a task for the customer (upload) and, once the upload
  scans clean and is checked, a task of its own for the team that owns the document type
  (`config.document_type.owner_role`): **Valid**, or **Not valid** with a note, which asks the customer again. The set is a
  placeholder until the document catalogue (open item Q3) exists. The decision is `workflow_engine/documents.py`.
* **Step 5, team review.** Credit, MDM, GPO enrollment, Manufacturer Declaration, Technology and Customer Success each
  start on their own fact (`<function>_start`) and report with `command_center.<function>.reported` (green, failed,
  exception, restarted), recorded as the decision `<function>_function`. A failure is a task for the team lead
  (Terminate / Restart with a reason / Return to onboarding), a problem a task for the case owner. A restart is a new
  version of the decision, so the function's task is asked again (`generation_of`). The gate to Step 6 is Credit and MDM
  green and the pricing loaded; Technology, GPO and Customer Success never block. The credit override of a decline is
  `credit_decline_override_enabled` (a `customer_type_in` fact, empty: off everywhere).
* **Steps 6 and 7.** MDM confirms the lift; a refusal is a new task naming what is missing; the unlock
  (`salesforce.unlock_account`, a mock) is sent once; E17 records it. The test order, the E18 rejection and fix, the first
  order (E27), the 10 day support period and the hand-over follow. 30 days with no first order tells the lead only.
  The timers are literals in the definition (like Step 2's), not parameters.
* **Not built:** the customer's "place the first order" task (no way yet to close a task by an event), the Credit and MDM
  SLA clocks (configure them with task clocks), the HIBCC event of a missing HIN, the case status names (Ready to order,
  Onboarding_success) and the DocuSign signing that makes the paperwork "signed".

## Task clocks: a deadline on one task

An author puts a deadline on **one task** of a step, and says what happens when it runs out. Step-level SLA rules
(`app/sla_rules.py`) put a reminder or expiry on a whole step; a task clock is on a single `create_task` action.

```
PUT    /configurator/steps/{id}/task-clocks/{name}     make or replace a clock (a draft version only)
GET    /configurator/steps/{id}/task-clocks            the clocks of a step, read back
DELETE /configurator/steps/{id}/task-clocks/{name}     remove one
```

```json
{
  "task_position": 30,
  "after": "48 hours",
  "calendar": "business_us",
  "escalation": {
    "role": "onboarding.team_lead",
    "title": "Sales review is overdue: decide what to do",
    "answers": [
      {"status": "cancel", "label": "Cancel the case", "event": "command_center.onboarding.cancelled",
       "reason": "terminated_by_person", "requires_note": true}
    ],
    "clock": {"after": "24 hours", "escalation": {"role": "onboarding.manager"}}
  }
}
```

- `task_position` is the position of the `create_task` action in the step. `after` is an interval ("48 hours",
  "30 minutes", "1 day 4 hours"); `calendar` is optional (working time; left out: wall-clock time).
- **The default escalation** (when `escalation` is left out) is a task for `onboarding.team_lead` with one answer:
  **cancel the case**. Any other answers are configuration: each answer raises its own event, so "give 24 more hours",
  "reassign" or "release anyway" are answers that raise events the workflow already responds to.
- **Chains.** An escalation can carry its own `clock`: Sales, then the team lead after 48 hours, then a manager after
  24 more. At most 5 levels.
- **How it works.** The Configurator expands the clock into ordinary actions of the step (a `schedule_event`, and an
  `on_event` `create_task` for the escalation), so the controller has no special case. The deadline starts when the
  task is queued and is shown as the task's `due_at`.
- **Completing the task stops the clock** (the pending event is cancelled, so nothing escalates). **A case on hold
  stops it** and keeps the time that was left; the resume runs it again for that time (wall-clock seconds, whatever
  calendar counted them). **Cancelling the case ends it.**
- Rows: `runtime.scheduled_event` with `source_kind = 'task_clock'` and status `paused` while on hold;
  `runtime.task.clock_name`. Migration `TCLK_0001`. Tests: `tests/test_task_clocks.py`,
  `itests/test_temporal_task_clocks.py`.

## The onboarding settings (MPL-1081 / MPL-1082)

case-service owns and serves the settings; the runner is only a client (`app/clients/onboarding_settings.py`:
`GET /onboarding-settings/current`, kept in the process for `ONBOARDING_SETTINGS_CACHE_SECONDS`, one refresh at a time).
A saved change reaches the next evaluation or send within that time: no restart, no release. On a failure
the last good copy is served (`onboarding_settings_stale`). With no good copy at all the runner does not fall
back to the built-in defaults (they could pass a field check or run a lookup an administrator switched off):
the work that needs the settings (evaluation, lookup and notice sends, handoff readiness) is deferred with a
503 `service_unavailable` and no attempt is counted, until case-service answers
(`onboarding_settings_unavailable`). The defaults are used only with `ONBOARDING_SETTINGS_SOURCE=defaults`
(local development and tests).

Two things to know. The settings are read at each evaluation, so a changed required list also applies to
an onboarding already running (its open "mandatory fields" task can appear or go away); they are not pinned
at the case start. And after a restart with case-service down, the cases wait (they are not decided on
defaults) until it answers: alert on `onboarding_settings_unavailable`.

| Setting | Where it applies |
|---|---|
| `required_fields` | `runtime/evaluation.py` applies `app/onboarding_settings_overlay.py` after the cached snapshot is loaded: the fact `mandatory_fields_present`, and the lists of mandatory fields in the S01 task params (`missing`, `ask_values`), are replaced in a copy (the cached snapshot is never changed). A fact of another shape is logged (`onboarding_settings_overlay_failed`) and the published snapshot is served. The same overlay is used by `routes/milestones.py` |
| `lookups.<source>` (replaces `LOOKUP_TIMEOUT_SECONDS` for a source that has a setting, and every source has one once case-service answers; the variable is only the fallback when no setting can be read) | `executor/senders/adapter.py`: `timeout_seconds` per try, `max_attempts` tries, `backoff_seconds` between them. A source that is off is not called: it is answered `not_enriched` and the case goes to the Sales review marked NOT ENRICHED (`lookup_source_skipped`). A setting is cut down at read time to fit `EXECUTOR_SEND_TIMEOUT_SECONDS - 15` (fewer tries first, then a shorter try; `lookup_setting_clamped`); case-service refuses such a setting at save time. A source with no setting keeps `LOOKUP_TIMEOUT_SECONDS` and two tries |
| `notification_mappings` | `executor/senders/notice.py` sends the mapped template; one that no longer exists is ignored (`notice_mapping_ignored`) |
| `release_check` | never read to skip a check: the workflow's facts always need the Sales release and a valid contact email. A copy with a flag off (a manual database edit) is logged (`release_check_setting_ignored`) and treated as on |
| `lookups.dnb` | stored and shown only: there is no D&B adapter |

Integration tests: `itests/test_onboarding_settings.py` (a real case-service, saved through its staff route).

## The Workflow Runner (development only)

`WORKER_CONSOLE_API=true` (default `false`) serves the console APIs at the root, for example `/cases` (code in `app/console/`). The Workflow Test Console itself is a React screen in `web-internal` (`/internal/admin/console`, for staff with `roles.manage` or `wf_runner.access`): it reaches these APIs through `bff-internal`'s `/wfr/**` proxy (`WF_RUNNER_UI=true` there). The runner serves no page any more. Locally, start `scripts/dev-start.*` (runner on port 8004), then `bff-internal` with `WF_RUNNER_UI=true` and `web-internal`.
Never switch it on where real customers are: it shows onboardings and sends real events. The APIs need the same
`X-Service-Token` as `POST /events` (the BFF adds it).

| Tab | What it shows |
| --- | --- |
| Workflows | A dropdown of the **active** onboardings. For the one chosen: the **steps the controller has started** and the **actions it has queued**, each with what it is (a task's title, the lookup's operation, the notice's template) and where it goes (saved rows; empty until the consumer has evaluated the onboarding), the **open tasks** with an Approve button, a **table of events that fit where the onboarding stands**, each with a Fire button, the values or identifiers it carries (a sample to edit) and a **Payload...** button that opens a popup editor with the whole event, the decisions and values recorded (personal-data fields are hidden), and the events seen |
| Start an onboarding | **Start a new onboarding**: a form (opportunity id, customer type, tenant name, a tenant code that is filled in from the opportunity id as you type it (change it to use your own), contact email, an optional organization NPI, values); a line beside the opportunity id shows the tenant code and whether the simulated HIBCC will find a HIN for it that fires the start event, E01, and, when it succeeds, switches to the Workflows tab with the new onboarding selected (an error stays on this tab). **Show full payload...** opens the same popup editor with the complete event (the exact JSON sent to `POST /events`): it checks the JSON as you type, and can format, reset, copy and fire it (Esc closes it) |
| Inbox | The latest events received, for the chosen onboarding or all |

| API | Returns |
| --- | --- |
| `GET /cases` | the active onboardings, newest first |
| `GET /cases/{id}` | steps, facts, values, decisions, events seen, **expected events**, needs no event supplies |
| `GET /event-types` | the event catalog |
| `GET /start-options` | the start event type and the customer types |
| `GET /inbox?onboarding_id=` | the inbox |

The page shows only what is saved. The events it offers are those that meet what the steps the controller has **actually started** are waiting for (an event for a step that has not started is not offered), matched to the event types whose actions can supply it: a decision, a value, an identifier, or the event itself. The API also returns `steps`, `facts`, `expected_events` and `unservable`: a
**calculation** of which steps could run and which events would meet what they wait for (`workflow_engine`'s
`derive_steps` over the pinned snapshot and the recorded state, with each need matched to the event types whose
prerequisite actions can supply it). It is not saved state, so the page does not show it; it is there for the
controller work. **Fire** is a plain `POST /events` (subject = the onboarding, a fresh `dedupe_key`, actor
`test-console`), so it goes through the same door as every event. Otherwise the screen is read-only.

**S21 is "Contact approval & Invitation".** It is done only when the contact is approved AND the invitation to sign in has
been sent. The invitation (`invite_user`, a mock sender) fires as soon as the contact is approved (an `on_event` action on the fact
`contact_approved`), and S21 waits for it to flow back as the event `okta.invitation.sent` (fact `invitation_sent`). The invitation
service will raise that event once it is connected (TODO(invitation)); until then the worker does. With `WORKER_ADAPTERS=manual` the
sender raises a yellow task (queue `simulated_systems`, like the adapters' stand-in tasks): completing it from the Runner raises the
event. In any other mode the mock raises it as it "sends" (no task). The seed is `itests/db/071_s21_contact_invitation.sql`.

**An event an open task raises is not fired by hand.** In "Expected Events" the Fire and Payload buttons are
disabled for an event that an open task above would raise (the contact decision, the invitation, the Customer Center and technology
setups, the SAP account number ...), with a note naming the task: complete the task instead, so the task and the event cannot
disagree. An event no task raises (the customer signing in, approved pricing) is still fired from the table. This is the Runner's
page only: `POST /events` itself is unchanged.

**Mocks are highlighted.** A step or an action that involves a mock is purple in the Steps table, the Action Register and
the Outbox tab (hover the "mock" tag for the reason). Which ones are decided in `app/mocks.py`: a simulated adapter operation
(`AdapterOperation.mock` is true until an operation says it is real: S01's `onboard.*` write real records), an action whose
sender is a mock (the invitation, the credit application, the credit package, the notice), and a stand-in task (a task that
exists because an outside system is not connected: `STAND_IN_TASKS`; a test checks each title is still in the seed). A step is
highlighted for any mock among its *configured* actions, queued yet or not. Tick steps in "Steps started" to show only what
belongs to them below.

## Layout

```
src/app/
  main.py            create_app: the HTTP side (the loops will start here too)
  config.py db.py deps.py errors.py schemas.py
  repository/        intake.py, view.py (state and reads), snapshots.py (cached loader), writes.py (the Decision
                     writer), tasks.py
  runtime/           intake.py, prerequisites.py, actions/ (the factory and the actions), claim.py, inbox.py,
                     inbox_signal.py, evaluation.py (written); timers.py, sweep.py (not yet)
  executor/          base.py, factory.py, services.py, senders/ (task.py, adapter.py), outbox.py: the executor
  adapters/          base.py, factory.py, lookups.py, simulated.py: the adapter operations
  routes/            events.py, tasks.py, health.py
  (scripts/          dev-start.ps1, dev-stop.ps1)
  console/           the Workflow Test Console APIs (`/cases`, `/inbox`, ...): routes, service, expected, schemas
tests/
  unit/
  integration/       need WORKFLOW_TEST_DATABASE_URL (or TEST_DATABASE_URL)
```

## Start and stop it for development (Windows)

Always the same port, **8004**, so there is never more than one instance and the old one is easy to stop:

```powershell
cd services/mckesson-onboard-workflow-runner
.\scripts\dev-stop.ps1                      # stops every process of the worker; checks that 8004 is free
$env:DATABASE_URL = 'postgresql://<user>:<password>@localhost:5432/<database>'   # never kept in the repo
.\scripts\dev-start.ps1                     # background, waits for /ready, prints where the console is
```

`dev-start.ps1` turns on the Workflow Test Console and the consumer (`-NoConsumer` leaves the consumer off) and uses a local
development token unless `WORKFLOW_RUNNER_TOKEN` is set. It refuses to start while 8004 is in use. Output goes to
`logs/worker-dev.log` (git-ignored). Run `dev-stop.ps1` before every start, because an instance that is still
running keeps its old code and its worker keeps taking the cases from the same database. One server is several
`python.exe` processes; the stop script ends all of them and leaves other Python programs alone.

## Develop

```bash
cd services/mckesson-onboard-workflow-runner
poetry install
poetry run pytest tests     # unit tests: no database
poetry run pytest itests    # integration tests: need a throwaway database (see conftest.py)
```

## Documents a step needs

A step may list the documents it needs before it is done (`config.workflow_step.documents`: `[{"type": "w_9"}]`, or
`[{"from_rule": "required_documents"}]` for the types a rule gives). For every document a **started** step needs, the
controller (`workflow_engine/documents.py`) plans, once for each document type and version:

| Where the document stands | What is planned |
|---|---|
| none, or the last file was infected | a task in the `customer_documents` queue, "Upload <document>", with an upload link |
| uploaded, the scan not back | nothing |
| scanned clean | the check: `document_ai.validate_document` (adapter) |
| the check failed | a task in the `document_review` queue; approving it raises `document_ai.document.checked` with the status `resolved` |
| passed, or resolved | nothing: verified |

The events record it (`record_document`): `portal.document.uploaded` keeps a new version (scan and check pending);
`document_ai.document.checked` sets the scan (`clean`, `infected`) or the check (`passed`, `failed`, `resolved`) of the
current version. `POST /documents/upload` is a **mock** of the customer upload and the virus scan (TODO(upload)): the file
is only a name, and a name containing `virus` fails the scan. The check is simulated: a name containing `bad`, `fail` or
`blurry` fails (TODO(adapter)). Today S06 needs the documents of `required_documents` and S10 the credit application.

**The signature is a stand-in** (`TODO(docusign)`): nothing sends the credit application for signature yet. S06 starts a customer task, "Sign the credit application", and approving it raises E09 (`docusign.envelope.completed`, `data.document_type = credit_application`), whose `record_document` action marks the document signed. That makes the fact `credit_application_signed` true and lets S10 start. The task is created for every customer (the credit application rule is mocked). S13 has the same stand-in for the declaration form ("Sign the manufacturer declaration form", `document_type = declaration_form`), and a second one, "Record the manufacturer response", that raises E14 with status `accepted`; E14 keeps the response as a received document (`TODO(integration)`).

## The PS shell account process (S04 and S15)

For the MVP (release 1) master data (MDM) creates an account in two requests, because the fix for the shell account process
is not deployed yet. **S04** asks for a *shell account* (credit and pricing empty) as soon as the onboarding is launched
(S03 done), for every customer; the SAP account number comes back. **S15** sends the *finished request* when the values, credit,
pricing and the HIN are in, and MDM completes the account (S16, the account unblocked). A child site makes its own two
requests, because the child workflow copies both steps.

Each request is **a task in the `master_data` queue** (it stands for MDM's work item and carries the data: S04 the legal name,
address and customer type; S15 the account number, approved pricing and HIN) **plus a mock call**
(`salesforce.request_account_number`, `salesforce.complete_account`: `SimulatedRequestClient`, nothing is sent). Approving the S04
task returns the number (`salesforce.account.number_returned`); S16's stand-in task is MDM finishing the account.

`TODO(mdm)`: the real requests (the Master Data Case in Salesforce or a message for the MDM queue), what they carry, and how
the answer comes back are not settled; release 2 will change them. The rule `shell_account_eligible` is not used (every customer
gets a shell account). Open: a child's S04 does not wait for its parent's account number (the rule says a child is eligible only
when its parent account exists).

## S01 creates the onboarding's entities, then checks them (and what happens when it fails)

The tenant and the onboarding record are created at intake, by the start event's prerequisite actions: a step needs an
onboarding, and an onboarding needs a tenant. Everything else is an action of **S01** (`itests/db/071_onboarding_entities.sql`),
each an `on_event` action (it fires once its `when` condition is true while S01 runs) that calls an `onboard.*` operation
(`app/adapters/onboarding.py`) and raises its own event:

| # | Operation | Waits for | Raises |
|---|---|---|---|
| 1-4 | `create_user`, `create_account`, `record_start_values`, `record_start_identifiers` | the onboarding exists | `onboard.user.created`, `.account.created`, `.values.recorded`, `.identifiers.recorded` |
| 5 | `add_external_ref` | the accounts exist | `onboard.external_ref.added` |
| 6 | `init_wf` | 1 to 5 all created | `onboard.workflow.initialised` |
| 7 | `start_wf` | `init_wf` done | `onboard.workflow.started` |
| 8 | `validate_records` | the workflow has started | `onboard.records.validated` (only when nothing is wrong) |

**The validation is the last action.** It reads the records the others created (the contact's user, the parent account, each
site's Salesforce id, and the required values and numbers: by default the legal name, the address, the contact's email and the
NPI, which S02's lookups and S21 cannot go on without) and writes nothing. S01 is done, and **S02 starts, when the records have
been validated.** What refuses the request itself (a taken Salesforce id, a value of the wrong type) fails the action that created
it, earlier. TODO(service): each operation is to call its own microservice later; they are real now, and registered in every
adapter mode.

**Invalid records.** `validate_records` fails for good with the codes of the problems (`ValidationFailed`, never values), and
staff get the task **"The onboarding details need correcting"** (queue `onboarding_specialist`). That is the chance to
correct the details and restart S01: send the corrected request for the opportunity again (the actions read the latest start
event), then **complete the task**. Send it straight to `POST /events` with a **new** `dedupe_key`: through the Kafka ingest a
message for the same opportunity has the same key, so the runner answers 200 `event_duplicate_ignored` and the correction never arrives. Completing it raises `onboard.setup.restarted`, whose prerequisite action `restart_step`
bumps S01's run number (the database allows one instance of a step for each scope; the actions carry the run number in
their key, so they are queued again) and the `onboard.*` events of the earlier run stop counting, so the actions wait for each other again in order.
The records the first run created stay: the actions are idempotent, a corrected value becomes the next version, but a corrected
contact email creates a second user and leaves the first. TODO: cleaning those up.

**When any action fails.** Each operation runs in the executor's transaction together with its response event and the outbox
row, so a failure leaves nothing half created. A transient failure is retried with a backoff (`outbox_max_attempts`, 5). A refused
record (a `PermanentFailure`) is not retried. Either way, once out of attempts the row is `dead_letter` and an
`executor.call.failed` event goes into the inbox. The event the action would have raised never arrives, so the fact it feeds
stays false and **nothing after it starts: S02 and every later step wait, and S01 stays `started`.** Staff get a task: "Onboarding
setup failed: <operation>" in the `onboarding_specialist` queue (once for the row; the operation, the error's type and the
attempts, no personal data). The failed action is in the Runner's table with its Retry button; a successful replay closes
the task (outcome `resolved`) and the chain continues by itself. Only S01's `onboard.*` actions raise these tasks; any other
dead letter does not. TODO: an exception type for them as well.

## Value checks (S07)

S07 has a run for each value, so the controller does not run it as a step; like the documents, it plans the check of each value (`workflow_engine/values.py`). The S07 `call_adapter` action names the fields it checks (`params.fields`: `dea_number`, `license_state`, `license_type`). For each of those whose current value is `pending`, the controller queues one `value_sources.check_value` call with the field only (never the value). The answer is raised as `value_sources.value.checked` (status `passed` or `failed`, `data.field_key`), and `record_value_check` sets the status of the value. A changed value is a new version, `pending` again, so it is checked again.

**Simulated** (TODO(adapter)): the check always passes, nothing is sent anywhere. Not built: a task for a person when a check fails, tying the answer to a version of the value, and a way for the customer to change a value after the start event (`portal.value.changed` records nothing yet). Which fields to check is open question B45.

## Accounts, child sites and the customer

A start event can carry the accounts of the onboarding, and name the customer's Salesforce Account:

```json
"tenant":   {"name": "Patel Ophthalmology", "salesforce_account_id": "001ACCT1"},
"accounts": [
  {"key": "parent", "name": "Patel Ophthalmology", "salesforce_id": "001PARENT"},
  {"key": "site_1", "name": "North", "parent": "parent", "salesforce_id": "001NORTH",
   "address": {"line1": "1 Main St", "city": "Austin", "state": "TX", "zip": "78701"},
   "dea_number": "AB1234563", "license_state": "TX", "license_type": "MD"}
]
```

- **`accounts`**: exactly one parent account (no `parent`) and its child sites (`parent` is the parent's key). The action
  `create_account` writes a row for each, the parent first, and keeps a `salesforce_id` in `external_ref` against the account.
  The same event again makes no second account. An event with no `accounts` makes none. A unique index allows one parent in
  each onboarding.
- **A child site brings its own details** (`address`, `dea_number`, `license_state`, `license_type`: the site-level data fields,
  `data_field.inherit` false). `create_account` keeps them as values of that account (source `sales`), not of the customer. A
  **child site needs its `salesforce_id`** (`site_salesforce_id_required`, 422). The Workflow Test Console's Start tab has a row for each
  site with these fields. The SAP account number is not in the event: S04 returns it. `TODO(child-workflows)`: until
  `create_child_onboarding` exists these values wait on the account; then they become the child onboarding's own values.
- **`tenant.salesforce_account_id`**: the tenant is the customer, found by this id (`runtime.tenant_id`, type
  `salesforce_account`, one tenant for each id). A returning customer is the same tenant with another onboarding; a new one is
  made and keeps the id. **It is required** (`salesforce_account_id_required`, 422): without it a returning customer would
  become a second customer and nothing could add the id later (open question D10 on the design page).
- **Duplicate checks on Salesforce Account ids.** In one event no child site may share its id with another site, the parent
  account or the customer (`duplicate_salesforce_id`, 422). A site id that another onboarding already holds is refused
  (`salesforce_id_in_use`, 409, nothing of the event is kept): the external reference is unique, so it used to be dropped
  silently. The same event delivered again is not a duplicate. The Workflow Test Console checks each id as you type
  (`GET /salesforce-id?id=`): new, a known customer (this would be another onboarding of it) or already used.
  The customer name is checked the same way (`GET /customer-name`), and the Start tab fills the Salesforce Account id,
  customer code, opportunity id and contact email from the customer name until you type your own.
- **A HIN for a child site**: an event with `account: "site_1"` and `identifiers: {"hin": ...}` records the HIN for that site.
  A site does not have to have one: `OnboardingState.identifier_for(account_key, "hin")` gives its own HIN, else the
  customer's. A site's HIN is not the customer's.
- **Not built**: steps that run once for each account (S04, S15, S16 as account-scope runs), and the transformer that turns the
  Salesforce intake submission into this event.

## Notes for a reviewer / release

- An `on_event` action keeps the payload it was first sent with: its idempotency key is its trigger (the `when` condition), not the payload, so a corrected input does not send it again.
- A step whose action lacks an input waits in `needs_attention` (it does not finish). The case cannot complete, and the SLA clock keeps running, until the input arrives or a person overrides it.
- `/events` for a person (BFF key): an empty scope is a 403; the case an event lands in (a start event, or the one a repeated `dedupe_key` names) must belong to a tenant the scope allows, or nothing is kept and the answer is 404.
- The case owner must be an active internal user with a role who belongs to the tenant that works the case (a McKesson Team Lead may also pick a member of the McKesson tenant: `owner_pool_tenants`); approving a task checks the role inside that tenant.
- WFE_0008's downgrade turns `failed` scheduled events back to `scheduled`: after a rollback they fire again (a customer reminder can be sent twice). Do not roll back with failed rows without looking at them.

