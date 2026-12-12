"""evaluate_facts: every fact of the snapshot, true or false.

Each fact is worked out once, from the state and the facts it uses. A fact that is scoped to an
account, a value, a document or a form is worked out here for the onboarding as a whole: the
per-item evaluation comes with the step instances.
"""

from __future__ import annotations

from workflow_engine.condition_eval import EvalContext


def evaluate_facts(ctx: EvalContext) -> dict[str, bool]:
    return {fact.fact_key: ctx.fact(fact.fact_key) for fact in ctx.snapshot.facts}
