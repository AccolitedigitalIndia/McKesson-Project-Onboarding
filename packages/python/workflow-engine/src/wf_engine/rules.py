"""RuleEvaluator: how the controller asks the rule engine.

evaluate(rule, state) returns whether the rule is satisfied and which inputs it read, so a
rule-based fact can tell that its inputs changed.
"""
