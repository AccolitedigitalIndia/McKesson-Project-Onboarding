---
id: intake-account-structure
name: Account structure and bulk upload
kind: decision rule
owner: Onboarding Operations (suggested)
version: 1
uses: [location_count, existing_parent_account, existing_customer]
produces: [account_request_type, bulk_upload]
---

## What It Does

Decides how a new customer is entered into the system: as a parent, a child, or a parent with children, and whether the locations are loaded in bulk.

## Rule

1. If existing_parent_account is yes, then set account_request_type to child_only.
2. If existing_parent_account is no and location_count is 1, then set account_request_type to parent_only.
3. If existing_parent_account is no and location_count is above 1, then set account_request_type to parent_plus_child.
4. If location_count is above 3, then set bulk_upload to yes.
5. Otherwise, set bulk_upload to no.

## Examples

| Example | Locations | Existing parent | Request type | Bulk upload |
| --- | --- | --- | --- | --- |
| Single-site practice | 1 | No | parent_only | No |
| New site for known parent | 1 | Yes | child_only | No |
| Oncology group, three sites | 3 | No | parent_plus_child | No |
| Large group | 8 | No | parent_plus_child | Yes |

## Notes

Why it matters: the request type controls how the master data case is built. For parent_plus_child, the master data case covers the parent only, and the children follow after credit and underwriting approval. A wrong value sends the case down the wrong sequence.

Open: the source says "more than three locations uses bulk upload", but its own worked example (three locations) calls three "the bulk-upload boundary". Confirm whether the cut-off is more than 3 or 3 and above.

Status: partly documented.

Source: orchestrator experiment spec, step S1.2 and Rules Engine Catalog.
