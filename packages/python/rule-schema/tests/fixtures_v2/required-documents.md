---
id: required-documents
name: Required documents
kind: data requirement
owner: Onboarding
version: 1
effective: 2026-01-01
match: all
uses: [archetype, license_state]
produces: [required_documents]
lists: [documents-per-archetype]
---

## What It Does

Decides which documents to ask the customer for.

## Rule

1. Always, add the required_documents in documents-per-archetype for archetype to required_documents.
2. Always, add State license copy to required_documents.

## Examples

| Example | Customer type | License state | Required documents |
| --- | --- | --- | --- |
| GPO in Texas | GPO | Texas | W-9, State license copy |
| Pharmacy in Ohio | Independent pharmacy | Ohio | W-9, Bank statement, State license copy |

## Notes

Sample data.
