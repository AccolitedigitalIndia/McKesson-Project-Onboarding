---
id: account-sequencing
name: Parent before child
kind: decision rule
owner: Master Data (suggested)
version: 1
uses: [account_hierarchy, parent_account_number]
produces: [can_create]
---

## What It Does

Controls the order in which accounts can be created. A child account cannot be created until its parent exists in SAP.

## Rule

1. If account_hierarchy is parent, then set can_create to yes.
2. If account_hierarchy is child and parent_account_number is issued, then set can_create to yes.
3. If account_hierarchy is child and parent_account_number is not issued, then set can_create to wait.

## Examples

| Example | Hierarchy | Parent has number | Result |
| --- | --- | --- | --- |
| Group headquarters | parent | n/a | yes |
| Clinic site, parent done | child | Yes | yes |
| Clinic site, parent pending | child | No | wait |

## Notes

A parent can be created once the other entry conditions are met.

Why it matters: many downstream triggers need every account on a project to have a number. One delayed child therefore blocks notifications for all of them. This rule gives the orchestrator a clear reason to flag a stalled child instead of leaving it idle.

Status: documented.

Source: Account Classification Vocabulary (account_hierarchy) and Known Failure Modes, "The multi-site multiplier".
