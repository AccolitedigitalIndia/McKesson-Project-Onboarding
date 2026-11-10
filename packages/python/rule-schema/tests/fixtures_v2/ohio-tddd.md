---
id: ohio-tddd
name: Ohio TDDD
kind: data validation
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [license_state, tddd_exemption_signed, tddd_exemption_date, evaluation_date]
produces: [tddd_requirement_met]
---

## What It Does

Checks the Ohio TDDD requirement.

## Rule

1. If license_state is not Ohio, then set tddd_requirement_met to yes.
2. If tddd_exemption_signed is yes and tddd_exemption_date is within 1 year before evaluation_date, then set tddd_requirement_met to yes.
3. Otherwise, set tddd_requirement_met to no.

## Examples

| Example | License state | TDDD exemption signed | Exemption date | Evaluation date | TDDD requirement met |
| --- | --- | --- | --- | --- | --- |
| Not Ohio | Texas | No |  | 2026-12-01 | Yes |
| Signed 11 months before | Ohio | Yes | 2026-01-15 | 2026-12-01 | Yes |
| Signed 13 months before | Ohio | Yes | 2025-11-15 | 2026-12-01 | No |

## Notes

Sample data.
