---
description: Save an edit to a rule that already has a draft
argument-hint: [rule name and what to change]
---

Save an edit to an existing rule draft: $ARGUMENTS

If no rule was named, list rules with status draft or rejected (list_rules) and ask which one.
Read it (get_rule) and restate the edit in plain English; get a confirmation before writing. Save
the complete new file with update_rule_draft, putting what the user asked for in the note. Do not
edit a rule that is submitted or owned by another team (it has a source line). Report the checks
in plain words, fix errors, and show the change as a short before/after with any examples that
changed.
