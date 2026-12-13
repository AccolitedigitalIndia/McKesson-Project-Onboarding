"""Password hashing for the dev/QA sign-in: argon2id, never the password itself."""

from __future__ import annotations

import pytest

from session_login.passwords import (
    MIN_PASSWORD_LENGTH,
    PasswordRefused,
    check_password_rules,
    hash_password,
    verify_dummy,
    verify_password,
)

GOOD = "correct horse battery"


def test_a_hash_is_argon2id_and_not_the_password() -> None:
    hashed = hash_password(GOOD)
    assert hashed.startswith("$argon2id$")
    assert GOOD not in hashed


def test_the_right_password_matches_and_a_wrong_one_does_not() -> None:
    hashed = hash_password(GOOD)
    assert verify_password(hashed, GOOD) == (True, False)
    assert verify_password(hashed, GOOD + "x") == (False, False)


def test_two_hashes_of_the_same_password_differ() -> None:
    assert hash_password(GOOD) != hash_password(GOOD)


@pytest.mark.parametrize("stored", ["", "not-a-hash", "$argon2id$broken", "$2b$12$abc"])
def test_a_hash_that_cannot_be_read_never_matches(stored: str) -> None:
    assert verify_password(stored, GOOD) == (False, False)


def test_the_length_rules() -> None:
    with pytest.raises(PasswordRefused):
        check_password_rules("x" * (MIN_PASSWORD_LENGTH - 1))
    check_password_rules("x" * MIN_PASSWORD_LENGTH)
    with pytest.raises(PasswordRefused):
        hash_password("short")
    with pytest.raises(PasswordRefused):
        check_password_rules("x" * 1025)


def test_the_dummy_check_returns_nothing_and_does_not_raise() -> None:
    assert verify_dummy("anything") is None


def test_dob_and_answers_are_normalised_before_hashing() -> None:
    from session_login.passwords import hash_secret, normalise_answer, normalise_dob, verify_secret

    assert normalise_dob(" 1990-04-02 ") == "1990-04-02"
    assert normalise_answer("  Rex   THE  Dog ") == "rex the dog"
    stored = hash_secret(normalise_answer("Rex"))
    assert stored.startswith("$argon2id$")
    assert verify_secret(stored, normalise_answer("  rex "))
    assert not verify_secret(stored, normalise_answer("max"))
    assert not verify_secret(None, "rex") and not verify_secret(stored, None)


@pytest.mark.parametrize("bad", ["", "2 April 1990", "1990-13-01", "1850-01-01", "2999-01-01"])
def test_a_date_of_birth_must_be_a_plausible_iso_date(bad: str) -> None:
    from session_login.passwords import normalise_dob

    with pytest.raises(ValueError):
        normalise_dob(bad)


@pytest.mark.parametrize("bad", ["", "   ", "x" * 201])
def test_an_answer_must_have_one_to_two_hundred_characters(bad: str) -> None:
    from session_login.passwords import normalise_answer

    with pytest.raises(ValueError):
        normalise_answer(bad)
