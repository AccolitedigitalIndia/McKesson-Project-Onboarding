---
id: shell-account-eligible
name: Shell account eligibility
kind: decision rule
owner: Master Data (suggested)
version: 1
uses: [account_hierarchy, account_request_type, open_case_count, underwriting_status, parent_account_number]
produces: [shell_account_eligible]
---

## What It Does

Decides whether master data may create a "shell account" early. A shell account exists in Vistex with credit and pricing fields left empty, so downstream work can continue while underwriting is still running.

## Rule

1. If underwriting_status is approved, then set shell_account_eligible to no.
2. If account_hierarchy is child and parent_account_number is not issued, then set shell_account_eligible to no.
3. [Further conditions based on account_request_type and open_case_count are not documented.]
4. Otherwise, set shell_account_eligible to yes.

## Examples

| Example | Situation | Result |
| --- | --- | --- |
| Parent, credit under review | Request raised, not approved | Eligible (draft) |
| Child, parent not created | Fails rule 3 | Not eligible |
| Credit already approved | Full account can be created | Not needed |

## Notes

Draft logic, to be confirmed. The SAP account request must already be raised, and underwriting must not yet be approved. A child account is eligible only when its parent account already exists (see account-sequencing); parent_account_number is added to the facts used to express that link.

Why it matters: shell accounts are a workaround for the serial credit bottleneck on Provider. They let declaration letters, GPO documents and other work proceed in parallel. The documented risk is silent completion: when underwriting finishes, nothing tells master data to return to the account. So the orchestrator must always emit a notification action when a shell account exists and underwriting approves.

Open: the real eligibility conditions. The inputs are listed in the source, but the logic is not.

Status: partly documented.

Source: orchestrator experiment spec (S5.3, Glossary, Known Failure Modes).
