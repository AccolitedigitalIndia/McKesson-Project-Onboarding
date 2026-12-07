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

from app.runtime.actions.base import ActionExecutor, Context

log = get_logger(__name__)


class RestartStepParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: str = Field(pattern=r"^S[0-9]{2}$")  # the step's code


class RestartStep(ActionExecutor):
    action_type = EventActionType.RESTART_STEP
    params_model = RestartStepParams
    params: RestartStepParams

    async def execute(self, ctx: Context) -> None:
        case = ctx.require_onboarding()
        restarted = await ctx.repo.restart_step(case, self.params.step)
        log.info(
            "step_restarted" if restarted else "step_restart_skipped",
            step=self.params.step,
            onboarding_case_uid=str(case.uid),
        )
