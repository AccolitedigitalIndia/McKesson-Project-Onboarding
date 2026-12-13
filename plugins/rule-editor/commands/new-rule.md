---
description: Write a brand-new rule, for example "ask Ohio customers for a TDDD license"
argument-hint: [what the new rule should do]
---

The user wants a new onboarding rule. Follow the rule-editing skill.

What they asked for: $ARGUMENTS

If that is empty, ask what the rule should decide or require. First check that no existing rule
already covers it (list_rules, get_rule); if one does, offer to change that rule instead. Check
get_fact_catalog so the rule only uses facts and outcomes that exist. Restate the rule in plain
English and get a confirmation, ask for examples including edge cases, then save it as a draft
(create_rule_draft). Report the checks in plain words and fix any errors.
