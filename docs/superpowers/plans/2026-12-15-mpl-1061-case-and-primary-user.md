# MPL-1061 Case and Primary User Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a Salesforce Secure VOC event, open one case for a new opportunity with one primary user on a fixed workflow version, with S01 as the creator of the records (the cut-over of `PROGRESS.md` item 1).

**Architecture:** Intake (one transaction) runs a new `check_start_event` action (shape check, opportunity gate), then `create_tenant` and `create_onboarding`. The five duplicate creation rows of E01 are disabled, so the existing separate S01 operations create the records. `create_user` gets a primary-user rule and a case-to-user link.

**Tech Stack:** Python 3.11, FastAPI, SQLAlchemy (raw `text` SQL), Alembic (`WFE_*` revisions), pytest (`tests/` unit, `itests/` integration), ruff, mypy.

**Spec:** `docs/superpowers/specs/2026-12-15-mpl-1061-case-and-primary-user-design.md` (v5, approved). Commit 3 of the spec (AC6-AC9) is **not** in this plan; it gets a spec addendum first.

**Deviation from the spec, to confirm:** spec 4.5 says one revision `WFE_0010`. So that each commit is green on its own, this plan uses two: `WFE_0010_cut_over_e01` (commit 1: disable the five rows) and `WFE_0011_check_start_event` (commit 2: CHECK constraint, row, positions, column).

## Global Constraints

- Paths below are relative to `services/mckesson-onboard-workflow-runner` unless they start with `packages/` or `docs/`.
- Tests: unit in `tests/` (no DB, network or service), integration in `itests/`, helpers in `testing/` (`docs/testing-standard.md`; `check:test-layout` may be absent in this worktree).
- Logging (ADR-0005): `from mckesson_logging import get_logger`; events are `snake_case` noun + past-tense verb; ids and codes only, never emails, names, Salesforce ids or payloads; no `print`.
- Existing error codes are kept: `tenant_required`, `salesforce_account_id_required`, `contact_required`, `salesforce_account_taken`, `tenant_code_taken`.
- The existing-customer rule is the **opportunity id** (`case_by_opportunity`), marked `TODO(salesforce-payload)` at the check.
- Migrations are idempotent (`DROP CONSTRAINT IF EXISTS`, guarded data steps) because the release-retry Job re-runs revisions; the pattern is `WFE_0007_case_owner_user.py`. Next free revision numbers are `WFE_0010` and `WFE_0011` (head is `WFE_0009`; re-check with `alembic heads`).
- Do not log or commit database URLs or passwords.
- Run the tests with `poetry run python -m pytest tests` (unit) and with `WORKFLOW_TEST_DATABASE_URL` set to a throwaway database whose name contains `test` for `itests` (never `mckesson_dev`).

## Review Focus

1. A contact email in different case or with spaces (`Jane@Clinic.com `) twice, or a returning contact who is already a user elsewhere: no second user, no second primary (tests in Task 8).
2. A replay of the same `dedupe_key` after an ignore, and a new key for an opportunity whose case was cancelled: both stay ignored, no case (Task 6 and 9).
3. Two concurrent starts for the same opportunity, and for two opportunities of one new account: one case each as designed, no 500 (Task 9).
4. A start event before its S01 finished receiving E02/E03: the late start-values write must not overwrite a newer value (Task 2).
5. A malformed start event (no contact, no account id, no tenant name): 422 with the existing code, and nothing stored (Task 6).

---

## Commit 1: the cut-over

### Task 1: Test helper that settles S01

**Files:**
- Create: `testing/start_settle.py`
- Test: `itests/test_start_settle.py`

**Interfaces:**
- Consumes: the `settle` helper in `itests/helpers.py` (read its signature first; it drives the controller and the sender to quiescence) and the existing `start_event(...)` builder used by `itests/test_event_api.py`.
- Produces: `async def start_and_settle(client, db, body: dict) -> dict` in `testing/start_settle.py`: POSTs the start event, runs `settle` until S01's creations have run, returns the response JSON.

- [ ] **Step 1: Write the failing test** `test_start_and_settle_creates_the_records` in `itests/test_start_settle.py`: after the call, the case has an external user for the contact, a parent account, version-1 start values, and the opportunity external ref.
- [ ] **Step 2: Run it** (`pytest itests/test_start_settle.py -v`): FAIL, module missing.
- [ ] **Step 3: Implement `start_and_settle`** in `testing/start_settle.py`, wrapping `settle` from `itests/helpers.py`; keep it a thin function (no new fixtures).
- [ ] **Step 4: Run it**: PASS (records exist because S01's operations create them; at this point intake still creates them too, the test is not yet distinguishing).
- [ ] **Step 5: Commit** `MPL-1061: test helper that settles S01 after a start event`.

### Task 2: S01 operations idempotent; start values are a baseline write

**Files:**
- Modify: `src/app/adapters/onboarding.py` (`record_start_values`), `src/app/runtime/actions/records.py` (`RecordValues` baseline mode)
- Test: `itests/test_s01_idempotent.py`

**Interfaces:**
- Produces: `RecordValuesParams.baseline: bool = False`; with `baseline=True`, a field that already has a current value is skipped (no new version). `onboard.record_start_values` passes `baseline=True`.

- [ ] **Step 1: Write failing tests** in `itests/test_s01_idempotent.py`:
  - `test_each_s01_operation_run_twice_changes_nothing_the_second_time` (user count, account count, value versions, identifier rows, external refs equal after the second run);
  - `test_start_values_do_not_overwrite_a_newer_value`: record `legal_name` v1, record a newer `legal_name` (as E02 or a Sales correction does), run `onboard.record_start_values`; the current value is still the newer one and no version was added.
- [ ] **Step 2: Run**: the second FAILS (today a different value supersedes as a new version); the first may pass.
- [ ] **Step 3: Implement** the `baseline` parameter in `RecordValues` (skip fields with a current value; count only recorded fields in `ctx.values_recorded`) and use it from `onboard.record_start_values` in `adapters/onboarding.py`.
- [ ] **Step 4: Run** the new tests and `itests/test_accounts.py`, `itests/test_identifiers.py`: PASS.
- [ ] **Step 5: Commit** `MPL-1061: S01 start values are a baseline write; S01 operations proven idempotent`.

### Task 3: `WFE_0010` disables the five E01 creation rows; seed matches

**Files:**
- Create: `packages/python/mckesson-onboard-db/migrations/versions/WFE_0010_cut_over_e01.py`
- Modify: `itests/db/056_events.sql`
- Test: `packages/python/mckesson-onboard-db/tests/test_wfe_0010_cut_over_e01.py`

**Interfaces:**
- Produces: for `salesforce.opportunity.secure_voc`: rows `record_values`, `add_external_ref`, `create_user`, `record_identifier`, `create_account` at positions 13-17, `enabled = false`; `create_tenant` (1) and `create_onboarding` (2) unchanged. The seed `056_events.sql` produces the same end state.

- [ ] **Step 1: Write failing migration tests** (pattern of the existing `test_wfe_*` tests in that package): upgrade gives the end state above; running the upgrade function twice gives the same state; downgrade restores positions 3-7 and `enabled = true`; a row edited by a person (its `updated_by` is not the system user) is left untouched and `wfe_0010_row_edited` is logged; **the seed, applied to a fresh schema, equals the migrated state**.
- [ ] **Step 2: Run** (`poetry run python -m pytest tests/test_wfe_0010_cut_over_e01.py`, `TEST_DATABASE_URL` set): FAIL.
- [ ] **Step 3: Implement the revision** (`down_revision = "WFE_0009"`), updating by `(event_definition_uid, action_type)` and system `updated_by`; edit `056_events.sql` so the five rows are inserted disabled at 13-17. Update the comment block in that file that describes E01.
- [ ] **Step 4: Run** the new tests and the whole db package tests: PASS.
- [ ] **Step 5: Commit** `MPL-1061: cut-over: the start event no longer creates the records itself (WFE_0010)`.

### Task 4: Move the existing integration tests to the settled start

**Files:**
- Modify: `itests/test_event_api.py`, `itests/test_accounts.py`, `itests/test_tenant_scope.py`, `itests/test_identifiers.py`, `itests/test_test_ui.py`, `src/app/testui/expected.py`
- Test: those files

**Interfaces:**
- Consumes: `start_and_settle` (Task 1).

- [ ] **Step 1: Run the integration suite** (`pytest itests -x -q`): record which tests now fail (those asserting records right after `POST /events`; about 56 `start_event(` call sites).
- [ ] **Step 2: Change each failing call site** that asserts a record to use `start_and_settle`; tests that only assert the 202, the case or the tenant stay as they are. In `testui/expected.py` stop deriving the expected events from the E01 `record_values` row (derive them from S01's operations).
- [ ] **Step 3: Run** `pytest itests -q`: PASS (no skips beyond the existing DB/Kafka ones).
- [ ] **Step 4: Commit** `MPL-1061: integration tests start events through S01`.

### Task 5: Atomicity and gate tests

**Files:**
- Test: `itests/test_cut_over_atomicity.py`

- [ ] **Step 1: Write the tests:**
  - `test_failure_in_each_intake_action_stores_nothing`: for `create_tenant` and `create_onboarding`, inject a failure (monkeypatch the action to raise `ApiError(409, ...)`): no tenant, no case, no inbox row for that `dedupe_key`.
  - `test_failed_creation_stops_the_case_in_s01`: make `onboard.create_account` fail for good (dead letter); settle; S02 never started, a staff task "Onboarding setup failed" exists, the user and values created by the siblings remain.
  - `test_replay_completes_s01_and_s02_starts`: remove the failure, replay; `validate_records` passes and S02 starts.
- [ ] **Step 2: Run**: the tests should PASS on the code of Tasks 1-4 (they pin existing behaviour). Any FAIL is a real bug: fix it in this task and say so in the commit.
- [ ] **Step 3: Commit** `MPL-1061: tests for intake atomicity and the S01 stop-forward gate`.

---

## Commit 2: the case and the primary user

### Task 6: `check_start_event` action and the ignored outcome

**Files:**
- Create: `src/app/runtime/actions/start_check.py`
- Modify: `packages/python/mckesson-onboard-db/src/mckesson_db/workflow_constants.py` (`EventActionType.CHECK_START_EVENT = "check_start_event"`), `src/app/runtime/actions/{__init__,base}.py`, `src/app/runtime/prerequisites.py`, `src/app/runtime/intake.py`, `src/app/repository/intake.py`, `src/app/schemas.py`, `src/app/routes/events.py`, `src/app/ingest/forwarder.py`
- Test: `tests/test_check_start_event.py`, `tests/test_ingest_forwarder.py`

**Interfaces:**
- Produces: `class CheckStartEvent(ActionExecutor)` with `action_type = EventActionType.CHECK_START_EVENT`, `params_model = NoParams`; `Context.ignored_reason: str | None = None`; `Accepted.ignored_reason: str | None = None`; `IntakeRepository.mark_inbox_ignored(inbox_uid: uuid.UUID, reason: str) -> None` (sets `status='ignored'`, `last_error=reason`, `processed_at=now()`); `EventAccepted.status: Literal["accepted","duplicate","ignored"]` and `EventAccepted.reason: str | None = None`.
- Behaviour pinned by the spec: shape checks raise the existing 422 codes; if `repo.case_by_opportunity(subject.ident)` is not `None` set `ctx.ignored_reason = "existing_customer"`; `run_prerequisites` stops at the first action that sets it; `accept_event` then marks the inbox row ignored and skips `attach_case`, `notify` and the `onboarding_started` log, and logs `event_ignored` (event_type, reason, the existing case uid, duration_ms).

- [ ] **Step 1: Write failing unit tests** in `tests/test_check_start_event.py` with a fake repo: `test_missing_contact_is_422_contact_required`, `test_missing_account_id_is_422_salesforce_account_id_required`, `test_missing_tenant_name_is_422_tenant_required`, `test_new_opportunity_passes`, `test_opportunity_with_a_case_is_ignored_existing_customer`, `test_second_opportunity_of_a_known_account_passes`, `test_run_prerequisites_stops_after_ignore`. Add to `tests/test_ingest_forwarder.py`: `test_ignored_202_is_delivered_and_logged_not_dead_lettered`.
- [ ] **Step 2: Run** (`pytest tests/test_check_start_event.py tests/test_ingest_forwarder.py -v`): FAIL.
- [ ] **Step 3: Implement** the interfaces above; register `CheckStartEvent` in `default_factory`; put `# TODO(salesforce-payload): "existing customer" is the opportunity id for now ...` at the check (explain: the payload and the account-level rule are not confirmed; see spec D1/D2). The forwarder reads `status` from the 2xx body only to log `event_ignored_by_runner`.
- [ ] **Step 4: Run** unit tests (`pytest tests -q`) and `mypy src`: PASS, clean.
- [ ] **Step 5: Commit** `MPL-1061: check_start_event action and the ignored outcome`.

### Task 7: `WFE_0011` adds the check row, the CHECK value and `primary_user_uid`

**Files:**
- Create: `packages/python/mckesson-onboard-db/migrations/versions/WFE_0011_check_start_event.py`
- Modify: `itests/db/056_events.sql`, the SQLAlchemy model of `runtime.onboarding_case` in `packages/python/mckesson-onboard-db/src/mckesson_db/` (add `primary_user_uid`)
- Test: `packages/python/mckesson-onboard-db/tests/test_wfe_0011_check_start_event.py`

**Interfaces:**
- Produces: CHECK `event_prerequisite_action_action_type_ck` includes `check_start_event`; `runtime.onboarding_case.primary_user_uid uuid NULL REFERENCES onboard."user"(uid)`; E01 rows: `check_start_event` at 1, `create_tenant` 2, `create_onboarding` 3 (approved like their siblings, moved descending to respect `(event_definition_uid, position)` uniqueness).

- [ ] **Step 1: Write failing migration tests:** upgrade end state; repeat-safe; downgrade removes the row, the column and restores positions; the migrated state equals the seed result; the two indexes the design relies on exist (`tenant_id_salesforce_account_uk`, `onboarding_case_tenant`).
- [ ] **Step 2: Run**: FAIL.
- [ ] **Step 3: Implement** the revision (`down_revision = "WFE_0010"`, pattern of `WFE_0007`) and the seed change.
- [ ] **Step 4: Run** db package tests, then `pytest itests -q`: PASS (the E01 now refuses nothing it accepted before; the row exists and the class from Task 6 is registered).
- [ ] **Step 5: Commit** `MPL-1061: WFE_0011 adds check_start_event to E01 and the case's primary user link`.

### Task 8: The primary user

**Files:**
- Modify: `src/app/runtime/actions/tenant.py` (`CreateUser`), `src/app/repository/intake.py` (`create_user`, new `primary_user_of_tenant`, `set_case_primary_user`, `case_primary_user`), `src/app/adapters/onboarding.py` (`ValidateRecords`)
- Test: `tests/test_primary_user_rule.py`, `itests/test_primary_user.py`

**Interfaces:**
- Produces: `IntakeRepository.primary_user_of_tenant(tenant_uid) -> uuid.UUID | None`; `IntakeRepository.set_case_primary_user(case_uid, user_uid) -> None`; `IntakeRepository.case_primary_user(case_uid) -> uuid.UUID | None`; `IntakeRepository.correct_user_email(user_uid, email) -> None` (updates `onboard.user.email` and `user_addon_info.okta_login`; raises `ApiError(409, "email_in_use", ...)` when another user has it). `CreateUser.execute` takes `pg_advisory_xact_lock(hashtextextended(:tenant::text, 0))` first. Rules (spec 4.4): no primary in tenant -> the contact becomes it (new user created with `is_primary = true`; an existing non-primary user is added and `validate_records` reports `primary_user_conflict`); tenant has a primary -> keep it, add the contact as a non-primary member, log `primary_user_exists`; restart with a corrected email -> `case_primary_user` found, user `pending_approval` and never invited -> `correct_user_email` and log `primary_user_corrected`; invited or signed in -> `validate_records` fails (task). Email comparison is case-insensitive and trimmed.

- [ ] **Step 1: Write failing tests.** Unit table in `tests/test_primary_user_rule.py` (fake repo): `test_no_primary_contact_becomes_primary`, `test_existing_primary_is_kept`, `test_returning_non_primary_user_is_a_conflict`, `test_restart_corrected_email_updates_pending_user`, `test_restart_with_invited_user_fails`, `test_email_compare_ignores_case_and_spaces`. Integration in `itests/test_primary_user.py`: `test_ac1_one_case_and_one_primary_user` (after `start_and_settle`: one case, exactly one primary in the tenant, `case.primary_user_uid` set), `test_restart_after_corrected_email_leaves_one_user`, `test_validate_records_requires_exactly_one_primary`.
- [ ] **Step 2: Run**: FAIL.
- [ ] **Step 3: Implement** the interfaces and rules; add `primary_user_created`, `primary_user_exists`, `primary_user_corrected` logs (ids only, with `onboarding_case_uid`); extend `ValidateRecords` to check one primary and that it equals `case.primary_user_uid`.
- [ ] **Step 4: Run** `pytest tests -q`, `pytest itests -q`, `mypy src`: PASS.
- [ ] **Step 5: Commit** `MPL-1061: one primary user per tenant; restart-safe create_user`.

### Task 9: Acceptance tests and the concurrency test

**Files:**
- Create: `itests/test_case_and_primary_user.py`, `itests/test_concurrent_start.py`
- Modify: `itests/test_ingest_kafka.py` (ignored outcome)

**Interfaces:**
- Consumes: `start_and_settle` (Task 1). `test_concurrent_start.py` gets its **own** fixture with an engine, committed data and cleanup, modelled on the module-scoped `world` in `itests/conftest.py` (the shared `db`/`client` fixtures are one connection in a savepoint and cannot test two transactions).

- [ ] **Step 1: Write the tests**, one per AC: `test_ac2_case_keeps_its_workflow_version` (publish v2, create a case, publish v3, send another event for the case; the pin is unchanged), `test_ac3_existing_customer_gets_no_case` (second event, new `dedupe_key`, same opportunity: 202 `ignored`, no second case, inbox row `ignored` with `last_error = 'existing_customer'`; a scoped caller's response never carries another tenant's case uid), `test_ac4_duplicate_event_is_ignored` (same `dedupe_key`: 200 `duplicate`; a replay of an ignored key stays ignored), `test_ac5_event_before_secure_voc_creates_no_case` (any other opportunity-subject event creates no case: 409 `onboarding_not_found` or stored unresolved). Concurrency: `test_two_starts_for_one_opportunity_make_one_case`, `test_two_opportunities_of_one_new_account_make_two_cases_one_tenant` (the loser gets 409 `salesforce_account_taken`, a retry succeeds). Kafka: an `ignored` 202 is committed, not dead-lettered.
- [ ] **Step 2: Run** (needs the DB URL and, for Kafka, `KAFKA_TEST_BOOTSTRAP`): the tests should PASS on Tasks 1-8; a FAIL is a bug to fix here.
- [ ] **Step 3: Commit** `MPL-1061: acceptance tests for AC1-AC5 and the concurrent start`.

### Task 10: Gates, docs, review

**Files:**
- Modify: `PROGRESS.md` (item 1 done, new S01 behaviour), `README.md` of the runner (E01 now: check, tenant, onboarding; the ignored outcome)

- [ ] **Step 1: Run the gates:** `poetry run ruff check .`, `poetry run ruff format --check .`, `poetry run mypy src`, `pytest tests`, `pytest itests` (DB URL), the db package tests, the Kafka e2e (`KAFKA_TEST_BOOTSTRAP=localhost:9092`). Expected: all green.
- [ ] **Step 2: Update the two docs.**
- [ ] **Step 3: Run `/review-code`** and fix blockers.
- [ ] **Step 4: Commit** `MPL-1061: docs and review fixes`. Then push and open one PR titled `MPL-1061: ...` (ticket link on the first line of the description), base = the Kafka branch until #80 merges.

## Self-review

- Spec coverage: AC1 (Task 8, 9), AC2 (9), AC3 (6, 9), AC4 (9), AC5 (9); cut-over (3, 4); atomicity (5); baseline start values (2); idempotency (2); `WFE` migration (3, 7); concurrency (9); logging (6, 8); ingest (6, 9); docs (10). Not covered, by design: AC6-AC9 (commit 3 addendum), user-service move.
- Types: `Accepted.ignored_reason`, `Context.ignored_reason`, `mark_inbox_ignored`, `EventAccepted.reason`, `case_primary_user`, `set_case_primary_user` are used with the same names in Tasks 6 and 8.
- Open to verify while building: the exact signature of `settle` in `itests/helpers.py`, the SQLAlchemy model file for `onboarding_case`, and whether the Kafka e2e test already sends an E01 that now needs `start_and_settle`.
