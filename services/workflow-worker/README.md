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
| `routes/health.py` | `/health` and `/ready` |

The database belongs to `packages/python/db-migrations`. This service runs no migrations.

## Status

Structure only: the modules are empty. Not yet decided (see the Open questions tab of
`designdocs/wf/Event_Driven_Workflow_Model.html`): whether this is one worker service with the
configuration service as a module of it (B17), the lock type and the poller design (B01, B02), and
who serves the step-state read model (B18). There is no Dockerfile or Kubernetes manifest yet.

## Layout

```
src/app/
  main.py            entry point: starts the loops and the health server
  config.py          settings from the environment
  repository/        snapshots.py, state.py, writes.py
  runtime/           inbox.py, evaluation.py, timers.py, sweep.py
  executor/          outbox.py, dispatch.py
  routes/            health.py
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
