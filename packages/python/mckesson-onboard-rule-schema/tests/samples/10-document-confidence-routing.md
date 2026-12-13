---
id: document-confidence-routing
name: Document extraction confidence routing
kind: decision rule
owner: Onboarding Operations / AI governance (suggested)
version: 1
uses: [document_type, extraction_confidence, validation_result, auto_apply_enabled]
produces: [review_route]
---

## What It Does

Decides whether a value that AI read from an uploaded document is applied automatically or sent to a person for review.

## Rule

1. If validation_result is failed, then set review_route to human_review.
2. If extraction_confidence is below [threshold], then set review_route to human_review.
3. If auto_apply_enabled is no, then set review_route to human_review.
4. Otherwise, set review_route to auto_apply.

## Examples

| Example | Confidence | API validation | Day-one result |
| --- | --- | --- | --- |
| Clear DEA scan | High | Passed | human_review (default) |
| Blurry fax of a state license | Low | Passed | human_review |
| Clear scan, NPI not found | High | Failed | human_review |

## Notes

The deterministic validation covers DEA, NPI Registry, state license, HIBCC and address. On day one every extraction goes to human_review, because no customer-impacting decision is fully autonomous in v1; auto_apply_enabled is the setting that models this, and it is added to the facts used. Over time, once accuracy is measured, high-confidence extractions may move to auto_apply.

Why it matters: the extraction engine only reads values. A separate API call verifies them. This rule is where the human-in-the-loop commitment becomes explicit and adjustable: loosening the threshold later is a rule change with an approval and an audit trail, not a code change. Every extraction is logged with the document, values, confidence, model version and human approval status.

Open: the confidence threshold, and the accuracy bar at which auto_apply is allowed.

Status: partly documented.

Source: Baseline Brief, section 7 (AI components, confidence routing, human-in-the-loop posture).
