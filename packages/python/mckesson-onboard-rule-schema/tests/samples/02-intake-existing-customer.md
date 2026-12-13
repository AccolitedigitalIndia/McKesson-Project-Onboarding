---
id: intake-existing-customer
name: Existing customer path
kind: decision rule
owner: Onboarding Operations (suggested)
version: 1
uses: [existing_customer]
produces: [intake_path, assumption_flag]
---

## What It Does

Decides whether the standard intake form can be used at all. A customer who already holds a McKesson account number cannot use it.

## Rule

1. If existing_customer is not stated, then assume existing_customer is no and flag assumption_flag.
2. If existing_customer is no, then set intake_path to standard.
3. If existing_customer is yes, then set intake_path to manual.

## Examples

| Example | existing_customer | Path | Flag |
| --- | --- | --- | --- |
| New practice, status known | false | standard | None |
| Status not provided by sales | not stated | standard | Assumed false |
| Customer already has an account number | true | manual | Route to specialist |

## Notes

Assume steps are applied before the other steps are checked. When existing_customer is yes, the case is routed to the onboarding specialist (routing is not an outcome of this rule).

Why it matters: the documents prefer moving forward on a flagged assumption over stopping to ask. The cost of being wrong is real: if the customer turns out to be existing, the plan built on the assumption is void and the case becomes manual. The flag makes that risk visible early.

Status: documented.

Source: Account Classification Vocabulary and Known Failure Modes in the orchestrator experiment spec.
