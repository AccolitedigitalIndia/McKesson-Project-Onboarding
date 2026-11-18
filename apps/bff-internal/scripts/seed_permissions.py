"""Seed sample groups, actions and mappings so /permissions/sync can be tried.

Idempotent.
    cd apps/bff-internal
    poetry run alembic upgrade head
    poetry run python scripts/seed_permissions.py

Reads DATABASE_URL from the environment or apps/bff-internal/.env.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from app.db.engine import dispose_engine, get_sessionmaker, is_db_enabled  # noqa: E402
from app.db.models import actions, group_actions, groups  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

MATRIX: dict[str, list[str]] = {
    "Specialist": ["case.view", "case.update"],
    "TeamLead": ["case.view", "case.update", "case.assign"],
    "Admin": ["case.view", "case.update", "case.assign", "user.manage"],
    "NoActions": [],  # group exists but grants nothing (403 path)
}


async def main() -> int:
    if not is_db_enabled():
        print("DATABASE_URL is not set.", file=sys.stderr)
        return 2
    async with get_sessionmaker()() as s, s.begin():
        for name in MATRIX:
            await s.execute(pg_insert(groups).values(name=name).on_conflict_do_nothing())
        for name in {a for acts in MATRIX.values() for a in acts}:
            await s.execute(pg_insert(actions).values(name=name).on_conflict_do_nothing())
        gid = {r.name: r.id for r in await s.execute(select(groups.c.id, groups.c.name))}
        aid = {r.name: r.id for r in await s.execute(select(actions.c.id, actions.c.name))}
        for g, acts in MATRIX.items():
            for a in acts:
                await s.execute(
                    pg_insert(group_actions)
                    .values(group_id=gid[g], action_id=aid[a])
                    .on_conflict_do_nothing()
                )
    await dispose_engine()
    print(f"Seeded {len(MATRIX)} groups.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
