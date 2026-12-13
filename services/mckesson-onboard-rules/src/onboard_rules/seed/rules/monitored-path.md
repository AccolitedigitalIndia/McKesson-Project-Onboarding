---
id: monitored-path
name: Monitored path for large accounts
kind: decision rule
owner: Sales Ops
version: 1
effective: 2026-01-01
uses: [health_system, annual_spend]
produces: [path]
---

## What It Does

Decides whether a case follows the monitored path, where an onboarding specialist watches each step, or the automated path.

## Rule

1. If the customer is a health system, use the monitored path.
2. If annual spend is more than $20,000,000, use the monitored path.
3. Otherwise, use the automated path.

## Examples

| Example             | Health system | Annual spend | Path      |
| ------------------- | ------------- | ------------ | --------- |
| Small clinic        | No            | $2,000,000   | Automated |
| Small health system | Yes           | $5,000,000   | Monitored |
| Just over the line  | No            | $20,000,001  | Monitored |
| Exactly on the line | No            | $20,000,000  | Automated |

## Notes

From the Sales Ops future-state session, October 2026. The threshold was given as roughly $20M and needs confirming. Sample data: the threshold is a placeholder.
