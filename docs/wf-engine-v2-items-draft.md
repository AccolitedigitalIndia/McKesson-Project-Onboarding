# Workflow engine: V2.1 requirements and decisions (draft)

Source: the "Flow v2.1" tab of `docs/public/3.Workflow_Engine/0.Step_By_Step_Playback_For_All_Teams.html` (the page was `designdocs/wf/WF_V2_Flow.html`), which is final. This file records what each
V2.1 step needs from the engine and the product decisions taken so far. It replaces an earlier draft that
wrongly said V2.1 repeats work in three places: only Step 4 repeats tasks (one per document).

## Decisions

| # | Topic (V2.1 step) | Decision |
|---|---|---|
| 1 | Step 4: one task per document | Each document has its own task for the team that owns its type. A team with three documents gets three tasks. |
| 2 | Step 4: where the owning team lives | `config.document_type.owner_role` (migration `DOCT_0001`). The document catalogue table, when it lands, feeds or replaces it. |
| 3 | Step 4: the decision | Two answers: Valid, and Not valid with a required note. Not valid asks the customer to upload again (a new version). |
| 4 | Step 4: when the task appears | When the upload scans clean (after the automatic check, if one is configured). |
| 5 | Step 4: who decides | Every document whose type has an owning team gets a team decision, whatever the automatic check said. A type with no owner keeps the automatic verdict. |
| 6 | Step 5: start conditions | Each function's start condition is a named rule, seeded with the V2.1 dependencies. Connor's per-customer conditions replace the rule later. |
| 7 | Step 5: Technology and Customer Success | They do not block the gate to Step 6. |
| 8 | Clocks (Credit SLA, MDM, onboarding, support) | Expiry raises a team-lead task, with Terminate the case as the default. |
| 9 | Expiry answers | The same as V2.1's "lead decides" task: Terminate the case, Restart the task with a reason, Return to onboarding. (Task clocks built so far offer only Cancel the case; to be changed.) |
| 10 | Step 5: credit decline override | The setting `credit_decline_override_enabled` is per customer type, off everywhere by default. When on, Sales may Continue, which needs the lead's approval and a reason. |
| 11 | Step 6: lift refused | Each refusal closes the task and raises a new one that lists what is missing (HIN, pricing, credit). |
| 12 | Step 7: no first order | After 30 days (a `config_parameter`) the lead gets a read-only note. The case stays open until the first-order event arrives. |

## Built so far

* Task clocks (a deadline on one task, escalating to the team lead): `07e60ab8`.
* Step 4 owning team and the Valid / Not valid decision: `559bb573`.

## Not built yet

* The seed definitions of Steps 3 to 7 (`itests/db/v2/100_workflow_v2.sql` has Steps 1 and 2, and part of 3).
* Decision 9 (expiry answers) and decision 10 (override setting).
* Open item Q3 (the document catalogue and per-function conditions, Connor).
