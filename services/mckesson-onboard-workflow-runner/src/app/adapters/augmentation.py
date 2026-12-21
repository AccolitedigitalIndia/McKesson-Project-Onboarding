"""The augmentation score of workflow v2, step 1: are the lookups' results good enough to go on?

The score is computed once all the data is in (the lookups and the HIN). Its answer is raised as
``onboard.augmentation.scored`` with the outcome as the status, ``satisfied`` or ``not_satisfied``;
the event records it as a decision (``augmentation``), which the step's facts read.

TODO(score): the logic is NOT defined yet (it is a placeholder in the requirement). Today the
simulation says ``satisfied`` every time. In ``manual`` mode a person gives the answer in the
Workflow Test Console, so both branches can be tried. The real rule will read the lookups' results
(``lexisnexis_result``, ``hibcc_result``, ``npi_result``) and what Sales entered.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.adapters.base import (
    AdapterContext,
    AdapterOperation,
    AdapterResult,
    HumanOption,
    HumanTask,
)


class NoInputs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScoreAugmentation(AdapterOperation):
    key = "augmentation.score"
    inputs_model = NoInputs
    response_event = "onboard.augmentation.scored"

    def human_task(self, ctx: AdapterContext) -> HumanTask:
        """TODO(score): HARD-CODED human task, in place of the score (see ``HumanTask``)."""
        return HumanTask(
            title="Augmentation score: is the data good enough?",
            context={},
            options=(
                HumanOption("satisfied", "Satisfied"),
                HumanOption("not_satisfied", "Not satisfied"),
                HumanOption("error", "Unexpected error"),
            ),
        )

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        ok = await self.client.satisfied(tenant_code=ctx.tenant_code)
        return AdapterResult("satisfied" if ok else "not_satisfied")
