# int-test/db: insert scripts for the onboarding workflow

SQL that puts the onboarding definitions into the database: the reference data the steps use (data fields, document types,
calendars, settings, queues, adapters, notification templates, events) and the workflow itself, `onboarding_v2`, in the
`v2/` folder. The scripts are for **integration tests and local development**. Production definitions are created in the
Configurator, by an author and approved by a second person. These scripts write a **draft** version; `v2/190_publish_v2.sql`
publishes it.

There is one workflow. The 21-step Provider Solutions workflow (`provider_solutions`) and its child workflow
(`provider_site`) were removed, with their rules, facts, steps, dependencies, actions, SLA and publish scripts. Every
customer archetype starts on `onboarding_v2`.

## Run them

In file-name order, against a database that has the migrations applied (`alembic upgrade head`), then the workflow, then
its publish script:

```bash
for f in services/workflow-worker/int-test/db/*.sql; do psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f "$f"; done
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f services/workflow-worker/int-test/db/v2/100_workflow_v2.sql
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f services/workflow-worker/int-test/db/v2/190_publish_v2.sql
```

- **Safe to run again.** A data field, a customer type or a document type that already exists is updated, so editing a row
  and re-running changes the draft.
- **Author is the system user** (`ffffffff-ffff-ffff-ffff-ffffffffffff`, seeded by migration 0003), because `created_by`
  and `updated_by` are NOT NULL.
- **Drafts only, for the workflow.** Once a workflow version is approved or published a database trigger refuses any change
  to it. To change a published workflow, reset the database (or add a new version).
- `tests/integration/test_seed_scripts.py` runs them (twice) against a throwaway database and checks the result.

## The scripts

| File | Creates |
|---|---|
| `005_dev_users.sql` | a dev user who approves versions (an author cannot approve their own) |
| `015_customer_types.sql` | the **5 customer types** (the application's archetypes): `healthcare_network`, `gpo`, `independent_pharmacy`, `ltc_facility`, `other` |
| `040_data_fields.sql` | the **91 data fields**: inputs and outcomes |
| `045_document_types.sql` | the **14 document types** |
| `046_calendars.sql` | the business calendar `mckesson_business` (Mon-Fri 08:00-17:00, Eastern, 8 holidays) |
| `047_config_parameters.sql` | the **10 settings** the timers, the controller and the executor read |
| `048_reasons_and_exceptions.sql` | the **8 reason codes** (hold, cancel) and **8 exception types** |
| `050_queues.sql` | the queues (to be removed: a task is addressed by role and user type, not by a queue) |
| `052_adapters.sql` | the **adapters** (outside systems) and their operations |
| `054_notifications.sql` | the **notification templates** and **audiences** |
| `056_events.sql` | the **events** and their **prerequisite actions** (what the worker does before it passes an event on) |
| `071_onboarding_entities.sql` | the `onboard` adapter (its operations), the `onboard.*` events and facts for creating the onboarding's records |
| `v2/100_workflow_v2.sql` | the workflow `onboarding_v2`, its draft version 1, and its assignment to the five customer archetypes |
| `v2/190_publish_v2.sql` | **not part of the normal run**: approve, build the snapshot, publish and make version 1 current |

## The workflow (`v2/`)

`v2/100_workflow_v2.sql` is hand-written, not produced by a generator. Defined so far: **S01 ON SVOC** (the entities, the
three lookups in parallel, the HIN task with a 10-day reminder and a 20-day expiry, the augmentation score, the manual review
and the customer task) and **S02**, a placeholder. The placeholders and open points are listed at the top of the script
(`TODO(score)`, `TODO(hin-expiry)`, `TODO(roles)`, `TODO(customer-details)`). The design that replaces them is
`designdocs/wf/WF_V2.html`. `tests/integration/test_workflow_v2.py` runs it end to end.

## Publishing

`v2/190_publish_v2.sql` is in its own folder because a published version cannot change: after it runs, re-running the draft
script is refused. It approves the version (by the dev approver), builds `definition_snapshot` with its SHA-256, sets it
published, and makes it the workflow's current version. The snapshot is built in SQL as a test fixture; in the real system the
configuration service builds it.
