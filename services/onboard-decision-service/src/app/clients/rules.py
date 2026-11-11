"""Read-only client for onboard-rules: the approved versions of a rule.

Uses `GET /rules/{id}/versions`, which returns every approved version with its
`effective_date` and markdown `content`. Choosing which version applies on a date is
done here (`select_version`), so the decision service works with the API as it is today;
a server-side as-of-date lookup can replace it later without changing callers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from app.config import Settings
from app.errors import NoEffectiveVersion, RuleNotFound, UpstreamUnavailable
from app.logging import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class RuleVersion:
    rule_id: str
    version_num: int
    effective_date: date
    content: str


def select_version(rule_id: str, versions: list[RuleVersion], as_of: date) -> RuleVersion:
    """The latest version whose effective date is on or before `as_of`."""
    candidates = [v for v in versions if v.effective_date <= as_of]
    if not candidates:
        raise NoEffectiveVersion(
            f"Rule '{rule_id}' has no approved version in effect on {as_of.isoformat()}.",
            rule_id=rule_id,
            as_of_date=as_of.isoformat(),
        )
    return max(candidates, key=lambda v: (v.effective_date, v.version_num))


class RulesClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self._base = settings.rules_service_url.rstrip("/")
        self._actor = settings.upstream_actor
        self._http = http

    async def approved_versions(self, rule_id: str) -> list[RuleVersion]:
        url = f"{self._base}/rules/{rule_id}/versions"
        try:
            resp = await self._http.get(url, headers={"X-Actor": self._actor})
        except httpx.HTTPError as exc:
            log.warning("rules_service_unreachable", error_type=type(exc).__name__)
            raise UpstreamUnavailable("The rules service is not reachable.") from exc
        if resp.status_code == 404:
            raise RuleNotFound(f"Rule '{rule_id}' does not exist.", rule_id=rule_id)
        if resp.status_code != 200:
            log.warning("rules_service_error", status_code=resp.status_code)
            raise UpstreamUnavailable("The rules service returned an unexpected response.")
        return [_version(rule_id, row) for row in resp.json()]


def _version(rule_id: str, row: dict[str, Any]) -> RuleVersion:
    return RuleVersion(
        rule_id=rule_id,
        version_num=int(row["version_num"]),
        effective_date=date.fromisoformat(row["effective_date"]),
        content=str(row["content"]),
    )
