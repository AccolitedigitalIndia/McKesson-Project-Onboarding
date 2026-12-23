"""What the saved onboarding settings change in a case (MPL-1081 / MPL-1082).

Two pure pieces, no I/O:

* ``apply_onboarding_settings``: the published snapshot with the current required opportunity
fields.
  The snapshot is cached and shared (one per published version): it is never changed, a changed
  copy is made. The default list gives the same object back.
* ``lookup_plan``: how one lookup source is called (tries, time per try, wait between tries), cut
  down so it can never outlast the executor's send budget.

The release check (the Sales release and the contact email check) is not read by any code path to
skip a check: the workflow's facts always require both. ``apply_onboarding_settings`` only reports a
setting that says otherwise, and behaves as if it said true.

``dnb`` (D&B) is stored and shown in the settings only: there is no adapter for it yet, so nothing
here or in the executor reads it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mckesson_logging import get_logger
from pydantic import ValidationError
from shared_api.onboarding_settings import DEFAULTS, LookupSetting, OnboardingSettings
from workflow_engine.snapshot import Snapshot
from workflow_engine.snapshot.models import Action, Fact, Step

log = get_logger(__name__)

MANDATORY_FACT = "mandatory_fields_present"
# params keys that carry the Sales review's list of the mandatory fields: what the "Missing fields"
# line of the review lists, and what Sales is asked to correct. Only a list equal to the default
# list is the mandatory list; any other (the contact email alone) is left as it is.
_LIST_KEYS = ("missing", "ask_values")
# The lookups of a send may use at most this much of the send budget; the rest is the margin for
# the database work around them and for a cold read of the settings (up to one service timeout).
BUDGET_MARGIN_SECONDS = 15.0
MIN_TIMEOUT_SECONDS = 1.0

_DEFAULT_REQUIRED = list(DEFAULTS.required_fields)

# One changed copy per (snapshot, list): the copy is not made again for every evaluation. The value
# keeps the snapshot it was made from, so an entry is used only for that very object.
_OVERLAYS: dict[tuple[int, tuple[str, ...]], tuple[Snapshot, Snapshot]] = {}
MAX_CACHED = 32


def _rewrite_lists(value: Any, required: list[str]) -> Any:
    """``value`` with every default mandatory-fields list replaced (a new structure)."""
    if isinstance(value, dict):
        return {
            k: list(required)
            if k in _LIST_KEYS and v == _DEFAULT_REQUIRED
            else _rewrite_lists(v, required)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_rewrite_lists(item, required) for item in value]
    return value


def _present_expression(expression: dict[str, Any]) -> bool:
    items = expression.get("all")
    return isinstance(items, list) and all(
        isinstance(i, dict) and set(i) == {"value_present"} for i in items
    )


def _changed_copy(snapshot: Snapshot, required: list[str]) -> Snapshot:
    facts: list[Fact] = []
    for fact in snapshot.facts:
        if fact.fact_key == MANDATORY_FACT:
            if not _present_expression(fact.expression):
                raise ValueError("the mandatory-fields fact is not a list of value_present")
            fact = fact.model_copy(
                update={"expression": {"all": [{"value_present": f} for f in required]}}
            )
        facts.append(fact)
    steps: list[Step] = []
    for step in snapshot.steps:
        actions: list[Action] = [
            action.model_copy(update={"params": _rewrite_lists(action.params, required)})
            if _has_lists(action.params)
            else action
            for action in step.actions
        ]
        steps.append(step.model_copy(update={"actions": actions}))
    return snapshot.model_copy(update={"facts": facts, "steps": steps})


def _has_lists(value: Any) -> bool:
    if isinstance(value, dict):
        return any(
            (k in _LIST_KEYS and v == _DEFAULT_REQUIRED) or _has_lists(v) for k, v in value.items()
        )
    if isinstance(value, list):
        return any(_has_lists(i) for i in value)
    return False


def apply_onboarding_settings(snapshot: Snapshot, settings: OnboardingSettings) -> Snapshot:
    """The snapshot as the current settings make it. Never raises: a settings problem must not stop
    cases, so a copy that cannot be made is logged and the snapshot is served as it is."""
    check = settings.release_check
    if not (check.sales_release_required and check.contact_email_check):
        # not possible through the API (phase 1 refuses it); a manual edit of the database. The
        # workflow's facts require both whatever this says.
        log.error("release_check_setting_ignored")
    required = list(settings.required_fields)
    if required == _DEFAULT_REQUIRED:
        return snapshot
    if not any(f.fact_key == MANDATORY_FACT for f in snapshot.facts):
        return snapshot  # another workflow: nothing here to change
    key = (id(snapshot), tuple(required))
    cached = _OVERLAYS.get(key)
    if cached is not None and cached[0] is snapshot:
        return cached[1]
    try:
        changed = _changed_copy(snapshot, required)
    except (ValueError, KeyError, TypeError, ValidationError) as exc:
        log.error(
            "onboarding_settings_overlay_failed",
            workflow_key=snapshot.workflow_key,
            version_no=snapshot.version_no,
            error_type=type(exc).__name__,
        )
        return snapshot
    if len(_OVERLAYS) >= MAX_CACHED:
        _OVERLAYS.clear()
    _OVERLAYS[key] = (snapshot, changed)
    return changed


@dataclass(frozen=True)
class LookupPlan:
    attempts: int
    timeout_seconds: float
    backoff_seconds: float
    clamped: bool = False

    def worst_case_seconds(self) -> float:
        return self.attempts * self.timeout_seconds + (self.attempts - 1) * self.backoff_seconds


def lookup_plan(setting: LookupSetting, send_budget_seconds: float) -> LookupPlan:
    """How to call a source, never longer than ``send_budget_seconds - 15`` in the worst case:
    fewer tries first, then a shorter try. ``clamped`` says the setting was cut down."""
    limit = max(send_budget_seconds - BUDGET_MARGIN_SECONDS, MIN_TIMEOUT_SECONDS)
    attempts = setting.max_attempts
    timeout = float(setting.timeout_seconds)
    backoff = float(setting.backoff_seconds)
    plan = LookupPlan(attempts, timeout, backoff)
    while plan.attempts > 1 and plan.worst_case_seconds() > limit:
        plan = LookupPlan(plan.attempts - 1, timeout, backoff)
    if plan.worst_case_seconds() > limit:
        plan = LookupPlan(1, limit, backoff)
    if plan.attempts != attempts or plan.timeout_seconds != timeout:
        plan = LookupPlan(plan.attempts, plan.timeout_seconds, plan.backoff_seconds, clamped=True)
    return plan
