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
| `values` | optional | data field key to value. A start event writes them as version 1 of the onboarding's values (source `sales`, not yet validated). Every key must be a data field and every value of its type (number, flag, date as `YYYY-MM-DD`, text, JSON); nothing is converted. One bad key or value refuses the whole event |
| `data` | optional | anything else the source sent. Stored as it is, never read |

No other field is accepted. Keys are lower case with underscores.

What happens, in one transaction:

1. The definition is found by `event_type` (else **422** `unknown_event_type`) and the `status` is checked
   (**422** `invalid_status` or `status_not_allowed`).
2. The event goes into `runtime.event_inbox` (`status = new`) once, as the whole envelope. A repeated
   `dedupe_key` changes nothing.
3. If the definition has an **enabled, approved trigger** (E01, the opportunity reaching Secure VOC) the
   **onboarding is created**: `subject` must be an `opportunity_id` (**422** `subject_not_allowed`) and
   `customer_type` is needed (**422** `customer_type_required`, `unknown_customer_type`). It is pinned to the
   current published version of the workflow assigned to the customer type (**409** `no_workflow` if there is
   none), with a status history row and an external ref. `values` are checked (**422** `invalid_values`, naming
   the keys but never the values). An opportunity that already has an onboarding does not start a second one.
4. Any other event is tied to the onboarding its `subject` names. **No match is not an error**: the event may
   have arrived before its start event, so it is stored with `onboarding_case_uid: null` for the consumer to
   try again.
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

### What the transformer will do (not written)

For each source message it will build this envelope: choose the `event_type`, make the `dedupe_key`, put the
onboarding id in `subject`, the status in `status`, and the data fields in `values`. The columns of the config
tables that describe a source message are for it, not for the listener, and the listener does not read them:
`event_definition.correlation_path`, `status_path`, `topic`, and `event_trigger.case_key_path`,
`customer_type_path`, `start_input_map`. The listener uses from the definition only `event_type`,
`source_system` and `statuses`, and from the trigger only that one exists, is enabled and is approved.

### Open points

- **Out-of-order events.** An event with no onboarding yet is stored, but nothing retries it: the consumer is
  not written, and how long to wait before giving up is not decided (the parameter `inbox_max_attempts` limits
  attempts after a failure, not the wait for a start event).
- **Who may send.** One shared token for every caller. Per-source credentials (a DocuSign webhook signature)
  belong to the transformer's edge, not here.
- **Values after the start.** Only a start event writes `values`. For any other event they are stored in the
  inbox, and applying them (a new version of a value, validation status) is the consumer's job.
- **Which workflow a start event uses** comes from `customer_type`, through `workflow_for_customer_type`.
  The trigger itself names no workflow.
- **The unused columns** above could be dropped from the migration once the transformer's needs are known.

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
| `WORKER_CONSUMER_ENABLED` | default `false`. `true` needs a handler |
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

## Layout

```
src/app/
  main.py            create_app: the HTTP side (the loops will start here too)
  config.py db.py deps.py errors.py schemas.py
  repository/        intake.py (written), snapshots.py, state.py, writes.py
  runtime/           intake.py (written), inbox.py, evaluation.py, timers.py, sweep.py
  executor/          outbox.py, dispatch.py
  routes/            events.py, health.py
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
