from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from app.schemas import InvitationBounceIn, InvitationBounceOut


def test_the_body_needs_a_user_and_an_event_id() -> None:
    with pytest.raises(ValidationError):
        InvitationBounceIn.model_validate({"okta_event_id": "evt-1", "occurred_at": AT})
    with pytest.raises(ValidationError):
        InvitationBounceIn.model_validate({"user_uid": str(uuid.uuid4()), "occurred_at": AT})


AT = "2026-11-30T14:26:04+00:00"


def test_an_event_id_that_cannot_fit_the_dedupe_key_is_refused() -> None:
    # The dedupe key is "<event id>:<case uuid>" (37 more characters) and is capped at 200.
    InvitationBounceIn.model_validate(
        {"user_uid": str(uuid.uuid4()), "okta_event_id": "e" * 160, "occurred_at": AT}
    )
    with pytest.raises(ValidationError):
        InvitationBounceIn.model_validate(
            {"user_uid": str(uuid.uuid4()), "okta_event_id": "e" * 161, "occurred_at": AT}
        )


def test_the_time_of_the_bounce_is_required() -> None:
    with pytest.raises(ValidationError):
        InvitationBounceIn.model_validate({"user_uid": str(uuid.uuid4()), "okta_event_id": "evt-1"})


def test_an_empty_event_id_is_refused() -> None:
    with pytest.raises(ValidationError):
        InvitationBounceIn.model_validate(
            {"user_uid": str(uuid.uuid4()), "okta_event_id": "", "occurred_at": AT}
        )


def test_an_unknown_field_is_refused() -> None:
    with pytest.raises(ValidationError):
        InvitationBounceIn.model_validate(
            {
                "user_uid": str(uuid.uuid4()),
                "okta_event_id": "evt-1",
                "occurred_at": AT,
                "email": "a@b.c",
            }
        )


def test_the_answer_lists_the_cases() -> None:
    case = uuid.uuid4()
    assert InvitationBounceOut(case_uids=[case]).model_dump(mode="json") == {
        "case_uids": [str(case)]
    }
