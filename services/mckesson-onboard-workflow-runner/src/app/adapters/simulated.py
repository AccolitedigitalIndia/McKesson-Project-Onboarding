"""A simulated lookup client, for development and tests. No real system is called.

It answers from the query alone, so a run is repeatable, and it marks every answer ``simulated`` so
it is never taken for real data. Three names let a person (or a test) choose the outcome:

* a legal name containing ``[not-found]`` (or an NPI of ``0000000000``): no such subject;
* a legal name containing ``[outage]`` (or an NPI of ``9999999999``): the system cannot answer,
  so the executor retries;
* anything else: found.

The answer holds no part of the query, so nothing personal is copied into it.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from app.adapters.base import AdapterError


# TODO(adapter): this is the only client there is. Replace it, per system, with a real client (HTTP,
# authentication, timeouts), and make sure ``WORKER_ADAPTERS=simulated`` cannot be switched on in a
# deployed environment: its answers are made up (every one says ``simulated``), and a real customer
# must never be onboarded on them.
def has_a_hin(tenant_code: str) -> bool:
    """HIBCC's simulated rule: a customer has a HIN if its tenant code ends in an odd digit."""
    last = tenant_code[-1:]
    return last.isdigit() and int(last) % 2 == 1


class SimulatedLookupClient:
    async def lookup(
        self, system: str, query: Mapping[str, Any], *, tenant_code: str
    ) -> dict[str, Any] | None:
        subject = str(query.get("legal_name") or query.get("npi") or "")
        if "[outage]" in subject or subject == "9999999999":
            raise AdapterError("simulated outage")
        if system == "hibcc":
            if not has_a_hin(tenant_code):
                return None
        elif "[not-found]" in subject or subject == "0000000000":
            return None
        digest = hashlib.sha256(f"{system}:{tenant_code}:{subject}".encode()).hexdigest()
        answer: dict[str, Any] = {"simulated": True, "system": system, "reference": digest[:10]}
        if system == "hibcc":
            answer["hin"] = f"SIM{int(digest[:8], 16) % 10**7:07d}"
        return answer

    async def request_hin(self, query: Mapping[str, Any], *, tenant_code: str) -> dict[str, Any]:
        """HIBCC accepts the request. The HIN comes later, as an event."""
        subject = str(query.get("legal_name") or "")
        if "[outage]" in subject:
            raise AdapterError("simulated outage")
        digest = hashlib.sha256(f"request_hin:{tenant_code}".encode()).hexdigest()
        return {"simulated": True, "request_id": f"SIMREQ-{digest[:8]}", "status": "requested"}


class SimulatedScoreClient:
    """The augmentation score, simulated. TODO(score): the real logic is not defined yet."""

    async def satisfied(self, *, tenant_code: str) -> bool:
        return True
