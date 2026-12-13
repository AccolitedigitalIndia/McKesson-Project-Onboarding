---
id: controlled-substance-limits
name: Controlled-substance limits
kind: decision rule
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [license_state, license_type]
produces: [controlled_substances_allowed]
---

## What It Does

Decides whether a license holder is authorized for controlled substances.

## Rule

1. If the license state is Ohio and the license type is APRN, controlled substances allowed is no.
2. If the license state is Colorado and the license type is Physician assistant, controlled substances allowed is no.
3. If the license state is Utah and the license type is Nurse practitioner, controlled substances allowed is no.
4. Otherwise, controlled substances allowed is yes.

## Examples

| Example                      | License state | License type        | Controlled substances allowed |
| ---------------------------- | ------------- | ------------------- | ----------------------------- |
| Ohio APRN                    | Ohio          | APRN                | No                            |
| Colorado physician assistant | Colorado      | Physician assistant | No                            |
| Utah nurse practitioner      | Utah          | Nurse practitioner  | No                            |
| Texas MD                     | Texas         | MD                  | Yes                           |
| Utah MD                      | Utah          | MD                  | Yes                           |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.

Hedged limits: for Colorado and Utah the document says these are not authorized "under the recorded rule" without saying what that rule is. For Ohio APRNs it only says that the OneNote it cites records no controlled-substance authorization. The wording is kept as the source gives it.

The document lists only the exclusions. Rule 4, which treats everyone else as allowed, is an assumption that needs confirming.
