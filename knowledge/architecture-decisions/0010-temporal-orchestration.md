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
Temporal), is the *Decision* tab of `docs/public/3.Workflow Engine/Z_Workflow_Engine_Full_Design_(Reference).html`.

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

## 5. Outcome of the spike (17 December 2026)

Built and tested on the local Temporal CLI server and a local PostgreSQL (`itests/test_temporal_*.py`):

- **Gate 1 passed.** Secure VOC runs to the Sales review and the release; a case survives its worker
  being replaced mid-run with no action sent twice; the history stays under 200 events.
- **Gate 2 (partly).** A send that keeps failing is retried on the case's own rule, dead-lettered at
  its limit, the controller is told (`executor.call.failed`) and the case goes on.
- Events wake the workflow through a bridge on the existing NOTIFY, with a start-up and timer
  reconciler; scheduled events are durable timers that follow a cancel or a move.
- Phase 10 removed the inbox consumer, the action executor and the scheduler (`run_consumer`,
  `run_executor`, `run_scheduler`) and their flags. `scan_inbox`, `scan_outbox` and `deliver_due`
  stay as one-shot drivers for tests and operations. `WORKER_ENGINE=temporal` is the switch.

Also built after the spike: per-task clocks (a deadline on one task, a team-lead escalation that can
cancel the case, configurable answers and chained deadlines; the runner README has the details). Timers
use the calendars the engine already reads, so business hours work; the daily sweep was never built in
the old engine (`runtime/sweep.py` is a stub), so there was nothing to convert. The alert for overdue
and failed scheduled events moved into the bridge.

Not verified, and the reason this is not yet "done" for production: a real Temporal cluster (the
chart overlay renders and lints with Helm, but nothing was applied; Terraform and the server values
are unrun), the self-hosted or Cloud choice, and two v2 engine items (for-each and preconditions)
that wait for answers on `docs/wf-engine-v2-items-draft.md`. One test of the worker swap failed once
in a full run and could not be reproduced.

## 6. Database set-up from the pipeline (decided 17 December 2026)

The pipeline creates Temporal's role and databases (`infra/devops/scripts/temporal-db.sh`), so the deploy
identity is a Microsoft Entra administrator of the dev PostgreSQL server (`github_deploy.postgresql_admin`).
An administrator can read and change every database on the server, including `onboard`. This is accepted for
**dev only**, where the identity can only be used by runs of `refs/heads/dev`. In QA and production the role and
databases stay a one-time manual step (`TEMPORAL_DB_ADMIN` empty, `postgresql_admin` false) until a narrower
mechanism is chosen. Temporal's frontend has no TLS in dev; a NetworkPolicy (chart template `network-policies.yaml`) lets only
Temporal's own pods, the workflow runner (7233) and bff-internal (the web UI, 8080, served to staff at `/temporal`)
reach the Temporal pods. Mutual TLS is required before QA.
The list for DevOps to close before QA is in `infra/devops/docs/temporal-operations.md` ("TODO for DevOps before QA").

## 7. What a case's workflow shows in the Temporal UI (decided 18 December 2026)

Section 2 kept customer data out of Temporal: ids only. For the people who watch the Temporal UI (`/temporal`, staff
with `roles.manage` or `wf_runner.access`) that made a workflow a bare `case-<id>`, so the runner now starts each case's
workflow with search attributes and a memo naming it: the **customer's name**, the tenant code, the opportunity id,
the customer type, the workflow version and the case's status (kept up to date by the workflow). The customer's name
is the one item that breaks "ids only"; it was accepted on purpose, because the UI is behind the staff sign-in. It is
kept in workflow history for the namespace's retention (7 days) and in Temporal's own databases. Search attributes are
registered by `releases.sh temporal-deploy`; a namespace that does not know them still starts the workflow (with the
memo alone, `search_attributes_not_registered` in the runner log). Workflows that were already running keep what they
had.

