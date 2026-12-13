---
id: sla-due-date
name: SLA due date and escalation
kind: decision table
owner: Onboarding Operations (suggested)
version: 1
uses: [step, start_date, sap_account_type, distribution_type]
produces: [due_date, escalation_threshold]
---

## What It Does

Sets the due date and the escalation threshold for each onboarding step. Today there is no end-to-end SLA, so stalled cases are not flagged.

## Rule

1. If step is underwriting review, then set due_date to start_date plus 2 days.
2. If distribution_type is secondary and step is end to end, then set due_date to start_date plus 14 days.
3. Otherwise, set due_date to start_date plus [SLA duration for the step].
4. Otherwise, set escalation_threshold to [to be set].

## Examples

| Example | Step | Start | Due |
| --- | --- | --- | --- |
| Underwriting review | S5.2 | Day 0 | Day 2 (stated SLA) |
| Secondary-distribution customer | End to end | Day 0 | No later than day 14 (expectation) |

## Notes

Underwriting review has a stated SLA of 2 days. For secondary distribution customers, the expectation is two weeks or less overall. Other step values are not documented. The due date is counted in business hours once Provider business hours are configured; until then, calendar days. The escalation threshold is the point at which the case is flagged and escalated to the onboarding manager. The clock pauses while the case is waiting on the customer (the pause statuses are still being specified); this is not expressed in the steps above.

Why it matters: SLA values are one of the things the business changes most often, so they belong in a rule or reference table, not in code. Two design choices are still open: whether SLAs are enforced at runtime (alerts fire) or only observed for reporting, and when Provider business hours get configured in Salesforce.

Open: SLA durations for the other steps, the escalation thresholds, and who owns configuring Provider business hours. The underwriting dollar-threshold phone escalation exists today, but its value is not documented.

Status: partly documented.

Source: orchestrator experiment spec (S5.2, Rules Engine Catalog), Workstream 08.
