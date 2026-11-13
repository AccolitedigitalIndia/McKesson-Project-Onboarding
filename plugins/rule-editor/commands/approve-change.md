---
description: Reviewers: approve a change that is waiting for review
---

For reviewers. If they have not said which change, show the review queue (get_pending_approvals)
and ask. Read the rule (get_rule) and give a short before/after and anything the checks found
(validate_rule). Ask for the date the change takes effect, and confirm: "Approve <rule name>,
effective <date>?". Only after they say yes, call approve_rule (add their comment if they gave
one). Tell them the result in plain words. If the service refuses (for example it is their own
change), explain why.
