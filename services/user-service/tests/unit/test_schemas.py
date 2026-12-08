import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID
from pydantic import ValidationError

from app.schemas import AddonInfoOut, TenantLinkCreate, UserCreate, UserOut, UserUpdate

TENANT = uuid.uuid4()


def test_internal_defaults_tenant() -> None:
    user = UserCreate(user_type="internal", email="a@mckesson.com", display_name="A")
    assert user.tenant_uid == PROVIDER_SOLUTIONS_TENANT_UID


def test_external_requires_tenant() -> None:
    with pytest.raises(ValidationError):
        UserCreate(user_type="external", email="a@acme.com", display_name="A")


def test_external_keeps_given_tenant() -> None:
    user = UserCreate(user_type="external", tenant_uid=TENANT, email="a@acme.com", display_name="A")
    assert user.tenant_uid == TENANT


def test_email_is_trimmed() -> None:
    user = UserCreate(user_type="internal", email="  A@X.com ", display_name="A")
    assert user.email == "A@x.com"  # trimmed; the domain is lower-cased by EmailStr


def test_blank_display_name_rejected() -> None:
    with pytest.raises(ValidationError):
        UserCreate(user_type="internal", email="a@x.com", display_name="   ")


def test_update_rejects_empty() -> None:
    with pytest.raises(ValidationError):
        UserUpdate()


@pytest.mark.parametrize("field", ["tenant_uid", "user_type"])
def test_update_rejects_immutable_fields(field: str) -> None:
    with pytest.raises(ValidationError):
        UserUpdate.model_validate({"display_name": "B", field: str(TENANT)})


def test_user_out_hides_sync_error() -> None:
    assert "sync_error" not in AddonInfoOut.model_fields
    assert "sync_error" not in UserOut.model_json_schema()["$defs"]["AddonInfoOut"]["properties"]


@pytest.mark.parametrize("field", ["display_name", "email", "status"])
def test_update_rejects_explicit_null(field: str) -> None:
    with pytest.raises(ValidationError):
        UserUpdate.model_validate({field: None})


def test_an_external_user_can_start_invited() -> None:
    user = UserCreate(
        user_type="external",
        tenant_uid=TENANT,
        email="a@acme.com",
        display_name="A",
        status="invited",
    )
    assert user.status == "invited"


def test_only_external_users_can_be_invited_and_nobody_starts_disabled() -> None:
    with pytest.raises(ValidationError):
        UserCreate(user_type="internal", email="a@mckesson.com", display_name="A", status="invited")
    with pytest.raises(ValidationError):
        UserCreate(
            user_type="external",
            tenant_uid=TENANT,
            email="a@acme.com",
            display_name="A",
            status="disabled",
        )


def _out(links: list[SimpleNamespace]) -> UserOut:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return UserOut.model_validate(
        SimpleNamespace(
            uid=uuid.uuid4(),
            user_type="external",
            email="a@acme.com",
            display_name="A",
            status="active",
            last_login_at=None,
            created_at=now,
            updated_at=now,
            created_by=None,
            updated_by=None,
            addon_info=None,
            tenant_links=links,
        )
    )


def test_user_out_lists_tenants_oldest_first_then_by_uid() -> None:
    early, late = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)
    a, b, c = sorted(uuid.uuid4() for _ in range(3))
    out = _out(
        [
            SimpleNamespace(tenant_uid=c, created_at=late),
            SimpleNamespace(tenant_uid=b, created_at=early),
            SimpleNamespace(tenant_uid=a, created_at=early),
        ]
    )
    assert out.tenant_uids == [a, b, c]


def test_user_out_serializes_tenant_uids_and_hides_the_links() -> None:
    out = _out([SimpleNamespace(tenant_uid=TENANT, created_at=datetime(2026, 1, 1, tzinfo=UTC))])
    dumped = out.model_dump(mode="json")
    assert dumped["tenant_uids"] == [str(TENANT)]
    assert "tenant_links" not in dumped
    assert "tenant_uid" not in dumped


def test_tenant_link_create_requires_a_uuid_and_forbids_extras() -> None:
    assert TenantLinkCreate(tenant_uid=TENANT).tenant_uid == TENANT
    with pytest.raises(ValidationError):
        TenantLinkCreate.model_validate({})
    with pytest.raises(ValidationError):
        TenantLinkCreate.model_validate({"tenant_uid": str(TENANT), "user_type": "internal"})
