"""Request-body rules for the tenant (uid or code), is_primary and the Okta details update."""

from __future__ import annotations

import uuid

import pytest
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID
from pydantic import ValidationError

from app.schemas import OktaDetailsUpdate, UserCreate

BASE = {"email": "buyer@acme.com", "display_name": "Buyer"}


def test_external_by_tenant_code_is_valid_and_not_primary_by_default() -> None:
    user = UserCreate(user_type="external", tenant_code="PATEL_OPHTHALMOLOGY", **BASE)
    assert user.tenant_code == "PATEL_OPHTHALMOLOGY"
    assert user.tenant_uid is None
    assert user.is_primary is False


def test_external_by_tenant_uid_is_valid() -> None:
    tenant = uuid.uuid4()
    assert UserCreate(user_type="external", tenant_uid=tenant, **BASE).tenant_uid == tenant


@pytest.mark.parametrize(
    "extra",
    [
        {},  # neither
        {"tenant_uid": str(uuid.uuid4()), "tenant_code": "ACME"},  # both
        {"tenant_code": "acme"},  # lower case: not a valid code
        {"tenant_code": "A"},  # too short
    ],
)
def test_external_needs_exactly_one_valid_tenant(extra: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        UserCreate(user_type="external", **BASE, **extra)


def test_internal_defaults_to_the_provider_solutions_tenant() -> None:
    assert UserCreate(user_type="internal", **BASE).tenant_uid == PROVIDER_SOLUTIONS_TENANT_UID


def test_internal_cannot_have_a_tenant_code_or_be_primary() -> None:
    with pytest.raises(ValidationError):
        UserCreate(user_type="internal", tenant_code="ACME", **BASE)
    with pytest.raises(ValidationError):
        UserCreate(user_type="internal", is_primary=True, **BASE)


def test_okta_update_needs_a_field_and_rejects_nulls_and_unknown_fields() -> None:
    assert OktaDetailsUpdate(okta_status="STAGED").okta_status == "STAGED"
    with pytest.raises(ValidationError):
        OktaDetailsUpdate()
    with pytest.raises(ValidationError):
        OktaDetailsUpdate(okta_status=None)
    with pytest.raises(ValidationError):
        OktaDetailsUpdate(okta_status="STAGED", sync_state="synced")  # type: ignore[call-arg]
