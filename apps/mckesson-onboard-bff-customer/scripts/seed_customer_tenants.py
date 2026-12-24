"""Create an `onboard.tenant` for every customer, so invitees can be placed on a customer.

    cd apps/mckesson-onboard-bff-customer
    poetry run python scripts/seed_customer_tenants.py

A customer's tenant is how a signed-in person is tied to that customer: the portal reads the user's
tenant from `onboard.user` and matches its `tenant_code` to the customer code (see
`app/data/onboard_users.py`). The code is the customer code without the `cust-` prefix, upper-cased
with `_` for `-`: `cust-patel-ophthalmology` -> `PATEL_OPHTHALMOLOGY`.

The customer is linked to its tenant (`customers.tenant_uid`), which the document upload uses.

Idempotent: re-running updates the name. It never touches users or other tenants. Run
`scripts/seed_customers.py` first (the customers must exist). Reads DATABASE_URL from the
environment or apps/mckesson-onboard-bff-customer/.env, and prints each tenant's id: use it as the
`tenant_uid` when inviting someone to that customer.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# apps/mckesson-onboard-bff-customer uses package-mode = false, so `app` isn't installed in the
# venv.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from app.db.engine import dispose_engine, get_sessionmaker, is_db_enabled  # noqa: E402
from sqlalchemy import text  # noqa: E402

PREFIX = "cust-"

# tenant_code must match ^[A-Z][A-Z0-9_]{1,24}$ (a database check constraint).
_UPSERT = text(
    """
    INSERT INTO onboard.tenant (tenant_code, tenant_type, name)
    VALUES (:code, 'external', :name)
    ON CONFLICT (tenant_code) DO UPDATE SET name = EXCLUDED.name
    RETURNING uid
    """
)


# The link the document upload files a customer's documents by (migration MK203_0001).
_LINK = text("UPDATE customers SET tenant_uid = :tenant WHERE customer_code = :customer")


def tenant_code_for(customer_code: str) -> str:
    """`cust-patel-ophthalmology` -> `PATEL_OPHTHALMOLOGY`."""
    body = customer_code.removeprefix(PREFIX)
    return body.upper().replace("-", "_")


async def main() -> int:
    if not is_db_enabled():
        print(
            "DATABASE_URL is not set (env or apps/mckesson-onboard-bff-customer/.env).",
            file=sys.stderr,
        )
        return 2
    async with get_sessionmaker()() as session, session.begin():
        customers = (
            await session.execute(
                text("SELECT customer_code, legal_name FROM customers ORDER BY customer_code")
            )
        ).all()
        if not customers:
            print("No customers found. Run scripts/seed_customers.py first.", file=sys.stderr)
            return 1
        for customer_code, legal_name in customers:
            code = tenant_code_for(customer_code)
            uid = (await session.execute(_UPSERT, {"code": code, "name": legal_name})).scalar_one()
            await session.execute(_LINK, {"tenant": uid, "customer": customer_code})
            print(f"{code:<26} {uid}  <- {customer_code}")
    await dispose_engine()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
