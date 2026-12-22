"""The customer a person belongs to, read from `onboard.user` and its tenant (real PostgreSQL).

Skipped unless TEST_DATABASE_URL is set; same throwaway-database rules as
test_first_signin_activation.py (name contains `test`, migrations are applied to it):

    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/mckesson_test \
        pytest -k customer_link_from
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from app.data import onboard_users
from app.db.engine import get_engine
from sqlalchemy import text

from itests.test_first_signin_activation import UNASSIGNED, pg  # noqa: F401

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"
)

CUSTOMER_CODE = "cust-acme-clinic"
TENANT_CODE = "ACME_CLINIC"


@pytest_asyncio.fixture
async def tenant(pg: None) -> AsyncIterator[str]:  # noqa: F811
    """A customer and its tenant (code = customer code without `cust-`, upper-cased)."""
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO customers (customer_code, archetype, legal_name, tax_id) "
                "VALUES (:c, 'independent_pharmacy', 'Acme Clinic LLC', '00-0000000') "
                "ON CONFLICT (customer_code) DO NOTHING"
            ),
            {"c": CUSTOMER_CODE},
        )
        uid = (
            await conn.execute(
                text(
                    "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                    "VALUES (:t, 'external', 'Acme Clinic') "
                    "ON CONFLICT (tenant_code) DO UPDATE SET status = 'active' RETURNING uid"
                ),
                {"t": TENANT_CODE},
            )
        ).scalar_one()
    yield str(uid)
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM config.onboarding_settings"))  # seeded by OSET_0001
        await conn.execute(
            text(
                "DELETE FROM config.config_parameter "
                "WHERE param_key = 'onboarding_settings_freeze_from'"
            )
        )
        await conn.execute(text('DELETE FROM onboard."user"'))
        await conn.execute(
            text("DELETE FROM onboard.tenant WHERE tenant_code = :t"), {"t": TENANT_CODE}
        )
        await conn.execute(
            text("DELETE FROM customers WHERE customer_code = :c"), {"c": CUSTOMER_CODE}
        )


async def _user(
    *tenant_uids: str,
    email: str = "dr@clinic.test",
    status: str = "active",
    idp_user_id: str | None = "00u1",
) -> None:
    """An external user, in each of ``tenant_uids`` (in the order given).

    ``idp_user_id`` is their Okta id (user_addon_info.okta_user_id).
    """
    async with get_engine().begin() as conn:
        uid = (
            await conn.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                    "VALUES ('external', :e, 'Dr', :s) RETURNING uid"
                ),
                {"e": email, "s": status},
            )
        ).scalar_one()
        # The Okta details row holds the is_primary flag (any external user may have several
        # tenants since MPL971_0001, so the order no longer matters).
        await conn.execute(
            text(
                "INSERT INTO onboard.user_addon_info (user_uid, okta_login, okta_user_id, "
                "is_primary) VALUES (:u, :e, :o, :p)"
            ),
            {"u": uid, "e": email, "o": idp_user_id, "p": len(tenant_uids) > 1},
        )
        for tenant_uid in tenant_uids:
            await conn.execute(
                text("INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)"),
                {"u": uid, "t": tenant_uid},
            )


async def test_an_active_user_is_linked_to_their_tenants_customer_by_idp_id(tenant: str) -> None:
    await _user(tenant)

    link = await onboard_users.find_customer_link(idp_user_id="00u1")

    assert link is not None
    assert (link.customer_code, link.customer_name, link.role) == (
        CUSTOMER_CODE,
        "Acme Clinic",  # the tenant's own name
        "member",
    )


async def test_a_user_whose_idp_id_is_not_recorded_yet_is_found_by_email(tenant: str) -> None:
    await _user(tenant, idp_user_id=None)

    assert await onboard_users.find_customer_link(idp_user_id="00u9") is None
    link = await onboard_users.find_customer_link(email="DR@clinic.test")
    assert link is not None and link.customer_code == CUSTOMER_CODE


async def test_an_invited_user_is_not_linked_until_active(tenant: str) -> None:
    await _user(tenant, status="invited")

    assert await onboard_users.find_customer_link(idp_user_id="00u1") is None
    assert await onboard_users.find_customer_link(email="dr@clinic.test") is None


async def test_the_unassigned_placeholder_tenant_is_not_a_customer(tenant: str) -> None:
    await _user(UNASSIGNED)

    assert await onboard_users.find_customer_link(idp_user_id="00u1") is None


async def test_a_user_in_several_tenants_is_linked_to_the_customer_one(tenant: str) -> None:
    # The placeholder membership comes first; it is not a customer, so it is skipped.
    await _user(UNASSIGNED, tenant)

    link = await onboard_users.find_customer_link(idp_user_id="00u1")

    assert link is not None and link.customer_code == CUSTOMER_CODE


async def test_a_disabled_tenant_is_not_a_customer(tenant: str) -> None:
    await _user(tenant)
    async with get_engine().begin() as conn:
        await conn.execute(
            text("UPDATE onboard.tenant SET status = 'disabled' WHERE tenant_code = :t"),
            {"t": TENANT_CODE},
        )

    assert await onboard_users.find_customer_link(idp_user_id="00u1") is None


async def test_someone_elses_idp_id_gets_nothing(tenant: str) -> None:
    await _user(tenant)

    assert await onboard_users.find_customer_link(idp_user_id="00u-other") is None
