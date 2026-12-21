"""The invited contact's first and last name, from the name Step 1 recorded.

Step 1 stores the contact as ``display_name``: "First Last" (the first and last name of the start
event joined by a space), or the part of the email before the ``@`` when the event gave no name.
The invitation service makes the Okta user with a first and a last name (it defaults them to
``Test User`` when it is given none), so the sender passes what it can recover:

* the email's own local part is not a name: nothing is passed for it;
* one word is a first name only; more than one: the last word is the last name, the rest the first
  (a surname of several words ends up partly in the first name, which Okta accepts);
* a part Okta would refuse (over 50 characters, a digit or markup, no letter: the invitation
  service's ``PersonName`` rule) is left out, so the service's placeholder is used and the
  invitation is never refused over a name.

Names are personal data (ADR-0005): they go into the request body and nowhere else, never a log.
"""

from __future__ import annotations

import unicodedata

MAX_NAME_LENGTH = 50  # Okta's limit, as in the invitation service
_PUNCTUATION = frozenset(" '’-.,")


def _clean(part: str) -> str | None:
    part = part.strip()
    if not part or len(part) > MAX_NAME_LENGTH:
        return None
    for char in part:
        if not (char.isalpha() or unicodedata.category(char).startswith("M")) and (
            char not in _PUNCTUATION
        ):
            return None
    return part if any(char.isalpha() for char in part) else None


def person_names(display_name: str | None, email: str) -> tuple[str | None, str | None]:
    """(first name, last name) of the contact; each None when it cannot be told or Okta would
    refuse it."""
    words = (display_name or "").split()
    if not words or " ".join(words).lower() == email.split("@", 1)[0].strip().lower():
        return None, None
    if len(words) == 1:
        return _clean(words[0]), None
    return _clean(" ".join(words[:-1])), _clean(words[-1])
