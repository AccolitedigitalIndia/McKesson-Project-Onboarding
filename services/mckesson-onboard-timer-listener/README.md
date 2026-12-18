# timer-listener

Internal service. It receives the **timer messages** the workflow runner scheduled on Azure Service Bus (the 48 hour reminder and the 72 hour lock-out of Step 2) and, when each is due, posts it to the runner's timer door, `POST /timer-events`. It has no database and decides nothing about the workflow: the runner counts the event once (by its `dedupe_key`) and the controller responds.

```
runner (schedule_event) ──publishes──► Service Bus (holds it until due) ──► timer-listener ──POST /timer-events──► runner
```

## The message

JSON, made by the runner's `ServiceBusCarrier` (`app/carriers/servicebus.py`). `message_id` is the dedupe key. Only ids, never a name or an email:

```json
{"event_type": "workflow.timer.s02_reminder.due", "onboarding_id": "<uuid>", "dedupe_key": "<the runner's outbox key>"}
```

The listener posts the same three fields to `POST /timer-events` with the header `X-Service-Token` set to its own **timer-listener** key (`WORKFLOW_RUNNER_TOKENS` of the runner names it). That key opens that route and no other, and the route delivers **only a timer the runner recorded** (a `scheduled_event` row with the same key, case and event type): a stolen key, or anyone who can write to the queue, cannot make the runner raise any other event.

## What happens to each message

| Runner answers | The message |
|---|---|
| 202 delivered, 200 already delivered or cancelled (`ignored`) | **completed** |
| network error, timeout, 5xx, 401, 403, 408, 409, 429 (409 `timer_not_recorded`: the runner publishes the message before it commits the row, so a timer that is due right away can arrive first; or nothing recorded it) | **retried later**: a copy is scheduled 30 s, 60 s, 120 s ... (at most 15 min) ahead and the message is completed; after 20 attempts (about four hours) it is dead-lettered. Abandoning would redeliver at once and the queue's max delivery count would dead-letter it within seconds of a runner outage |
| any other 4xx (for example 422), or a body that is not what the runner wrote | **dead-lettered** (reason `timer_not_deliverable`) |

A late timer (the customer signed in, the step restarted or the case was cancelled) still arrives: the runner does not cancel the Service Bus message (it would need the sequence number kept on the row; not built). The runner's door answers 200 `ignored` for it, stores nothing, and the message is completed.

## Configuration (environment)

| Variable | |
|---|---|
| `RUNNER_URL` | required, for example `http://onboarding-workflow:8004` |
| `RUNNER_TIMER_KEY` | required, at least 24 characters: the runner's `timer-listener` key |
| `SERVICEBUS_QUEUE` | required while the receiver is on |
| `SERVICEBUS_NAMESPACE` | fully qualified, for example `x.servicebus.windows.net`; the service signs in with its managed identity |
| `SERVICEBUS_CONNECTION_STRING` | only with `ENVIRONMENT=local`; refused anywhere else |
| `RECEIVER_ENABLED` | default `true`; `false` leaves only the probes |
| `ENVIRONMENT` | unset counts as production |
| `RUNNER_TIMEOUT_SECONDS` | default 10 |

Probes: `GET /livez` (the process is up) and `GET /health` (also says whether the receiver is `running`, `off` or `stopped`).

## Develop

```bash
cd services/mckesson-onboard-timer-listener
poetry install
poetry run pytest -q
poetry run ruff check . && poetry run mypy src
```

Port 8009 in `pnpm dev`. The image is built from the repo root (see the header of the `Dockerfile`).

## Dead letters (runbook)

Every dead letter is logged at ERROR (`timer_dead_lettered`, with `reason`: `message_not_valid`, `body_not_json`, `runner_refused`, `retries_exhausted`) and is worth an alert on that event. After a runner outage of about four hours the 48 and 72 hour timers end up here with `retries_exhausted`. To replay: fix the cause, read the message from the queue's dead-letter sub-queue (Service Bus Explorer, or the SDK), and send its body again to the main queue; the runner counts a key once, so a replay of a timer that was delivered meanwhile is a 200.

**A dead-lettered message does not lose the timer when Temporal runs the runner** (`WORKER_ENGINE=temporal`, ADR-0010): the case's own workflow keeps a durable timer for every `scheduled` row and delivers it when it is due, whatever happened to the Service Bus message, and an overdue row is warned about. The Service Bus path is then a second, redundant way to deliver. **Without Temporal nothing else delivers the row**, so a dead letter means the reminder or the lock-out never fires: replay it as above, or restart the runner once with `WORKER_TIMER_REPUBLISH_ON_START=true` (it publishes every row still `scheduled`; repeating is harmless). Alert on `timer_dead_lettered` (ERROR) in any case.

## Throughput

One message at a time. That is enough for timers. After a backlog, run a second replica: the key makes two replicas safe.

## Azure setup (for DevOps)

Create these for dev and QA, and mirror them in Terraform. Some can not be changed afterwards.

**The queue**
- **Tier:** Standard (or Premium). Azure's pricing page lists scheduled messages for every tier, Basic included, so that is not the reason; Basic has queues only, and DevOps should confirm that the features this setup relies on (duplicate detection below) are in the tier chosen before creating the queue.
- **Duplicate detection: on, set when the queue is created. It can not be turned on later.** The runner publishes with the dedupe key as the message id, so a repeat publish (the runner retries a send that failed after its row was saved, and the cut-over republish) is dropped by Service Bus. The runner's door counts a key once as well, so this is a second guard, not the only one. Use the default window of 10 minutes or longer.
- **Lock duration:** at least 60 seconds, and more than `RUNNER_TIMEOUT_SECONDS` (10 by default): the listener holds the lock while it calls the runner.
- **Max delivery count:** the default (10) is fine. A timer that fails is not abandoned: the listener puts a copy back on the queue for later (30 s, 60 s, 120 s ... at most 15 min, 20 attempts) and completes the original, so a runner outage does not use up the delivery count.
- **Dead-letter sub-queue:** keep it, and alert on messages in it (see "Dead letters" above).

**Identities and access** (managed identities; no connection strings outside `ENVIRONMENT=local`). Give each only what it needs, scoped to this one queue:
- **The workflow runner:** `Azure Service Bus Data Sender`. It only publishes.
- **The timer-listener:** `Azure Service Bus Data Receiver` and `Azure Service Bus Data Sender`. It receives, and it sends the retry copy.
- Nobody else gets access to the queue. Whoever can write to it can only deliver timers the runner recorded (the runner refuses any other), but it can still flood the runner with retries.

**Runner settings**
- `WORKER_TIMER_CARRIER=servicebus`, `WORKER_SERVICEBUS_NAMESPACE` (fully qualified), `WORKER_SERVICEBUS_QUEUE`.
- In `WORKFLOW_RUNNER_TOKENS`, add the caller `timer-listener` with its own key (at least 24 characters, different from the others).
- Cut-over only: start once with `WORKER_TIMER_REPUBLISH_ON_START=true`, then switch it off (see the runner README). With Service Bus carrying the timers the polling scheduler is off by default.

**Listener deployment (Helm values)**
- Image built from the repo root (see the header of the `Dockerfile`); container port **8009**.
- Probes: liveness `GET /livez`, readiness `GET /health`.
- Environment: `RUNNER_URL` (for example `http://workflow-runner:8004`), `SERVICEBUS_NAMESPACE`, `SERVICEBUS_QUEUE`, `ENVIRONMENT` (never `local` outside a laptop).
- Secret: `RUNNER_TIMER_KEY`, the same value as the runner's `timer-listener` entry in `WORKFLOW_RUNNER_TOKENS`.
- No database and no other secrets. One replica is enough; a second is safe if a backlog builds up.

## Not done

* The deployment itself (Helm values file, pipeline, secrets) and the Azure queue: created by DevOps from "Azure setup" above.
* A check against a real queue in CI (the Service Bus emulator would cover it). The tests use fakes for Service Bus and for the runner; the ordering of publish and commit was tried by hand against a real queue.
* An image-build check in CI (no service has one yet).
