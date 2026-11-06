---
description: Check a rule for errors and conflicts without saving anything
argument-hint: [rule name]
---

Check a rule without saving it: $ARGUMENTS

If no rule was named, ask which one. Read it (get_rule) and run validate_rule on its current
text, or on the wording the user is trying out. This does not save or change anything. Explain
errors and warnings in plain words; a boundary warning means an example is missing. If the check
stops at errors, say the overlap check has not run yet. Name any rules that may overlap and ask
which should win. Do not claim a check passed unless the result says so.
