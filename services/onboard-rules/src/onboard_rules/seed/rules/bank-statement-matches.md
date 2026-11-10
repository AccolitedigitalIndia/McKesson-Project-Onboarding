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

1. If bank_statement_entity_matches is no, then set send_back_reason to Bank statement mismatch.
2. Otherwise, set send_back_reason to None.

## Examples

| Example | Bank statement entity matches application | Send-back reason |
| --- | --- | --- |
| Same entity | Yes | None |
| Different entity | No | Bank statement mismatch |
| Same entity again | Yes | None |
| Different entity again | No | Bank statement mismatch |

## Notes

Chris's example. Sample data: the details are placeholders.
