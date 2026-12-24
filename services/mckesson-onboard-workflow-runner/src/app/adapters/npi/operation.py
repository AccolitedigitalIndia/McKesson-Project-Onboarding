"""``npi.lookup`` against the real registry, in place of the simulated one.

The same operation key, inputs and answer fields as ``lookups.NpiLookup``, so the step, the rules
and the facts do not change: ``npi_result`` holds the answer, ``npi_failed`` says the call failed.
It is registered by ``default_adapters`` when ``NPI_MODE=live``.

Any result counts as found, whatever its status (an NPI that is deactivated is still in the
registry); the status is in the answer for the rules to read. A number that cannot be an NPI (not
ten digits) is answered ``not_found`` without a call.
"""

from __future__ import annotations

import re
from typing import ClassVar

from app.adapters.base import AdapterContext, AdapterResult, HumanTask
from app.adapters.lookups import NpiLookup, NpiNumber
from app.adapters.npi.connector import NpiConnector

_NPI_FORMAT = re.compile(r"\d{10}")
INVALID_NPI_MESSAGE = "NPI must be 10 digits"


class NpiRegistryLookup(NpiLookup):
    mock: ClassVar[bool] = False

    def human_task(self, ctx: AdapterContext) -> HumanTask | None:
        return None  # the registry answers; nobody stands in for it

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        assert isinstance(self.inputs, NpiNumber) and isinstance(self.client, NpiConnector)
        if not _NPI_FORMAT.fullmatch(self.inputs.npi):
            # our own words, never the number: the note ends up in the Inbox line of the answer
            return AdapterResult(
                "not_found",
                {"found": False, "reason": "invalid_npi_format", "message": INVALID_NPI_MESSAGE},
                note=INVALID_NPI_MESSAGE,
            )
        answer = await self.client.find(self.inputs.npi, ctx)
        if answer is None:
            return AdapterResult("not_found", {"found": False})
        # ``data``: what the registry returned, in one place (the fields stay beside it, as before)
        return AdapterResult(
            "found", {"found": True, **answer, "data": dict(answer)}, self.identifiers_of(answer)
        )
