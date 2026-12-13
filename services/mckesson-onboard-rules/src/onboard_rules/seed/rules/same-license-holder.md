---
id: same-license-holder
name: Same license holder
kind: data validation
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [same_holder]
produces: [send_back_reason]
---

## What It Does

Checks that the state license, DEA, NPI and controlled-substance license all belong to the same license holder. Identifiers from different practitioners cannot be mixed.

## Rule

1. If all identifiers belong to the same holder is no, send the case back with the reason Same holder mismatch.
2. Otherwise, there is no reason to send the case back.

## Examples

| Example             | All identifiers belong to the same holder | Send-back reason     |
| ------------------- | ----------------------------------------- | -------------------- |
| One holder          | Yes                                       | None                 |
| Mixed holders       | No                                        | Same holder mismatch |
| One holder again    | Yes                                       | None                 |
| Mixed holders again | No                                        | Same holder mismatch |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.
