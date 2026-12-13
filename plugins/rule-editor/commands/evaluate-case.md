---
description: Run a customer case through every rule
argument-hint: [facts about the customer]
---

Run this case through every rule: $ARGUMENTS

Turn the description into facts (get_fact_catalog), call evaluate_case_all_rules, and report each outcome with
the rule and statement that decided it. Separate firm outcomes from those with status
decided_without_all_facts or no_statement_applied, and list the facts that are still needed.
