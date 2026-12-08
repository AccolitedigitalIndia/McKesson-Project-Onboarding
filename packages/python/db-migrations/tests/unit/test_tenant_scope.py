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
