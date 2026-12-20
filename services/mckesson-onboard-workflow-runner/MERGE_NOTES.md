# Merge of origin/dev into WF_V2.3_Sree: what was decided

## Seed (`itests/db/v2/100_workflow_v2.sql`)
dev's seed (flow version 3 layout: Step 4 Documents, Step 5 team review) is the base, and
`itests/test_workflow_v2.py` is dev's version with it. Our flow v2.2 seed (per-team intake, team
review, DocuSign signing) is parked, not loaded, in `itests/db/not_loaded/100_workflow_v2_2_flow.sql`.
Not an end state: flow v2.2 must be the loaded `onboarding_v2` workflow (the user deploys to dev to
test it). A second pass ports it onto this base.

## Flow v2.2 pieces to port (where they are)
- Seed: `itests/db/not_loaded/100_workflow_v2_2_flow.sql` (steps S01-S03, S31-S32, S41-S48; version 1
  of `onboarding_v2`). dev's seed builds versions 1 and 3 with steps S01-S07.
- Dropped tests: the v2.2 Step 1-4 tests of `itests/test_workflow_v2.py` (our version is in git:
  `git show 3188e239:services/mckesson-onboard-workflow-runner/itests/test_workflow_v2.py`; the
  per-team intake, team review and DocuSign signing tests, e.g. `test_credit_signing_is_one_task_for_the_team_and_waits_for_every_document`).
  Also changed to dev's step codes for now: `configurator-service/itests/test_sla_rules_api.py` uses
  `S04` instead of `S41` (one test, `test_a_rule_is_put_on_a_step_validates_and_reads_back`, still
  fails: it asserts an event of S41 in the snapshot).
- Database: `WFV22_0001_team_roles_and_actions` (roles `external.licensing_compliance` and
  `external.accounts_payable`, the `complete_tasks` action type), re-chained after `TASK_0004`.
  Adapter op `check_signature` is in `itests/db/052_adapters.sql`, data fields in `040_data_fields.sql`
  (kept: they differ from dev's only by our additions).
- Release: nothing freezes v2.2 yet. Needs a new `WFR_000N` revision (`mckesson_db.workflow_release`,
  see `itests/db/README.md`), after `WFV22_0001`.

## How dev loads its workflow in a deployed environment
Not by the seed. The seed is a local draft. A deployed database gets `onboarding_v2` from the frozen
release revisions `WFR_0001` (v1), `WFR_0002` (v2), `WFR_0003` (deletes the retired v1),
`WFR_0004` (version 3, `migrations/releases/onboarding_v2_3/`, current). They run only when
`APPLY_WORKFLOW_RELEASES` is true (the migrate Job) and an active internal `portal.admin` exists (else
the retry Job `infra/devops/jobs/workflow-release-retry.yaml`).

## dev's v3 layout (base of this commit)
Steps S01-S07 (S04 Documents, S05 team review: credit, MDM, GPO, manufacturer declaration, technology,
customer success; S06-S07 first order). Step 2 invitation tasks are round robin over
`onboarding.specialist` with fallback `onboarding.team_lead`; the case owner is picked by
`auto_assign_owner`. Events `<function>_start` / `command_center.<function>.reported`.
`itests/db/045_document_types.sql` is dev's (it carries `owner_role`).

## Where dev's runner code now gets its data
The runner still touches only `runtime`. dev's SQL on `onboard.*` / `config.*` goes through
`app/identity.py` (user-service: contact, membership, bounced invitations, display names, roles)
and `app/config_client.py` (configurator-service: task types, calendars, case-view templates,
adapter operation policy). New routes: user-service `GET /users/invitation-bounces`,
`/users/display-names`, `/users/{uid}/membership`; configurator-service `GET /task-types`,
`/task-types/resolve`, `/case-view-templates`, `/calendars/{key}` and the admin `/case-views*`
(bff-internal's `/workflow/case-views*` call these). `step2_settings` and `task_clocks` moved to
`workflow_engine`.

## Other
- Temporal replaced the consumer/executor/scheduler loops; `run_missing_staff_tasks` (main.py,
  every 60 s) keeps the sweep that made the staff task of a dead-lettered setup row.
- Alembic: `WFV22_0001` now follows dev's head `TASK_0004`.
- Itests moved to the configurator-service: step2 settings API, task-type CRUD.

## Known not green
- configurator-service itest `test_a_rule_is_put_on_a_step_validates_and_reads_back` (needs S41).
- bff-internal unit `test_auth_flow::test_callback_with_a_different_binding_cookie_is_rejected`: auth
  code and the test are identical to origin/dev; fails here on the redirect host (environment).
- runner `tests/test_ingest_settings.py::test_the_process_says_what_is_wrong...`: subprocess lacks
  `integration_core` on PYTHONPATH in my shell (environment).

## Runner itests at the merge commit (not green: to fix in the next pass)
Run once against a throwaway database. Failing, with the likely cause:
- `test_invitation_bounce.py` (all): still call the old `cases_awaiting_invitation(user)` signature
  and read `onboard.*` rows; the runner now takes `(tenant_uids, occurred_at)` from the user-service.
- `test_case_views.py` (2): the admin routes moved to the configurator-service (`/case-views*`); the
  runner only serves `GET /cases/{id}/view`.
- `test_auto_assign_owner.py` (3), `test_adapter_failure_answer.py` (1), `test_timer_door.py` (3),
  `test_workflow_v2.py` (2: trash/move and "offers only the events the state waits for"):
  not looked at; they run against dev's seed and the re-routed senders.
- `test_temporal_*` (ERROR/FAIL): no Temporal server on this machine (`localhost:7233`).
- Not run: user-service itests for the three new routes (no tests written yet), helm template (the
  chart's guards need the pipeline's values), web suites, mypy.
