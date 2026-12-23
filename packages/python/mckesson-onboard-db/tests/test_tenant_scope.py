"""tenant_scope: which tenants' data a caller may see (no database needed)."""

from __future__ import annotations

import uuid

from mckesson_db.access import tenant_scope
from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID, SES_TENANT_UID, SUPER_TENANT_UID


def test_a_member_of_the_super_tenant_sees_every_tenant() -> None:
    scope = tenant_scope([SUPER_TENANT_UID, PROVIDER_SOLUTIONS_TENANT_UID])
    assert scope.everything
    assert scope.allows(uuid.uuid4())
    assert scope.allows(SES_TENANT_UID)


def test_the_super_tenant_is_the_mckesson_tenant() -> None:
    assert str(SUPER_TENANT_UID) == "00000000-0000-0000-0000-000000010000"


def test_any_other_user_sees_only_their_own_tenants() -> None:
    scope = tenant_scope([PROVIDER_SOLUTIONS_TENANT_UID])
    assert not scope.everything
    assert scope.allows(PROVIDER_SOLUTIONS_TENANT_UID)
    assert not scope.allows(SES_TENANT_UID)
    assert not scope.allows(uuid.uuid4())


def test_no_tenants_means_nothing_never_no_filter() -> None:
    scope = tenant_scope([])
    assert not scope.everything
    assert scope.tenant_uids == frozenset()
    assert not scope.allows(PROVIDER_SOLUTIONS_TENANT_UID)
    assert not scope.allows(SUPER_TENANT_UID)


def test_a_repeated_tenant_counts_once() -> None:
    scope = tenant_scope([SES_TENANT_UID, SES_TENANT_UID])
    assert scope.tenant_uids == frozenset({SES_TENANT_UID})


# ---------------------------------------------------- who a Team Lead may pick as case owner
def test_a_ps_or_ses_lead_picks_only_from_the_case_tenant() -> None:
    from mckesson_db.access import TenantScope, owner_pool_tenants
    from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID, SES_TENANT_UID

    ps_lead = TenantScope(everything=False, tenant_uids=frozenset({PROVIDER_SOLUTIONS_TENANT_UID}))
    ses_lead = TenantScope(everything=False, tenant_uids=frozenset({SES_TENANT_UID}))
    assert owner_pool_tenants(PROVIDER_SOLUTIONS_TENANT_UID, ps_lead) == {
        PROVIDER_SOLUTIONS_TENANT_UID
    }
    assert owner_pool_tenants(SES_TENANT_UID, ses_lead) == {SES_TENANT_UID}
    assert owner_pool_tenants(SES_TENANT_UID, None) == {SES_TENANT_UID}


def test_a_mckesson_lead_picks_from_the_case_tenant_and_mckesson() -> None:
    from mckesson_db.access import TenantScope, owner_pool_tenants, owner_qualifying_tenants
    from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID, SUPER_TENANT_UID

    everything = TenantScope(everything=True, tenant_uids=frozenset())
    assert owner_pool_tenants(PROVIDER_SOLUTIONS_TENANT_UID, everything) == {
        PROVIDER_SOLUTIONS_TENANT_UID,
        SUPER_TENANT_UID,
    }
    assert owner_qualifying_tenants(PROVIDER_SOLUTIONS_TENANT_UID) == {
        PROVIDER_SOLUTIONS_TENANT_UID,
        SUPER_TENANT_UID,
    }
