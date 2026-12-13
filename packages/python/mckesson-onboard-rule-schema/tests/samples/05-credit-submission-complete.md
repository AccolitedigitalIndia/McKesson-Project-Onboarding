---
id: credit-submission-complete
name: Credit submission complete
kind: decision rule
owner: Credit / Underwriting (suggested)
version: 1
uses: [documents_received, enhanced_docs_required]
produces: [package_complete, missing_documents]
---

## What It Does

Decides whether the customer's financial package is complete enough to send to underwriting. Underwriting rejects partial packages, so sending one wastes time.

## Rule

1. If enhanced_docs_required is no, then set missing_documents to [standard financial documents] minus documents_received.
2. If enhanced_docs_required is yes, then set missing_documents to [standard and enhanced financial documents] minus documents_received.
3. If missing_documents is empty, then set package_complete to yes.
4. If missing_documents is not empty, then set package_complete to no and flag hold_submission.

## Examples

| Example | Received | Result |
| --- | --- | --- |
| Everything in | All required documents | Complete, send to underwriting |
| Bank statements missing | All except bank statements | Not complete; request bank statements; continue master data |

## Notes

A step may use an outcome set by an earlier step (missing_documents). When anything is missing, the submission is held and master data work continues in parallel.

Why it matters: this is one of the documented failure modes. Holding the credit step while advancing master data keeps the case moving instead of stalling serially, which is where much of the 48-day average comes from. The customer-document wait alone averages around 18 days.

Open: the required document list. The Baseline Brief names the categories (P&L, bank statements, insurance, AR aging, voided checks) but not which are required for which case.

Status: partly documented.

Source: orchestrator experiment spec (S2.3, Known Failure Modes) and Baseline Brief, Data scope.
