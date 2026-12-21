"""Local only: give the mock staff sign-in's administrator a database row and the permissions to use the console.

The mock sign-in (SIGNIN_GATEWAY=mock) keeps its people in the bff-internal's memory, but the workflow runner and the
configurator ask user-service (the database) what a person may do. A local database has no such row, and the
`portal.admin` role holds no permission there (the migrations that map them run in dev and QA only), so the console
answers 403. This adds, idempotently: the mock `admin@mckesson.example` as an active internal user of the McKesson tenant
(same uid the mock sign-in derives), in role `portal.admin`, and maps `roles.manage` and `configurator.access` to that role.

Run by start_wfc.py. Refuses a host that is not this machine. The URL is read as in reset_local_db.py and never printed.
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reset-local-db"))
from reset_local_db import database_url  # noqa: E402

EMAIL = "admin@mckesson.example"
ROLE = "portal.admin"
PERMISSIONS = ("roles.manage", "configurator.access")
MCKESSON_TENANT = "00000000-0000-0000-0000-000000010000"
# The same derivation as apps/mckesson-onboard-bff-internal/src/app/mock/users.py
UID = uuid.uuid5(uuid.uuid5(uuid.NAMESPACE_URL, "urn:onboard:mock-staff"), EMAIL)


async def seed(url: str) -> None:
    import asyncpg

    conn = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://", 1))
    try:
        async with conn.transaction():
            await conn.execute(
                'INSERT INTO onboard."user" (uid, user_type, email, display_name, status) '
                "VALUES ($1, 'internal', $2, 'Alex Admin', 'active') ON CONFLICT (uid) DO NOTHING",
                UID,
                EMAIL,
            )
            await conn.execute(
                "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                UID,
                uuid.UUID(MCKESSON_TENANT),
            )
            group = await conn.fetchval("SELECT uid FROM onboard.auth_group WHERE group_name = $1", ROLE)
            if group is None:
                sys.exit(f"role {ROLE} does not exist: run reset-local-db first.")
            has_role = await conn.fetchval(
                "SELECT count(*) FROM onboard.user_group WHERE user_uid = $1 AND group_uid = $2", UID, group
            )
            if not has_role:
                await conn.execute(
                    "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid, user_type, role_type) "
                    "VALUES ($1, $2, $3, 'internal', 'internal')",
                    UID,
                    group,
                    uuid.UUID(MCKESSON_TENANT),
                )
            for code in PERMISSIONS:
                await conn.execute(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT $1, uid FROM onboard.auth_permission WHERE code = $2 "
                    "ON CONFLICT (group_uid, permission_uid) DO NOTHING",
                    group,
                    code,
                )
    finally:
        await conn.close()


def main() -> None:
    url = database_url()
    host = urlsplit(url.replace("postgresql+asyncpg://", "postgresql://", 1)).hostname or ""
    if host not in ("localhost", "127.0.0.1", "::1"):
        sys.exit("not a local database: refusing.")
    asyncio.run(seed(url))
    print(f"mock administrator {EMAIL} is a database user with {ROLE} ({', '.join(PERMISSIONS)})")


if __name__ == "__main__":
    main()
