from __future__ import annotations

import dataclasses
import enum
import uuid
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel

from audit_core import changed_fields, snapshot
from audit_core.diff import REDACTED, redact


class Color(enum.Enum):
    RED = "red"


class Model(BaseModel):
    uid: uuid.UUID
    when: datetime


@dataclasses.dataclass
class Row:
    a: int


def test_snapshot_makes_json_safe_values() -> None:
    uid = uuid.uuid4()
    when = datetime(2026, 1, 2, tzinfo=UTC)
    assert snapshot(Model(uid=uid, when=when)) == {"uid": str(uid), "when": "2026-01-02T00:00:00Z"}
    assert snapshot({"c": Color.RED, "s": {2, 1}}) == {"c": "red", "s": [1, 2]}
    assert snapshot(Row(a=1)) == {"a": 1}
    assert snapshot(None) is None


def test_snapshot_refuses_what_it_cannot_read() -> None:
    with pytest.raises(TypeError):
        snapshot(42)


def test_changed_fields() -> None:
    assert changed_fields({"a": 1, "b": 2}, {"a": 1, "b": 3, "c": 4}) == ["b", "c"]
    assert changed_fields(None, {"b": 1, "a": 1}) == ["a", "b"]
    assert changed_fields({"b": 1, "a": 1}, None) == ["a", "b"]
    assert changed_fields({"a": 1}, {"a": 1}) == []
    assert changed_fields(None, None) == []


def test_redact_hides_credentials_and_the_routes_own_fields() -> None:
    values = {
        "email": "a@b.c",
        "password_hash": "h",
        "otp_code": "1",
        "status": "active",
        "x": None,
    }
    assert redact(values, ("email",)) == {
        "email": REDACTED,
        "password_hash": REDACTED,
        "otp_code": REDACTED,
        "status": "active",
        "x": None,
    }
    assert redact(None) is None


def test_redact_goes_into_nested_values_and_ignores_case_and_separators() -> None:
    values = {
        "okta": {"password": "x", "id": "00u"},
        "items": [{"apiKey": "k", "n": 1}, {"api-key": "k"}],
        "footprint": "kept",
        "tokens_used": 3,
    }
    assert redact(values) == {
        "okta": {"password": REDACTED, "id": "00u"},
        "items": [{"apiKey": REDACTED, "n": 1}, {"api-key": REDACTED}],
        "footprint": "kept",
        "tokens_used": 3,
    }
    assert redact({"a": {"Email_Address": "x"}}, ("email_address",)) == {
        "a": {"Email_Address": REDACTED}
    }


@pytest.mark.parametrize(
    "key",
    [
        "securityAnswer1",
        "answer1",
        "password1",
        "token2",
        "security_answer_1",
        "passcode",
        "bearer",
        "cookie",
        "jwt",
        "pin",
        "dob",
        "date_of_birth",
        "refresh_token",
        "clientSecret",
    ],
)
def test_credentials_and_birth_dates_are_redacted_whatever_their_spelling(key: str) -> None:
    assert redact({key: "value"}) == {key: REDACTED}


@pytest.mark.parametrize("key", ["ID", "userID", "okta_user_id", "tokens_used", "footprint"])
def test_ordinary_keys_are_kept(key: str) -> None:
    assert redact({key: "value"}) == {key: "value"}
