import uuid

import pytest
from mckesson_db import INTERNAL_TENANT_UID
from pydantic import ValidationError

from app.schemas import AddonInfoOut, UserCreate, UserOut, UserUpdate

TENANT = uuid.uuid4()


def test_internal_defaults_tenant() -> None:
    user = UserCreate(user_type="internal", email="a@mckesson.com", display_name="A")
    assert user.tenant_uid == INTERNAL_TENANT_UID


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
