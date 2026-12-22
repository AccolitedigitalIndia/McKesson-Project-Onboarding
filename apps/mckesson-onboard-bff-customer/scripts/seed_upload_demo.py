"""Seed a customer tenant and one onboarding case, to try the document upload to Azure Blob locally.

    cd apps/mckesson-onboard-bff-customer
    poetry run python scripts/seed_upload_demo.py

The upload (`POST /documents/upload`) needs a tenant for the customer and a case that belongs to
it (`app/document_storage.py`). A fresh local database has neither. This creates, idempotently:

* the tenant `PATEL_OPHTHALMOLOGY` (the hero customer, `cust-patel-ophthalmology`);
* the customer type `independent_pharmacy` (as `015_customer_types.sql` does);
* a workflow `local_upload_demo` with one DRAFT version (a case needs a workflow version; a draft
  one needs no approval or snapshot);
* one case, opportunity id `LOCAL-UPLOAD-DEMO-001`, owned by Provider Solutions.

It prints the tenant id and the case id: use the case id as the `case_id` form field, and
`cust-patel-ophthalmology` as `customer_id`. Running it again changes nothing.

LOCAL DATABASES ONLY. It refuses to run unless ENVIRONMENT=local and the database host is this
machine: demo rows must never reach a shared or deployed database. Reads DATABASE_URL from the
environment or apps/mckesson-onboard-bff-customer/.env.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

# This app uses package-mode = false, so `app` is not installed in the venv.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from app.db.engine import database_url, dispose_engine, get_sessionmaker  # noqa: E402
from sqlalchemy import text  # noqa: E402

CUSTOMER_CODE = "cust-patel-ophthalmology"
TENANT_CODE = "PATEL_OPHTHALMOLOGY"
TENANT_NAME = "Patel Ophthalmology"
CUSTOMER_TYPE_KEY = "independent_pharmacy"
WORKFLOW_KEY = "local_upload_demo"
OPPORTUNITY_ID = "LOCAL-UPLOAD-DEMO-001"

# The system user every seed file uses as `created_by` (it exists after the migrations).
SYSTEM_USER = "ffffffff-ffff-ffff-ffff-ffffffffffff"
# Provider Solutions: the internal tenant that works the cases of phase 1 (migration MTIS_0001).
PROVIDER_SOLUTIONS_TENANT = "00000000-0000-0000-0000-000000020000"

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def local_only_problem(environment: str, url: str | None) -> str | None:
    """Why this must not run here, or None when it is safe (local environment, local database)."""
    if environment.strip().lower() != "local":
        return "ENVIRONMENT must be 'local'"
    if not url:
        return "DATABASE_URL is not set (env or apps/mckesson-onboard-bff-customer/.env)"
    host = (urlsplit(url).hostname or "").lower()
    if host not in _LOCAL_HOSTS:
        return f"the database host must be this machine, not '{host}'"
    return None


_TENANT = text(
    """
    INSERT INTO onboard.tenant (tenant_code, tenant_type, name)
    VALUES (:code, 'external', :name)
    ON CONFLICT (tenant_code) DO UPDATE SET name = EXCLUDED.name
    RETURNING uid::text
    """
)
_CUSTOMER_TYPE = text(
    """
    INSERT INTO config.customer_type (created_by, updated_by, customer_type_key, name)
    VALUES (:user, :user, :key, 'Independent pharmacy')
    ON CONFLICT (customer_type_key) DO UPDATE SET name = EXCLUDED.name
    RETURNING uid::text
    """
)
_WORKFLOW = text(
    """
    INSERT INTO config.workflow (created_by, updated_by, workflow_key, name, config_scope)
    VALUES (:user, :user, :key, 'Local upload demo', 'foundation')
    ON CONFLICT (workflow_key) DO UPDATE SET name = EXCLUDED.name
    RETURNING uid::text
    """
)
_WORKFLOW_VERSION = text(
    """
    INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no, status)
    VALUES (:user, :user, CAST(:workflow AS uuid), 1, 'draft')
    ON CONFLICT (workflow_uid, version_no) DO UPDATE SET updated_at = now()
    RETURNING uid::text
    """
)
_CASE = text(
    """
    INSERT INTO runtime.onboarding_case (
        created_by, updated_by, tenant_uid, owning_tenant_uid, opportunity_id,
        customer_type_uid, workflow_version_uid, status
    )
    VALUES (
        :user, :user, CAST(:tenant AS uuid), CAST(:owner AS uuid), :opportunity,
        CAST(:customer_type AS uuid), CAST(:version AS uuid), 'active'
    )
    ON CONFLICT (opportunity_id) DO UPDATE SET updated_at = now()
    RETURNING uid::text, tenant_uid::text
    """
)


async def main() -> int:
    problem = local_only_problem(os.getenv("ENVIRONMENT", ""), database_url())
    if problem:
        print(f"Refusing to seed: {problem}.", file=sys.stderr)
        return 2
    async with get_sessionmaker()() as session, session.begin():
        tenant = (
            await session.execute(_TENANT, {"code": TENANT_CODE, "name": TENANT_NAME})
        ).scalar_one()
        customer_type = (
            await session.execute(_CUSTOMER_TYPE, {"user": SYSTEM_USER, "key": CUSTOMER_TYPE_KEY})
        ).scalar_one()
        workflow = (
            await session.execute(_WORKFLOW, {"user": SYSTEM_USER, "key": WORKFLOW_KEY})
        ).scalar_one()
        version = (
            await session.execute(_WORKFLOW_VERSION, {"user": SYSTEM_USER, "workflow": workflow})
        ).scalar_one()
        case_uid, case_tenant = (
            await session.execute(
                _CASE,
                {
                    "user": SYSTEM_USER,
                    "tenant": tenant,
                    "owner": PROVIDER_SOLUTIONS_TENANT,
                    "opportunity": OPPORTUNITY_ID,
                    "customer_type": customer_type,
                    "version": version,
                },
            )
        ).one()
    await dispose_engine()

    if case_tenant != tenant:
        print(
            f"The case {OPPORTUNITY_ID} already exists under another tenant ({case_tenant}).",
            file=sys.stderr,
        )
        return 1
    print(f"tenant   {TENANT_CODE:<22} {tenant}")
    print(f"case     {OPPORTUNITY_ID:<22} {case_uid}")
    print()
    print(f"customer_id = {CUSTOMER_CODE}")
    print(f"case_id     = {case_uid}")
    print(f"blob path   = {tenant}/{case_uid}/<document_uid>/<file name>")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
