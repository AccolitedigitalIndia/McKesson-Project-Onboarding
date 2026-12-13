"""The value check: ``value_sources.check_value`` (step S07).

Asks whether one value of the onboarding is valid (a DEA number, a license state, a license type).
The answer is raised as ``value_sources.value.checked`` with the outcome as the status
(``passed`` or ``failed``) and the field as data, which the event's ``record_value_check``
action writes to the current value. The inputs name the field only: the value itself stays in
the database, and a real check reads it there by the onboarding.

TODO(adapter): SIMULATED only (``SimulatedValueClient``): every value passes. The real checks (the
DEA registry, the state license board), what a failure sends back, and a review task for a person
are still to do (TODO(value-check-review)). Which fields S07 checks is the ``fields`` of its
action, and is an open question.
"""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.base import (
    AdapterContext,
    AdapterOperation,
    AdapterResult,
    HumanOption,
    HumanTask,
)

CHECK_EVENT = "value_sources.value.checked"


class ValueToCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_key: str = Field(min_length=1)


class ValueCheckClient(Protocol):
    async def check(self, field_key: str) -> bool: ...


class SimulatedValueClient:
    """TODO(adapter): a stand-in for the real checks: every value is valid."""

    async def check(self, field_key: str) -> bool:
        return True


class CheckValue(AdapterOperation):
    key = "value_sources.check_value"
    inputs_model = ValueToCheck
    response_event = CHECK_EVENT
    inputs: ValueToCheck
    client: ValueCheckClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        ok = await self.client.check(self.inputs.field_key)
        return AdapterResult("passed" if ok else "failed")

    def human_task(self, ctx: AdapterContext) -> HumanTask:
        """TODO(adapter): HARD-CODED human task, in place of the real checks (see ``HumanTask``).
        The person says whether the value is valid. The value itself is not shown (it is personal
        data): it is on the onboarding."""
        return HumanTask(
            title="Value check: is this value valid?",
            context={"Field": self.inputs.field_key},
            options=(
                HumanOption("passed", "Passed"),
                HumanOption("failed", "Failed"),
                HumanOption("error", "Unexpected error"),
            ),
        )

    def event_data(self) -> dict[str, str]:
        return {"field_key": self.inputs.field_key}
