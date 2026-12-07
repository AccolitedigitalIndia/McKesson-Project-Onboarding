---
description: Check that a rule works by running its own examples through the engine
argument-hint: [rule name, "all", or paste the rule markdown]
---

Verify: $ARGUMENTS

If the user pasted rule markdown, call verify_rule_text with it. Otherwise call verify_rule with the rule
id, or "all" if none was named.

Report the verdict first (verified, failed or cannot_run). Then:
- failed: for each failing example, give its name, what the row expects, what the engine decided and the
  statement that decided it. Say the statements and the example disagree; do not say which one is wrong.
- cannot_run: give the reason as written.
- verified: say how many examples passed, and name any statements in untested_statements, because no
  example exercises them.

Do not say a rule works unless the verdict is verified.
