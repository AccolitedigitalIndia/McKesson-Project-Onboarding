# Workflow runner: progress (parked 2026-12-03)

Branch `wf-engine/impl`. Last commit `8c8c543 till the demo`. This file says where the work stands, what was decided and why, how to run
and reset it, and what is left. The design lives in `designdocs/wf/`; the detail of each part is in `README.md` and `itests/db/README.md`.

## Update 2026-12-19: the runner touches only `runtime`

- No `onboard.*` table (user-service API, `app/identity.py`) and no `config.*` table: the definition and the catalogues come from `mckesson-onboard-configurator-service` through `app/config_client.py` (caches: published snapshot for good, catalogues 60 s with ETag, current version never). `information_schema` is gone too.
- The `/configurator` routes, `repository/configurator.py` and `sla_rules.py` moved to the configurator-service; the runner serves the console APIs (`/cases`, `/inbox`, ...) and the staff and event routes only.
- Needs running: user-service (8003) and configurator-service (8010); env `USER_SERVICE_URL/TOKEN`, `CONFIGURATOR_SERVICE_URL/TOKEN`.
- Guards: `tests/test_no_onboard_access.py`, `tests/test_no_config_access.py`; stand-ins `testing/fake_user_service.py`, `testing/fake_configurator_service.py`.

## State in one look

| | |
|---|---|
| Committed | Everything in `8c8c543`: the engine change, the S01 chain, S21, the descriptions, the seeds, the tests. |
| **Not committed** | the old Runner page work below (the page is gone: the console is now in web-internal) and three design pages in `designdocs/wf/` (`Child_Workflows_Design.html`, `Runner_Gap_Audit.html`, `SLA_Timers_Proposal.html`). |
| Tests (all green) | worker **632** (unit 291, integration 341), schema/migrations **544**, engine **114**. `ruff` and `mypy` clean. The integration tests need a throwaway database (see "Run it"). |
| Dev runner | Reset and running on port 8004 against `mckesson_dev`: adapters `manual`, rules `mock`, no onboardings, both workflows published. |

## What was built

**1. The engine can wait for events (`on_event`).** A step action may fire when a condition becomes true while its step runs
(`fires_when = 'on_event'`, condition in `params.when`, the format of a dependency). Planned on every evaluation, queued once (same
idempotency key). The parser refuses an `on_event` action with no `when`, and any other action with one. (`workflow_engine/actions.py`,
`controller.py`, `snapshot/parse.py`; schema check and `ActionTrigger`.)

**2. S01 creates the onboarding's records, then checks them.** The tenant and the onboarding record are still made at intake (a step needs
an onboarding, an onboarding needs a tenant). Everything else is an action of S01, each calling an `onboard.*` operation
(`adapters/onboarding.py`) that raises its own event:

`create_user` → `create_account` → `record_start_values` → `record_start_identifiers` (all wait for the onboarding) → `add_external_ref`
(waits for the accounts) → `init_wf` (waits for all five) → `start_wf` → **`validate_records` (last)**.

The operations are real (they write the records through the same classes the start event uses) and are registered in every adapter mode.
Behind an `OnboardServiceClient` interface, so each can later call its own microservice (`TODO(service)`).

- **S01 is done, and S02 starts, only when the validation passes.** The check reads the records (contact user, parent account, each site's
  Salesforce id, legal name, address, contact email, NPI) and writes nothing.
- **A failed validation** fails for good with problem codes only (never values) and gives staff the task **"The onboarding details need
  correcting"** (`onboarding_specialist`). Correct the details (send the corrected request again), complete the task, and S01 runs again
  (`restart_step`: bumps S01's `run_no`; the `onboard.*` events of the earlier run stop counting).
- **Any other S01 action that dead-letters** also makes a staff task ("Onboarding setup failed: <operation>"), closed by a successful replay.
- **The child workflow has its own plain S01** (no actions, done when its record exists), because a child has no start request.

**3. S21 is "Contact approval & Invitation".** Done when the contact is approved AND `okta.invitation.sent` has arrived. The invitation
(`invite_user`, a mock sender) fires when the contact is approved. In `manual` mode it raises a yellow task; completing it raises the event.
In the other modes the mock raises it as it "sends". The invitation service will raise it once connected (`TODO(invitation)`).

**4. Step descriptions** (the Configurator tab) corrected and completed in one seed, `071_step_descriptions.sql`, and guarded by a test:
every step has all four parts, and a step with a mock or stand-in says so.

**5. The Workflow Test Console (WFC)** is no longer a page of this service: it is `web-internal` at `/internal/admin/console`, reached
through `bff-internal` at `/wfr/**`. This service serves its API (`app/console/`, switch `WORKER_CONSOLE_API`). Mocks stay listed in `app/mocks.py`.

## Decisions worth remembering

| Decision | Why |
|---|---|
| Intake keeps `create_tenant` and `create_onboarding` | The schema forces it: every runtime row has an `onboarding_case_uid` and a tenant, and a step instance needs the case. |
| Validation is the **last** action of S01 | Your call (final). It checks the records, so invalid details can be corrected and S01 restarted. Cost: invalid records already exist when it fails. |
| Restart bumps `run_no` on the one instance | A unique index allows one step instance per scope, so a "new run" cannot be a new row (found by the integration test). |
| Entity operations are real in every mode, `off` too | They write our own records; S01 cannot finish without them. `off` now means "no outside systems". |
| A new adapter operation is a mock until marked real | `AdapterOperation.mock` defaults to true, so nothing real-looking is silently unmarked. |
| Mocks are classified in code (`app/mocks.py`), not in the definition | "Not real yet" is a property of the implementation; it goes away when the sender or adapter becomes real. A test checks the stand-in task titles still exist in the seed. |
| Events a task raises are not fired by hand (page only) | The task and the event cannot then disagree. `POST /events` is unchanged. |

## Run it

Never put the database URL (it has a password) in a file. Set it in the shell.

```
cd services/mckesson-onboard-workflow-runner
$env:DATABASE_URL = 'postgresql://<user>:<password>@localhost:5432/mckesson_dev'
.\scripts\dev-stop.ps1        # a just-stopped worker can hold port 8004 for a few seconds: wait, then start
.\scripts\dev-start.ps1       # port 8004; console: web-internal /internal/admin/console
```

**Reset `mckesson_dev`** (a published version is frozen, so any seed change needs it): stop the runner; `poetry run python -m alembic -c
..\..\packages\python\db\alembic.ini downgrade 0011`; remove the worker's customers (the `OPP_` tenants and their pending users,
`dev-tools/wipe_dev.py` in the memory folder); `... upgrade head`; apply `itests/db/*.sql` then `publish/090_publish.sql` (`dev-tools/seed_publish.py`);
start the runner. **It deletes every onboarding in that database.**

**Tests:** unit tests need nothing: `poetry run python -m pytest tests`. Integration and schema tests need an empty throwaway database
whose name contains `test` (never `mckesson_dev`): create it, set `TEST_DATABASE_URL`, run `poetry run python -m pytest tests`, drop it.
The engine: `cd packages/python/mckesson-onboard-workflow-engine; poetry run python -m pytest tests`. The schema: `packages/python/mckesson-onboard-db`.

## Left to do

1. **The cut-over.** The start event still creates the records itself (`056_events.sql`: `record_values`, `add_external_ref`, `create_user`,
   `record_identifier`, `create_account`), so S01's actions currently find them already made. Remove those rows and S01 is the real creator.
   Then a bad request (no contact, a taken Salesforce id) fails in S01 as a task, not as a 422 at intake. Many tests assume the records exist
   at intake and will need the S01 chain run first.
2. **Update the design page** `Event_Driven_Workflow_Model.html`: S01's eight actions, the `onboard.*` events, the restart, S21's new name and
   done condition, the child's plain S01. It is the master copy (the generators in `workflow-engine-arch/_generators` are out of date).
3. **Child workflows, stages 2 to 5** (stage 1, the database, is done): `onboarding.child.requested` and `create_child_onboarding`, the
   controller reading `when_satisfied`, inheritance, S22 and the `children_ended` wait, cancel and hold following, a site added later.
4. **S21 and S05.** S21 starts on the contact's email, not on S01's `create_user` having run; add a dependency on `onboarding_user_created` if
   you want it formal. S05 starts when the contact is approved, not when the invitation has been sent.
5. **More yellow tasks.** The credit application, the credit package and the notices are mock senders with no task. Stand-in tasks are not
   highlighted in the Open tasks list (only in the Action Register).
6. **An exception type** for a dead-lettered S01 action (today only the task alerts staff).
7. **A restart leaves records behind**: a corrected contact email makes a second user and keeps the first. Clean-up is not written.
8. **A hard guard** at `POST /events` for `okta.invitation.sent` before the approval (today only the page hides it).
9. **Microservices.** `onboard.*` operations and the invitation: swap the in-process client for HTTP clients (`TODO(service)`, `TODO(invitation)`).
10. **Still open from before:** timers and SLA wake-up (`SLA_Timers_Proposal.html`, a proposal only), the onboarding status (complete or
    cancelled), the real MDM requests, the real sources for the lookups and checks, the method name `make` (a code identifier, left as is).

## Things learned the hard way

- The runner serves `index.html` fresh; a change to Python code needs a restart; a change to a seed needs a reset.
- In one transaction every `received_at` is equal. The restart scoping orders events by it, so a test that restarts S01 must age the earlier
  events first (`test_s01_chain.py` does).
- `event_inbox.onboarding_case_uid` is nullable, but nothing else in `runtime` is: that is what pins the tenant and case before S01.
- Do not create and delete test onboardings in the live runner: the page selects the newest one, and a deleted task answers 404.
- The seed splitter skips `--` comments before it looks at quotes, so apostrophes in comments are safe.
- Windows: a stopped worker's closing socket keeps port 8004 busy for up to a minute; the start script then refuses. Wait for the port to clear.

## Where things are

- AC8: an owner who loses access (disabled, no role, or no longer a member of the case's tenant, as the user-service staff check says) loses their open cases on each inbox-bridge pass (`temporal/bridge.py`): `runtime/owner_release.py`, `IntakeRepository.release_unqualified_owners`, tests `itests/test_owner_release.py`, `tests/test_owner_release.py`.
- Engine `packages/python/mckesson-onboard-workflow-engine`; schema `packages/python/mckesson-onboard-db` (migrations `WFE_0001`, the workflow schema, and `WFE_0002`, the case's owning tenant; the `WFE_` prefix keeps them from colliding with other branches, as `MTIS_` does; they follow `MTIS_0001`); worker `services/mckesson-onboard-workflow-runner`.
- New this stretch: `adapters/onboarding.py`, `mocks.py`, `runtime/actions/restart.py`, seeds `071_onboarding_entities.sql`,
  `071_s21_contact_invitation.sql`, `071_step_descriptions.sql`, tests `test_s01_chain.py`, (removed V1 child-workflow tests), `test_step_descriptions.py`,
  `test_setup_failure_task.py`, `unit/test_mocks.py`, `unit/test_onboarding_operations.py`.
- Design pages: `designdocs/wf/` (`Event_Driven_Workflow_Model.html`, `Child_Workflows_Design.html`, `SLA_Timers_Proposal.html`, `Runner_Gap_Audit.html`).
