---
id: queue-priority
name: Queue prioritization by spend
kind: decision table
owner: Onboarding Operations (to be decided)
version: 1
status: proposed
uses: [est_drug_spend, days_in_queue, distribution_type]
produces: [priority]
---

## What It Does

A new rule suggested here. It decides how urgent a case is, so that high-value accounts are worked first.

## Rule

1. If est_drug_spend is above [high-value threshold], then set priority to high.
2. If distribution_type is secondary, then set priority to high.
3. If days_in_queue is above [idle limit], then raise priority one level.
4. Otherwise, set priority to normal.

## Examples

| Example | Spend | Distribution | Priority |
| --- | --- | --- | --- |
| Small practice | $80K | primary | normal |
| Very large account | $80M | primary | high |
| Secondary customer | $150K | secondary | high |

## Notes

Illustrative logic. A secondary distribution customer expects two weeks or less.

Why it matters: today there is no formal prioritization. Underwriting and master data queues run in the order work was entered, so an $80K account and an $80M account are treated the same. Priority arrives out of band, through Teams messages, "urgent" in a subject line, or manual flagging. This rule would bring it into the system. Whether priority is hard preemption or only soft ordering of the queue is an open design choice, so the rule only produces the priority, not the queue behavior.

Open: this rule does not exist today. Both thresholds, the owner, and the preemption question need a business decision.

Status: proposed.

Source: gap described in Workstream 08 (no formal prioritization today). The rule itself is a proposal.
