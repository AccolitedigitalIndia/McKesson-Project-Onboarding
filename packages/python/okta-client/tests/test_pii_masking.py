"""Personal data in stored bodies: profile fields and any email address are masked (default on)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from okta_client.redaction import (
    MASK,
    mask_headers,
    mask_json,
    pii_masking_enabled,
    set_pii_masking,
)


@pytest.fixture(autouse=True)
def _restore() -> Iterator[None]:
    yield
    set_pii_masking(True)


PROFILE = {
    "id": "00u1abcdefghijkl",
    "status": "ACTIVE",
    "profile": {
        "email": "dr.patel@example.com",
        "login": "dr.patel@example.com",
        "firstName": "Amit",
        "last_name": "Patel",
        "displayName": "Dr Amit Patel",
        "mobilePhone": "555-0100",
        "organization": "Patel Ophthalmology",
    },
}


def test_profile_fields_are_masked_and_the_rest_is_kept() -> None:
    masked = mask_json(PROFILE)
    assert masked["id"] == "00u1abcdefghijkl" and masked["status"] == "ACTIVE"
    assert masked["profile"]["organization"] == "Patel Ophthalmology"
    for field in ("email", "login", "firstName", "last_name", "displayName", "mobilePhone"):
        assert masked["profile"][field] == MASK, field
    assert "dr.patel" not in str(masked) and "Amit" not in str(masked)


def test_an_email_inside_free_text_is_masked() -> None:
    masked = mask_json(
        {
            "errorCode": "E0000001",
            "errorSummary": "login: dr.patel@example.com: An object with this field already exists",
            "errorCauses": [{"errorSummary": "contact o'brien+x@sub.example.co.uk now"}],
        }
    )
    assert masked["errorCode"] == "E0000001"  # codes stay readable
    assert masked["errorSummary"] == f"login: {MASK}: An object with this field already exists"
    assert masked["errorCauses"][0]["errorSummary"] == f"contact {MASK} now"


def test_the_switch_turns_it_off() -> None:
    set_pii_masking(False)
    assert pii_masking_enabled() is False
    assert mask_json(PROFILE)["profile"]["email"] == "dr.patel@example.com"
    set_pii_masking(True)
    assert mask_json(PROFILE)["profile"]["email"] == MASK


def test_a_dpop_proof_header_is_masked_but_the_nonce_is_not() -> None:
    """The proof's `htu` is the full request URL (it can hold a login); the nonce is harmless."""
    masked = mask_headers(
        {"DPoP": "eyJ.htu=https://x/users/dr.patel@example.com.sig", "DPoP-Nonce": "n-1"}
    )
    assert masked == {"DPoP": MASK, "DPoP-Nonce": "n-1"}
