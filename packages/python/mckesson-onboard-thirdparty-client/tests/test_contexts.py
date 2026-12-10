from __future__ import annotations

import pytest
from pydantic import ValidationError
from thirdparty_client.contexts import NpiLookupContext, NpiSearchContext

VALID_NPIS = ["1467949560", "1427907088", "1750688206", "1234567893"]


@pytest.mark.parametrize("npi", VALID_NPIS)
def test_a_valid_npi_is_accepted(npi: str) -> None:
    assert NpiLookupContext(npi=npi).npi == npi


@pytest.mark.parametrize(
    "npi",
    [
        "1234567890",  # right shape, wrong check digit
        "146794956",  # 9 digits
        "14679495601",  # 11 digits
        "146794956x",  # not all digits
        "0467949560",  # NPIs start with 1 or 2
        "",
    ],
)
def test_an_invalid_npi_is_refused(npi: str) -> None:
    with pytest.raises(ValidationError):
        NpiLookupContext(npi=npi)


def test_surrounding_whitespace_is_stripped() -> None:
    assert NpiLookupContext(npi=" 1467949560 ").npi == "1467949560"


def test_an_unknown_field_is_refused() -> None:
    with pytest.raises(ValidationError):
        NpiLookupContext(npi="1467949560", number="1")  # type: ignore[call-arg]


def test_search_accepts_the_sample_query_and_uppercases_the_state() -> None:
    ctx = NpiSearchContext(last_name="Smith", state="oh", enumeration_type="NPI-1", limit=3)
    assert (ctx.last_name, ctx.state, ctx.enumeration_type, ctx.limit) == (
        "Smith",
        "OH",
        "NPI-1",
        3,
    )


def test_search_defaults() -> None:
    ctx = NpiSearchContext(last_name="Smith")
    assert (ctx.limit, ctx.skip) == (10, 0)


def test_search_with_only_a_state_is_refused() -> None:
    with pytest.raises(ValidationError, match="at least one"):
        NpiSearchContext(state="OH")


def test_search_with_only_a_city_is_refused() -> None:
    with pytest.raises(ValidationError):
        NpiSearchContext(city="Akron")


def test_empty_strings_count_as_absent() -> None:
    with pytest.raises(ValidationError):
        NpiSearchContext(last_name="  ", first_name="")


@pytest.mark.parametrize("limit", [0, 201, -1])
def test_search_limit_is_between_1_and_200(limit: int) -> None:
    with pytest.raises(ValidationError):
        NpiSearchContext(last_name="Smith", limit=limit)


@pytest.mark.parametrize("skip", [-1, 1001])
def test_search_skip_is_between_0_and_1000(skip: int) -> None:
    with pytest.raises(ValidationError):
        NpiSearchContext(last_name="Smith", skip=skip)


@pytest.mark.parametrize("name", ["*", "S*", "*mith"])
def test_a_wildcard_needs_two_letters_before_it(name: str) -> None:
    with pytest.raises(ValidationError, match="wildcard"):
        NpiSearchContext(last_name=name)


def test_a_wildcard_with_two_letters_is_accepted() -> None:
    assert NpiSearchContext(last_name="Sm*").last_name == "Sm*"


@pytest.mark.parametrize("state", ["O", "OHIO", "1H"])
def test_state_is_two_letters(state: str) -> None:
    with pytest.raises(ValidationError):
        NpiSearchContext(last_name="Smith", state=state)


def test_enumeration_type_is_one_of_the_two() -> None:
    with pytest.raises(ValidationError):
        NpiSearchContext(last_name="Smith", enumeration_type="NPI-3")  # type: ignore[arg-type]


def test_search_unknown_field_is_refused() -> None:
    with pytest.raises(ValidationError):
        NpiSearchContext(lastname="Smith")  # type: ignore[call-arg]
