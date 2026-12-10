"""The context contract: what a caller must give for each service.

A context is plain data (a mapping) validated here before anything is sent. Models forbid unknown
fields, so a mistyped key fails loudly instead of quietly widening a search.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_NPI_PREFIX = "80840"  # the ISO prefix the NPI check digit is computed with
_NAME_FIELDS = ("first_name", "last_name", "organization_name", "taxonomy_description", "city")
_WILDCARD_MIN_PREFIX = 2  # NPPES needs two characters before a `*`


def npi_check_digit_ok(npi: str) -> bool:
    """The Luhn test over `80840` + the NPI, as CMS defines the check digit."""
    total = 0
    for position, char in enumerate(reversed(_NPI_PREFIX + npi)):
        digit = int(char)
        if position % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _blank_to_none(value: Any) -> Any:
    if isinstance(value, str) and not value.strip():
        return None
    return value


class NpiLookupContext(BaseModel):
    """One provider by NPI number."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    npi: str

    @field_validator("npi")
    @classmethod
    def _valid_npi(cls, value: str) -> str:
        if len(value) != 10 or not value.isascii() or not value.isdigit():
            raise ValueError("an NPI is 10 digits")
        if value[0] not in "12":
            raise ValueError("an NPI starts with 1 or 2")
        if not npi_check_digit_ok(value):
            raise ValueError("the NPI check digit is wrong")
        return value


class NpiSearchContext(BaseModel):
    """A search of the registry. At least one name-like criterion is required: NPPES refuses a
    search made only of a state or a city."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str | None = None
    last_name: str | None = None
    organization_name: str | None = None
    taxonomy_description: str | None = None
    postal_code: str | None = None
    city: str | None = None
    state: str | None = None
    enumeration_type: Literal["NPI-1", "NPI-2"] | None = None
    limit: Annotated[int, Field(ge=1, le=200)] = 10
    skip: Annotated[int, Field(ge=0, le=1000)] = 0

    @field_validator(
        "first_name",
        "last_name",
        "organization_name",
        "taxonomy_description",
        "postal_code",
        "city",
        "state",
        "enumeration_type",
        mode="before",
    )
    @classmethod
    def _blank_is_absent(cls, value: Any) -> Any:
        return _blank_to_none(value)

    @field_validator("state")
    @classmethod
    def _two_letter_state(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if len(value) != 2 or not value.isascii() or not value.isalpha():
            raise ValueError("a state is two letters")
        return value.upper()

    @model_validator(mode="after")
    def _criteria(self) -> NpiSearchContext:
        for name in _NAME_FIELDS:
            value = getattr(self, name)
            if value is not None and "*" in value:
                if len(value.split("*", 1)[0]) < _WILDCARD_MIN_PREFIX:
                    raise ValueError(
                        f"{name}: a wildcard needs at least {_WILDCARD_MIN_PREFIX} characters "
                        "before the *"
                    )
        anchors = (
            self.first_name,
            self.last_name,
            self.organization_name,
            self.taxonomy_description,
            self.postal_code,
        )
        if not any(anchors):
            raise ValueError(
                "give at least one of first_name, last_name, organization_name, "
                "taxonomy_description or postal_code"
            )
        return self
