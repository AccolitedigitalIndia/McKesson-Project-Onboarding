# ADR-0010: Temporal as the orchestration layer of the workflow engine

- **Status:** Proposed (spike on branch `wf-engine/temporal-spike`, cut from `dev`). Nothing runs on
  Temporal yet; phase 0 only adds the groundwork.
- **Date:** 2026-12-16
- **Scope:** how the workflow runner decides *when* things run (evaluation, action sends, timers,
  retries, hold and cancel). **Out of scope:** what a workflow is (steps, facts, rules and SLAs stay
  data in the Configurator, frozen in a pinned snapshot), the rule engine, and the UI.

## 1. Context

The runner is a custom event-driven engine on PostgreSQL: an event inbox with `NOTIFY`, a row-lock
claim, a pure controller (`workflow_engine.evaluate`), an outbox with our own executor, and scheduled
events with a polling carrier. The timer carrier, the daily sweep and multi-node proof are not built.
Workflow v2 adds per-task SLA clocks, escalations and reminders, which makes them the next thing to
build. The goal is to write as little custom plumbing as possible without giving up the requirements:
workflows are data that staff change without a developer, cases stay pinned to the version they
started on, and state is relational (Command Center, tenant scoping, audit).

The comparison, with options A (custom), B (Temporal under actions and timers) and C (everything on
Temporal), is the *Decision* tab of `designdocs/wf/Event_Driven_Architecture_Deployment.html`.

## 2. Decision (proposed)

Option C, in the form the *Temporal plan* tab describes:

1. One Temporal workflow per onboarding. It loops on a wake-up signal or a timer.
2. **PostgreSQL stays the system of record**: state, `event_inbox` (dedupe and audit), the action
   table (`outbox_action`, the ledger) and `scheduled_event`. Temporal decides *when*.
3. **The controller runs inside an activity** (`evaluate_and_apply`), not in workflow code, so it can
   change while cases are running. The activity is the only writer of a Decision, in one transaction.
4. **Ids only** in workflow inputs, signals and activity arguments: no customer data in Temporal.
5. Every sender takes an idempotency key (sends are at-least-once).

The spike must pass two gates before the old runtime is deleted: a case survives a worker restart
and a controller code change, with acceptable history growth (after phase 1); and failure and replay
tests pass with no double send (after phase 4).

## 3. Consequences

- About 1,200 lines go (claim, inbox consumer, signal listener, executor loop, scheduler) with their
  tests. A workflow loop, two activities, a worker and a reconciler are added.
- A Temporal server has to be hosted, secured and operated in every environment. Availability and
  approval are open (SAD OQ-29) and are not weighed in the comparison.
- The Runner page needs rework: no inbox and outbox views, and a dev-only "Move time".
- If the spike fails a gate the fallback is option B (Temporal for actions and timers only), then A.

## 4. Settings (phase 0)

`WORKER_TEMPORAL_ENABLED` (default `false`), `TEMPORAL_ADDRESS`, `TEMPORAL_NAMESPACE`,
`TEMPORAL_TASK_QUEUE`. A local server: `compose.temporal.yaml` in the runner, or the kind manifest
`infra/k8s/local/manifests/temporal.yaml`.
