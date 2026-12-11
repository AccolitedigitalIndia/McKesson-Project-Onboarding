"""``restart_step``: a new run of a step, so its actions run again.

Used by ``onboard.setup.restarted``, the event a staff member raises by completing the task that
a failed validation created (see ``adapters/onboarding.py``). The step's one instance goes back to
``started`` with the next ``run_no`` (the database allows one instance for each scope), and the
actions the controller plans carry that run number in their key, so they are queued again. The
``onboard.*`` events of the earlier run no longer count (``view.py``), so the step's actions wait
for each other again, in order.
"""

from __future__ import annotations

from mckesson_db.workflow_constants import EventActionType
from onboard_logging import get_logger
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
        log.info(
            "step_restarted" if restarted else "step_restart_skipped",
            step=self.params.step,
            onboarding_case_uid=str(case.uid),
        )
