---
id: attestation-request
name: Attestation request
kind: data requirement
owner: Compliance
version: 1
effective: 2026-01-01
uses: [address_check_result]
produces: [attestation_required]
---

## What It Does

Asks the customer for an attestation letter when the license address check says one would be accepted.

## Rule

1. If the address check result is Attestation accepted, ask the customer for an attestation letter.
2. Otherwise, do not ask for an attestation letter.

## Examples

| Example                       | Address check result | Attestation required |
| ----------------------------- | -------------------- | -------------------- |
| Address matches               | Match                | No                   |
| Attestation would be accepted | Attestation accepted | Yes                  |
| Mismatch is blocked           | Blocked              | No                   |
| No address check needed       | Not required         | No                   |

## Notes

This is an OnBoard rule that depends on the regulatory License address check rule.
