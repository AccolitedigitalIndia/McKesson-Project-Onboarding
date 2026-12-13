"""Password rules shown on 2.8 and 3.8 ("Password must include").

The identity provider's password policy is the real control (Okta enforces
it on set/reset). These rules mirror it so the mock behaves the same and the
screens can explain a rejection. Keep them in sync with PASSWORD_RULES in
@mckesson/api-types and with the Okta password policy (docs/okta-setup.md).
"""

from __future__ import annotations

import re
from collections.abc import Callable

MIN_LENGTH = 10

RULES: dict[str, Callable[[str], bool]] = {
    "min_length": lambda p: len(p) >= MIN_LENGTH,
    "uppercase": lambda p: re.search(r"[A-Z]", p) is not None,
    "number": lambda p: re.search(r"\d", p) is not None,
    "special": lambda p: re.search(r"[^A-Za-z0-9]", p) is not None,
}


def failed_rules(password: str) -> list[str]:
    return [name for name, check in RULES.items() if not check(password)]
