# MPL-1061: Step 1 workflow, from the Secure VOC event to the Sales review task

Status: DRAFT v5 for approval (v1 was reviewed against the code; changes in section 11).
Date: 2026-12-15. Ticket: MPL-1061 (parent MPL-1241, feature MPL-345).
Branch: `feature/MPL-1061-case-and-primary-user`, stacked on `worktree-mulesoft-kafka-intake` (PR #80).
Service: `services/mckesson-onboard-workflow-runner` (the runner) and `packages/python/mckesson-onboard-db`.

Tickets are reference, not the source of truth. The source of truth is the workflow-v2 flow
(`designdocs/wf/WF_V2_Flow.html`, Step 1) and the runner's code and seeds on this branch. Where they
disagree this document says so and asks for a decision (section 9).

## 1. Intent

When Salesforce says an opportunity reached Secure VOC, OnBoard opens **one case** for a **new
customer**, with **one primary user**, on a **fixed workflow version**. It does nothing for a
customer that already has a case, for a repeat of the same opportunity, or for an opportunity that is
not at Secure VOC. The held case, the lookups and the Sales review task all hang off this case, so an
error here (two users, a second case, a case for an existing customer) is inherited by every later
ticket.

## 2. What exists today (verified on this branch)

- `POST /events` -> `accept_event` (`runtime/intake.py`): in one transaction it stores the event
  (unique `dedupe_key`), runs the **prerequisite actions** of the event type, attaches the case and
  notifies the controller.
- The actions are rows of `config.event_prerequisite_action` (global, not per workflow version; unique
  on `(event_definition_uid, position)`). The kinds are a closed list (`EventActionType`, a CHECK
  constraint, `ActionFactory`). E01 (`salesforce.opportunity.secure_voc`) has 7 rows: `create_tenant`,
  `create_onboarding`, `record_values`, `add_external_ref`, `create_user` (`is_primary: true`,
  `pending_approval`), `record_identifier`, `create_account`.
- S01 then runs the same operations again (`adapters/onboarding.py`: `create_user`, `create_account`,
  `record_start_values`, `record_start_identifiers` all wait only on `onboarding_exists`;
  `add_external_ref` waits on the accounts; `init_wf` waits on all five facts; then `start_wf`,
  `validate_records`). They use the same executor classes and find the records already made.
  `PROGRESS.md` calls removing the intake rows "the cut-over".
- `create_case` pins `workflow_version_uid` from `current_version_uid(customer_type)` (published
  versions only), and is idempotent per opportunity.
- `event_inbox.status` allows `'ignored'`, and the consumer only claims `status = 'new'`
  (`runtime/claim.py`, `runtime/inbox.py`).
- `CreateUser` finds an existing external user by **email**; a changed email on a restart makes a
  second user (`PROGRESS.md` item 7). There is no link from a case to its contact user, only
  `onboard.user_tenant`.

| Ticket AC | Today |
|---|---|
| AC1 one case, one primary user | Case: yes. User: one per **email**; nothing stops a second primary in a tenant, and a restart after a corrected email leaves two. |
| AC2 fixed version | Done (pinned at creation). Needs a test. |
| AC3 existing customer gets no case | Not implemented. For now (D1) "existing" means **the opportunity id already has a case**; the account-level rule is deferred until the Salesforce payload is confirmed. |
| AC4 duplicate event ignored | Done (dedupe key, 200). Needs a test through ingest. |
| AC5 not yet Secure VOC gets no case | Structural only (only E01 has `create_tenant`). Not asserted by a test. |

## 3. Scope

**One branch, one pull request** for MPL-1061 (AC1-AC9), titled `MPL-1061: ...`, with three commits,
each green on its own so a reviewer can step through them. The PR is stacked on #80 and retargeted to
`dev` once #80 merges.

| Commit | ACs | Content | Designed here |
|---|---|---|---|
| 1 Cut-over | none (enabler) | S01 creates the records; `WFE_0010`; test helper and the ~56 integration-test call sites | Yes (4.5, 6, 8) |
| 2 Case and primary user | AC1-AC5 | `check_start_event` (shape + new-customer gate), one primary user, restart-safe `create_user` | Yes (4.2-4.4) |
| 3 Held case | AC6-AC9 | Required fields from a setting, one Sales task naming every missing field, correct or override with a mandatory reason | **No.** It gets an addendum to this document, approved before commit 3 is built. |

AC10-AC13 (lookup fan-out, HIN request, review task content, stop-and-resume) are not in this PR:
they depend on MPL-1064 and MPL-1066, which have their own tickets and PRs.

Non-goals of this PR: lookups, review task, release, settings API (MPL-1081/1082), moving user
creation into user-service (5.4), Salesforce write-backs.

Anti-goals: two cases for one opportunity; a user without a case; a contact silently dropped or
duplicated by a restart; records that are visible half-made to the next step (see "Atomicity" below).

**The cut-over is what `PROGRESS.md` (item 1) says, nothing more:** remove the five duplicate creation
rows from the start event so the **existing, separate** S01 operations are the real creators:
`create_user`, `create_account`, `record_start_values`, `record_start_identifiers`, `add_external_ref`,
then `init_wf`, `start_wf`, and `validate_records` last. There is no combined operation and no new
workflow version. The operations are in-process database writes behind `OnboardServiceClient`; swapping
that client for HTTP clients of the microservices is a **later, separate ticket** (`TODO(service)`) and
changes none of the operations or their events.

**Atomicity: what "abort the rest" means.** A set of separate (and later remote) calls cannot be
rolled back as one unit, so this design does not pretend to.

| Group | Mechanism | Result when one operation fails |
|---|---|---|
| Intake: gate, `create_tenant`, `create_onboarding`, the inbox row | One database transaction in `accept_event` (as today) | Nothing is stored: no tenant, no case, no inbox row. The sender gets the error; the Kafka ingest dead-letters a 4xx and retries a 5xx. A test injects a failure at each action and asserts the tables are unchanged. |
| S01: the five creations, then `init_wf`, `start_wf`, `validate_records` | Separate, idempotent operations; each later one waits on the facts the earlier ones raise | **Nothing proceeds.** `init_wf` waits for all five creations and `validate_records`/S02 wait for `init_wf`, so a creation that failed for good stops the case in S01. Staff get the existing "Onboarding setup failed: <operation>" task and the case is held. Siblings that already succeeded stay (they are valid, nothing is deleted); a replay or restart completes the set. |

Consequences, accepted: between intake and the end of S01 a case can exist without its user or
accounts (nothing reads it as ready, and a stalled case is caught by the stuck-case task of
MPL-1064); a failure in S01 is a staff task, not a 4xx at intake (D5).

**What keeps it stable (also when the operations later become HTTP calls):** every operation is
idempotent (run twice, same result); `create_user` is restart-safe (4.4); start values are a baseline
write (4.5); each operation is keyed by case and operation so a retried remote call is safe; and a test
proves S02 never starts unless `validate_records` passed.

## 4. Design (commits 1 and 2)

### 4.1 Flow after the change

```
POST /events (E01)
 -> accept_event  (one transaction)
     1 insert inbox (dedupe)           duplicate -> 200, nothing else
     2 prerequisites (data rows):
         1 check_start_event   NEW     shape + new-customer gate
         2 create_tenant               (unchanged)
         3 create_onboarding           (unchanged; pins workflow version)
     3 attach case, notify  -> 202 accepted     |  202 ignored (inbox row status 'ignored')
S01 (after intake; restartable; order is by facts)
     create_user | create_account | record_start_values | record_start_identifiers
       -> add_external_ref -> init_wf -> start_wf -> validate_records (last)
```

The opportunity -> case lookup used by later events (`case_by_opportunity`) does not depend on the
external ref, so E02/E03 find the case from intake on. Only a lookup by `external_ref` (a different
subject kind) waits for S01's `add_external_ref`.

### 4.2 New prerequisite action: `check_start_event`

A new `EventActionType` and class `runtime/actions/start_check.py`, registered in `default_factory`.
In this order:

1. **Shape (422).** `tenant.name`, `tenant.salesforce_account_id`, `contact.email` and the customer
   type are present. Codes are the existing ones (`tenant_required`, `salesforce_account_id_required`,
   `contact_required`), so a malformed event stays a synchronous 422.
2. **Existing customer -> ignored (AC3).** For now, **the opportunity id is the unique key**: if
   `case_by_opportunity(subject.ident)` finds a case, the event is for an opportunity OnBoard already
   has a case for (a repeat with a different `dedupe_key`, or a re-send) and no case is made. The inbox
   row is kept with `status = 'ignored'` and `last_error = 'existing_customer'` (a code), and
   `POST /events` answers **202** `{status: "ignored", reason: "existing_customer",
   onboarding_case_uid: null}`.

   `TODO(salesforce-payload)` goes at this check in the code: this is a stand-in. We do not know the
   exact payload Salesforce will send, and whether it says an account is already a customer (a flag,
   an SAP account number) or whether customers set up before OnBoard are in scope. Salesforce and SAP
   know that business fact; OnBoard only knows what it has onboarded. When it is confirmed the rule
   moves to the account (and honours the sender's signal first) in this one function. Until then a
   second opportunity of an account that already has a case **does** get its own case, as
   `CreateTenant` already does for a returning customer (4.3).

Mechanics: the action sets `ctx.ignored_reason`; `run_prerequisites` stops; `accept_event` marks the
inbox row ignored (`IntakeRepository.mark_inbox_ignored`), skips `attach_case` and `notify`, and
returns `Accepted(ignored_reason=...)`. An ignore is an outcome, not an exception.

No new query is needed: `case_by_opportunity` exists and is keyed by the unique `opportunity_id`.

Limitation, stated: a later replay of the **same dedupe key** of an ignored event stays ignored, and
so does a new key for an opportunity whose case was cancelled (the case still exists). Reopening a
cancelled opportunity is not in scope.

### 4.3 CreateTenant: unchanged

The code stays as it is. It finds the tenant of a known Salesforce account (a returning customer) and
the new opportunity becomes another onboarding in that tenant: one tenant per customer.
`salesforce_account_taken` and `tenant_code_taken` are unchanged.

### 4.4 The primary user (AC1)

Rule: **a tenant has exactly one primary user, chosen by its first onboarding.**

- New column `runtime.onboarding_case.primary_user_uid` (nullable FK to `onboard."user"`), set by
  S01's `create_user`. It is the link a restart needs: the user this onboarding made or adopted.
- `create_user` runs under `pg_advisory_xact_lock(hashtextextended(tenant_uid::text, 0))` (the tenant row
  may not be lockable and `FOR UPDATE` would block the FK inserts of `user_tenant`).
- **No primary yet in the tenant:** the contact becomes it. A new user is created with
  `is_primary = true`. An existing user (a returning contact of another customer) is added to the
  tenant; `is_primary` is per user (ADR-0008) and is never rewritten, so if that user is not primary
  `validate_records` fails with `primary_user_conflict` and staff decide (a task, no silent result).
- **The tenant already has a primary** (a second opportunity of the same account): the existing
  primary is kept, the new contact is added to the tenant as a non-primary member, and
  `primary_user_exists` is logged. This is D3.
- **Restart with a corrected email:** `create_user` finds `case.primary_user_uid`. If that user is
  `pending_approval` and has never been invited, its email and `user_addon_info.okta_login` are
  corrected in place (and a new email that belongs to another user is a `email_in_use` failure for
  staff). If it was invited or signed in, `validate_records` fails with a task; nothing is duplicated.
- The user stays `pending_approval` and is not invited; the invitation is Step 2.
- There is no database uniqueness rule for primaries (ADR-0008). The guarantee is the lock plus the
  rule above, proved by a real two-transaction test (section 8).

`validate_records` (`ValidateRecords` in `adapters/onboarding.py`) is extended: it checks that the
tenant has exactly one primary and that it is `case.primary_user_uid`.

### 4.5 The cut-over mechanics (one revision, `WFE_0010_check_start_event`)

`config.event_prerequisite_action` is global and not tied to a workflow version, and a workflow
**release** (`WFR_*`) is insert-only and skipped where `APPLY_WORKFLOW_RELEASES` is false (production
chart, CI). So a release cannot change E01's rows; they change in an ordinary schema + data revision,
which runs everywhere. S01's definition is **not** changed by this PR:

1. Widen the CHECK `event_prerequisite_action_action_type_ck` with `check_start_event` (pattern of
   `WFE_0007`; `DROP CONSTRAINT IF EXISTS`, so it can be repeated by the release-retry Job).
2. Add `runtime.onboarding_case.primary_user_uid`.
3. Data, guarded and repeatable, for E01 only: move rows 3-7 (`record_values`, `add_external_ref`,
   `create_user`, `record_identifier`, `create_account`) to positions 13-17 and set `enabled = false`
   (they are disabled, not deleted, so the kill switch works); move `create_onboarding` to 3 and
   `create_tenant` to 2 (descending, to respect the `(event, position)` unique key); insert
   `check_start_event` at 1, approved like its siblings. Rows are matched by type and untouched by
   anyone since the seed; if a row was edited the step logs `wfe_0010_row_edited` and leaves it.
4. `itests/db/056_events.sql` (the dev seed) produces the **same end state**, and a migration test
   compares the seed result with the migrated result.
5. Downgrade deletes the new rows and the column and restores positions and `enabled`; it cannot
   restore a state edited in between, and says so.

Cases already created keep their version and their records. S01 of an in-flight case finds its
records (the actions are idempotent), so no data migration and no new workflow version are needed.

Rollback without a deploy: re-enable rows 13-17 and disable `check_start_event` (both are the
`enabled` flag), which restores the old behaviour of E01 for new events.

`record_start_values` becomes a **baseline write**: it records a field only when the case has no value
for it yet. Today a different value supersedes the current one as a new version, so a late S01 (or a
restart) would overwrite a correction made by Sales or a newer E02 edit. A test pins it.

### 4.6 When S01 fails

A creation that fails for good gives the existing staff task and is closed by a successful replay (3).
A replay of an operation whose siblings already ran changes nothing for them (idempotent).

## 5. Interfaces

### 5.1 API

| Case | Status | Body |
|---|---|---|
| New customer, case made | 202 | `status: accepted`, `started: true`, case and tenant uids |
| Duplicate dedupe key | 200 | `status: duplicate` (unchanged) |
| Opportunity already has a case (D1) | 202 | `status: ignored`, `reason: existing_customer`, no case |
| Malformed start event | 422 | existing codes |

Only a system caller or the super tenant can start a case (a scoped person gets 404, as today), so
`ignored` is never returned to a scoped caller and `_check_resolved_tenant` is not changed. `EventAccepted`
gets `status: "ignored"` and an optional `reason`. Authorization declarations are unchanged (no new route).

### 5.2 Kafka ingest (PR #80)

`forwarder.py` already treats 200 and 202 as delivered. The only change is to read `status` from the
body to log `event_ignored_by_runner` (reason, ids). The 409 above is bounded retry in the forwarder
already (`RETRY_CONFLICT`), which is what makes a concurrent pair converge. No contract change unless
D2 says Salesforce sends a signal.

### 5.3 Database

`WFE_0010` (4.5). No new column on `event_inbox`. Indexes are asserted, not added.

### 5.4 Microservice boundary

User creation stays in the runner behind `OnboardServiceClient` (`TODO(service)`). The primary-user
rule is one function that client will call; moving it to user-service is a later ticket. this PR writes
`email` and `okta_login` on an existing user in-process; that is the part user-service must own then.

### 5.5 Concurrency (honest version)

Two E01 for the **same opportunity** both pass the gate; `create_onboarding` is idempotent per
opportunity (unique `opportunity_id`), so the second waits for the first's commit and returns its case
(`started: false`): one case. Two E01 for different opportunities of one **new** account both try to
create the tenant; the second blocks on the first's uncommitted `tenant_id_salesforce_account_uk`
entry and gets 409 `salesforce_account_taken`; the ingest retries (bounded), now finds the tenant and
makes the second onboarding. The per-tenant advisory lock serialises `create_user`.

## 6. Folder structure (changes only)

```
services/mckesson-onboard-workflow-runner/
  src/app/
    runtime/actions/start_check.py        NEW   CheckStartEvent
    runtime/actions/tenant.py             CHANGED  CreateUser: primary rule, restart, lock
    runtime/actions/records.py            CHANGED  RecordValues baseline mode for start values
    runtime/actions/{__init__,base}.py    CHANGED  register; Context.ignored_reason
    runtime/prerequisites.py, intake.py   CHANGED  stop on ignored; Accepted.ignored_reason; mark ignored
    adapters/onboarding.py                CHANGED  validate_records (one primary); idempotent operations
    repository/intake.py                  CHANGED  mark_inbox_ignored, set/find primary_user_uid
    schemas.py, routes/events.py          CHANGED  "ignored" outcome
    ingest/forwarder.py                   CHANGED  log the ignored status
    testui/expected.py                    CHANGED  expectations no longer come from E01 record_values
  tests/   test_check_start_event.py, test_primary_user_rule.py   NEW (no database)
  itests/  test_case_and_primary_user.py                          NEW (one test per AC)
           test_concurrent_start.py                               NEW (see 8)
           test_event_api.py, test_accounts.py, test_tenant_scope.py, test_identifiers.py,
           test_test_ui.py                                        CHANGED (~56 call sites)
           db/056_events.sql                                      CHANGED
  testing/ start_event helper that settles S01 (wraps itests `settle`)               NEW
packages/python/mckesson-onboard-db/
  migrations/versions/WFE_0010_check_start_event.py   NEW
  src/mckesson_db/workflow_constants.py               CHANGED  EventActionType
docs/superpowers/specs/ (this file)
```

## 7. Logging, security, operations (ADR-0005, ADR-0007)

- New: `event_ignored` (event_type, reason, the existing case uid, duration_ms), `primary_user_created`, `primary_user_exists`, `primary_user_corrected`
  (each with `onboarding_case_uid`, ids only). Reuse the existing `event_rejected` for shape refusals.
- `onboarding_started` and `event_accepted` stop reporting `user_created`, `values_recorded`,
  `accounts_created`, `identifiers_recorded` for E01 (always empty now); the S01 operations log what
  they made (`onboarding_entity_made`). `gate_ms` is added to `event_accepted`.
- No emails, names, Salesforce ids or payloads in logs.
- Authorization unchanged; a test asserts an ignored response carries no other tenant's case uid.
- Failure modes: DB error -> 5xx and the ingest retries (no loss); unknown action kind in config ->
  refused before anything is written (existing); disabling `check_start_event` -> old behaviour.

## 8. Test plan (`docs/testing-standard.md` layout)

Unit: gate decision table (new opportunity, opportunity with a case, a second opportunity of a known account),
shape refusals, the primary-user rule table (no primary, existing primary, returning contact,
restart with corrected email, invited user).
Integration (named per AC): `test_ac1_one_case_and_one_primary_user`,
`test_ac2_case_keeps_its_workflow_version` (publish v2, create case, publish v3, send another event
for the case, the pin is unchanged), `test_ac3_existing_customer_gets_no_case`,
`test_ac4_duplicate_event_is_ignored`, `test_ac5_event_before_secure_voc_creates_no_case`; plus
restart-safety, baseline `record_start_values`, the cut-over (S01 makes every record; a bad shape fails
intake), **atomicity** (a failure injected into each intake action leaves no tenant, case or inbox row;
a failure injected into each of the five S01 creations stops the case in S01: S02 never starts, a staff
task exists, and a replay completes the set); **idempotency** (each S01 operation run twice), the WFE_0010 upgrade/downgrade/repeat and the
seed-equals-migration comparison.
`test_concurrent_start.py` needs **real commits on two connections**: the shared `db`/`client`
fixtures run on one connection in a savepoint (`itests/helpers.py`), so this test gets its own fixture
(an engine, committed data, cleanup) modelled on the module-scoped `world` in `itests/conftest.py`.
Kafka e2e: an `ignored` outcome is committed and not dead-lettered.
Gates before the PR: ruff, ruff format, mypy src, unit tests, db package tests, itests, code review.

## 9. Decisions needed

- **D1 What is an "existing customer"?** Decided for now: the **opportunity id** already has a case,
  marked `TODO(salesforce-payload)` in the code. To be revisited when the Salesforce payload is
  confirmed: product (Miche or Ranjani) to say how Salesforce tells us an account is already a customer
  and whether customers set up before OnBoard are in scope.
- **D2 Does Salesforce send an existing-customer signal (a flag, an SAP account number) or the opportunity stage?**
  Unknown. If yes, it is honoured in the same check and AC5 gains a second guard.
- **D3 Second onboarding of the same tenant:** default keeps the existing primary and adds the new
  contact as a non-primary member. Alternative: the new contact replaces the primary.
- **D4 Primary uniqueness in the database?** Default: code and lock only (ADR-0008).
- **D5 Failures after the shape check surface as S01 staff tasks, not intake rejections.** Accepted by
  the cut-over of `PROGRESS.md`. If not acceptable, the alternative is not to cut over.

## 10. Risks

- The cut-over touches about 56 itest call sites; the helper and a review of `testui/expected.py` carry that.
- Cases in flight keep their records; new cases follow the new rows. Rows are disabled, not deleted, so
  the old behaviour can return by data.
- The Salesforce contract fields are provisional (PR #80); a rename changes the shape check only.
- AC3 is only partly met until the Salesforce payload is known (D1): an account that is a customer but whose opportunity id is new gets a case.
- A case can sit briefly between intake and the end of S01 without its user; the gate test and MPL-1064's stuck-case task cover it.

## 11. Changes from v1 (after review)

The release-based cut-over was replaced by one `WFE_0010` revision (releases are insert-only, skipped
in production and CI, and the rows are not per version); the "all or nothing" anti-goal was replaced
by the accepted consequence; the primary-user rules were made consistent and given a case-to-user link;
the concurrency mechanism was corrected (unique index and 409, advisory lock for `create_user`); the
itest cost and the real two-connection fixture were budgeted; `record_start_values` became a baseline
write; table names, status rule and the scoped-caller case were corrected; logging was trimmed.

v3: one PR with three commits (section 3); the two-layer existing-customer reasoning (4.2, D1, D2).

v4: the opportunity id is the existing-customer key with a `TODO(salesforce-payload)` (4.2, D1); explicit atomicity at intake and in S01 (section 3, 4.5, 4.6, D5, tests).

v5: the cut-over is exactly `PROGRESS.md` item 1; the combined `create_entities` operation and the new workflow version were removed; atomicity is intake-transactional and S01 stop-forward with idempotent operations (section 3).
