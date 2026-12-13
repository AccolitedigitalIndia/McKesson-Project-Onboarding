"""Reading the user-import CSV (no database): what is accepted and what is refused, and how."""

from __future__ import annotations

from pathlib import Path

import pytest

from session_login.user_import import COLUMNS, MAX_ROWS, MAX_TENANT_NAME, ImportRejected, parse

HEADER = ",".join(COLUMNS)
STAFF = "jane@example.com,Jane,internal,PS,,onboarding.specialist,,1990-04-02,Pet?,Rex,City?,Lisbon"
CONTACT = "sam@example.com,Sam,external,ACME,Acme Co,,true,23/11/1985,Car?,Corolla,School?,St Mary"


def _csv(*lines: str) -> bytes:
    return ("\n".join(lines) + "\n").encode()


def _problems(content: bytes) -> list[tuple[int, str, str]]:
    with pytest.raises(ImportRejected) as e:
        parse(content)
    return [(p.line, p.column, p.message) for p in e.value.problems]


def test_a_good_file_gives_one_row_per_person() -> None:
    rows = parse(_csv(HEADER, STAFF, CONTACT))
    assert [(r.line, r.email, r.user_type, r.tenant_code) for r in rows] == [
        (2, "jane@example.com", "internal", "PS"),
        (3, "sam@example.com", "external", "ACME"),
    ]
    assert rows[0].role == "onboarding.specialist" and rows[0].is_primary is False
    assert rows[1].is_primary is True and rows[1].tenant_name == "Acme Co"
    assert rows[0].answer_1 == "rex"  # normalised like the sign-in compares them


@pytest.mark.parametrize(
    "value", ["1985-11-23", "23/11/1985", "23-11-1985", "23111985", " 1985-11-23 "]
)
def test_the_date_of_birth_is_read_in_the_accepted_forms(value: str) -> None:
    line = CONTACT.replace("23/11/1985", value)
    assert parse(_csv(HEADER, line))[0].dob_iso == "1985-11-23"


@pytest.mark.parametrize("value", ["11/23/1985", "31/02/1990", "1985/11/23", "yesterday", ""])
def test_a_date_that_is_not_one_of_those_is_refused(value: str) -> None:
    problems = _problems(_csv(HEADER, CONTACT.replace("23/11/1985", value)))
    assert [p[:2] for p in problems] == [(2, "date_of_birth")]


def test_a_bom_header_case_and_blank_lines_are_fine() -> None:
    content = b"\xef\xbb\xbf" + _csv(HEADER.upper(), "", STAFF, ",,,,,,,,,,,", CONTACT)
    assert [r.line for r in parse(content)] == [3, 5]


def test_a_quoted_cell_can_hold_a_comma() -> None:
    line = STAFF.replace("Pet?", '"Pet, first?"')
    assert parse(_csv(HEADER, line))[0].question_1 == "Pet, first?"


def test_every_problem_is_listed_with_its_line_and_column() -> None:
    bad_email = STAFF.replace("jane@example.com", "not-an-email")
    no_role = CONTACT.replace(",external,ACME,Acme Co,,true", ",internal,ACME,Acme Co,,false")
    problems = _problems(_csv(HEADER, bad_email, no_role))
    assert (2, "email") in [p[:2] for p in problems]
    assert (3, "role") in [p[:2] for p in problems]


@pytest.mark.parametrize(
    ("line", "column"),
    [
        (STAFF.replace("internal", "boss"), "user_type"),
        (STAFF.replace(",PS,", ",ps 1,"), "tenant_code"),
        (STAFF.replace(",onboarding.specialist,", ",,"), "role"),
        (CONTACT.replace(",,true,", ",portal.admin,true,"), "role"),
        (STAFF.replace(",onboarding.specialist,,", ",onboarding.specialist,true,"), "is_primary"),
        (CONTACT.replace(",true,", ",maybe,"), "is_primary"),
        (STAFF.replace(",Rex,", ",,"), "answer_1"),
        (STAFF.replace(",Pet?,", ",,"), "question_1"),
        (STAFF.replace("Jane,", ","), "display_name"),
    ],
)
def test_each_rule_names_the_column(line: str, column: str) -> None:
    assert column in [p[1] for p in _problems(_csv(HEADER, line))]


def test_the_same_person_twice_is_refused() -> None:
    problems = _problems(
        _csv(HEADER, STAFF, STAFF.upper().replace("JANE@EXAMPLE.COM", "Jane@Example.com"))
    )
    assert problems[0][:2] == (3, "email") and "line 2" in problems[0][2]


def test_the_same_email_as_staff_and_as_a_contact_is_two_people() -> None:
    both = [STAFF, CONTACT.replace("sam@example.com", "jane@example.com")]
    assert len(parse(_csv(HEADER, *both))) == 2


def test_header_problems() -> None:
    assert _problems(_csv("email,colour", STAFF))[0][1] == "colour"
    missing = HEADER.replace("answer_2", "")
    assert "answer_2" in [p[1] for p in _problems(_csv(missing.rstrip(","), STAFF))]
    assert _problems(b"") == [(0, "", "The file is empty.")]
    assert _problems(_csv(HEADER))[0][0] == 0  # no rows


def test_wrong_number_of_columns_is_refused() -> None:
    assert _problems(_csv(HEADER, STAFF + ",extra"))[0][:2] == (2, "")


def test_limits() -> None:
    many = [HEADER] + [STAFF.replace("jane@", f"p{i}@") for i in range(MAX_ROWS + 1)]
    assert "At most" in _problems(_csv(*many))[0][2]
    assert "larger" in _problems(b"x" * (300 * 1024))[0][2]
    assert "UTF-8" in _problems(b"\xff\xfe\x00bad")[0][2]


def test_no_message_quotes_a_value_from_the_file() -> None:
    nasty = "secret-answer"
    line = f"x@@bad,{nasty},boss,ps1,,,maybe,{nasty},,{nasty},,"
    text = " ".join(m for _, _, m in _problems(_csv(HEADER, line)))
    assert nasty not in text and "x@@bad" not in text


def test_the_template_in_the_staff_app_has_the_right_columns_and_empty_answers() -> None:
    path = (
        Path(__file__).resolve().parents[4]
        / "apps"
        / "web-internal"
        / "public"
        / "templates"
        / "user-import-template.csv"
    )
    if not path.exists():
        pytest.skip("the repository checkout has no staff app")
    assert path.read_text(encoding="utf-8").splitlines()[0] == HEADER
    # The answers are left empty on purpose: uploading the template as it is must be refused, and
    # say that exactly those values are missing.
    problems = _problems(path.read_bytes())
    assert sorted((line, column, message) for line, column, message in problems) == [
        (2, "answer_1", "Required."),
        (2, "answer_2", "Required."),
        (3, "answer_1", "Required."),
        (3, "answer_2", "Required."),
    ]
    # Filled in, the same rows are accepted.
    lines = path.read_text(encoding="utf-8").splitlines()
    filled = [lines[0]]
    for line in lines[1:]:
        cells = line.split(",")
        cells[COLUMNS.index("answer_1")] = "Rex"
        cells[COLUMNS.index("answer_2")] = "Lisbon"
        filled.append(",".join(cells))
    assert [r.user_type for r in parse(_csv(*filled))] == ["internal", "external"]


@pytest.mark.parametrize(
    "column",
    [
        "email",
        "display_name",
        "user_type",
        "tenant_code",
        "date_of_birth",
        "question_1",
        "answer_1",
        "question_2",
        "answer_2",
    ],
)
def test_every_mandatory_column_left_empty_is_reported_as_required(column: str) -> None:
    cells = STAFF.split(",")
    cells[COLUMNS.index(column)] = ""
    assert (2, column, "Required.") in _problems(_csv(HEADER, ",".join(cells)))


def test_all_the_empty_mandatory_values_of_a_row_are_listed_together() -> None:
    row = ",,,,,,,,,,,x"  # only the last cell is filled in
    columns = {c for _, c, m in _problems(_csv(HEADER, row)) if m == "Required."}
    assert columns == {
        "email",
        "display_name",
        "user_type",
        "tenant_code",
        "date_of_birth",
        "question_1",
        "answer_1",
        "question_2",
    }


def test_a_tenant_name_longer_than_the_limit_is_refused() -> None:
    long_name = "N" * (MAX_TENANT_NAME + 1)
    contact = CONTACT.replace("Acme Co", long_name)
    assert _problems(_csv(HEADER, contact)) == [
        (2, "tenant_name", f"At most {MAX_TENANT_NAME} characters.")
    ]
    assert parse(_csv(HEADER, CONTACT.replace("Acme Co", "N" * MAX_TENANT_NAME)))
