"""The helper that makes a PWLOGIN_0002 entry: hashes only, never the plain date or answers."""

from __future__ import annotations

import pytest

from session_login.passwords import normalise_answer, normalise_dob, verify_secret
from session_login.provision_hash import make_entry

BASE = {
    "email": " a@example.com ",
    "display_name": "A B",
    "user_type": "internal",
    "tenant_code": "PS",
    "role": "portal.admin",
    "is_primary": False,
    "dob": "1990-04-02",
    "question_1": "First pet?",
    "answer_1": "Rex",
    "question_2": "First city?",
    "answer_2": "Lisbon",
}


def test_an_entry_has_hashes_and_no_plain_secret() -> None:
    entry = make_entry(**BASE)  # type: ignore[arg-type]
    assert entry["email"] == "a@example.com" and entry["role"] == "portal.admin"
    text = repr(entry)
    for secret in ("1990-04-02", "Rex", "rex", "Lisbon", "lisbon"):
        assert secret not in text
    assert verify_secret(str(entry["dob_hash"]), normalise_dob("1990-04-02"))
    assert verify_secret(str(entry["answer_1_hash"]), normalise_answer("REX"))
    assert verify_secret(str(entry["answer_2_hash"]), normalise_answer("lisbon"))


def test_a_contact_entry_has_is_primary_and_no_role() -> None:
    entry = make_entry(**{**BASE, "user_type": "external", "role": None, "is_primary": True})  # type: ignore[arg-type]
    assert entry["is_primary"] is True and "role" not in entry


@pytest.mark.parametrize(
    "change",
    [
        {"role": None},
        {"user_type": "other"},
        {"question_1": " "},
        {"dob": "nope"},
        {"answer_2": ""},
    ],
)
def test_unusable_values_are_refused(change: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        make_entry(**{**BASE, **change})  # type: ignore[arg-type]
