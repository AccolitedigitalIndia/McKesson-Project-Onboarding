# What the workflow runner (WFR) reads and writes in `config`, and the route that replaces it

Source: the SQL of `services/mckesson-onboard-workflow-runner/src/app` on branch `WF_V2.3_Sree`.
R = read, W = write. "Hot" = on the path of every event or evaluation (cache it). Phase 2 swaps each
query for the route named here; this service does not change WFR in phase 1.

## Reads (all `workflow-runner` routes, see README)

| WFR module | `config` table(s) | Used for | Hot | Route |
| ---------- | ----------------- | -------- | --- | ----- |
| `repository/intake.py` | `event_definition`, `workflow_action` (prerequisites) | Is the event type known, which actions must exist first | yes | `GET /event-definitions/{event_type}` |
| `repository/intake.py` | `customer_type` | customer type key to uid | yes | `GET /customer-types?keys=` |
| `repository/intake.py` | `workflow_for_customer_type`, `workflow_current_version`, `workflow_version` | The published version a new onboarding starts on (`for_child` too) | yes | `GET /customer-types/{uid}/current-workflow-version?for_child=` |
| `repository/intake.py` | `data_field` | Which values an event may carry, by key | yes | `GET /data-fields?keys=` |
| `repository/intake.py` | `reason_code` | Is a reason code valid | no | `GET /reason-codes?scope=&code_key=` |
| `repository/view.py` | `workflow_version.snapshot`, hash | Load the pinned definition, check its hash and word | yes | `GET /workflow-versions/{uid}/snapshot` |
| `repository/view.py` | `event_definition`, restart rules | Event catalogue, restart rules | no | `GET /event-definitions`, `GET /restart-rules` |
| `repository/view.py` | `customer_type`, `workflow_version`, `workflow` | Names on the case list and detail | no | batch lookups (see joins) |
| `repository/view.py` | `data_field` | Labels of the values of a case | no | `GET /data-fields?uids=` |
| `repository/view.py` | `workflow_step` | Step code and name of step instances, outbox rows, clock events | no | `GET /workflow-steps?uids=` |
| `repository/view.py` | `sla_milestone`, `sla_clock` join | Milestone names on clocks | no | `GET /sla-milestones?uids=` |
| `repository/view.py` | `document_type` | Document names | no | `GET /document-types?keys=` |
| `repository/writes.py` | `workflow_step` | step code to uid; step scope | yes | `GET /workflow-versions/{uid}/steps` |
| `repository/writes.py` | `reason_code`, `sla_milestone`, `adapter_operation`, `notification_template`, `notification_audience` | key to uid before a runtime insert | yes | `GET /reason-codes`, `/sla-milestones?keys=`, `/adapter-operations`, `/notification-templates?keys=`, `/notification-audiences?keys=` |
| `repository/parameters.py` | `config_parameter` | A parameter by key: the workflow's scope first, then the foundation | yes | `GET /parameters/{key}?workflow_version_uid=` |
| `repository/tasks.py` | `workflow_step` | Step joins on tasks | no | `GET /workflow-steps?uids=` |
| `executor/outbox.py` | `event_definition` | uid and source system of an event the executor raises | yes | `GET /event-definitions?event_types=` |
| `repository/documents.py` | `document_type` | document type key to uid | no | `GET /document-types?keys=` |
| `routes/milestones.py` | `milestone` | Handoff milestones of a case | no | `GET /workflow-versions/{uid}/milestones` |
| `adapters/onboarding.py` | `data_field` | field key to uid | no | `GET /data-fields?keys=` |
| `console/service.py` | `workflow_step` | step names in the console | no | `GET /workflow-steps?uids=` |

## Writes

| WFR module | `config` table(s) | Route |
| ---------- | ----------------- | ----- |
| `repository/configurator.py`, `routes/configurator.py`, `sla_rules.py` (R/W: draft, edit, validate, approve, publish, SLA rules, which also register their `event_definition`s) | `workflow`, `workflow_version`, `workflow_step`, `workflow_dependency`, `workflow_action`, `workflow_fact`, `milestone`, `event_definition` (rule events) and the tables the clone copies | moved as is: `/configurator/...` (caller `bff-internal`) |
| `repository/writes.py` step restart | `UPDATE runtime... FROM config.workflow_step` | reads steps first, then updates `runtime` only (see joins) |

WFR writes no other `config` table. Rules (`config.rule`, `config.rule_version`) are the rules
service's: WFR reads them from there.

## Joins phase 2 must replace

A query of `runtime` that joins `config` becomes: the `runtime` query first, then **one** batch
lookup for the uids or keys it returned (at most 200 per call; page the case list at 200 or fewer).

1. `runtime.onboarding_case` + `customer_type` + `workflow_version` + `workflow` (case list/detail):
   collect `customer_type_uid` and `workflow_version_uid`, call `/customer-types?uids=` and
   `/workflow-versions?uids=` (it carries the workflow key and name).
2. `runtime.workflow_step_instance`, `outbox_action`, `task`, clock events + `workflow_step`: collect
   `workflow_step_uid`, call `/workflow-steps?uids=`.
3. `runtime.onboarding_case_value` + `data_field`: `/data-fields?uids=`.
4. `runtime.sla_clock` + `sla_milestone`: `/sla-milestones?uids=`.
5. `INSERT ... SELECT ... FROM config.workflow_step` (step instances for a version) and
   `UPDATE runtime.workflow_step_instance ... FROM config.workflow_step` (restart): read
   `/workflow-versions/{uid}/steps` and insert or update by the uids it returns.
6. `routes/milestones.py` joins `config.milestone` with `runtime.onboarding_case`: read the version's
   milestones and match in Python.

## Caching WFR may do

* A published snapshot, by version uid, for ever (the sha256 is its ETag; it never changes).
* Event definitions, parameters, adapters, templates, data fields, customer types: about 60 s, with
  `If-None-Match`.
* Never keep `current-workflow-version` (a publish moves it) or any permission answer.

## Not covered by a route (decide in phase 2)

* `information_schema` is already gone from WFR (the clone's column lists are in this service).
* A route for `reason_code` by uid and for `workflow_step` by code (`GET /workflow-steps?codes=`)
  were not added: WFR resolves codes through `/workflow-versions/{uid}/steps`. Add them if the
  call count matters.
