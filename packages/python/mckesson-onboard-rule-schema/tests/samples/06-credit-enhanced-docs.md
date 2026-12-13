---
id: credit-enhanced-docs
name: Enhanced credit documentation
kind: decision rule
owner: Credit / Underwriting (suggested)
version: 1
effective: [to be set]
uses: [est_drug_spend]
produces: [enhanced_docs_required]
---

## What It Does

Decides whether a customer needs the heavier credit documentation path, based on how much they expect to spend. The more a customer buys, the more credit scrutiny applies.

## Rule

1. If est_drug_spend is above [$250K or $300K, to be confirmed], then set enhanced_docs_required to yes.
2. Otherwise, set enhanced_docs_required to no.

## Examples

| Example | Estimated spend | Result |
| --- | --- | --- |
| Small practice | $80K | Standard documentation |
| Just under | $299K | Standard documentation |
| Mid-size practice | $400K | Enhanced documentation |

## Notes

Examples use $300K as a placeholder. At a $250K threshold, the $299K example would flip to enhanced. That gap is exactly why the threshold needs confirming.

Why it matters: the result changes the document set requested from the customer and sets expectations for underwriting. Underwriting's stated turnaround is 2 days, but 3 to 4 weeks is common when extra documentation is needed. This is the most obvious business-owned threshold, so it is changed through an approved rule, not by editing code. It also needs an effective date: "which threshold applied when this account was underwritten" has to be answerable years later.

Open: the documents describe this threshold inconsistently as $250K and $300K. Confirm the correct value and its owner before approving this rule.

Status: partly documented.

Source: Production Shape opinion ("Why it fits") and orchestrator experiment spec (S5.2, Example 1).
