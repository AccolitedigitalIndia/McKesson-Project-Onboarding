# timer-listener

Internal service. It receives the **timer messages** the workflow runner scheduled on Azure Service Bus (the 48 hour reminder and the 72 hour lock-out of Step 2) and, when each is due, posts it to the runner's event door, `POST /events`. It has no database and decides nothing about the workflow: the runner counts the event once (by its `dedupe_key`) and the controller responds.

```
runner (schedule_event) ──publishes──► Service Bus (holds it until due) ──► timer-listener ──POST /events──► runner
```

## The message

JSON, made by the runner's `ServiceBusCarrier` (`app/carriers/servicebus.py`). `message_id` is the dedupe key. Only ids, never a name or an email:

```json
{"event_type": "workflow.timer.s02_reminder.due", "onboarding_id": "<uuid>", "dedupe_key": "<the runner's outbox key>"}
```

The listener posts `{"event_type", "dedupe_key", "subject": {"onboarding_id"}}` with the header `X-Service-Token` set to its own **event-source** key (`WORKFLOW_RUNNER_TOKENS` of the runner names it; that caller may only post events).

## What happens to each message

| Runner answers | The message |
|---|---|
| 202 accepted, 200 already had it | **completed** |
| network error, timeout, 5xx, 401, 403, 408, 409, 429 | **retried later**: a copy is scheduled 30 s, 60 s, 120 s ... (at most 15 min) ahead and the message is completed; after 20 attempts (about four hours) it is dead-lettered. Abandoning would redeliver at once and the queue's max delivery count would dead-letter it within seconds of a runner outage |
| any other 4xx (for example 422), or a body that is not what the runner wrote | **dead-lettered** (reason `timer_not_deliverable`) |

A late timer (the customer signed in, the step restarted or the case was cancelled) still arrives: nothing is cancelled in Service Bus. The runner's door answers 200 `ignored` for it, stores nothing, and the message is completed.

## Configuration (environment)

| Variable | |
|---|---|
| `RUNNER_URL` | required, for example `http://onboarding-workflow:8004` |
| `RUNNER_EVENT_SOURCE_KEY` | required, at least 24 characters: the runner's `event-source` key |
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

Port 8008 in `pnpm dev`. The image is built from the repo root (see the header of the `Dockerfile`).

## Not done

* Deployment (Helm values, pipeline, secrets), and the Azure queue itself: created by DevOps.
* A check against a real queue. The tests use fakes for Service Bus and for the runner.
