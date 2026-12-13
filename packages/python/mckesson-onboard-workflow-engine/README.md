# workflow_engine (`mckesson-onboard-workflow-engine`)

The workflow controller, as a library. It is a **pure function**: given the pinned workflow
snapshot, the state of one onboarding, the current time and a rule evaluator, it returns a
`Decision`: which steps start, finish, go stale or reopen, which actions to send, which changes to
raise, the SLA clock events, and when to look again.

```python
decision = evaluate(snapshot, state, now, rules)
```

It does **no input or output**: no database, no HTTP, no clock, no randomness. Everything it needs
is an argument. That is what lets the 36-event by 20-step matrix be tested without any
infrastructure. A test (`tests/test_purity.py`) fails if a module imports a database driver, an HTTP
client, the clock or a random source.

The worker service (`services/mckesson-onboard-workflow-runner`) is the other half: it loads the data, takes the row
lock, calls `evaluate`, and saves the `Decision` in one transaction.

## Layout

```
src/workflow_engine/
  snapshot/            the published snapshot
    models.py            frozen models: workflow, fields, parameters, calendars, rules, sla, facts, steps
    conditions.py        condition trees (all, any, not over facts) and fact expressions
    parse.py             parse_snapshot(raw): strict parsing, format version, hash check
    validate.py          cross-reference checks, shared with publish
    builder.py           build_snapshot(rows): what the configuration service does at publish
    canonical.py         canonical JSON and the SHA-256
    rows.py              the plain row objects the builder reads (they mirror the config tables)
  state/models.py      the state of one onboarding, as the controller sees it
  decision/models.py   the Decision the controller returns: step changes, actions to queue, actions held
  rules.py             RuleEvaluator: how the controller asks the rule engine
  controller.py        evaluate(snapshot, state, now, rules) -> Decision (steps of the onboarding scope so far)
  facts.py             evaluate_facts
  condition_eval.py    evaluate_condition
  steps.py             derive_steps: where each step stands (done, in progress, waiting) and what it waits for
  actions.py           action payloads: the params mapping (field, case, value sources), its checks, plan_actions
  staleness.py         detect_stale, choose_response
  expiry.py            check_expiry
  actions.py           plan_actions
  clock.py             plan_clock_events
  case_status.py       apply_case_status
  reminders.py         plan_reminders
  wakeup.py            compute_next_wake_up
  stuck.py             detect_stuck
  workflow_choice.py   select_workflow
tests/
  test_purity.py       no I/O imports in src
  snapshot/            snapshot tests
  controller/          controller tests
  fixtures/            snapshots and states used by the tests (data, not code)
  matrix/              the event-by-step oracle and the tests generated from it
```

The modules are empty for now: this is the structure, not the code. Design: the Schema design,
Event-driven model and Open questions tabs of `designdocs/wf/Event_Driven_Workflow_Model.html`.

## Develop

```bash
cd packages/python/mckesson-onboard-workflow-engine
poetry install
poetry run pytest -q
poetry run ruff check .
poetry run mypy src
```
