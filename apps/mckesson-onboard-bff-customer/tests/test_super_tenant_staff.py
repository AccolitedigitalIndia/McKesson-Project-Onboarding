"""BFF-1 (ADR-0008): the staff paths of this BFF read cases of the older engine, which carry no
owning internal tenant, so only staff in the super tenant may use them."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from app import access
from fastapi import HTTPException
from mckesson_db import SUPER_TENANT_UID
from mckesson_db.access import TenantInfo
from mckesson_logging import AccessDenied
from sqlalchemy.exc import SQLAlchemyError

USER_UID = uuid.uuid4()
PS_TENANT = uuid.UUID("00000000-0000-0000-0000-000000020000")


class _Session:
    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


def _wire(monkeypatch: pytest.MonkeyPatch, tenants: list[uuid.UUID], *, db: bool = True) -> None:
    monkeypatch.setattr(access, "is_db_enabled", lambda: db)
    monkeypatch.setattr(access, "get_caller", lambda request: SimpleNamespace(user_uid=USER_UID))
    monkeypatch.setattr(access, "get_sessionmaker", lambda: lambda: _Session())

    async def fake_load(session: Any, user_uid: uuid.UUID) -> tuple[TenantInfo, ...]:
        assert user_uid == USER_UID
        return tuple(TenantInfo(uid=t, code="X", name="X") for t in tenants)

    monkeypatch.setattr(access, "load_staff_tenants", fake_load)


def _staff(monkeypatch: pytest.MonkeyPatch, staff: bool = True) -> Any:
    monkeypatch.setattr(access, "is_internal", lambda user: staff)
    return SimpleNamespace()


@pytest.mark.asyncio
async def test_a_super_tenant_member_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire(monkeypatch, [SUPER_TENANT_UID])
    await access.require_super_tenant_staff(SimpleNamespace(), _staff(monkeypatch))


@pytest.mark.asyncio
async def test_staff_of_another_internal_tenant_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _wire(monkeypatch, [PS_TENANT])
    with pytest.raises(AccessDenied):
        await access.require_super_tenant_staff(SimpleNamespace(), _staff(monkeypatch))


@pytest.mark.asyncio
async def test_staff_with_no_tenant_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire(monkeypatch, [])
    with pytest.raises(AccessDenied):
        await access.require_super_tenant_staff(SimpleNamespace(), _staff(monkeypatch))


@pytest.mark.asyncio
async def test_a_customer_is_refused_before_any_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire(monkeypatch, [SUPER_TENANT_UID])
    with pytest.raises(AccessDenied):
        await access.require_super_tenant_staff(SimpleNamespace(), _staff(monkeypatch, False))


@pytest.mark.asyncio
async def test_without_a_database_nothing_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire(monkeypatch, [], db=False)
    await access.require_super_tenant_staff(SimpleNamespace(), _staff(monkeypatch))


@pytest.mark.asyncio
@pytest.mark.parametrize(("tenant", "allowed"), [(SUPER_TENANT_UID, True), (PS_TENANT, False)])
async def test_staff_access_to_a_customer_follows_the_tenant_scope(
    monkeypatch: pytest.MonkeyPatch, tenant: uuid.UUID, allowed: bool
) -> None:
    _wire(monkeypatch, [tenant])
    monkeypatch.setattr(access, "enforcement_enabled", lambda: True)
    user = _staff(monkeypatch)
    assert await access.may_access_customer("cust-1", user, SimpleNamespace()) is allowed
    if allowed:
        await access.require_customer_access("cust-1", user, SimpleNamespace())
        return
    with pytest.raises(HTTPException) as raised:
        await access.require_customer_access("cust-1", user, SimpleNamespace())
    assert raised.value.status_code == 404


@pytest.mark.asyncio
async def test_a_store_error_is_a_503_never_an_allow(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire(monkeypatch, [SUPER_TENANT_UID])

    async def broken(session: Any, user_uid: uuid.UUID) -> tuple[TenantInfo, ...]:
        raise SQLAlchemyError("boom")

    monkeypatch.setattr(access, "load_staff_tenants", broken)
    with pytest.raises(HTTPException) as raised:
        await access.require_super_tenant_staff(SimpleNamespace(), _staff(monkeypatch))
    assert raised.value.status_code == 503
    assert "boom" not in str(raised.value.detail)
