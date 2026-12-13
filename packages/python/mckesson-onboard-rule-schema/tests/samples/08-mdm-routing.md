---
id: mdm-routing
name: Master data routing
kind: decision table
owner: Master Data (suggested)
version: 1
uses: [est_drug_spend, site_count, customer_group_count, hierarchy_depth]
produces: [mdm_queue]
---

## What It Does

Decides whether an account goes to a standard master data analyst or to the senior analyst. Complex or large accounts need senior handling.

## Rule

1. If est_drug_spend is above [T1], then set mdm_queue to senior.
2. If site_count is above [T2], then set mdm_queue to senior.
3. If customer_group_count is above [T3], then set mdm_queue to senior.
4. If hierarchy_depth is above [T4], then set mdm_queue to senior.
5. Otherwise, set mdm_queue to standard.

## Examples

| Example | Profile | Result |
| --- | --- | --- |
| Single-site practice | 1 site, 1 customer group | standard |
| Health-system-sized group | Many sites, several customer groups, deep hierarchy | senior |

## Notes

Thresholds T1 to T4 are to be set. Enterprise accounts carry several customer groups at once.

Why it matters: master data is the slowest stage: about 17 days on average, with roughly 6 of those sitting idle in the queue. Routing complex accounts to the right person at the start avoids a handoff later. Master data validates around 300 required fields per account, so complexity drives real effort.

Open: T1 to T4 are not documented. Master Data would need to set them.

Status: partly documented.

Source: orchestrator experiment spec (S5.5, Rules Engine Catalog) and Baseline Brief.
