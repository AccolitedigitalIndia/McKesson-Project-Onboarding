# int-test/db: insert scripts for the Provider Solutions workflow

SQL that puts the Provider Solutions definitions into the database: a workflow, its **21 steps** with
their dependencies, change responses and actions, **34 rules and lists** with their markup, **85 facts**,
the **91 data fields** they read and write, the customer types and documents they name, and the queues,
adapters and notification templates the steps use. The scripts are for **integration tests and local development**.
Production definitions are created in the Configurator, by an author and approved by a second person.
These scripts write a **draft** version, and approved rule versions.

All such insert scripts live in this folder. The content is generated from three sources (below) and
the scripts are kept as plain SQL.

## Run them

In file-name order, against a database that has the migrations applied (`alembic upgrade head`):

```bash
for f in services/workflow-worker/int-test/db/*.sql; do psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f "$f"; done
```

- **Safe to run again.** The workflow, its version, the rules and the rule versions are created once.
  A fact, a data field, a customer type or a document type that already exists is updated, so editing
  a row and re-running changes the draft.
- **Author is the system user** (`ffffffff-ffff-ffff-ffff-ffffffffffff`, seeded by migration 0003),
  because `created_by` and `updated_by` are NOT NULL.
- **Drafts only, for the workflow.** Once a workflow version is approved or published a database
  trigger refuses any change to it, so a script cannot touch it. That is intended.
- **Approved rule versions never change.** To change a rule's markup add a version 2: editing version 1
  is refused by the same kind of trigger. The 9 stage-catalog rules have a version 2 (provisional drafts
  from the Model design tab, 8 December 2026), and the pins take it.
- `tests/integration/test_seed_scripts.py` runs them (twice) against a throwaway database and checks
  the result.

## The scripts

| File | Creates |
|---|---|
| `005_dev_users.sql` | a dev user who approves rule versions (an author cannot approve their own) |
| `010_workflow.sql` | the workflow `provider_solutions` and its version 1, a draft |
| `015_customer_types.sql` | the **5 customer types** (the application's archetypes) |
| `020_rules.sql` | the **34 rules and lists** (the rule rows) |
| `025_reqfacts_rule_versions.sql` | version 1 of each, with its **markup**, approved |
| `030_facts.sql` | the **39 facts** of the stage catalog (start and done conditions of the 20 steps) |
| `035_facts_from_sample_rules.sql` | the **22 facts** that follow from the outcomes of the 11 sample rules |
| `036_facts_from_poc_rules.sql` | the **22 facts** that follow from the outcomes of the 12 Rules Editor rules |
| `040_reqfacts_data_fields.sql` | the **91 data fields**: inputs and outcomes (including `legal_name`, `address` and `npi`, which the S02 lookups send) |
| `045_document_types.sql` | the **14 document types** the facts and rules name |
| `046_calendars.sql` | the business calendar `mckesson_business` (Mon-Fri 08:00-17:00, Eastern, 8 holidays) |
| `047_config_parameters.sql` | the **10 settings** the timers, the controller and the executor read (reminder gaps 14 and 21 days, SLA warning at 80 percent, inbox and outbox attempt limits, ...) |
| `048_reasons_and_exceptions.sql` | the **8 reason codes** (hold, cancel) and **8 exception types** |
| `050_queues.sql` | the **8 queues** the step tasks go to, on the business calendar |
| `052_adapters.sql` | the **8 adapters** (outside systems) and their **9 operations** |
| `054_notifications.sql` | the **9 notification templates** and **5 audiences** |
| `056_events.sql` | the **32 events** (E01-E31 and `command_center.contact.decided`) and the **14 prerequisite actions** (E01, the decisions, the lookup and pricing values) (what the worker does before it passes them on) |
| `058_facts_for_steps.sql` | the **2 facts** the steps need that the catalog lacks (`declaration_form_signed`, `contact_approved`) |
| `060_steps.sql` | the **21 steps**: S01 to S20 and **S21 Contact approval**, with `done_when` |
| `062_dependencies.sql` | the **35 dependencies** (and their 36 `dependency_fact` links) |
| `064_change_responses_and_expiry.sql` | the **12 change responses** (5 freeze points) and the **S13 expiry rule** |
| `066_actions.sql` | the **30 actions** (task, adapter call, notice). S02 and S21 have `params` that fill their payload (see `wf_engine/actions.py`): the lookups take `inputs` from data fields, the S21 task a title and a context of contact email, tenant, opportunity and customer type |
| `068_sla.sql` | **2 clocks**, **4 milestones**, **2 targets** (draft), and the **4 step clock events** |
| `070_reqfacts_pins_and_assignment.sql` | the pins (34 rule versions, 2 SLA targets) and the workflow's assignment to provider scope |
| `071_step_descriptions.sql` | The **full descriptions** of the steps this build changed or gave stand-ins (S01, S02, S03, S04, S05, S06, S07, S08, S09, S10, S12, S13, S15, S16, S20, S21), as the Configurator tab shows them: what starts the step, what finishes it, and which parts are mocks or stand-in tasks. The other steps keep the design page's text. The child workflow's own S01 and S02 text is in `072`. A test checks every step has all four parts and that a step with a mock says so |
| `071_s21_contact_invitation.sql` | **S21 is "Contact approval & Invitation"**: done when the contact is approved AND the event `okta.invitation.sent` has arrived (fact `invitation_sent`). The `invite_user` action now fires when the contact is approved (`on_event`) instead of when the step is done. Runs before 072, so the child workflow has it |
| `071_onboarding_entities.sql` | **S01's eight actions**, the last of them the validation of the records the others created (a failure makes a staff task; completing it restarts S01): the `onboard` adapter (8 operations), the 9 `onboard.*` events (one of them, `onboard.setup.restarted`, runs the prerequisite action `restart_step`), 9 facts, S01 done and S02 starting when `records_validated`. Each action is an `on_event` action: it fires once its `when` condition is true. Runs before 072, so the child workflow has them. Transitional: the start event still makes the records at intake, so the actions find them made |
| `072_child_workflow.sql` | the **child workflow** `provider_site` (child-only): a copy of the Provider Solutions draft (all 21 steps, `when_satisfied` skip except S15), assigned for children to the default and the five archetypes. **Hand-written, not generated**: run after 060 to 070 |
| `publish/090_publish.sql` | **not part of the normal run**: approve, build the snapshot, publish, make current (both workflows) |

## Where it all comes from

| Source | Gives |
|---|---|
| The stage catalog (Design Discussion: Event Driven, PS Stage Catalog) | the 39 facts, and the 9 rules they name (skeletons) |
| The HTML sample of draft rules (`Sample_Rules_Onboarding.html`) | 11 rules and 50 data fields (their inputs and outcomes) |
| The Rules Editor POC branch (`origin/RuleEditor-POC`, `services/onboard-rules`) | 12 rules, 2 lists, 38 data fields (its catalog of 27 facts and 11 outcomes), the 5 customer types, the 8 documents of `required_documents` |

## Workflow v2 (`v2/`): the redefinition, one step at a time

`v2/100_workflow_v2.sql` defines a second workflow, `onboarding_v2`, next to the 21-step one (which it does not change, apart from
one more allowed field, `dnb_result`, on the lookup answer). It is not part of the normal run above, so the 21-step seeds and their
tests are unaffected. Run it after them (and after `publish/090_publish.sql` if you publish both), then `v2/190_publish_v2.sql`:

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f services/workflow-worker/int-test/db/v2/100_workflow_v2.sql
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f services/workflow-worker/int-test/db/v2/190_publish_v2.sql
```

A start event with `customer_type: "wf_v2"` runs on it (the Workflow Runner lists the type). Defined so far: **S01 ON SVOC** (the
entities, the four lookups in parallel, the HIN task with a 10-day reminder and a 20-day expiry, the augmentation score, the manual
review and the customer task) and **S02**, a placeholder. The placeholders and open points are listed at the top of the script
(`TODO(score)`, `TODO(hin-expiry)`, `TODO(roles)`, `TODO(dnb)`, `TODO(customer-details)`). `tests/integration/test_workflow_v2.py`
runs it end to end. The script is hand-written: it is not produced by the generators.

### "Fact" means two things

The POC calls its inputs **facts** (`est_drug_spend`, `annual_spend`, `license_state`). In this schema
they are **data fields**, and a **fact** is a true or false statement about an onboarding. So:

- a POC fact is a row in `040_reqfacts_data_fields.sql`;
- a POC outcome (`enhanced_docs_required`, `credit_application`, `path`) is also a data field, written
  by the rule engine (`writer_role` is `rule_engine`);
- a true/false fact that depends on an outcome is in `035_` or `036_`, for example
  `credit_application_full` = the rule `credit_application` ran and decided `Full application`.

## How the Rules Editor POC maps onto this schema

The schema is unchanged; the POC is mapped onto it.

| POC | Here |
|---|---|
| rule, kind `decision rule` / `data requirement` / `data validation` | `config.rule`, kind `decision`; the POC kind stays in the markup header (`kind:`) |
| list (`documents-per-archetype`, `state-address-groups`) | a `config.rule` too (a versioned, approved table of values), POC kind `list` |
| id with hyphens (`monitored-path`) | key with underscores (`monitored_path`); the header `id:` and `lists:` are rewritten to match |
| rule file (markdown + front matter) | `rule_version.expression` = `{"format": "markdown", "text": ...}`, verbatim |
| `effective`, `source`, `source-version` in the header | stay in the markup header: `rule_version` has no columns for them |
| fact (input) in `facts.yaml` | `config.data_field` |
| outcome in `outcomes.yaml` | `config.data_field` with `writer_role = rule_engine` |
| catalog type `yes/no`, `number`, `money`, `text`, `date`, `choice`, `state`, `choices` | `boolean`, `numeric`, `numeric`, `text`, `date`, `code`, `code`, `json` |
| catalog `description`, `values`, `aliases`, `collected`, `downstream` | SQL comment above the field: `data_field` has no column for them |
| `archetype` values | `config.customer_type` |
| `required_documents` values | `config.document_type` |

The 11 sample rules and the 9 stage rules are written in the same layout, so one parser reads all 34.

### What the POC would change to match this design

If the POC is to change to fit, these are the points:

1. **Keys**: use underscores (`^[a-z0-9_]+$`), not hyphens.
2. **Rule kind**: add the schema's `kind` next to the POC kind, or drop the POC kind from the header.
3. **Rule store**: the POC has its own `rules`, `rule_versions`, `rule_drafts` and `rule_audit_log` tables
   (and branch `MPL_219_design_db_schema_for_rules` a `rules_editor` schema with no cross-schema FKs).
   Here rules live in `config.rule` / `config.rule_version`, with FKs to `onboard."user"` and approval by a
   second person. Which one is the store of record is **an open decision**.
4. **Data catalog**: `facts.yaml` and `outcomes.yaml` would be read from `config.data_field`. Its
   description, values, aliases, collected and downstream have no column yet (add them, or keep them in
   the catalog files).
5. **Facts**: the POC has no true/false facts. The `035_`/`036_` rows are what a step would depend on.
6. **Effective date and source**: columns on `rule_version`, if they should be queryable.

## Overlaps to settle with the rule owners

- `credit_requirements` (stage skeleton) and `credit_submission_complete` / `credit_application`.
- `gpo_form_requirements` / `declaration_form_requirements` and `packet_form_set`.
- `required_documents` (POC) and `documents_per_archetype` (list) overlap the old
  `document_requirement` idea in the design: here the list is a rule.
- `dea_registration` (POC, asked when ...) and the sample's DEA/licence checks (`validation_result`).
- `existing_customer` is in the sample and the catalog; the catalog's definition is used.
- The outcome `license_copy_required` is in the catalog but no POC rule produces it, so it has no fact.
- `send_back_reason` is produced by three rules; there is one fact each and `case_must_be_sent_back` is
  any of them.

## The steps

**S21 Contact approval** is not on the design page. It was added when the onboarding request's contact became a user of
the customer's tenant who must be approved by a person before the invitation goes out. It starts when the primary contact
is recorded (`primary_contact_email_known`), creates a task in the `sales_ops` queue, and is done when the fact
`contact_approved` is true: a decision of kind `contact_approval` with outcome `approved`, recorded from the event
`command_center.contact.decided` (statuses `approved`, `rejected`). **S05 Customer access (the invitation) now waits for it**
too. It is shown second, after S01, and keeps the code S21 so S02 to S20 are not renumbered. The contact is recorded as a
user of the onboarding's new tenant, status `pending_approval`, by E01; `record_decision` records the approval. **Not
written yet:** the invitation-service accepting a `pending_approval` user.

From the Model design tab (name, scope, who, what starts and finishes it, material inputs, what happens on a
change), the stage catalog facts (which fact starts or finishes which step) and the End-to-end tab (the
actions of each step). All in version 1, the draft.

- **`done_when`** is the catalog's "done" fact of the step, `{"fact": ...}`. **S10 and S15 are the exception**:
  their catalog fact (`credit_package_sent`, `account_setup_sent`) is `{"step_done": "S10"}`, the step's own
  result, so the step cannot use it to say it is done. Their work is to queue a task and notify a person when
  they start, so they are done once their start inputs are in (the facts of their dependencies), in the same
  evaluation. They are not done when the person completes the task: S10's notice is its own `on_done` action.
  The `task_complete` primitive is left in the format but no step uses it, and the engine answers false for it.
- **Dependencies** are one row per start fact. **All of a step's dependencies must be true** before it starts
  (an assumption). S09's second one is `any[not hin_lookup_found, customer_has_no_hin]`. S14 has none: OnBoard
  does not start pricing. A step may only use facts of its own scope or a wider one; the tests check it.
  `is_material` follows the catalog's "material inputs" (my reading). `dependency_fact` is filled by the
  service in the real system; here the script does it.
- **Change responses** are the three defaults, with `freezes_inputs` at the five freeze points S04, S11, S12,
  S13, S15. A row exists for each step with a material dependency or a freeze point.
- **Expiry**: S13's signed declaration form goes stale after 30 days (`resign`). The catalog says only
  "30 days for Amgen"; it is used for all declarations until real limits are known. It counts from the
  document type `declaration_form` (there is no signature-date field).
- **Actions** use `create_task` (a queue), `call_adapter` (an adapter operation) and `send_notice` (a template and an
  audience). S11 sends the approval to the customer and the denial to Sales with `params.only_if`, a condition over
  facts: a **proposal**, because the action table has no condition column.
- **Left out on purpose**: tasks that exist only when a check fails (S07, S08) and the lookup mismatch notice (S02) are
  exceptions the step raises, not actions of it; S03's "invitation is triggered" is S05 starting on the launch;
  D&B until contracted; S01 and S14 have no action; S16 and S20 have a stand-in task each (E17, E27), and S13 has two (the declaration form signature, E09; the manufacturer response, E14, kept by `record_document` mode `received`).
- **Placeholders**: role keys (a queue's `roles` is its own key), adapter timeouts and the notice wording.

## SLA, pins and publishing

- **SLA is a draft.** The design names `onboarding_time` (10 business days for provider; S01 done starts it, S16 done
  stops it) and S10/S11 for credit. The twelve clock events are not given, so there are four. The credit target (2 days)
  is a guess. A target that a version has pinned cannot change, so targets are created once; to change one, add a row.
- **Pins** (`070`): each rule's latest approved version, and the two targets. They can change until the version is
  published.
- **Publishing** (`publish/090_publish.sql`) is in its own folder because a published version cannot change: after it
  runs, re-running the scripts above is refused. It approves the version (by the dev approver), builds
  `definition_snapshot` with its SHA-256, sets it published, and makes it the workflow's current version. The test runs it
  inside a transaction that it rolls back.
- **The snapshot is built in SQL here as a fixture.** The real configuration service builds it; its output should match
  this shape: rule versions with markup, SLA targets, facts, steps (dependencies, actions, change response, expiry, clock
  events), provider parameters, data fields, document types and calendars. A builder in `wf_engine` can be tested against it.

## Events, calendar, parameters, reasons

- **Events** are E01 to E31 of the End-to-end tab. The event type of the three that facts name (`event_seen`) is exactly
  that key. **Topic and correlation path are placeholders**: the design gives the events and sources, not the message
  formats. E32 to E36 (reminder, SLA warning, signature expiry, recheck, daily sweep) are timers the controller sets,
  not events that arrive, so they have no definition; their gaps are in `047_config_parameters.sql`.
- **Prerequisite actions** (`config.event_prerequisite_action`): E01 has `create_tenant`, `create_onboarding`,
  `record_values` (from `sales`), `add_external_ref` and `create_user`; `record_decision` for contact approval,
  launch, credit, master-data unblock, Customer Center activation, tech setup and test order; `record_values`
  (limited to `fields`) for E04 pricing, E11 lookup results and E22 GPO enrollment (`gpo_status`, free text;
  TODO: the allowed codes and the decline path are open); `record_value_check` for
  `value_sources.value.checked` (the S07 check of a value; its action names `dea_number`, `license_state`
  and `license_type`). All approved by the dev approver. They are **data, not code**: edit a row and the next
  event follows it, with no deployment. The kinds of action are a closed list in the worker (see its README).
- **Calendar and parameters** are fixed test values; the real hours, holidays and gaps are McKesson's to confirm.
- **Exception types** are the ones the walkthrough raises (lookup mismatch, failed checks, declined form, bounced
  invitation, failed outside call, master data rejection, HIBCC unavailable). The list is not confirmed.

## The markup of a rule

Markdown with YAML front matter, the format of the POC (`services/onboard-rules/FORMAT.md`):

```
---
id: ohio_tddd
name: Ohio TDDD
kind: data validation
owner: Regulatory
version: 1
effective: 2026-01-01
uses: [license_state, ...]
produces: [tddd_requirement_met]
---
## What It Does   ## Rule (numbered)   ## Examples (table)   ## Notes
```

`uses`, `produces` and `columns` are keys of data fields, and `lists` are keys of rules, so what a rule
reads and writes is declared. The tests check that all of them exist. Values in square brackets in a rule
are unconfirmed in the source. Some sample rules have fewer than three examples, which the POC's own checks flag.

## The expression of a fact

A fact's expression is a JSON tree.

**Combinators:** `{"all": [...]}`, `{"any": [...]}`, `{"not": x}`, and `{"fact": "key"}` to use another
fact. A fact may only use a fact of its own scope or a wider one (account may use onboarding; value,
document and form may use account or onboarding).

**Primitives** appear only inside a fact. This is a proposal, to be fixed when the snapshot models are
written:

| Primitive | True when |
|---|---|
| `{"event_seen": "key"}` | an event with this key has been recorded for the onboarding |
| `{"case_exists": true}` | the onboarding record exists |
| `{"value_present": "field"}` | the field has a current value (for the account, if the fact is account-scoped) |
| `{"value_equals": {"field", "value"}}` | the current value equals this |
| `{"value_includes": {"field", "value"}}` | a list-valued field contains this |
| `{"value_status": {"any_of": [...]}}` | the validation status of the value this evaluation is about is one of these |
| `{"document_present": "key"}` | a current document with this key exists |
| `{"document_signed": "key"}` | it exists and has been signed |
| `{"document_status": {"scan_any_of", "validation_any_of"}}` | the scan or validation status of the document this evaluation is about |
| `{"decision_is": {"kind", "outcomes"}}` | a current decision of this kind has one of these outcomes |
| `{"step_done": "S10"}` | that step is done |
| `{"rule_satisfied": "key"}` | the rule engine says the rule has an answer (it ran) |
| `{"task_complete": "queue"}` | `done_when` only. **Not implemented: always false. No seeded step uses it.** |

A fact that follows from a rule outcome is `{"all": [{"rule_satisfied": <rule>}, {"value_equals":
{"field": <outcome>, "value": <answer>}}]}`: the rule has run, and its answer is this.

## Assumptions

All of this is a draft. The stage catalog is a first draft by Bounteous, and the POC rules are "drafts,
not approved McKesson policy". Where the sources did not settle it, the reading is mine:

- **`augmentation_complete`**: the three lookup results are present; "compared with what Sales entered"
  is not checked.
- **`service_purchased`**: `value_includes` with the value `technology`; the real service keys are unknown.
- **`launch_confirmed`, `account_unblocked`, `customer_center_activated`, `tech_setup_done`,
  `test_order_done`**: decisions of invented kinds and outcomes; the design only says "a decision exists".
- **Event keys** `portal.customer.signed_in` and `customer.first_order_placed` are invented.
- **Data fields**: types, `writer_role` and `sensitivity` are first guesses. The catalog's `collected`
  decides `customer`; a description that mentions a lookup decides `integration`.
- **Customer types**: the pilot customer ("infusion services" in the design) is not one of the five
  archetypes; how they relate is open.
- **Facts from POC outcomes**: the value texts are the catalog's exact choices ("Short form").
- **Rule `kind` and `owner_function`** for the 9 stage rules are placeholders.

## Still to define

| What | Why it is not here |
|---|---|
| the other eight clock events | the design says twelve; McKesson has to give them |
| escalation mappings | queue escalation, lower priority |
| the first-order event (E27) | "not defined in the stage catalog": its name, source and path are placeholders |
| steps for the possible additions in the Model design tab | third-party credit data, soft credit approval, early drop ship and controlled-substance determination, regulatory review, other downstream teams: speculative, no source gives their logic |
