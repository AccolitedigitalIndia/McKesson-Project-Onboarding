# itests/db: insert scripts for the onboarding workflow

SQL that puts the onboarding definitions into the database: the reference data the steps use (data fields, document types,
calendars, settings, queues, adapters, notification templates, events) and the workflow itself, `onboarding_v2`, in the
`v2/` folder. These are the **drafts** developers build and test with (integration tests, local development, the runner UI).
They write a **draft** version; `v2/190_publish_v2.sql` publishes it locally. A version that goes to QA and production is frozen from
them into an Alembic release (next section).

There is one workflow. The 21-step Provider Solutions workflow (`provider_solutions`) and its child workflow
(`provider_site`) were removed, with their rules, facts, steps, dependencies, actions, SLA and publish scripts. Every
customer archetype starts on `onboarding_v2`.

## Releasing a version of the workflow (Alembic)

A version of the workflow reaches QA and production as a **migration**, not by running these scripts by hand. These
scripts stay the **drafts**: build and test the next version here (the runner UI, Claude), then freeze it:

```bash
cd packages/python/mckesson-onboard-db
poetry run python -m mckesson_db.workflow_release --workflow onboarding_v2 --version 7 --name onboarding_v2_7 \
    [--replaces 6] --note "Sprint 14"
```

`100_workflow_v2.sql` must already build the version you release (`version_no = 7`). The command writes a frozen folder
(`migrations/releases/onboarding_v2_7/`) and the revision `WFR_000n` that loads it. Review both, run the db package tests, commit them
together. A frozen folder and an applied revision are never edited.

| Case | Flag | What the release does |
|---|---|---|
| QA found a problem, same sprint | `--replaces 5` | Publishes the new version and makes it current; **retires** version 5. A published version cannot be edited (the database refuses it), so the old snapshot stays as a retired row. |
| A new sprint | none | Publishes the new version and makes it current; the older versions **stay published**. |

Cases keep the version they started on in both. Flow v2.1 is `WFR_0001_release_onboarding_v2_1`.

Releases so far: `WFR_0001` (version 1, flow v2.1), `WFR_0002` (version 2), `WFR_0003` (deletes version 1), `WFR_0004` (version 3,
flow v2.1 Steps 4-7) and `WFR_0005` (**version 4, flow v2.2**: per-team intake, team review with mock DocuSign signing,
steps S01-S03, S31-S32, S41-S48, then S05 order block and S06 first order; replaces version 3; chains after `WFV22_0001`),
`WFR_0006` (version 5: Sales review lookups, contact email check before release, case owner through the services; replaces version 4) and `WFR_0007` (**version 6, flow v2.3 of the playback
page**: the shell account request goes out as a Salesforce call with the invitation, no approvals in Step 3 (the team intake is complete
when its validations pass), MDM no longer waits for GPO, the signing tasks go to each signer persona with the optional personal guarantee
instead of the ACH form, Technology and Customer Success get a send instead of a task; replaces version 5; chains after `OPPEDIT_0001`)
and `WFR_0008` (**version 7, flow v2.4**: a Credit decline offers Cancel and Pause (Continue only when `credit_decline_override_enabled` is on), GPO
enrollment waits for the HIN and the classified intake, Technology and Customer Success start after Credit with a read-only task, no test order, first
order or hand-over, and the GPO specialist closes the case with `command_center.onboarding.closed`; replaces version 6; chains after `VIEW_0001`).
The seed in `v2/` builds version 7. The product decisions of the dev merge (v2.2 replaces dev's S04 Documents and S05 team review) are
in the PR description; versions 1 to 6 are frozen releases. The playback page numbers the flow (v2.4), the database numbers the release
(7): `.claude/skills/sree_release_wf` maps one to the other.

**Deleting the version a release replaced.** `--replaces K` only retires version K: its row and snapshot stay. `WFR_0003`
(`delete_previous_workflow_version`) goes one step further for `onboarding_v2` version 1 (the one `WFR_0002` retired): it deletes
the version and everything it owns (steps, actions, dependencies, facts, milestones, pinned rules and SLA targets). It deletes only
when `APPLY_WORKFLOW_RELEASES` is true, the version is **retired**, **no onboarding runs it** and it is not the current version;
otherwise it logs `workflow_version_delete_skipped reason=...` and changes nothing. A database whose cases still run version 1
keeps it retired. Copy the revision for a later version (change `_VERSION_NO`); the guard triggers are switched off inside its
transaction only. The downgrade does nothing.

Rules of a release:

- **Reference data is insert-only.** Every `ON CONFLICT ... DO UPDATE` of these scripts becomes `DO NOTHING` in the frozen copy, so a
  release never overwrites a row someone changed in QA or production. A row that has to change is an explicit statement in a
  revision of its own.
- **Reference data is only changed where the release owns it.** Besides inserts, a release may run `UPDATE`/`DELETE`, but only when the
  statement is limited to the draft version the release builds (`version_no = N`) or to rows nobody edited since the seed
  (`updated_by` is the system user). The generator lists each one in the revision's docstring and **refuses** any other
  (`--allow-updates` overrides, and the docstring then says "NOT limited"). It also refuses `$$` quoting and `/* */` comments, which the
  statement splitter of the revision cannot read.
- **Approver:** an **existing admin** approves the version: the earliest active internal user who holds the `portal.admin` role. A release creates no user.
  With nobody holding the role the release is **skipped, not failed** (a failure would roll back the whole upgrade, the password-login
  revisions included, and stop every deploy): it logs `workflow_release_skipped ... reason=no_approver retry_from=<revision>`, records
  itself, and `run-job.sh` shows a warning on the deploy run. Nothing is published until you retry (below). **First deploy of a dev or QA database:** the release runs after the password-login revisions (`RULE_0001` → `PWLOGIN_0001` → `PWLOGIN_0002` → `WFR_0001`), and `PWLOGIN_0002` creates the first administrator (its `USERS` list), so one upgrade creates the administrator and publishes the release. If that list is ever empty, or the release was skipped for another reason, create an administrator with `python -m session_login.import_cli users.csv` and run **`infra/devops/jobs/workflow-release-retry.yaml`** (it moves the pointer back to `retry_from` and upgrades again). The dev users
  (`005`, `006` here) are not part of a release.
- **The system user is restored if it is missing.** Every row a release writes names the system user (`ffffffff-…`, "Workflow engine", made by migration 0003) as its author, and the audit foreign keys need it to exist. A database that lost it (dev did) would fail the first insert and roll the whole upgrade back, so the revision puts it back as 0003 and MTIS_0001 made it (disabled, internal, member of the McKesson and Provider Solutions tenants) and logs `system_user_restored`. Nothing is written when it exists.
- **It runs only where `APPLY_WORKFLOW_RELEASES` is true.** Both migrate paths set it: the standalone Job (`infra/devops/jobs/db-migrate.yaml`, used by
  the dev and QA pipelines; production goes through the hook) and the chart's hook Job (`migration.applyWorkflowReleases`, default true, false in `values-prod.yaml`). A laptop, a test database and CI do not,
  and the revision logs `workflow_release_skipped`. Alembic still records it as applied: to load it later, use `infra/devops/jobs/workflow-release-retry.yaml`
  (`alembic stamp <the revision before>`, then `upgrade head`, with the flag; no downgrade runs). On a laptop the same works by hand.
- **A database that already ran an earlier arrangement of these revisions** (WFR_0001 before the password-login revisions, commit `73caab7`): the
  chain was re-ordered, so `alembic stamp RULE_0001` first, then upgrade (the password-login revisions are idempotent). The dev database was read at `RULE_0001`; QA was not checked.
- It skips a version that is already published or retired. The downgrade does nothing (a published version cannot be withdrawn).
- The snapshot is built by the SQL of `v2/190_publish_v2.sql`, written as a fixture; moving it to the configuration service is open.

The `workflow-seed` Job remains for a database that is not migrated this way.

## Run them

In file-name order, against a database that has the migrations applied (`alembic upgrade head`), then the workflow, then
its publish script:

```bash
for f in services/mckesson-onboard-workflow-runner/db/*.sql; do psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f "$f"; done
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f services/mckesson-onboard-workflow-runner/db/v2/100_workflow_v2.sql
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f services/mckesson-onboard-workflow-runner/db/v2/190_publish_v2.sql
```

- **Safe to run again.** A data field, a customer type or a document type that already exists is updated, so editing a row
  and re-running changes the draft.
- **Author is the system user** (`ffffffff-ffff-ffff-ffff-ffffffffffff`, seeded by migration 0003), because `created_by`
  and `updated_by` are NOT NULL.
- **Drafts only, for the workflow.** Once a workflow version is approved or published a database trigger refuses any change
  to it. To change a published workflow, reset the database (or add a new version).
- `itests/test_seed_scripts.py` runs them (twice) against a throwaway database and checks the result.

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
| `v2/100_workflow_v2.sql` | the workflow `onboarding_v2`, its draft version 7, and its assignment to the five customer archetypes |
| `v2/190_publish_v2.sql` | **not part of the normal run**: approve, build the snapshot, publish and make version 7 current |

## The workflow (`v2/`)

`v2/100_workflow_v2.sql` is hand-written, not produced by a generator. Defined so far: **S01 ON SVOC** (the entities, the
three lookups in parallel, the HIN task with a 10-day reminder and a 20-day expiry, the augmentation score, the manual review
and the customer task) and **S02**, a placeholder. The placeholders and open points are listed at the top of the script
(`TODO(score)`, `TODO(hin-expiry)`, `TODO(roles)`, `TODO(customer-details)`). The design that replaces them is
`designdocs/wf/WF_V2.html`. `itests/test_workflow_v2.py` runs it end to end.

## Publishing

`v2/190_publish_v2.sql` is in its own folder because a published version cannot change: after it runs, re-running the draft
script is refused. It approves the version (by the dev approver), builds `definition_snapshot` with its SHA-256, sets it
published, and makes it the workflow's current version. The snapshot is built in SQL as a test fixture; in the real system the
configuration service builds it.
