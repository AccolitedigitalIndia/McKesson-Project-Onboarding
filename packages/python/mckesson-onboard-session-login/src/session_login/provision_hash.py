"""Make the entry for one dev/QA test user (see migration PWLOGIN_0002).

    cd packages/python/mckesson-onboard-session-login
    poetry run python -m session_login.provision_hash

Asks for the date of birth and the two security questions with their answers (the answers and the
date are typed hidden, never put on a command line), then prints a Python dict to paste into
``TEST_USERS`` in the migration. Only argon2id hashes are printed: the date and the answers
themselves are not written anywhere. The questions are printed as typed, so do not put a secret in
them. Email, name, tenant and role are given with options and are printed as they are.

    poetry run python -m session_login.provision_hash --email a.b@example.com --name "A B" \
        --user-type internal --tenant PS --role portal.admin
"""

from __future__ import annotations

import argparse
import getpass
import pprint
import sys

from session_login.passwords import hash_secret, normalise_answer, normalise_dob


def make_entry(
    *,
    email: str,
    display_name: str,
    user_type: str,
    tenant_code: str,
    role: str | None,
    is_primary: bool,
    dob: str,
    question_1: str,
    answer_1: str,
    question_2: str,
    answer_2: str,
) -> dict[str, object]:
    """The migration entry. Raises ValueError when a value is unusable (no values in the text)."""
    if user_type not in ("internal", "external"):
        raise ValueError("user type must be internal or external")
    if user_type == "internal" and not role:
        raise ValueError("a staff user needs --role")
    if not question_1.strip() or not question_2.strip():
        raise ValueError("both questions are required")
    entry: dict[str, object] = {
        "email": email.strip(),
        "display_name": display_name.strip(),
        "user_type": user_type,
        "tenant_code": tenant_code.strip(),
        "dob_hash": hash_secret(normalise_dob(dob)),
        "question_1": question_1.strip(),
        "answer_1_hash": hash_secret(normalise_answer(answer_1)),
        "question_2": question_2.strip(),
        "answer_2_hash": hash_secret(normalise_answer(answer_2)),
    }
    if user_type == "internal":
        entry["role"] = role
    else:
        entry["is_primary"] = is_primary
    return entry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True, help="display name")
    parser.add_argument("--user-type", choices=["internal", "external"], required=True)
    parser.add_argument("--tenant", required=True, help="tenant code, e.g. PS (staff)")
    parser.add_argument("--role", help="staff only: the role (auth_group.group_name)")
    parser.add_argument("--primary", action="store_true", help="contact only: primary contact")
    args = parser.parse_args(argv)

    dob = getpass.getpass("Date of birth (YYYY-MM-DD): ")
    q1 = input("Security question 1: ")
    a1 = getpass.getpass("Answer 1: ")
    q2 = input("Security question 2: ")
    a2 = getpass.getpass("Answer 2: ")
    try:
        entry = make_entry(
            email=args.email,
            display_name=args.name,
            user_type=args.user_type,
            tenant_code=args.tenant,
            role=args.role,
            is_primary=args.primary,
            dob=dob,
            question_1=q1,
            answer_1=a1,
            question_2=q2,
            answer_2=a2,
        )
    except ValueError as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 1
    print("\nAdd this to TEST_USERS in PWLOGIN_0002 (or a newer revision):\n")
    pprint.pprint(entry, sort_dicts=False, width=100)
    return 0


if __name__ == "__main__":
    sys.exit(main())
