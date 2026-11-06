---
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

1. Always ask for the documents listed for the customer's archetype in the Documents per archetype list.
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
