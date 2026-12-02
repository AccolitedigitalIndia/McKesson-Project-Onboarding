---
description: Reviewers: approve or send back a submitted change
argument-hint: [rule name]
---

For reviewers only. Approve or send back a submitted change: $ARGUMENTS

1. Find the change. If no rule was named, show the review queue (get_pending_approvals) and ask
   which one. Read it with get_rule and validate_rule, and check it is not one the reviewer wrote
   themselves (the service will refuse it anyway, but say so first).
2. Walk the reviewer through it in plain English: what it does now, what it will do, the examples
   that changed, and anything the checks found. Say plainly if there are errors.
3. Ask one question at a time:
   - Approve or send back?
   - If approving: the effective date (required, for example 2026-12-01). Ask for it; do not
     guess. Ask whether they want a comment recorded with the approval.
   - If sending back: the reason (required). The author will see it.
4. Read the decision back in one sentence (for example "Approve R-007 as version 3, effective
   2026-12-01?") and wait for an explicit yes. Only then call approve_change or reject_change.
5. If the service refuses, explain why in plain words. Never retry with different values to get
   past a refusal.
6. After it works, say what happened: the new version number and date, or the sent-back reason.
