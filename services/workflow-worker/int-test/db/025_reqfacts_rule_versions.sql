-- Version 1 of each of the 34 rules and lists, with its markup, approved, and version 2 of the 9 stage-catalog rules (at the end).
-- Safe to run again.
--
-- The markup is the rule file format of the Rules Editor POC (services/onboard-rules/FORMAT.md): a header, then What It Does, Rule
-- (numbered statements), Examples (a table, the regression tests) and Notes. A list has Values. The header names the rule (id, name,
-- kind, owner, version, effective) and the data it reads and writes (uses, produces, lists, columns: keys of data fields and of lists).
--   * The 12 rules and 2 lists of the POC are its own text.
--   * The 11 rules of the HTML sample are rewritten in the same layout. Some have fewer than three examples, which the POC checks flag.
--   * The 9 rules named by the stage-catalog facts are skeletons with no examples.
-- Stored in rule_version.expression in the shape the rule service (services/onboard-rules, service.py expression_of) writes, so
-- the rule editor and the workflow worker read the same rows: {"markdown", "parsed" (id, name, kind, owner, version, effective,
-- from the header), "poc_kind", "state": "approved", "effective_date" (the header's, else 2026-01-01, as the rule service's own
-- seed does), "author" and "approver": "seed", "comment": "Sample data", "submit_reason", "review_comment"}.
-- The ids in the markup use hyphens (intake-requirements), as the rule editor requires; config.rule.rule_key uses underscores.
--
-- An approved rule version cannot change (a database trigger refuses). To change a rule, add version 2 instead.
-- The approver is the dev user from 005_dev_users.sql, because an author cannot approve their own version.

INSERT INTO config.rule_version
  (created_by, updated_by, rule_uid, version_no, expression, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', r.uid, 1, jsonb_build_object('markdown', v.markup, 'parsed', jsonb_build_object('id', substring(v.markup from '(?n)^id: (.*)$'), 'name', substring(v.markup from '(?n)^name: (.*)$'), 'kind', substring(v.markup from '(?n)^kind: (.*)$'), 'owner', substring(v.markup from '(?n)^owner: (.*)$'), 'version', substring(v.markup from '(?n)^version: (\d+)$')::int, 'effective', substring(v.markup from '(?n)^effective: (.*)$')), 'poc_kind', substring(v.markup from '(?n)^kind: (.*)$'), 'state', 'approved', 'effective_date', coalesce(substring(v.markup from '(?n)^effective: (.*)$'), '2026-01-01'), 'author', 'seed', 'approver', 'seed', 'comment', 'Sample data', 'submit_reason', '', 'review_comment', ''), 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM (VALUES
  ('intake_requirements',
   '---
id: intake-requirements
name: Intake requirements
kind: decision rule
owner: Onboarding
version: 1
uses: []
produces: []
---

## What It Does

The rule intake_requirements is satisfied. It can go back to false.

## Rule

1. Not written yet: McKesson has not supplied what this rule requires.

## Examples

(none)

## Notes

Skeleton. This rule is named by the stage catalog, in the fact intake_complete. The owner is a placeholder.

Source: stage catalog (Design Discussion: Event Driven, PS Stage Catalog), first draft by Bounteous.
'),
  ('credit_requirements',
   '---
id: credit-requirements
name: Credit requirements
kind: decision rule
owner: Credit
version: 1
uses: []
produces: []
---

## What It Does

The rule credit_requirements is satisfied for the customer type.

## Rule

1. Not written yet: McKesson has not supplied what this rule requires.

## Examples

(none)

## Notes

Skeleton. This rule is named by the stage catalog, in the fact credit_info_complete. The owner is a placeholder.

Source: stage catalog (Design Discussion: Event Driven, PS Stage Catalog), first draft by Bounteous.
'),
  ('gpo_enrollment_needed',
   '---
id: gpo-enrollment-needed
name: GPO enrollment needed
kind: decision rule
owner: GPO
version: 1
uses: []
produces: []
---

## What It Does

The rule gpo_enrollment_needed is true for this customer.

## Rule

1. Not written yet: McKesson has not supplied what this rule requires.

## Examples

(none)

## Notes

Skeleton. This rule is named by the stage catalog, in the fact gpo_enrollment_required. The owner is a placeholder.

Source: stage catalog (Design Discussion: Event Driven, PS Stage Catalog), first draft by Bounteous.
'),
  ('gpo_form_requirements',
   '---
id: gpo-form-requirements
name: GPO form requirements
kind: decision rule
owner: GPO
version: 1
uses: []
produces: []
---

## What It Does

The rule gpo_form_requirements is satisfied.

## Rule

1. Not written yet: McKesson has not supplied what this rule requires.

## Examples

(none)

## Notes

Skeleton. This rule is named by the stage catalog, in the fact gpo_form_info_validated. The owner is a placeholder.

Source: stage catalog (Design Discussion: Event Driven, PS Stage Catalog), first draft by Bounteous.
'),
  ('declarations_required',
   '---
id: declarations-required
name: Declarations required
kind: decision rule
owner: GPO
version: 1
uses: []
produces: []
---

## What It Does

The rule declarations_required has an answer.

## Rule

1. Not written yet: McKesson has not supplied what this rule requires.

## Examples

(none)

## Notes

Skeleton. This rule is named by the stage catalog, in the fact declarations_determined. The owner is a placeholder.

Source: stage catalog (Design Discussion: Event Driven, PS Stage Catalog), first draft by Bounteous.
'),
  ('declaration_form_requirements',
   '---
id: declaration-form-requirements
name: Declaration form requirements
kind: decision rule
owner: GPO
version: 1
uses: []
produces: []
---

## What It Does

The rule declaration_form_requirements is satisfied.

## Rule

1. Not written yet: McKesson has not supplied what this rule requires.

## Examples

(none)

## Notes

Skeleton. This rule is named by the stage catalog, in the fact declaration_info_validated. The owner is a placeholder.

Source: stage catalog (Design Discussion: Event Driven, PS Stage Catalog), first draft by Bounteous.
'),
  ('sap_account_requirements',
   '---
id: sap-account-requirements
name: SAP account requirements
kind: decision rule
owner: Master Data
version: 1
uses: []
produces: []
---

## What It Does

The rule sap_account_requirements is satisfied.

## Rule

1. Not written yet: McKesson has not supplied what this rule requires.

## Examples

(none)

## Notes

Skeleton. This rule is named by the stage catalog, in the fact account_values_validated. The owner is a placeholder.

Source: stage catalog (Design Discussion: Event Driven, PS Stage Catalog), first draft by Bounteous.
'),
  ('customer_center_requirements',
   '---
id: customer-center-requirements
name: Customer Center requirements
kind: decision rule
owner: Customer Success
version: 1
uses: []
produces: []
---

## What It Does

The rule customer_center_requirements is satisfied.

## Rule

1. Not written yet: McKesson has not supplied what this rule requires.

## Examples

(none)

## Notes

Skeleton. This rule is named by the stage catalog, in the fact customer_center_info_validated. The owner is a placeholder.

Source: stage catalog (Design Discussion: Event Driven, PS Stage Catalog), first draft by Bounteous.
'),
  ('tech_setup_requirements',
   '---
id: tech-setup-requirements
name: Technology setup requirements
kind: decision rule
owner: Technology Services
version: 1
uses: []
produces: []
---

## What It Does

The rule tech_setup_requirements is satisfied.

## Rule

1. Not written yet: McKesson has not supplied what this rule requires.

## Examples

(none)

## Notes

Skeleton. This rule is named by the stage catalog, in the fact tech_setup_info_validated. The owner is a placeholder.

Source: stage catalog (Design Discussion: Event Driven, PS Stage Catalog), first draft by Bounteous.
'),
  ('intake_account_structure',
   '---
id: intake-account-structure
name: Account structure and bulk upload
kind: decision rule
owner: Onboarding Operations
version: 1
uses: [location_count, existing_parent_account, existing_customer]
produces: [account_request_type, bulk_upload]
---

## What It Does

Decides how a new customer is entered into the system: as a parent, a child, or a parent with children, and whether the locations are loaded in bulk.

## Rule

1. If an existing parent account is supplied and there is no new parent → child_only.
2. If there is no existing parent and only one location → parent_only.
3. If there is no existing parent and more than one location → parent_plus_child.
4. If location_count is more than 3 → bulk_upload = yes. Otherwise → no.

## Examples

| Example | Locations | Existing parent | Request type | Bulk upload |
|---|---|---|---|---|
| Single-site practice | 1 | No | parent_only | No |
| New site for known parent | 1 | Yes | child_only | No |
| Oncology group, three sites | 3 | No | parent_plus_child | No |
| Large group | 8 | No | parent_plus_child | Yes |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: partly documented.

Owner as suggested in the sample: Onboarding Operations (suggested).

Why it matters: The request type controls how the master data case is built. For parent_plus_child, the master data case covers the parent only, and the children follow after credit and underwriting approval. A wrong value sends the case down the wrong sequence.

Open: the source says "more than three locations uses bulk upload", but its own worked example (three locations) calls three "the bulk-upload boundary". Confirm whether the cut-off is more than 3 or 3 and above.

Source: orchestrator experiment spec, step S1.2 and Rules Engine Catalog.
'),
  ('intake_existing_customer',
   '---
id: intake-existing-customer
name: Existing customer path
kind: decision rule
owner: Onboarding Operations
version: 1
uses: [existing_customer]
produces: [intake_path, assumption_flag]
---

## What It Does

Decides whether the standard intake form can be used at all. A customer who already holds a McKesson account number cannot use it.

## Rule

1. If existing_customer is not stated → treat it as false, set assumption_flag, and continue. Do not block intake to ask.
2. If existing_customer = false → intake_path = standard.
3. If existing_customer = true → intake_path = manual and route to the onboarding specialist.

## Examples

| Example | existing_customer | Path | Flag |
|---|---|---|---|
| New practice, status known | false | standard | None |
| Status not provided by sales | not stated | standard | Assumed false |
| Customer already has an account number | true | manual | Route to specialist |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: documented.

Owner as suggested in the sample: Onboarding Operations (suggested).

Why it matters: The documents prefer moving forward on a flagged assumption over stopping to ask. The cost of being wrong is real: if the customer turns out to be existing, the plan built on the assumption is void and the case becomes manual. The flag makes that risk visible early.

Source: Account Classification Vocabulary and Known Failure Modes in the orchestrator experiment spec.
'),
  ('account_sequencing',
   '---
id: account-sequencing
name: Parent before child
kind: decision rule
owner: Master Data
version: 1
uses: [account_hierarchy, parent_account_number]
produces: [can_create]
---

## What It Does

Controls the order in which accounts can be created. A child account cannot be created until its parent exists in SAP.

## Rule

1. If the account is a parent → can_create = yes, once the other entry conditions are met.
2. If the account is a child and the parent has an account number → can_create = yes.
3. If the account is a child and the parent has no account number → can_create = wait.

## Examples

| Example | Hierarchy | Parent has number | Result |
|---|---|---|---|
| Group headquarters | parent | n/a | yes |
| Clinic site, parent done | child | Yes | yes |
| Clinic site, parent pending | child | No | wait |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: documented.

Owner as suggested in the sample: Master Data (suggested).

Why it matters: Many downstream triggers need every account on a project to have a number. One delayed child therefore blocks notifications for all of them. This rule gives the orchestrator a clear reason to flag a stalled child instead of leaving it idle.

Source: Account Classification Vocabulary (account_hierarchy) and Known Failure Modes, "The multi-site multiplier".
'),
  ('packet_form_set',
   '---
id: packet-form-set
name: DocuSign packet form set
kind: decision rule
owner: Onboarding Operations / form packet owner
version: 1
uses: [sap_account_type, specialty, account_hierarchy, gpo_type, designations]
produces: [form_set]
---

## What It Does

Decides which forms go into the customer''s DocuSign onboarding packet. This is a classic decision table: a form list chosen by a combination of account attributes.

## Rule

1. A child account always gets an 11-form packet, whatever the specialty.
2. A parent account gets a packet chosen by sap_account_type and specialty. The packet size ranges from 11 to 17 forms depending on the account.
3. The GPO type adds the matching GPO enrollment forms.
4. Each designation adds its own forms. For example, MID adds extra forms and a data sharing agreement.

## Examples

| Example | Account type | Hierarchy | Designations | Result |
|---|---|---|---|---|
| Oncology child site | ONCL | child | none | 11 forms |
| Urology child site | MSPL | child | none | 11 forms |
| Oncology parent | ONCL | parent | none | [form list to be confirmed] |
| Oncology parent with MID | ONCL | parent | MID | [base list + MID forms + data sharing agreement] |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: partly documented.

Owner as suggested in the sample: Onboarding Operations / form packet owner (suggested).

Why it matters: The form catalog changes often, with annual and quarterly updates as manufacturer documents go stale. The opinion document notes that part of this is really reference data (the list of forms) rather than logic (which list applies). Expect a small decision table plus a governed form catalog behind it. Oncology packets run 60-70 pages and abandonment is a known failure mode.

Open: the actual form lists per specialty and designation. They are probably in the specialty onboarding PDFs (urology, ophthalmology), which still need to be read. Also confirm who owns the form catalog.

Source: orchestrator experiment spec (S3.1, Account Classification Vocabulary, Glossary) and the Production Shape opinion.
'),
  ('credit_submission_complete',
   '---
id: credit-submission-complete
name: Credit submission complete
kind: decision rule
owner: Credit / Underwriting
version: 1
uses: [documents_received, enhanced_docs_required]
produces: [package_complete, missing_documents]
---

## What It Does

Decides whether the customer''s financial package is complete enough to send to underwriting. Underwriting rejects partial packages, so sending one wastes time.

## Rule

1. Build the required list: the standard financial documents, plus the enhanced documents when enhanced_docs_required = yes.
2. Compare it with documents_received.
3. If nothing is missing → package_complete = yes and the case can go to underwriting.
4. If anything is missing → package_complete = no, list the missing_documents, hold the submission, and let master data work continue in parallel.

## Examples

| Example | Received | Result |
|---|---|---|
| Everything in | All required documents | Complete, send to underwriting |
| Bank statements missing | All except bank statements | Not complete; request bank statements; continue master data |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: partly documented.

Owner as suggested in the sample: Credit / Underwriting (suggested).

Why it matters: This is one of the documented failure modes. Holding the credit step while advancing master data keeps the case moving instead of stalling serially, which is where much of the 48-day average comes from. The customer-document wait alone averages around 18 days.

Open: the required document list. The Baseline Brief names the categories (P&L, bank statements, insurance, AR aging, voided checks) but not which are required for which case.

Source: orchestrator experiment spec (S2.3, Known Failure Modes) and Baseline Brief, Data scope.
'),
  ('credit_enhanced_docs',
   '---
id: credit-enhanced-docs
name: Enhanced credit documentation
kind: decision rule
owner: Credit / Underwriting
version: 1
uses: [est_drug_spend]
produces: [enhanced_docs_required]
---

## What It Does

Decides whether a customer needs the heavier credit documentation path, based on how much they expect to spend. The more a customer buys, the more credit scrutiny applies.

## Rule

1. If est_drug_spend is above [$250K or $300K, to be confirmed] → enhanced_docs_required = yes.
2. Otherwise → no.

## Examples

| Example | Estimated spend | Result |
|---|---|---|
| Small practice | $80K | Standard documentation |
| Just under | $299K | Standard documentation |
| Mid-size practice | $400K | Enhanced documentation |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: partly documented.

Header in the sample: effective [to be set].

Owner as suggested in the sample: Credit / Underwriting (suggested).

Why it matters: The result changes the document set requested from the customer and sets expectations for underwriting. Underwriting''s stated turnaround is 2 days, but 3 to 4 weeks is common when extra documentation is needed, so knowing early lets the team plan for the heavier path. This is the most obvious business-owned threshold, and it is the one the opinion document says should be changed through an approved rule, not by editing code. It also needs an effective date: "which threshold applied when this account was underwritten" has to be answerable years later.

Note that at a $250K threshold, the $299K example would flip to enhanced. That gap is exactly why the threshold needs confirming.

Open: the documents describe this threshold inconsistently as $250K and $300K. Confirm the correct value and its owner before approving this rule.

Source: Production Shape opinion ("Why it fits") and orchestrator experiment spec (S5.2, Example 1).
'),
  ('shell_account_eligible',
   '---
id: shell-account-eligible
name: Shell account eligibility
kind: decision rule
owner: Master Data
version: 1
uses: [account_hierarchy, account_request_type, open_case_count, underwriting_status]
produces: [shell_account_eligible]
---

## What It Does

Decides whether master data may create a "shell account" early. A shell account exists in Vistex with credit and pricing fields left empty, so downstream work can continue while underwriting is still running.

## Rule

1. The SAP account request must already be raised, and underwriting must not yet be approved.
2. A child account is eligible only when its parent account already exists (see rule 3).
3. [Further conditions based on account_request_type and open_case_count are not documented.]

## Examples

| Example | Situation | Result |
|---|---|---|
| Parent, credit under review | Request raised, not approved | Eligible (draft) |
| Child, parent not created | Fails rule 3 | Not eligible |
| Credit already approved | Full account can be created | Not needed |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: partly documented.

Logic (draft, to be confirmed).

Owner as suggested in the sample: Master Data (suggested).

Why it matters: Shell accounts are a workaround for the serial credit bottleneck on Provider. They let declaration letters, GPO documents and other work proceed in parallel. The documented risk is silent completion: when underwriting finishes, nothing tells master data to return to the account. So the orchestrator must always emit a notification action when a shell account exists and underwriting approves.

Open: the real eligibility conditions. The inputs are listed in the source, but the logic is not.

Source: orchestrator experiment spec (S5.3, Glossary, Known Failure Modes).
'),
  ('mdm_routing',
   '---
id: mdm-routing
name: Master data routing
kind: decision rule
owner: Master Data
version: 1
uses: [est_drug_spend, site_count, customer_group_count, hierarchy_depth]
produces: [mdm_queue]
---

## What It Does

Decides whether an account goes to a standard master data analyst or to the senior analyst. Complex or large accounts need senior handling.

## Rule

1. If est_drug_spend is above [T1] → senior.
2. If site_count is above [T2] → senior.
3. If customer_group_count is above [T3] (enterprise accounts carry several at once) → senior.
4. If hierarchy_depth is above [T4] → senior.
5. Otherwise → standard.

## Examples

| Example | Profile | Result |
|---|---|---|
| Single-site practice | 1 site, 1 customer group | standard |
| Health-system-sized group | Many sites, several customer groups, deep hierarchy | senior |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: partly documented.

Logic (thresholds to be set).

Owner as suggested in the sample: Master Data (suggested).

Why it matters: Master data is the slowest stage: about 17 days on average, with roughly 6 of those sitting idle in the queue. Routing complex accounts to the right person at the start avoids a handoff later. Master data validates around 300 required fields per account, so complexity drives real effort.

Open: T1 to T4 are not documented. Master Data would need to set them.

Source: orchestrator experiment spec (S5.5, Rules Engine Catalog) and Baseline Brief.
'),
  ('sla_due_date',
   '---
id: sla-due-date
name: SLA due date and escalation
kind: decision rule
owner: Onboarding Operations
version: 1
uses: [step, start_date, sap_account_type, distribution_type]
produces: [due_date, escalation_threshold]
---

## What It Does

Sets the due date and the escalation threshold for each onboarding step. Today there is no end-to-end SLA, so stalled cases are not flagged.

## Rule

1. Look up the SLA duration for the step (and account type). Underwriting review has a stated SLA of 2 days. Other step values are not documented.
2. For secondary distribution customers, the expectation is two weeks or less overall.
3. due_date = start_date plus the SLA duration, counted in business hours once Provider business hours are configured. Until then, calendar days.
4. escalation_threshold = the point at which the case is flagged and escalated to the onboarding manager.
5. The clock pauses while the case is waiting on the customer (the pause statuses are still being specified).

## Examples

| Example | Step | Start | Due |
|---|---|---|---|
| Underwriting review | S5.2 | Day 0 | Day 2 (stated SLA) |
| Secondary-distribution customer | End to end | Day 0 | No later than day 14 (expectation) |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: partly documented.

Logic (values partly known).

Owner as suggested in the sample: Onboarding Operations (suggested).

Why it matters: SLA values are one of the things the business changes most often, so they belong in a rule or reference table, not in code. Two design choices are still open and shape this rule: whether SLAs are enforced at runtime (alerts fire) or only observed for reporting, and when Provider business hours get configured in Salesforce.

Open: SLA durations for the other steps, the escalation thresholds, and who owns configuring Provider business hours. The underwriting dollar-threshold phone escalation exists today, but its value is not documented.

Source: orchestrator experiment spec (S5.2, Rules Engine Catalog), Workstream 08.
'),
  ('document_confidence_routing',
   '---
id: document-confidence-routing
name: Document extraction confidence routing
kind: decision rule
owner: Onboarding Operations / AI governance
version: 1
uses: [document_type, extraction_confidence, validation_result]
produces: [review_route]
---

## What It Does

Decides whether a value that AI read from an uploaded document is applied automatically or sent to a person for review.

## Rule

1. If the deterministic validation (DEA, NPI Registry, state license, HIBCC, address) failed → human_review.
2. If extraction_confidence is below [threshold] → human_review.
3. On day one, every extraction goes to human_review, because no customer-impacting decision is fully autonomous in v1.
4. Over time, once accuracy is measured, high-confidence extractions may move to auto_apply.

## Examples

| Example | Confidence | API validation | Day-one result |
|---|---|---|---|
| Clear DEA scan | High | Passed | human_review (default) |
| Blurry fax of a state license | Low | Passed | human_review |
| Clear scan, NPI not found | High | Failed | human_review |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: partly documented.

Owner as suggested in the sample: Onboarding Operations / AI governance (suggested).

Why it matters: The extraction engine only reads values. A separate API call verifies them. This rule is where the human-in-the-loop commitment becomes explicit and adjustable: loosening the threshold later is a rule change with an approval and an audit trail, not a code change. Every extraction is logged with the document, values, confidence, model version and human approval status.

Open: the confidence threshold, and the accuracy bar at which auto_apply is allowed.

Source: Baseline Brief, section 7 (AI components, confidence routing, human-in-the-loop posture).
'),
  ('queue_priority',
   '---
id: queue-priority
name: Queue prioritization by spend
kind: decision rule
owner: Onboarding Operations
version: 1
uses: [est_drug_spend, days_in_queue, distribution_type]
produces: [priority]
---

## What It Does

A new rule suggested here. It decides how urgent a case is, so that high-value accounts are worked first.

## Rule

1. If est_drug_spend is above [high-value threshold] → high.
2. If distribution_type = secondary (customer expects two weeks or less) → high.
3. If days_in_queue is above [idle limit] → raise one level.
4. Otherwise → normal.

## Examples

| Example | Spend | Distribution | Priority |
|---|---|---|---|
| Small practice | $80K | primary | normal |
| Very large account | $80M | primary | high |
| Secondary customer | $150K | secondary | high |

## Notes

From the HTML sample of draft rules (Sample_Rules_Onboarding.html). Status there: proposed.

Logic (illustrative).

Header in the sample: status proposed.

Owner as suggested in the sample: Onboarding Operations (to be decided).

Why it matters: Today there is no formal prioritization. Underwriting and master data queues run in the order work was entered, so an $80K account and an $80M account are treated the same. Priority arrives out of band, through Teams messages, "urgent" in a subject line, or manual flagging. This rule would bring it into the system. Whether priority is hard preemption or only soft ordering of the queue is an open design choice, so the rule only produces the priority, not the queue behavior.

Open: this rule does not exist today. Both thresholds, the owner, and the preemption question need a business decision.

Source: gap described in Workstream 08 (no formal prioritization today). The rule itself is a proposal.
'),
  ('monitored_path',
   '---
id: monitored-path
name: Monitored path for large accounts
kind: decision rule
owner: Sales Ops
version: 1
effective: 2026-01-01
uses: [health_system, annual_spend]
produces: [path]
---

## What It Does

Decides whether a case follows the monitored path, where an onboarding specialist watches each step, or the automated path.

## Rule

1. If the customer is a health system, use the monitored path.
2. If annual spend is more than $20,000,000, use the monitored path.
3. Otherwise, use the automated path.

## Examples

| Example             | Health system | Annual spend | Path      |
| ------------------- | ------------- | ------------ | --------- |
| Small clinic        | No            | $2,000,000   | Automated |
| Small health system | Yes           | $5,000,000   | Monitored |
| Just over the line  | No            | $20,000,001  | Monitored |
| Exactly on the line | No            | $20,000,000  | Automated |

## Notes

From the Sales Ops future-state session, October 2026. The threshold was given as roughly $20M and needs confirming. Sample data: the threshold is a placeholder.
'),
  ('credit_application',
   '---
id: credit-application
name: Credit application by number of owners
kind: decision rule
owner: Credit
version: 1
effective: 2026-01-01
uses: [existing_customer, number_of_owners]
produces: [credit_application]
---

## What It Does

Decides which credit application a customer is asked to complete, based on whether they already have an account and how many owners they have.

## Rule

1. If the customer is an existing customer with more than 1 owner, ask for a Full application.
2. If the customer is an existing customer, ask for None.
3. If the number of owners is 1, ask for a Short form.
4. Otherwise, ask for a Full application.

## Examples

| Example              | Existing customer | Number of owners | Credit application |
| -------------------- | ----------------- | ---------------- | ------------------ |
| Existing, one owner  | Yes               | 1                | None               |
| Existing, two owners | Yes               | 2                | Full application   |
| New, one owner       | No                | 1                | Short form         |
| New, three owners    | No                | 3                | Full application   |

## Notes

Sample data: the owner bands and application names are placeholders.
'),
  ('required_documents',
   '---
id: required-documents
name: Required documents
kind: data requirement
owner: Onboarding
version: 1
effective: 2026-01-01
uses: [archetype, license_state]
produces: [required_documents]
lists: [documents-per-archetype]
---

## What It Does

Decides which documents a customer is asked to provide, from the documents for their customer type and the license state.

## Rule

1. Always ask for the documents listed for the customer''s archetype in the Documents per archetype list.
2. For every license state, ask for a State license copy.

## Examples

| Example                 | Customer type        | License state | Required documents                                          |
| ----------------------- | -------------------- | ------------- | ----------------------------------------------------------- |
| Pharmacy in Texas       | Independent pharmacy | Texas         | W-9, Bank statement, State license copy                     |
| Pharmacy in Ohio        | Independent pharmacy | Ohio          | W-9, Bank statement, State license copy                     |
| GPO in Colorado         | GPO                  | Colorado      | W-9, State license copy                                     |
| LTC facility in Florida | LTC facility         | Florida       | W-9, Bank statement, Credit application, State license copy |

## Notes

Sample data: document names are placeholders. This rule does not ask Ohio customers for the TDDD license yet.
'),
  ('dea_registration',
   '---
id: dea-registration
name: DEA registration
kind: data requirement
owner: Compliance
version: 1
effective: 2026-01-01
uses: [orders_controlled_substances, controlled_substances_allowed]
produces: [dea_required]
---

## What It Does

Asks for a DEA registration only when the customer orders controlled substances and the controlled-substance limits allow them.

## Rule

1. If the customer orders controlled substances and controlled substances allowed is yes, ask for a DEA registration.
2. Otherwise, do not ask for a DEA registration.

## Examples

| Example                     | Orders controlled substances | Controlled substances allowed | DEA registration required |
| --------------------------- | ---------------------------- | ----------------------------- | ------------------------- |
| Orders and allowed          | Yes                          | Yes                           | Yes                       |
| Orders but not allowed      | Yes                          | No                            | No                        |
| Does not order, allowed     | No                           | Yes                           | No                        |
| Does not order, not allowed | No                           | No                            | No                        |

## Notes

Controlled substances allowed comes from the Controlled-substance limits rule, which is a regulatory copy and read-only here.
'),
  ('attestation_request',
   '---
id: attestation-request
name: Attestation request
kind: data requirement
owner: Compliance
version: 1
effective: 2026-01-01
uses: [address_check_result]
produces: [attestation_required]
---

## What It Does

Asks the customer for an attestation letter when the license address check says one would be accepted.

## Rule

1. If the address check result is Attestation accepted, ask the customer for an attestation letter.
2. Otherwise, do not ask for an attestation letter.

## Examples

| Example                       | Address check result | Attestation required |
| ----------------------------- | -------------------- | -------------------- |
| Address matches               | Match                | No                   |
| Attestation would be accepted | Attestation accepted | Yes                  |
| Mismatch is blocked           | Blocked              | No                   |
| No address check needed       | Not required         | No                   |

## Notes

This is an OnBoard rule that depends on the regulatory License address check rule.
'),
  ('bank_statement_matches',
   '---
id: bank-statement-matches
name: Bank statement matches entity
kind: data validation
owner: Credit
version: 1
effective: 2026-01-01
uses: [bank_statement_entity_matches]
produces: [send_back_reason]
---

## What It Does

Checks that the bank statement is for the legal entity on the application, and sends the case back if it is not.

## Rule

1. If the bank statement entity matches application is no, send the case back with the reason Bank statement mismatch.
2. Otherwise, there is no reason to send the case back.

## Examples

| Example                | Bank statement entity matches application | Send-back reason        |
| ---------------------- | ----------------------------------------- | ----------------------- |
| Same entity            | Yes                                       | None                    |
| Different entity       | No                                        | Bank statement mismatch |
| Same entity again      | Yes                                       | None                    |
| Different entity again | No                                        | Bank statement mismatch |

## Notes

Chris''s example. Sample data: the details are placeholders.
'),
  ('dba_matches_hibcc',
   '---
id: dba-matches-hibcc
name: DBA name matches HIBCC
kind: data validation
owner: Onboarding
version: 1
effective: 2026-01-01
uses: [dba_matches_hibcc]
produces: [send_back_reason]
---

## What It Does

Sends the case back if the DBA name does not match the HIBCC record.

## Rule

1. If DBA name matches HIBCC is no, send the case back with the reason DBA name mismatch.
2. Otherwise, there is no reason to send the case back.

## Examples

| Example          | DBA name matches HIBCC | Send-back reason  |
| ---------------- | ---------------------- | ----------------- |
| Names match      | Yes                    | None              |
| Names differ     | No                     | DBA name mismatch |
| Another match    | Yes                    | None              |
| Another mismatch | No                     | DBA name mismatch |

## Notes

Sample data: the send-back reason wording is a placeholder.
'),
  ('same_license_holder',
   '---
id: same-license-holder
name: Same license holder
kind: data validation
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [same_holder]
produces: [send_back_reason]
---

## What It Does

Checks that the state license, DEA, NPI and controlled-substance license all belong to the same license holder. Identifiers from different practitioners cannot be mixed.

## Rule

1. If all identifiers belong to the same holder is no, send the case back with the reason Same holder mismatch.
2. Otherwise, there is no reason to send the case back.

## Examples

| Example             | All identifiers belong to the same holder | Send-back reason     |
| ------------------- | ----------------------------------------- | -------------------- |
| One holder          | Yes                                       | None                 |
| Mixed holders       | No                                        | Same holder mismatch |
| One holder again    | Yes                                       | None                 |
| Mixed holders again | No                                        | Same holder mismatch |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.
'),
  ('acceptable_license_types',
   '---
id: acceptable-license-types
name: Acceptable license types
kind: data validation
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [license_state, license_type, autonomous_practice_aprn, collaborative_agreement]
produces: [license_acceptable]
---

## What It Does

Decides whether a license type is acceptable in the license state.

## Rule

1. If the license type is MD or DO and the license state is any of the 50 states or the District of Columbia, the license is acceptable.
2. If the license state is Florida and the license type is Nurse practitioner and Autonomous Practice APRN is yes, the license is acceptable.
3. If the license state is Florida and the license type is Nurse practitioner and the collaborative-practice agreement at same location is yes, the license is acceptable.
4. If the license state is Florida and the license type is Nurse practitioner, the license is not acceptable.
5. If the license state is Montana or Ohio and the license type is APRN, the license is acceptable.
6. If the license state is Montana or Ohio and the license type is RN or LPN, the license is not acceptable.

## Examples

| Example                             | License state | License type       | Autonomous Practice APRN | Collaborative-practice agreement at same location | License acceptable |
| ----------------------------------- | ------------- | ------------------ | ------------------------ | ------------------------------------------------- | ------------------ |
| MD in Texas                         | Texas         | MD                 | No                       | No                                                | Yes                |
| Florida NP, autonomous practice     | Florida       | Nurse practitioner | Yes                      | No                                                | Yes                |
| Florida NP, collaborative agreement | Florida       | Nurse practitioner | No                       | Yes                                               | Yes                |
| Florida NP, neither                 | Florida       | Nurse practitioner | No                       | No                                                | No                 |
| RN in Montana                       | Montana       | RN                 | No                       | No                                                | No                 |
| APRN in Montana                     | Montana       | APRN               | No                       | No                                                | Yes                |
| LPN in Ohio                         | Ohio          | LPN                | No                       | No                                                | No                 |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.

Gaps in the source: Puerto Rico is in an address group, but the document only authorizes MD and DO licenses in the 50 states and the District of Columbia. This rule does not cover Puerto Rico.

The document uses nurse practitioner and APRN loosely: a Florida nurse practitioner with an APRN certification, Utah nurse practitioners, and Ohio and Montana APRNs. The catalog keeps both license types and this rule uses the term the source uses for each state. The two may overlap.
'),
  ('controlled_substance_limits',
   '---
id: controlled-substance-limits
name: Controlled-substance limits
kind: decision rule
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [license_state, license_type]
produces: [controlled_substances_allowed]
---

## What It Does

Decides whether a license holder is authorized for controlled substances.

## Rule

1. If the license state is Ohio and the license type is APRN, controlled substances allowed is no.
2. If the license state is Colorado and the license type is Physician assistant, controlled substances allowed is no.
3. If the license state is Utah and the license type is Nurse practitioner, controlled substances allowed is no.
4. Otherwise, controlled substances allowed is yes.

## Examples

| Example                      | License state | License type        | Controlled substances allowed |
| ---------------------------- | ------------- | ------------------- | ----------------------------- |
| Ohio APRN                    | Ohio          | APRN                | No                            |
| Colorado physician assistant | Colorado      | Physician assistant | No                            |
| Utah nurse practitioner      | Utah          | Nurse practitioner  | No                            |
| Texas MD                     | Texas         | MD                  | Yes                           |
| Utah MD                      | Utah          | MD                  | Yes                           |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.

Hedged limits: for Colorado and Utah the document says these are not authorized "under the recorded rule" without saying what that rule is. For Ohio APRNs it only says that the OneNote it cites records no controlled-substance authorization. The wording is kept as the source gives it.

The document lists only the exclusions. Rule 4, which treats everyone else as allowed, is an assumption that needs confirming.
'),
  ('license_address_check',
   '---
id: license-address-check
name: License address check
kind: data validation
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [license_state, address_group, license_type, address_matches_license, address_matches_physician_license, address_matches_dea, address_on_state_site, approved_attestation]
produces: [address_check_result]
lists: [state-address-groups]
---

## What It Does

Checks the account address against the license. The address group of the license state, from the State address groups list, decides how strict the check is.

## Rule

1. If the license type is Facility and the account address matches license address is yes, the address check result is Match.
2. If the license type is Facility, the address check result is Blocked.
3. If the address group is E, the address check result is Not required.
4. If the address group is A and the account address matches license address is yes, the address check result is Match.
5. If the address group is A and approved attestation on file is yes, the address check result is Attestation accepted.
6. If the address group is A, the address check result is Blocked.
7. If the address group is B and the account address matches physician license address is yes, or the account address matches DEA address is yes, the address check result is Match.
8. If the address group is B and approved attestation on file is yes, the address check result is Attestation accepted.
9. If the address group is B, the address check result is Blocked.
10. If the address group is C and the license state is Florida and the account address on state site is yes, the address check result is Match.
11. If the address group is C and the license state is Florida, the address check result is Blocked.
12. If the address group is C and the account address matches license address is yes, the address check result is Match.
13. If the address group is C, the address check result is Blocked.

## Examples

| Example                                       | License state | License type       | Address group | Account address matches license address | Account address matches physician license address | Account address matches DEA address | Account address on state site | Approved attestation on file | Address check result |
| --------------------------------------------- | ------------- | ------------------ | ------------- | --------------------------------------- | ------------------------------------------------- | ----------------------------------- | ----------------------------- | ---------------------------- | -------------------- |
| Group A exact match                           | Texas         | MD                 | A             | Yes                                     | No                                                | No                                  | No                            | No                           | Match                |
| Group A attestation                           | Arizona       | MD                 | A             | No                                      | No                                                | No                                  | No                            | Yes                          | Attestation accepted |
| Wisconsin practitioner attestation            | Wisconsin     | MD                 | A             | No                                      | No                                                | No                                  | No                            | Yes                          | Attestation accepted |
| Wisconsin facility attestation does not count | Wisconsin     | Facility           | A             | No                                      | No                                                | No                                  | No                            | Yes                          | Blocked              |
| Group B physician address                     | Maryland      | MD                 | B             | No                                      | Yes                                               | No                                  | No                            | No                           | Match                |
| Group B attestation                           | Virginia      | DO                 | B             | No                                      | No                                                | No                                  | No                            | Yes                          | Attestation accepted |
| Group C Florida on state site                 | Florida       | Nurse practitioner | C             | No                                      | No                                                | No                                  | Yes                           | No                           | Match                |
| Group C Florida not on state site             | Florida       | Nurse practitioner | C             | No                                      | No                                                | No                                  | No                            | Yes                          | Blocked              |
| Group C exact match                           | North Dakota  | MD                 | C             | Yes                                     | No                                                | No                                  | No                            | No                           | Match                |
| Group C mismatch blocks                       | South Dakota  | DO                 | C             | No                                      | No                                                | No                                  | No                            | Yes                          | Blocked              |
| Ohio facility mismatch                        | Ohio          | Facility           | D             | No                                      | No                                                | No                                  | No                            | No                           | Blocked              |
| Group E practitioner                          | Georgia       | MD                 | E             | No                                      | No                                                | No                                  | No                            | No                           | Not required         |
| Group E facility match                        | Georgia       | Facility           | E             | Yes                                     | No                                                | No                                  | No                            | No                           | Match                |
| Group E facility mismatch                     | Georgia       | Facility           | E             | No                                      | No                                                | No                                  | No                            | No                           | Blocked              |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.

Gaps in the source, not filled by this rule: the document does not say which address rule applies to an Ohio practitioner license (address group D), so this rule gives no result for Ohio practitioners. It also does not say how an attestation is approved, so Approved attestation on file is taken as given. For Oklahoma, the document says the account address must be listed as the practitioner''s Practice Address or Location; this copy treats Oklahoma as an exact match, which needs confirming.

Facility licenses always need an exact match, with no attestation option. Wisconsin''s attestation applies to practitioner licenses only.
'),
  ('ohio_tddd',
   '---
id: ohio-tddd
name: Ohio TDDD
kind: data validation
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [license_state, tddd_license_on_file, tddd_address_matches, tddd_supervisor_is_account_physician, tddd_exemption_signed, tddd_exemption_date, evaluation_date]
produces: [tddd_requirement_met]
---

## What It Does

Checks that every Ohio account has a Terminal Distributor of Dangerous Drugs (TDDD) license with a matching address and supervising physician, or a valid exemption.

## Rule

1. If the license state is not Ohio, the TDDD requirement met is yes.
2. If the TDDD license on file is yes and the TDDD address matches account is yes and the TDDD supervisor is account physician is yes, the TDDD requirement met is yes.
3. If the TDDD exemption signed by license holder is yes and the TDDD exemption signature date is within one year before the evaluation date, the TDDD requirement met is yes.
4. Otherwise, the TDDD requirement met is no.

## Examples

| Example                           | License state | TDDD license on file | TDDD address matches account | TDDD supervisor is account physician | TDDD exemption signed by license holder | TDDD exemption signature date | Evaluation date | TDDD requirement met |
| --------------------------------- | ------------- | -------------------- | ---------------------------- | ------------------------------------ | --------------------------------------- | ----------------------------- | --------------- | -------------------- |
| Not Ohio                          | Texas         | No                   | No                           | No                                   | No                                      |                               | 2026-12-15      | Yes                  |
| Ohio with a good license          | Ohio          | Yes                  | Yes                          | Yes                                  | No                                      |                               | 2026-12-15      | Yes                  |
| Ohio license, wrong supervisor    | Ohio          | Yes                  | Yes                          | No                                   | No                                      |                               | 2026-12-15      | No                   |
| Exemption signed 11 months before | Ohio          | No                   | No                           | No                                   | Yes                                     | 2026-01-15                    | 2026-12-15      | Yes                  |
| Exemption signed 13 months before | Ohio          | No                   | No                           | No                                   | Yes                                     | 2025-11-15                    | 2026-12-15      | No                   |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.

An exemption form must be signed by the license holder and is valid for one year from the signature date. Whether the supervising physician matches comes from an outside lookup; where it comes from is a question for the build.

Ohio APRN licenses can be used, but the source records no controlled-substance authorization for APRNs.
'),
  ('documents_per_archetype',
   '---
id: documents-per-archetype
name: Documents per archetype
kind: list
owner: Onboarding
version: 1
effective: 2026-01-01
columns: [archetype, required_documents]
---

## What It Does

Lists the documents asked of each customer type.

## Values

| Customer type        | Required documents                      |
| -------------------- | --------------------------------------- |
| Healthcare network   | W-9, Credit application                 |
| GPO                  | W-9                                     |
| Independent pharmacy | W-9, Bank statement                     |
| LTC facility         | W-9, Bank statement, Credit application |
| Other                | W-9                                     |

## Notes

Owned by OnBoard. Sample data: document names are placeholders.
'),
  ('state_address_groups',
   '---
id: state-address-groups
name: State address groups
kind: list
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
columns: [license_state, address_group]
---

## What It Does

Every state, the District of Columbia and Puerto Rico, with its address group from the MDM document. The group decides how the License address check treats the account address.

## Values

| License state        | Address group |
| -------------------- | ------------- |
| Alabama              | E             |
| Alaska               | E             |
| Arizona              | A             |
| Arkansas             | E             |
| California           | A             |
| Colorado             | A             |
| Connecticut          | E             |
| Delaware             | E             |
| District of Columbia | E             |
| Florida              | C             |
| Georgia              | E             |
| Hawaii               | E             |
| Idaho                | E             |
| Illinois             | A             |
| Indiana              | E             |
| Iowa                 | E             |
| Kansas               | E             |
| Kentucky             | A             |
| Louisiana            | A             |
| Maine                | E             |
| Maryland             | B             |
| Massachusetts        | E             |
| Michigan             | E             |
| Minnesota            | E             |
| Mississippi          | E             |
| Missouri             | E             |
| Montana              | E             |
| Nebraska             | A             |
| Nevada               | E             |
| New Hampshire        | E             |
| New Jersey           | E             |
| New Mexico           | E             |
| New York             | E             |
| North Carolina       | E             |
| North Dakota         | C             |
| Ohio                 | D             |
| Oklahoma             | C             |
| Oregon               | E             |
| Pennsylvania         | E             |
| Puerto Rico          | E             |
| Rhode Island         | E             |
| South Carolina       | E             |
| South Dakota         | C             |
| Tennessee            | E             |
| Texas                | A             |
| Utah                 | E             |
| Vermont              | E             |
| Virginia             | B             |
| Washington           | E             |
| West Virginia        | E             |
| Wisconsin            | A             |
| Wyoming              | E             |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.
')
) AS v(rule_key, markup)
JOIN config.rule r ON r.rule_key = v.rule_key
ON CONFLICT (rule_uid, version_no) DO NOTHING;

-- Version 2 of the 9 rules behind the rule facts: provisional drafts, written on 8 December 2026 from the Model design tab of
-- Event_Driven_Workflow_Model.html (the facts and the step cards S06, S10, S12, S13, S15, S17 and S18). McKesson has not supplied
-- any of them. Version 1 is the skeleton above, which cannot change. The pins (070) take the latest approved version.
-- A requirement rule lists what is required (Required values, Required documents, Required signed forms; outcomes.yaml); the
-- workflow worker's live rules (WORKER_RULES=live, app/rules/live.py) check whether it is in.

INSERT INTO config.rule_version
  (created_by, updated_by, rule_uid, version_no, expression, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', r.uid, 2, jsonb_build_object('markdown', v.markup, 'parsed', jsonb_build_object('id', substring(v.markup from '(?n)^id: (.*)$'), 'name', substring(v.markup from '(?n)^name: (.*)$'), 'kind', substring(v.markup from '(?n)^kind: (.*)$'), 'owner', substring(v.markup from '(?n)^owner: (.*)$'), 'version', substring(v.markup from '(?n)^version: (\d+)$')::int, 'effective', substring(v.markup from '(?n)^effective: (.*)$')), 'poc_kind', substring(v.markup from '(?n)^kind: (.*)$'), 'state', 'approved', 'effective_date', coalesce(substring(v.markup from '(?n)^effective: (.*)$'), '2026-01-01'), 'author', 'seed', 'approver', 'seed', 'comment', 'Sample data', 'submit_reason', '', 'review_comment', ''), 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM (VALUES
  ('intake_requirements',
   '---
id: intake-requirements
name: Intake requirements
kind: data requirement
owner: Onboarding
version: 2
effective: 2026-12-08
uses: [archetype]
produces: [required_values, required_signed_forms]
---

## What It Does

Says what customer intake (S06) needs before it is done: every required answer and document is given and the required forms are signed. The documents are those of the rule required_documents. The workflow worker checks that each listed value is validated, each document is validated and each form is signed. A new requirement reopens the intake.

## Rule

1. Always, the required values are DEA number, License state, License type.
2. Always, the required signed forms are Credit application.

## Examples

| Example              | Customer type        | Required values                         | Required signed forms |
| -------------------- | -------------------- | --------------------------------------- | --------------------- |
| Independent pharmacy | Independent pharmacy | DEA number, License state, License type | Credit application    |
| GPO                  | GPO                  | DEA number, License state, License type | Credit application    |
| LTC facility         | LTC facility         | DEA number, License state, License type | Credit application    |

## Notes

Provisional draft (8 December 2026), written from the Model design tab: fact intake_complete ("Every required answer, document and signed form is in"), step S06. McKesson has not supplied this rule. The required values are the values S07 checks today (DEA number, license state, license type). The signed form is the credit application, which S06 asks for every customer.
'),
  ('credit_requirements',
   '---
id: credit-requirements
name: Credit requirements
kind: data requirement
owner: Credit
version: 2
effective: 2026-12-08
uses: [archetype]
produces: [required_documents]
---

## What It Does

Says which documents the credit team requires for the customer type (S10). The workflow worker checks that each is in and validated (S08).

## Rule

1. Always, the required documents are W-9.
2. If the customer type is Independent pharmacy or LTC facility, the required documents are Bank statement.

## Examples

| Example              | Customer type        | Required documents |
| -------------------- | -------------------- | ------------------ |
| Independent pharmacy | Independent pharmacy | W-9, Bank statement |
| LTC facility         | LTC facility         | W-9, Bank statement |
| Healthcare network   | Healthcare network   | W-9                 |
| GPO                  | GPO                  | W-9                 |
| Other                | Other                | W-9                 |

## Notes

Provisional draft (8 December 2026), written from the Model design tab: fact credit_info_complete ("The information and documents credit requires are in and validated"), step S10. McKesson has not supplied this rule. The documents are the financial ones of the Documents per archetype list (W-9, and a bank statement for an independent pharmacy or an LTC facility). The signed credit application is a fact of its own (credit_application_signed). Legal entity and ownership (the material inputs of S11) are not listed: S07 does not check them yet.
'),
  ('gpo_enrollment_needed',
   '---
id: gpo-enrollment-needed
name: GPO enrollment needed
kind: decision rule
owner: GPO
version: 2
effective: 2026-12-08
uses: [archetype]
produces: [gpo_enrollment_required]
---

## What It Does

Says whether the GPO requires enrollment for this customer (S12).

## Rule

1. Always, GPO enrollment required is yes.

## Examples

| Example              | Customer type        | GPO enrollment required |
| -------------------- | -------------------- | ----------------------- |
| Independent pharmacy | Independent pharmacy | Yes                     |
| GPO                  | GPO                  | Yes                     |
| Healthcare network   | Healthcare network   | Yes                     |

## Notes

Provisional draft (8 December 2026), written from the Model design tab: fact gpo_enrollment_required ("The GPO requires enrollment"), step S12. Always yes, as decided. McKesson has not supplied this rule.
'),
  ('gpo_form_requirements',
   '---
id: gpo-form-requirements
name: GPO form requirements
kind: data requirement
owner: GPO
version: 2
effective: 2026-12-08
uses: [archetype]
produces: [required_values]
---

## What It Does

Says which information the GPO enrollment form needs (S12). The workflow worker checks that each listed value is validated.

## Rule

1. Always, the required values are None.

## Examples

| Example              | Customer type        | Required values |
| -------------------- | -------------------- | --------------- |
| Independent pharmacy | Independent pharmacy | None            |
| GPO                  | GPO                  | None            |
| LTC facility         | LTC facility         | None            |

## Notes

Provisional draft (8 December 2026), written from the Model design tab: fact gpo_form_info_validated ("The information the GPO form needs is validated"), step S12. The GPO form fields are not supplied, so no value is listed yet. McKesson has not supplied this rule.
'),
  ('declarations_required',
   '---
id: declarations-required
name: Declarations required
kind: decision rule
owner: GPO
version: 2
effective: 2026-12-08
uses: [archetype]
produces: [declaration_decision]
---

## What It Does

Determines which manufacturer declarations apply (S13).

## Rule

1. Always, the declaration decision is Specialist decides.

## Examples

| Example              | Customer type        | Declaration decision |
| -------------------- | -------------------- | -------------------- |
| Independent pharmacy | Independent pharmacy | Specialist decides   |
| GPO                  | GPO                  | Specialist decides   |
| LTC facility         | LTC facility         | Specialist decides   |

## Notes

Provisional draft (8 December 2026), written from the Model design tab: fact declarations_determined ("The rules have determined which declarations apply"), step S13. The tab: which manufacturer declarations apply is guessed by the specialist today. McKesson has not supplied this rule.
'),
  ('declaration_form_requirements',
   '---
id: declaration-form-requirements
name: Declaration form requirements
kind: data requirement
owner: GPO
version: 2
effective: 2026-12-08
uses: [archetype]
produces: [required_values]
---

## What It Does

Says which information a manufacturer declaration needs (S13, one per declaration). The workflow worker checks that each listed value is validated.

## Rule

1. Always, the required values are None.

## Examples

| Example              | Customer type        | Required values |
| -------------------- | -------------------- | --------------- |
| Independent pharmacy | Independent pharmacy | None            |
| GPO                  | GPO                  | None            |
| LTC facility         | LTC facility         | None            |

## Notes

Provisional draft (8 December 2026), written from the Model design tab: fact declaration_info_validated ("The information a declaration needs is collected and validated"), step S13. The declaration form fields are not supplied, so no value is listed yet. The HIN is a fact of its own (hin_present). McKesson has not supplied this rule.
'),
  ('sap_account_requirements',
   '---
id: sap-account-requirements
name: SAP account requirements
kind: data requirement
owner: Master Data
version: 2
effective: 2026-12-08
uses: [archetype]
produces: [required_values]
---

## What It Does

Says which values the account needs in SAP (S15). The workflow worker checks that each listed value is validated.

## Rule

1. Always, the required values are DEA number, License state, License type.

## Examples

| Example              | Customer type        | Required values                         |
| -------------------- | -------------------- | --------------------------------------- |
| Independent pharmacy | Independent pharmacy | DEA number, License state, License type |
| GPO                  | GPO                  | DEA number, License state, License type |
| Healthcare network   | Healthcare network   | DEA number, License state, License type |

## Notes

Provisional draft (8 December 2026), written from the Model design tab: fact account_values_validated ("Every value the account needs in SAP is validated"), step S15. The values are the site-level fields that S07 checks today. Legal name and address are also sent to master data, but S07 does not check them yet. Credit, pricing and the HIN are facts of their own. McKesson has not supplied this rule.
'),
  ('customer_center_requirements',
   '---
id: customer-center-requirements
name: Customer Center requirements
kind: data requirement
owner: Customer Success
version: 2
effective: 2026-12-08
uses: [archetype]
produces: [required_values]
---

## What It Does

Says which information Customer Center setup needs, such as the users (S17). The workflow worker checks that each listed value is validated.

## Rule

1. Always, the required values are None.

## Examples

| Example              | Customer type        | Required values |
| -------------------- | -------------------- | --------------- |
| Independent pharmacy | Independent pharmacy | None            |
| GPO                  | GPO                  | None            |
| LTC facility         | LTC facility         | None            |

## Notes

Provisional draft (8 December 2026), written from the Model design tab: fact customer_center_info_validated ("The information Customer Center setup needs is validated"), step S17. The user list is not a value the worker holds yet, so no value is listed. McKesson has not supplied this rule.
'),
  ('tech_setup_requirements',
   '---
id: tech-setup-requirements
name: Technology setup requirements
kind: data requirement
owner: Technology Services
version: 2
effective: 2026-12-08
uses: [archetype]
produces: [required_values]
---

## What It Does

Says which information technology services setup needs (S18), for a service the customer bought. The workflow worker checks that each listed value is validated.

## Rule

1. Always, the required values are None.

## Examples

| Example              | Customer type        | Required values |
| -------------------- | -------------------- | --------------- |
| Independent pharmacy | Independent pharmacy | None            |
| GPO                  | GPO                  | None            |
| LTC facility         | LTC facility         | None            |

## Notes

Provisional draft (8 December 2026), written from the Model design tab: fact tech_setup_info_validated ("The information technology setup needs is validated"), step S18. Whether a service was bought is a fact of its own (service_purchased). The setup information is not supplied, so no value is listed. McKesson has not supplied this rule.
')
) AS v(rule_key, markup)
JOIN config.rule r ON r.rule_key = v.rule_key
ON CONFLICT (rule_uid, version_no) DO NOTHING;
