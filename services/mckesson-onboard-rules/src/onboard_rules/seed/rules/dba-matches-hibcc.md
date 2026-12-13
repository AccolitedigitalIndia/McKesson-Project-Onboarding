---
id: dba-matches-hibcc
name: DBA name matches HIBCC
kind: data validation
owner: Onboarding
version: 1
effective: 2026-01-01
uses: [dba_matches_hibcc]
produces: [send_back_reason]
---

## What It Does

Sends the case back if the DBA name does not match the HIBCC record.

## Rule

1. If DBA name matches HIBCC is no, send the case back with the reason DBA name mismatch.
2. Otherwise, there is no reason to send the case back.

## Examples

| Example          | DBA name matches HIBCC | Send-back reason  |
| ---------------- | ---------------------- | ----------------- |
| Names match      | Yes                    | None              |
| Names differ     | No                     | DBA name mismatch |
| Another match    | Yes                    | None              |
| Another mismatch | No                     | DBA name mismatch |

## Notes

Sample data: the send-back reason wording is a placeholder.
