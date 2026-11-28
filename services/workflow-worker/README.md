# workflow-worker

Internal-only service. It runs the workflow controller (`packages/python/workflow-engine`) for each
onboarding, and sends the actions the controller decides on. A BFF writes events to the inbox; a
browser never calls this service.

The library holds the decisions; this service holds everything around them:

| Part | Does |
|---|---|
| `runtime/inbox.py` | takes an inbox row (`FOR UPDATE SKIP LOCKED`) and locks the onboarding |
| `runtime/evaluation.py` | one evaluation: load the snapshot and the state, call `evaluate`, write the `Decision` in one transaction |
| `runtime/timers.py` | the poller: onboardings whose `next_wake_up` is due |
| `runtime/sweep.py` | the daily sweep, and stuck detection |
| `executor/outbox.py` | takes due outbox rows, claims each, sends it, marks it done or failed |
| `executor/dispatch.py` | by action type: `create_task`, `call_adapter`, `send_notice`, `flag_change` |
| `repository/` | reads and writes the `config` and `runtime` tables, and converts rows to and from `wf_engine` models |
| `routes/events.py` | **`POST /events`**: the event listener (below) |
| `schemas.py` | the **input format** of the listener (`EventIn`) |
| `runtime/inbox_signal.py`, `runtime/inbox.py` | **the signal and the scan**: receive the API's signal and scan the inbox table (below) |
| `runtime/claim.py` | **the lock**: claims an onboarding with a row lock, so one evaluation runs at a time (below) |
| `runtime/actions/` | **the prerequisite actions**: one class for each kind, and the **`ActionFactory`** that builds one from a configured row (below) |
| `runtime/prerequisites.py` | the runner: reads an event type's rows, has the factory build every action, runs them in order |
| `runtime/intake.py` | accepting an event: find the definition, check the status, store it, start the onboarding or tie the event to one |
| `routes/health.py` | `/health` and `/ready` |

The database belongs to `packages/python/db-migrations`. This service runs no migrations.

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
  "dedupe_key": "salesforce:evt-90611",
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
| `dedupe_key` | required | the sender's own id for the event. The same key is accepted **once**: a retry returns 200 |
| `subject` | required | which onboarding the event is about: **exactly one** of `opportunity_id`, `onboarding_id` (uuid), `external_ref` (`{"system", "id"}`, an id recorded against the onboarding, such as a DocuSign envelope) |
| `occurred_at` | optional | when it happened at the source (ISO 8601) |
| `status` | by event type | required and one of the definition's `statuses` if the event type has statuses (for example `approved` or `denied` on `command_center.credit.decided`); refused if it has none |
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
   `dedupe_key` changes nothing.
3. The event type's **prerequisite actions** run, in order (next section). For E01 they create the onboarding
   (`subject` must be an `opportunity_id`, **422** `subject_not_allowed`; `customer_type` is needed, **422**
   `customer_type_required`, `unknown_customer_type`; pinned to the current published workflow version of the
   customer type, **409** `no_workflow` if none), record `values` (**422** `invalid_values`, naming keys but never
   values) and record the opportunity id as an external ref. An opportunity that already has an onboarding does not
   start a second one.
4. An event type with **no** actions just has its onboarding looked up from the `subject`. **No match is not an
   error**: the event may have arrived before its start event, so it is stored with `onboarding_case_uid: null`
   for the consumer to try again. (An event whose actions need an onboarding that is not there is refused with
   **409** `onboarding_not_found` instead, so the sender tries again.)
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
| `WORKFLOW_WORKER_TOKEN` | required, at least 24 characters: the shared secret in `X-Service-Token`. The service has no sign-in of its own and refuses to start without it |
| `DB_POOL_SIZE` | default 5 |
| `MAX_PAYLOAD_BYTES` | default 1000000 |

```bash
DATABASE_URL=... WORKFLOW_WORKER_TOKEN=... poetry run uvicorn app.main:create_app --factory --port 8004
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

**To add a kind of action:** (1) add it to `EventActionType` and to the table's CHECK (migration 0010);
(2) write a class that sets `action_type` and `params_model` and implements `execute`; (3) list it in
`default_factory`. Nothing else changes: the runner, the listener and the table are untouched. A test shows it: a
stub `create_account` is refused by the default app and runs in one built with it registered.

| `action_type` | Does | `params` | |
|---|---|---|---|
| `create_tenant` | the customer's new **external tenant** (`onboard.tenant`), its code made from the opportunity id. Needs `tenant.name` | none | written |
| `create_onboarding` | the onboarding for the subject's opportunity, **in that tenant**, on the published workflow of the customer type. Needs `create_tenant` before it, or an onboarding that exists | none | written |
| `record_values` | the envelope's `values`, each a new **version** of the value (the old one stops being current). The same value again changes nothing | `{"source": "sales"}`: who it came from (`customer`, `sales`, `system`, `employee`, `lookup`, `document_ai`). Optional `"fields": [...]`: the only data fields the event type may set; any other refuses the event (**422** `values_not_allowed`) | written |
| `add_external_ref` | the subject's id against the onboarding, so later events find it | `{"system": "docusign"}`, optional: defaults to the event's source system | written |
| `create_user` | the `contact` as an **external user** of the tenant (`onboard.user`, its `user_addon_info` with `is_primary`, and its `user_tenant` membership), status **`pending_approval`**: no Okta account, no invitation. One external user per email: a person already known is added to this tenant, not made again | `{"is_primary": true}` | written |
| `record_decision` | a decision about the onboarding as a new **version**; the same outcome again changes nothing. Needs an onboarding | `{"kind": "contact_approval", "outcome_from": "status"}`, or a fixed `"outcome"` instead | written |
| `create_account`, `record_document` | | | **planned**. A row for one is refused (**500** `action_not_implemented`), never skipped |

- **All or nothing.** They run in the transaction that stores the event, so if one fails (bad values, no workflow, no
  onboarding) the event is refused and nothing is kept.
- **Only facts about the world.** An action writes that an onboarding exists, a value changed. The step state, the
  status and the outbox are the controller's: it is the only writer of those. So hold, resume and cancel are not
  actions (B20).
- **Checked before anything is written.** An unknown type or bad `params` is a configuration error: **500**
  `definition_invalid`, logged with the event type and position, never with the event.
- **Seeded:** E01 (`create_tenant`, `create_onboarding`, `record_values` from `sales`, `add_external_ref`,
  `create_user`) and `command_center.contact.decided` (`record_decision` of kind `contact_approval`, its outcome the
  status). Also `record_decision` for E17, E19, E20, E24, E25 and E26 (`master_data_unblock`, `launch`,
  `credit_decision`, `customer_center_activation`, `tech_setup`, `test_order`), and `record_values` for E04
  (`pricing_approved`) and E11 (the three lookup results), each limited to its `fields`. Others (E06 values, E07 and
  E09 documents) come with their action types.
- **Every runtime row carries the tenant of its onboarding** (`tenant_uid`, in the 15 `runtime` tables). The database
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

### Open points

- **Out-of-order events.** An event with no onboarding yet is stored, but nothing retries it: the consumer is
  not written, and how long to wait before giving up is not decided (the parameter `inbox_max_attempts` limits
  attempts after a failure, not the wait for a start event).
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

## How the API triggers the controller: signal, then scan

The API does not call the controller. It **sends a signal**, and the controller **scans the inbox table**.

```
POST /events -> stores the event in runtime.event_inbox -> pg_notify('workflow_inbox')   (the signal)
                                                                  |
InboxSignal  (one dedicated LISTEN connection) --------------------+--> sets a flag
                                                                  |
run_consumer (waits on the flag, or on a timer) --> scan_inbox --> claim_next (row lock) --> handler --> commit
```

| Part | |
|---|---|
| `channels.py` | the channel name, `workflow_inbox`, shared by the sender and the receiver |
| `runtime/inbox_signal.py` | `InboxSignal`: listens on its own connection (outside the pool) and turns any signal into one flag |
| `runtime/inbox.py` | `scan_inbox`: claims one due onboarding at a time, reads its new events, calls the handler, commits, repeats until nothing is due. `run_consumer`: scan, wait for a signal or the timer, scan again |
| `main.py` | starts the consumer in the same process when `WORKER_CONSUMER_ENABLED=true` |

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
  be separate processes (or hosts). The lock is in the database, so several consumers are safe.

### The handler (the evaluation) and what the scanner checks

The evaluation is not written yet (it needs the snapshot models of `wf_engine`), so the consumer takes it as a
parameter: `create_app(settings, handler=...)`. **The consumer cannot be switched on without one**, because a
consumer with no evaluation would count every event as a failure and give up on it.

The handler gets `(session holding the lock, onboarding uid, its new events oldest first)` and must:
- work in that session and **not commit** (the scanner commits);
- mark every event it was given processed (or ignored or failed);
- move `next_wake_up` past now if the onboarding was due by its timer.

If it raises, or leaves an event `new`, or leaves the wake-up due, **everything it wrote is rolled back**, the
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
| `WORKER_CONSUMER_ENABLED` | default `false`. `true` starts the Postgres listener and the inbox consumer in this process. The evaluation it runs (`runtime/evaluation.py`) is a first version: it derives the step states, logs them and marks the events `processed`. It does not yet write step instances, set timers or queue actions |
| `WORKER_TEST_UI` | default `false`. `true` serves the development test screen (see below) |
| `SCAN_FALLBACK_SECONDS` | default 30 |

**The attempt limit is a config parameter, not an environment variable.** `inbox_max_attempts` in
`config.config_parameter` (seeded in `int-test/db/047_config_parameters.sql`: scope `provider`, value `5`, unit
`attempts`). The consumer reads it **when an event fails**, so a change applies at once, without a restart
(`repository/parameters.py`). The onboarding's own scope (its workflow's) wins and `foundation` is the fallback. If
there is none, or the value is not a whole number of at least 1, the limit is 5 and a `config_parameter_invalid`
warning names the key (never the value): a bad setting must not stop the controller.

Not here: the timer poller (scan by `next_wake_up` is in `claim_next`, but nothing moves `next_wake_up` yet), the
daily sweep, the executor.

## The lock: one evaluation per onboarding

Decided (design page, Open questions, closed B01 and B02): a **row lock on `runtime.onboarding_case`**, held for
the transaction of one evaluation. `runtime/claim.py`:

| Function | |
|---|---|
| `claim_next(session)` | locks the onboarding that has waited longest and is due: it has a `new` inbox row, or its `next_wake_up` has come (finished onboardings wake only on an event). `None` if nothing is due or every due onboarding is busy |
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

## The test screen (development only)

`WORKER_TEST_UI=true` (default `false`) serves a page at `GET /test-ui` and its read APIs under `/test-ui/api`.
Never switch it on where real customers are: it shows onboardings and sends real events. The page holds no secret:
paste the service token into it (or open `/test-ui#token=...`, which stays in the browser and is removed from the
address). The APIs need the same `X-Service-Token` as `POST /events`.

| Tab | What it shows |
| --- | --- |
| Workflows | A dropdown of the **active** onboardings. For the one chosen: each step (done, in progress, waiting) and what it waits for; **the events that would move it on**, each with a **Fire** button; the decisions and values recorded (personal-data fields are hidden); the events seen |
| (top of Workflows) | **Start a new onboarding**: a form (opportunity id, customer type, tenant name, contact email, values) that fires the start event, E01, and selects the new onboarding |
| Inbox | The latest events received, for the chosen onboarding or all |
| Event types | Every event type, its statuses and the actions it runs before it is stored |

| API | Returns |
| --- | --- |
| `GET /test-ui/api/workflows` | the active onboardings, newest first |
| `GET /test-ui/api/workflows/{id}` | steps, facts, values, decisions, events seen, **expected events**, needs no event supplies |
| `GET /test-ui/api/event-types` | the event catalog |
| `GET /test-ui/api/start-options` | the start event type and the customer types |
| `GET /test-ui/api/inbox?onboarding_id=` | the inbox |

How it works: the onboarding's pinned snapshot is read (and its hash checked against the stored one), the recorded
values, decisions and events are read into a `wf_engine` state, and `derive_steps` says where each step stands. A step
that is **in progress** has a done condition, and what is missing from it is a *need* (an event, a decision, a value).
The worker matches each need to the event types whose prerequisite actions can supply it (`record_decision` of that
kind and outcome, `record_values` that may write that field, or the event itself), so the list follows the
configuration. A **waiting** step is not listed: its dependencies come first. **Fire** is a plain `POST /events`
(subject = the onboarding, a fresh `dedupe_key`, actor `test-ui`), so it goes through the same door as every event.
It is read-only otherwise. **Not here yet:** rules are not evaluated (no rule counts as satisfied), tasks are not
tracked, and the controller does not run (the screen shows what an event *recorded*; moving a step needs the
evaluation).

## Layout

```
src/app/
  main.py            create_app: the HTTP side (the loops will start here too)
  config.py db.py deps.py errors.py schemas.py
  repository/        intake.py, view.py (written), snapshots.py, state.py, writes.py
  runtime/           intake.py, prerequisites.py, actions/ (the factory and the actions), claim.py, inbox.py,
                     inbox_signal.py (written); evaluation.py, timers.py, sweep.py (not yet)
  executor/          outbox.py, dispatch.py
  routes/            events.py, health.py
  testui/            the development test screen: routes, service, expected, schemas, static/index.html
tests/
  unit/
  integration/       need TEST_DATABASE_URL
```

## Develop

```bash
cd services/workflow-worker
poetry install
poetry run pytest
```
