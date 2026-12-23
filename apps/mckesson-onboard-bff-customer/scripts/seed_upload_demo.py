"""Seed a customer tenant and one onboarding case, to try the document upload to Azure Blob locally.

    cd apps/mckesson-onboard-bff-customer
    poetry run python scripts/seed_upload_demo.py

The upload (`POST /documents/upload`) needs a tenant for the customer and a case that belongs to
it (`app/document_storage.py`). A fresh local database has neither. This creates, idempotently:

* the tenant `PATEL_OPHTHALMOLOGY`, linked to the hero customer `cust-patel-ophthalmology`
  (`customers.tenant_uid`; run `scripts/seed_customers.py` first, the customer must exist);
* the customer type `independent_pharmacy` (as `015_customer_types.sql` does);
* a workflow `local_upload_demo` with one DRAFT version (a case needs a workflow version; a draft
  one needs no approval or snapshot);
* one case, opportunity id `LOCAL-UPLOAD-DEMO-001`, owned by Provider Solutions;
* the document type `w_9` with a published rule (2 MB; PDF, PNG, JPEG), because an upload names a
  document type and its rule decides what is accepted. A fresh local database has no document
  types (a release loads them); this is only enough to try the upload;
* three data fields (`legal_name`, `dba_name`, `dea_number`) and the requirement that an
  `independent_pharmacy` provides a `w_9`, so the intake wizard settings can be tried
  (`PUT /configurator/settings/intake/independent_pharmacy`): its questions must be data fields,
  and its documents page lists the customer type's document requirements.

It prints the tenant id and the case id: use the case id as the `case_id` form field,
`cust-patel-ophthalmology` as `customer_id` and `w_9` as `document_type`. Running it again changes
nothing (a rule an administrator published since is left alone).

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
DOCUMENT_TYPE_KEY = "w_9"
DOCUMENT_TYPE_NAME = "W-9"
DEMO_MAX_FILE_BYTES = 2_000_000
DEMO_CONTENT_TYPE_RULE = "^(application/pdf|image/png|image/jpeg)$"
# (field_key, label): text fields the customer answers, enough to build a wizard page.
DEMO_DATA_FIELDS = (
    ("legal_name", "Legal name"),
    ("dba_name", "Doing business as"),
    ("dea_number", "DEA number"),
)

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
_LINK_CUSTOMER = text(
    "UPDATE customers SET tenant_uid = CAST(:tenant AS uuid) WHERE customer_code = :customer "
    "RETURNING customer_code"
)
_CUSTOMER_TYPE = text(
    """
    INSERT INTO config.customer_type (created_by, updated_by, customer_type_key, name)
    VALUES (:user, :user, :key, 'Independent pharmacy')
    ON CONFLICT (customer_type_key) DO UPDATE SET name = EXCLUDED.name
    RETURNING uid::text
    """
)
_DOCUMENT_TYPE = text(
    """
    INSERT INTO config.document_type (created_by, updated_by, type_key, name)
    VALUES (:user, :user, :key, :name)
    ON CONFLICT (type_key) DO UPDATE SET name = EXCLUDED.name
    RETURNING uid::text
    """
)
# Only when the type has no version at all: a draft or published rule saved since is not touched.
_DOCUMENT_RULE = text(
    """
    INSERT INTO config.document_type_version (
        created_by, updated_by, document_type_uid, version_no, content_type_rule,
        max_file_size_bytes, status, approved_by, approved_at
    )
    SELECT CAST(:user AS uuid), CAST(:user AS uuid), CAST(:type AS uuid), 1, CAST(:rule AS text),
           CAST(:max_bytes AS bigint), 'published', CAST(:user AS uuid), now()
    WHERE NOT EXISTS (
        SELECT 1 FROM config.document_type_version WHERE document_type_uid = CAST(:type AS uuid)
    )
    """
)
_DATA_FIELD = text(
    """
    INSERT INTO config.data_field (
        created_by, updated_by, field_key, label, data_type, writer_role, sensitivity, is_pii
    )
    SELECT CAST(:user AS uuid), CAST(:user AS uuid), CAST(:key AS text), CAST(:label AS text),
           'text', 'customer', 'confidential', false
    WHERE NOT EXISTS (SELECT 1 FROM config.data_field WHERE field_key = CAST(:key AS text))
    """
)
_DOCUMENT_REQUIREMENT = text(
    """
    INSERT INTO config.document_requirement (
        created_by, updated_by, customer_type_uid, document_type_uid, required
    )
    SELECT CAST(:user AS uuid), CAST(:user AS uuid), CAST(:customer_type AS uuid),
           CAST(:document_type AS uuid), true
    WHERE NOT EXISTS (
        SELECT 1 FROM config.document_requirement
        WHERE customer_type_uid = CAST(:customer_type AS uuid)
          AND document_type_uid = CAST(:document_type AS uuid)
    )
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
        linked = (
            await session.execute(_LINK_CUSTOMER, {"tenant": tenant, "customer": CUSTOMER_CODE})
        ).first()
        customer_type = (
            await session.execute(_CUSTOMER_TYPE, {"user": SYSTEM_USER, "key": CUSTOMER_TYPE_KEY})
        ).scalar_one()
        document_type = (
            await session.execute(
                _DOCUMENT_TYPE,
                {"user": SYSTEM_USER, "key": DOCUMENT_TYPE_KEY, "name": DOCUMENT_TYPE_NAME},
            )
        ).scalar_one()
        await session.execute(
            _DOCUMENT_RULE,
            {
                "user": SYSTEM_USER,
                "type": document_type,
                "rule": DEMO_CONTENT_TYPE_RULE,
                "max_bytes": DEMO_MAX_FILE_BYTES,
            },
        )
        for field_key, label in DEMO_DATA_FIELDS:
            await session.execute(
                _DATA_FIELD, {"user": SYSTEM_USER, "key": field_key, "label": label}
            )
        await session.execute(
            _DOCUMENT_REQUIREMENT,
            {"user": SYSTEM_USER, "customer_type": customer_type, "document_type": document_type},
        )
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

    if linked is None:
        print(
            f"There is no customer {CUSTOMER_CODE}: run scripts/seed_customers.py first.",
            file=sys.stderr,
        )
        return 1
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
    print(f"document_type = {DOCUMENT_TYPE_KEY}")
    print(f"data fields   = {', '.join(k for k, _ in DEMO_DATA_FIELDS)}")
    print(f"intake        = {CUSTOMER_TYPE_KEY} requires {DOCUMENT_TYPE_KEY}")
    print(f"blob path   = {tenant}/{case_uid}/<document_uid>/<file name>")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
