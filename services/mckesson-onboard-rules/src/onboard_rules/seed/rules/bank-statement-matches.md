---
id: bank-statement-matches
name: Bank statement matches entity
kind: data validation
owner: Credit
version: 1
effective: 2026-01-01
uses: [bank_statement_entity_matches]
produces: [send_back_reason]
---

## What It Does

Checks that the bank statement is for the legal entity on the application, and sends the case back if it is not.

## Rule

1. If the bank statement entity matches application is no, send the case back with the reason Bank statement mismatch.
2. Otherwise, there is no reason to send the case back.

## Examples

| Example                | Bank statement entity matches application | Send-back reason        |
| ---------------------- | ----------------------------------------- | ----------------------- |
| Same entity            | Yes                                       | None                    |
| Different entity       | No                                        | Bank statement mismatch |
| Same entity again      | Yes                                       | None                    |
| Different entity again | No                                        | Bank statement mismatch |

## Notes

Chris's example. Sample data: the details are placeholders.
