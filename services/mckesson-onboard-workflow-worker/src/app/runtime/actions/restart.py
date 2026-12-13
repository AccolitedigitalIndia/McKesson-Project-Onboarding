"""``restart_step``: a new run of a step, so its actions run again.

Used by ``onboard.setup.restarted``, the event a staff member raises by completing the task that
a failed validation created (see ``adapters/onboarding.py``). The step's one instance goes back to
``started`` with the next ``run_no`` (the database allows one instance for each scope), and the
actions the controller plans carry that run number in their key, so they are queued again. The
events of the earlier run that the restart lists (``forget_events``) no longer count (``view.py``),
its ``clear_values`` are no longer current, and the events it had scheduled are cancelled, so the
step's actions wait for each other again, in order.
"""

from __future__ import annotations

from mckesson_db.workflow_constants import EventActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field

from app.errors import ApiError
from app.repository.intake import coerce
from app.runtime.actions.base import ActionExecutor, Context

log = get_logger(__name__)


class RestartStepParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: str = Field(pattern=r"^S[0-9]{2}$")  # the step's code
    # Yes/no data fields set back to "no" by the restart (the failure markers of a lookup: the
    # step runs the lookup again, so its failure no longer holds).
    reset_values: list[str] = Field(default_factory=list)
    # The events of the earlier run that stop counting once the step has restarted (SQL LIKE
    # patterns on the event type; ``%`` is any text). The snapshot (``repository/view.py``) reads
    # this from the restart event's definition: an event that matches no longer counts if it came
    # before the latest restart event. None by default; S01's restart lists ``onboard.%``.
    forget_events: list[str] = Field(default_factory=list)
    # Values (of any type) the earlier run recorded that no longer count: a lookup's answer, so
    # the lookup is asked again and the facts that wait for it are false until it answers.
    clear_values: list[str] = Field(default_factory=list)


class RestartStep(ActionExecutor):
    action_type = EventActionType.RESTART_STEP
    params_model = RestartStepParams
    params: RestartStepParams

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        restarted = await ctx.repo.restart_step(case, self.params.step)
        if restarted and self.params.reset_values:
            fields = await ctx.repo.data_fields(self.params.reset_values)
            for key in self.params.reset_values:
                field = fields.get(key)
                pair = coerce(field.data_type, False) if field is not None else None
                if field is None or pair is None:
                    raise ApiError(422, "invalid_reset_value", f"{key} is not a yes/no data field")
                await ctx.repo.record_value(
                    case, field, pair[0], pair[1], "system", ctx.definition.source_system
                )
        if restarted and self.params.clear_values:
            cleared = await ctx.repo.clear_values(case, self.params.clear_values)
            log.info("values_cleared", step=self.params.step, count=cleared)
        log.info(
            "step_restarted" if restarted else "step_restart_skipped",
            step=self.params.step,
            onboarding_case_uid=str(case.uid),
        )
