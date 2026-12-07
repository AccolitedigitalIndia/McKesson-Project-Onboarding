---
description: Run a rule against a customer case and show which statement decided
argument-hint: [rule name] [facts, e.g. annual spend $21,000,001, not a health system]
---

Evaluate a rule for this case: $ARGUMENTS

If no rule was named, call list_rules and ask which one. Turn the user's description into facts using the
rule's `uses` (get_fact_catalog gives labels and allowed values), call evaluate_rule, and explain the outcome
and the deciding statement in plain words. Report the status as it is: if it is
decided_without_all_facts, say which fact is missing and that the answer is provisional. If the rule
cannot run or no statement applied, say so and do not guess.
