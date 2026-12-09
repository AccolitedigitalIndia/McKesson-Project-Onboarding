# Implementation: the rules and facts of the Model design tab

Status: **implemented** (not committed). Date: 8 December 2026.
Source: `designdocs/wf/Event_Driven_Workflow_Model.html#evdesign` (Model design tab: Steps, Facts, "Kinds of fact", "All facts",
"The rules behind the rule facts"). Nothing outside that tab is in scope.

Goal: the facts of kind `rule` are answered by real rule versions, written from what the Model design tab says each fact checks,
instead of by `MockRules` ("always yes").

**Every rule is a provisional draft.** The tab says "The fact keys and the rule names are made up" and "Every fact that names a
rule needs McKesson to supply the rule." The drafts stand in until McKesson supplies the real ones.

## 1. What the tab defines

- 40 facts (39 from the start and done conditions of the 20 stage-catalog steps, plus `contact_approved` for S21), plus
  `declaration_form_signed` (built, not counted) and `children_ended` (Phase 2, not built).
- 9 of the facts are of kind `rule`: "A rule answers true or false for this customer type. The rule engine is called."
- 9 rules behind them. `required_documents` is named only as "not in this table" (it answers the document list from a table by
  customer type); it is also a live rule now, because S06 asks for its documents.
- "A fact scoped to an account, a value, a document or a form is worked out once for each of those items."

## 2. The 9 rules and their facts

| Rule | Fact | The tab's definition of the fact | Scope | Used by |
|---|---|---|---|---|
| `intake_requirements` | `intake_complete` | Every required answer, document and signed form is in. It can go back to false. | onboarding | S06 done |
| `credit_requirements` | `credit_info_complete` | The information and documents credit requires are in and validated. | onboarding | S10 start |
| `gpo_enrollment_needed` | `gpo_enrollment_required` | The GPO requires enrollment. | account | S12 start |
| `gpo_form_requirements` | `gpo_form_info_validated` | The information the GPO form needs is validated. | account | S12 start |
| `declarations_required` | `declarations_determined` | The rules have determined which declarations apply. The rule has an answer. | form | S13 start |
| `declaration_form_requirements` | `declaration_info_validated` | The information a declaration needs is collected and validated. | form | S13 start |
| `sap_account_requirements` | `account_values_validated` | Every value the account needs in SAP is validated. | account | S15 start |
| `customer_center_requirements` | `customer_center_info_validated` | The information Customer Center setup needs is validated. | account | S17 start |
| `tech_setup_requirements` | `tech_setup_info_validated` | The information technology setup needs is validated. | account | S18 start |

The fact keys, the `{"rule_satisfied": ...}` expressions (`int-test/db/030_facts.sql`) and the step dependencies (`060_steps.sql`,
`062_dependencies.sql`) already matched the tab, and are unchanged.

## 3. What was built

### 3.1 The rules (version 2)

Version 1 of each rule is a skeleton and an approved version cannot change, so the drafts are **version 2**, in
`services/workflow-worker/int-test/db/025_reqfacts_rule_versions.sql`, in the rule file format (`services/onboard-rules/FORMAT.md`).
`070_reqfacts_pins_and_assignment.sql` pins version 2 of the nine (it takes the latest approved version before publish).

| Rule | What the draft says |
|---|---|
| `intake_requirements` | Required values: DEA number, License state, License type. Required signed form: Credit application. Also needs the documents of `required_documents` (S06). |
| `credit_requirements` | Required documents: W-9 always; Bank statement as well for an Independent pharmacy or LTC facility. |
| `gpo_enrollment_needed` | Always, GPO enrollment required is yes (as the mock: always true). |
| `declarations_required` | Always, the declaration decision is "Specialist decides" (the tab: the specialist guesses today). |
| `gpo_form_requirements`, `declaration_form_requirements`, `customer_center_requirements`, `tech_setup_requirements` | Always, the required values are None. Their material inputs are not given by the tab. |
| `sap_account_requirements` | Required values: DEA number, License state, License type. |

The drafts require only values that exist in the data dictionary and that S07 validates (`dea_number`, `license_state`,
`license_type`), so a full onboarding can reach S15, S17 and S18. `required_documents` (version 1) keeps its list
`documents-per-archetype`.

### 3.2 One shape for `config.rule_version.expression`

The seed and the rule service now write the **same JSON shape**, the one the rule service writes (`expression_of` in
`services/onboard-rules`):

```json
{"markdown": "...", "parsed": {"id", "name", "kind", "owner", "version", "effective"},
 "poc_kind": "...", "state": "approved", "effective_date": "...", "author": "...", "approver": "...",
 "comment": "...", "submit_reason": "...", "review_comment": "..."}
```

Why: the seed used to write `{"format": "markdown", "text": ...}`, and the rule service failed with a 500 on listing rules (it
needs `effective_date`). Ids in the markup now use hyphens (`id: sap-account-requirements`), as the rule editor requires; the
`rule_key` keeps underscores (`sap_account_requirements`). The seed builds the whole shape in SQL from the markup.

### 3.3 New catalog outcomes and data fields

- `services/onboard-rules/src/onboard_rules/domain/catalog/outcomes.yaml`: `required_values`, `required_signed_forms`,
  `gpo_enrollment_required`, `declaration_decision`.
- `int-test/db/040_reqfacts_data_fields.sql`: the same four as `rule_engine` fields (96 fields in all).

### 3.4 The `live` rules mode in the workflow worker

`WORKER_RULES=off|mock|live` (`app/config.py`). `live` runs the pinned rule text through the rule engine (`rule-engine/live`,
found from the repo, or `WORKER_RULE_ENGINE_PATH`).

- `app/rules/facts.py`: where a rule's inputs live in the state. `archetype` is the customer type's label, `evaluation_date` is
  the evaluation's day (a rule never reads the clock), `license_state` is written out from the two-letter code, every other
  fact is the data field of the same key. A label in an answer is read as a key (`W-9` is `w_9`, `DEA number` is `dea_number`).
- `app/rules/live.py`: `LiveRules` is made once at start-up; `bind(snapshot, now)` gives the evaluator for one evaluation, so
  the controller stays a pure function of snapshot, state and `now`. Compiled rule sets are kept per set of pins.
  Answers are kept per state within one evaluation.
- `app/rules/__init__.py`: `RuleProvider`, `default_rules(mode)` and `bind(...)`. `evaluation.py` and `testui/service.py` bind
  the evaluator before `evaluate`, `evaluate_held` and `derive_steps`.
- The rule text is read only from `expression["markdown"]`. A rule or list is found under both spellings (hyphen and
  underscore), because the markup names a list with hyphens and the pin uses the rule key.

How each fact is answered (the shape the tab gives):

| Rule | The fact is true when the rule's status is `decided` and |
|---|---|
| the 7 requirement rules | every Required value is present and validated (`passed` or `resolved`), every Required document is validated, every Required signed form is signed. `None` in Required values means no value is required. `intake_requirements` also needs the documents of `required_documents`, so a new requirement reopens the intake (the fact goes back to false). |
| `gpo_enrollment_needed` | GPO enrollment required is yes |
| `declarations_required` | the rule gave a declaration decision |
| `required_documents` | it lists at least one document |

**Fail closed.** A rule that is not pinned, cannot be read, lacks a fact it needs (any status but `decided`), or names a field
or document the snapshot does not have, gives false. Other pinned rules (the sample and POC rules) are not run and give false.
Document lists are the one exception: `required_documents` also answers when `decided_without_all_facts`.

**Scope.** The tab scopes 6 of the facts to an account or a form. The controller runs account and form steps once per
onboarding, so these facts are answered once per onboarding; per-account and per-declaration answers come when those
instances exist.

### 3.5 Logging (ADR-0005)

`rule_set_loaded` (INFO: workflow, version, rule count, `duration_ms`), `rule_evaluation_failed` (WARNING, once per rule,
version and status: rule key, version, status, reason) and `rule_evaluation_errored` (ERROR, with exception info). No fact value
is logged (license and DEA numbers, names and addresses are among them).

### 3.6 Dependencies

`common-expression-language` and `pyyaml` added to `services/workflow-worker/pyproject.toml` (lock refreshed); a mypy override
for the `live` module (the engine is outside the service).

## 4. Tests

- `services/workflow-worker/tests/unit/test_live_rules.py`: each rule's drafted examples; for each of the nine facts a case
  where it is true and one where it is false; `intake_complete` going back to false when a requirement appears; fail-closed
  cases; the one expression shape and both spellings of an id.
- `services/workflow-worker/tests/integration/test_seed_scripts.py`: versions, pins (version 2 of the nine), counts, and that
  every seeded `expression` has the rule service's keys, an id equal to the key with hyphens, and lists that resolve.
- `packages/python/workflow-engine/tests/mini.py`: fixture moved to the one shape.
- Result at the time of writing: ruff clean; 348 worker unit tests and 180 workflow-engine tests pass. The integration tests
  need a throwaway `TEST_DATABASE_URL` and were not run.

## 5. Verified by hand (local)

Database `onboard_rules` on localhost reset and re-seeded: alembic WFE_0001; 43 rule versions, every `expression` with the same
key set; `provider_solutions` and `provider_site` published with 34 pins, version 2 of the nine. The rule service (port 8006)
lists 34 rules without error, with the nine at version 2; the worker (port 8004, `WORKER_RULES=live`) is ready.

## 6. What the tab leaves open (not decided here)

- The content of all 9 rules (McKesson supplies them).
- Which declarations apply (S13).
- Facts from expiry rules (a signature older than 30 days) and facts for exceptions and holds: "Not included yet".
- The format of a condition: "still open".
