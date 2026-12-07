---
id: dea-registration
name: DEA registration
kind: data requirement
owner: Compliance
version: 1
effective: 2026-01-01
uses: [orders_controlled_substances, controlled_substances_allowed]
produces: [dea_required]
---

## What It Does

Asks for a DEA registration only when the customer orders controlled substances and the controlled-substance limits allow them.

## Rule

1. If the customer orders controlled substances and controlled substances allowed is yes, ask for a DEA registration.
2. Otherwise, do not ask for a DEA registration.

## Examples

| Example                     | Orders controlled substances | Controlled substances allowed | DEA registration required |
| --------------------------- | ---------------------------- | ----------------------------- | ------------------------- |
| Orders and allowed          | Yes                          | Yes                           | Yes                       |
| Orders but not allowed      | Yes                          | No                            | No                        |
| Does not order, allowed     | No                           | Yes                           | No                        |
| Does not order, not allowed | No                           | No                            | No                        |

## Notes

Controlled substances allowed comes from the Controlled-substance limits rule, which is a regulatory copy and read-only here.
