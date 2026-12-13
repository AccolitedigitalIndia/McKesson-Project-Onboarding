"""Load customers.json and insights.json (apps/mckesson-onboard-bff-customer/src/app/data) into
PostgreSQL.

Idempotent: re-running upserts the customers and replaces their contacts,
addresses, verifications and insights from the fixtures. It never touches `customer_users`.

    pnpm db:migrate                          # from the repo root: the shared migrations module
    cd apps/mckesson-onboard-bff-customer
    poetry run python scripts/seed_customers.py

Reads DATABASE_URL from the environment or apps/mckesson-onboard-bff-customer/.env.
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

from app.data.customer_repo import seed_customers, seed_insights  # noqa: E402
from app.data.fixtures import load_customers, load_insights  # noqa: E402
from app.db.engine import dispose_engine, get_sessionmaker, is_db_enabled  # noqa: E402


async def main() -> int:
    if not is_db_enabled():
        print(
            "DATABASE_URL is not set (env or apps/mckesson-onboard-bff-customer/.env).",
            file=sys.stderr,
        )
        return 2
    customers = load_customers()  # validates the JSON against the Pydantic schemas
    insights = load_insights()
    async with get_sessionmaker()() as session, session.begin():
        count = await seed_customers(session, customers)
        n_insights = await seed_insights(session, customers, insights)
    await dispose_engine()
    print(f"Seeded {count} customers and {n_insights} insights.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
