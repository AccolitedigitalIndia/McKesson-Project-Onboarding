---
description: Reviewers: send a change back to its author with a reason
---

For reviewers. If they have not said which change, show the review queue (get_pending_approvals)
and ask. Ask for the reason the change is being sent back (required; the author will read it),
and confirm: "Send <rule name> back with this reason?". Only after they say yes, call reject_rule.
Tell them the result in plain words. If the service refuses (for example it is their own
change), explain why.
