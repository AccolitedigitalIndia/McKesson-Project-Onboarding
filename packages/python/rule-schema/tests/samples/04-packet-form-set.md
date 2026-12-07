---
id: packet-form-set
name: DocuSign packet form set
kind: decision table
owner: Onboarding Operations / form packet owner (suggested)
version: 1
match: all
uses: [sap_account_type, specialty, account_hierarchy, gpo_type, designations]
produces: [form_set]
---

## What It Does

Decides which forms go into the customer's DocuSign onboarding packet. This is a classic decision table: a form list chosen by a combination of account attributes.

## Rule

1. If account_hierarchy is child, then add 11-form child packet to form_set.
2. If account_hierarchy is parent, then add [base packet for the account type and specialty] to form_set.
3. [Add the matching GPO enrollment forms when a GPO type applies.]
4. If designations includes MID, then add [MID forms] to form_set and add data sharing agreement to form_set.

## Examples

| Example | Account type | Hierarchy | Designations | Result |
| --- | --- | --- | --- | --- |
| Oncology child site | ONCL | child | none | 11 forms |
| Urology child site | MSPL | child | none | 11 forms |
| Oncology parent | ONCL | parent | none | [form list to be confirmed] |
| Oncology parent with MID | ONCL | parent | MID | [base list + MID forms + data sharing agreement] |

## Notes

Every step that applies adds its forms (match: all). A child account always gets an 11-form packet, whatever the specialty. A parent packet ranges from 11 to 17 forms depending on the account. Each designation (MID, 340B, 3PL and others) adds its own forms.

Why it matters: the form catalog changes often, with annual and quarterly updates as manufacturer documents go stale. Part of this is reference data (the list of forms) rather than logic (which list applies). Expect a small decision table plus a governed form catalog behind it. Oncology packets run 60-70 pages and abandonment is a known failure mode.

Open: the actual form lists per specialty and designation. They are probably in the specialty onboarding PDFs (urology, ophthalmology), which still need to be read. Also confirm who owns the form catalog.

Status: partly documented.

Source: orchestrator experiment spec (S3.1, Account Classification Vocabulary, Glossary) and the Production Shape opinion.
