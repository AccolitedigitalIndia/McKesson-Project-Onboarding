"""The contact's first and last name, recovered from the display name Step 1 stored."""

from __future__ import annotations

import pytest

from app.contact_names import person_names


@pytest.mark.parametrize(
    ("display_name", "expected"),
    [
        ("Amit Patel", ("Amit", "Patel")),
        ("Mary Ann Smith", ("Mary Ann", "Smith")),
        ("  Amit   Patel ", ("Amit", "Patel")),
        ("Amit", ("Amit", None)),
        ("Zoë O'Brien-Müller", ("Zoë", "O'Brien-Müller")),
        ("José Álvarez", ("José", "Álvarez")),
    ],
)
def test_a_name_is_split_at_its_last_word(
    display_name: str, expected: tuple[str | None, str | None]
) -> None:
    assert person_names(display_name, "x@example.com") == expected


@pytest.mark.parametrize("display_name", [None, "", "   "])
def test_no_name_gives_nothing(display_name: str | None) -> None:
    assert person_names(display_name, "x@example.com") == (None, None)


def test_the_local_part_of_the_email_is_not_a_name() -> None:
    """The fallback Step 1 stores when the start event named nobody."""
    assert person_names("dr.patel", "Dr.Patel@example.com") == (None, None)


@pytest.mark.parametrize(
    ("display_name", "expected"),
    [
        ("Amit 2 Patel", (None, "Patel")),
        ("Amit <b>Patel</b>", ("Amit", None)),
        ("1234 5678", (None, None)),
        ("x" * 51 + " Patel", (None, "Patel")),
        ("Amit " + "y" * 51, ("Amit", None)),
    ],
)
def test_a_part_okta_would_refuse_is_left_out(
    display_name: str, expected: tuple[str | None, str | None]
) -> None:
    assert person_names(display_name, "x@example.com") == expected
