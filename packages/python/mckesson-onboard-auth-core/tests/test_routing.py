from __future__ import annotations

import pytest
from auth_core.routing import email_domain, route_for_email, staff_domains_from_env

STAFF = frozenset({"mckesson.com"})


@pytest.mark.parametrize(
    "email",
    ["a@mckesson.com", "A.B@McKesson.COM", "  a@mckesson.com  ", "a+tag@mckesson.com"],
)
def test_staff_domain_routes_to_staff(email: str) -> None:
    assert route_for_email(email, STAFF) == "staff"


@pytest.mark.parametrize(
    "email",
    [
        "dr@patelretina.example",
        "a@sub.mckesson.com",  # exact match only
        "a@mckesson.com.evil.io",  # lookalike
        "a@notmckesson.com",
        "mckesson.com@gmail.com",  # staff domain in the local part
    ],
)
def test_everything_else_routes_to_customer(email: str) -> None:
    assert route_for_email(email, STAFF) == "customer"


@pytest.mark.parametrize("email", ["", "no-at-sign", "@mckesson.com", "a@", "a@nodot", "a b@x.com"])
def test_malformed_email_is_rejected(email: str) -> None:
    with pytest.raises(ValueError):
        email_domain(email)


def test_domains_come_from_env_and_default_to_mckesson(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STAFF_EMAIL_DOMAINS", raising=False)
    assert staff_domains_from_env() == {"mckesson.com"}
    monkeypatch.setenv("STAFF_EMAIL_DOMAINS", " McKesson.com, @sub.example.org ,")
    assert staff_domains_from_env() == {"mckesson.com", "sub.example.org"}
