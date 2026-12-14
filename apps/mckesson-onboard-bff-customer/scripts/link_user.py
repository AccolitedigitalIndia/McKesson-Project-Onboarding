"""Pre-register an email for a customer so that user lands on that customer.

    cd apps/mckesson-onboard-bff-customer
    poetry run python scripts/link_user.py --email dr.patel@clinic.com \
        --customer cust-patel-ophthalmology [--role owner]

Creates a `customer_users` invite (status=invited, okta_sub empty). On the
user's first login, GET /me binds their immutable Okta `sub` to the row. The
user must also be assigned to the Okta app (done in the Okta admin console).
Safe to re-run.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from app.data import customer_repo  # noqa: E402
from app.db.engine import dispose_engine, is_db_enabled  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--email", required=True, help="Okta login email of the user")
    parser.add_argument(
        "--customer", required=True, help="customers.id, e.g. cust-patel-ophthalmology"
    )
    parser.add_argument("--role", choices=["owner", "member"], default="member")
    args = parser.parse_args()

    if not is_db_enabled():
        print(
            "DATABASE_URL is not set (env or apps/mckesson-onboard-bff-customer/.env).",
            file=sys.stderr,
        )
        return 2
    if await customer_repo.get(args.customer) is None:
        print(f"Unknown customer {args.customer!r}. Run seed_customers.py first.", file=sys.stderr)
        return 1
    await customer_repo.add_invite(args.email, args.customer, args.role)
    await dispose_engine()
    print(f"Invited {args.email} -> {args.customer} ({args.role}).")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
