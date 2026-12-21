"""The customer-name check of the start panel: another customer's name is taken, not one's own."""

from __future__ import annotations

import uuid

import pytest

from app.console.service import customer_name_taken
from app.identity import TenantInfo


class _Directory:
    def __init__(self, found: list[TenantInfo]) -> None:
        self._found = found

    async def tenants_named(self, name: str) -> list[TenantInfo]:
        return self._found


def _tenant(code: str) -> TenantInfo:
    return TenantInfo(uuid.uuid4(), code, "Patel Ophthalmology")


@pytest.mark.asyncio
async def test_a_name_nobody_has_is_free() -> None:
    assert await customer_name_taken("X", "OPP_1", _Directory([])) is False  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_a_name_another_customer_has_is_taken() -> None:
    directory = _Directory([_tenant("OPP_2")])
    assert await customer_name_taken("X", "OPP_1", directory) is True  # type: ignore[arg-type]
    assert await customer_name_taken("X", None, directory) is True  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_the_customers_own_tenant_is_not_another() -> None:
    directory = _Directory([_tenant("OPP_1")])
    assert await customer_name_taken("X", "OPP_1", directory) is False  # type: ignore[arg-type]
