"""HTTP clients of the services the runner calls: case-service and user-service (design 2026-12-16).

The runner no longer writes the tenant, the case or the records of an onboarding itself: it asks the
service that owns them. Every route called here is idempotent, so a retry never makes a second one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import httpx

from app.clients.case_service import CaseServiceClient
from app.clients.errors import ServiceUnavailable
from app.clients.step1_settings import (
    StaticStep1Settings,
    Step1SettingsClient,
    Step1SettingsSource,
)
from app.clients.user_service import UserServiceClient

if TYPE_CHECKING:
    from app.config import Settings

__all__ = [
    "CaseServiceClient",
    "ServiceClients",
    "ServiceUnavailable",
    "StaticStep1Settings",
    "Step1SettingsClient",
    "Step1SettingsSource",
    "UserServiceClient",
]


def _required(value: str, name: str) -> str:
    """No quiet fallback to an address nobody answers: a missing one is a start-up error."""
    if not value:
        raise RuntimeError(f"{name} is required to call the service")
    return value


@dataclass(frozen=True)
class ServiceClients:
    """The two services the runner calls, as one thing to pass around."""

    case: CaseServiceClient
    users: UserServiceClient
    # where the Step 1 settings are read (case-service, cached; or the defaults)
    step1: Step1SettingsSource = field(default_factory=StaticStep1Settings)

    @classmethod
    def from_settings(cls, settings: Settings) -> ServiceClients:
        def http() -> httpx.AsyncClient:  # one per service: each has its own connections
            limit = settings.service_timeout_seconds
            return httpx.AsyncClient(timeout=httpx.Timeout(limit, connect=min(2.0, limit)))

        case_url = _required(settings.case_service_url, "CASE_SERVICE_URL")
        step1: Step1SettingsSource
        if settings.step1_settings_source == "defaults":
            step1 = StaticStep1Settings()
        else:
            step1 = Step1SettingsClient(
                case_url,
                settings.case_service_token,
                http(),
                cache_seconds=settings.step1_settings_cache_seconds,
            )
        case = CaseServiceClient(
            case_url,
            settings.case_service_token,
            http(),
        )
        users = UserServiceClient(
            _required(settings.user_service_url, "USER_SERVICE_URL"),
            settings.user_service_token,
            http(),
        )
        case.total_timeout = users.total_timeout = settings.service_timeout_seconds
        return cls(case, users, step1)

    @classmethod
    def unconnected(cls) -> ServiceClients:
        """Clients that call nobody: for code that only needs the operations' descriptions."""
        return cls(
            CaseServiceClient("http://case-service.invalid", ""),
            UserServiceClient("http://user-service.invalid", ""),
        )

    async def aclose(self) -> None:
        await self.case.aclose()
        await self.users.aclose()
        if isinstance(self.step1, Step1SettingsClient):
            await self.step1.aclose()
