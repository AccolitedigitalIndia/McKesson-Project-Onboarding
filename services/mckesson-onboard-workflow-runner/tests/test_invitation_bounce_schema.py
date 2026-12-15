from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from app.schemas import InvitationBounceIn, InvitationBounceOut


def test_the_body_needs_a_user_and_an_event_id() -> None:
    with pytest.raises(ValidationError):
        InvitationBounceIn.model_validate({"okta_event_id": "evt-1"})
    with pytest.raises(ValidationError):
        InvitationBounceIn.model_validate({"user_uid": str(uuid.uuid4())})


def test_an_event_id_over_200_characters_is_refused() -> None:
    with pytest.raises(ValidationError):
        InvitationBounceIn(user_uid=uuid.uuid4(), okta_event_id="e" * 201)


def test_an_empty_event_id_is_refused() -> None:
    with pytest.raises(ValidationError):
        InvitationBounceIn(user_uid=uuid.uuid4(), okta_event_id="")


def test_an_unknown_field_is_refused() -> None:
    with pytest.raises(ValidationError):
        InvitationBounceIn.model_validate(
            {"user_uid": str(uuid.uuid4()), "okta_event_id": "evt-1", "email": "a@b.c"}
        )


def test_the_answer_lists_the_cases() -> None:
    case = uuid.uuid4()
    assert InvitationBounceOut(case_uids=[case]).model_dump(mode="json") == {
        "case_uids": [str(case)]
    }
