"""The intake form data classifier (Step 3): sorts the answers of the intake form by data group.

When the primary user closes the intake task, the answers are classified: each field goes to a data
group, and each team gets its part (the flow's "Classify the fields by data group; each team gets
its part"). The classifier answers by itself, so there is no person's task in ``manual`` mode: the
answer is raised as ``adapters.intake.classified`` and recorded in ``intake_classification``.

TODO(adapter): SIMULATED only (``SimulatedClassifierClient``): a fixed table of teams and groups
for the two document sets of the flow (5 teams, 3 teams). The real classifier is not decided: what
it reads (the form answers, the catalogue of Open Item Q3), what it returns, and whether it is a
service of ours or an outside system.
"""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.base import AdapterContext, AdapterOperation, AdapterResult


class IntakeToClassify(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_set: str = Field(min_length=1)  # the set the intake led to: full, small or two


class ClassifierClient(Protocol):
    async def classify(self, document_set: str) -> dict[str, Any]: ...


# team -> data group (the example teams of the flow page; the real list is the catalogue).
# Sets: full = 5 teams, small = 3, two = 2 (flow v2.2)
_TEAMS = (
    ("Licensing and compliance", "licensing"),
    ("Accounts payable", "banking"),
    ("Pharmacy operations", "pharmacy_operations"),
    ("Purchasing", "purchasing"),
    ("Receiving", "receiving"),
)
_SMALL = 3
_TWO = (
    2  # flow v2.2 shows two external teams (Open Item Q10): the set of the intake of this release
)


class SimulatedClassifierClient:
    """TODO(adapter): a stand-in for the classifier (see the module note)."""

    async def classify(self, document_set: str) -> dict[str, Any]:
        teams = (
            _TEAMS[:_TWO]
            if document_set == "two"
            else _TEAMS[:_SMALL]
            if document_set == "small"
            else _TEAMS
        )
        return {"document_set": document_set, "groups": {group: team for team, group in teams}}


class IntakeClassify(AdapterOperation):
    key = "intake.classify"
    inputs_model = IntakeToClassify
    response_event = "adapters.intake.classified"
    result_field = "intake_classification"
    inputs: IntakeToClassify
    client: ClassifierClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        answer = await self.client.classify(self.inputs.document_set)
        return AdapterResult("classified", answer, note=f"groups: {len(answer.get('groups', {}))}")
