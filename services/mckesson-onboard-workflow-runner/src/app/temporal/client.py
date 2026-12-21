"""Connecting to the Temporal server."""

from __future__ import annotations

import time
import uuid

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client, TLSConfig, WorkflowHandle
from temporalio.common import (
    SearchAttributeKey,
    SearchAttributePair,
    TypedSearchAttributes,
    WorkflowIDConflictPolicy,
)
from temporalio.contrib.opentelemetry import TracingInterceptor
from temporalio.service import RPCError, RPCStatusCode

from app.config import Settings
from app.config_client import current as current_catalog
from app.identity import current as current_identity
from app.temporal.models import WAKE_SIGNAL, CaseLabels, workflow_id
from app.temporal.workflows import OnboardingWorkflow

log = get_logger(__name__)


def tls_config(settings: Settings) -> TLSConfig | bool:
    """The connection's security: False for the local dev server, True for TLS with the system
    certificates (Temporal Cloud with an API key), a ``TLSConfig`` for mutual TLS (a self-hosted
    server: the client certificate and key, and the server's CA if it is a private one)."""
    if not settings.temporal_tls:
        return False
    if bool(settings.temporal_tls_cert_file) != bool(settings.temporal_tls_key_file):
        raise ValueError("TEMPORAL_TLS_CERT_FILE and TEMPORAL_TLS_KEY_FILE go together")
    if not (settings.temporal_tls_cert_file or settings.temporal_tls_ca_file):
        return True

    def read(path: str) -> bytes | None:
        if not path:
            return None
        with open(path, "rb") as handle:
            return handle.read()

    return TLSConfig(
        server_root_ca_cert=read(settings.temporal_tls_ca_file),
        client_cert=read(settings.temporal_tls_cert_file),
        client_private_key=read(settings.temporal_tls_key_file),
    )


async def connect(settings: Settings) -> Client:
    """A client for the configured server and namespace, over TLS or with an API key when the
    settings say so. Trace context rides on the calls (the same OpenTelemetry setup as the rest of
    the service), so a case's workflow and its activities join the trace of what woke it."""
    began = time.monotonic()
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
        tls=tls_config(settings),
        api_key=settings.temporal_api_key or None,
        interceptors=[TracingInterceptor()],
    )
    log.info(
        "temporal_connected",
        namespace=settings.temporal_namespace,
        tls=settings.temporal_tls,
        duration_ms=round((time.monotonic() - began) * 1000, 2),
    )
    return client


CASE_ID = SearchAttributeKey.for_keyword("CaseId")
CUSTOMER_NAME = SearchAttributeKey.for_text("CustomerName")
TENANT_CODE = SearchAttributeKey.for_keyword("TenantCode")
OPPORTUNITY_ID = SearchAttributeKey.for_keyword("OpportunityId")
CUSTOMER_TYPE = SearchAttributeKey.for_keyword("CustomerType")
WORKFLOW_VERSION = SearchAttributeKey.for_int("WorkflowVersion")
CASE_STATUS = SearchAttributeKey.for_keyword("CaseStatus")


def search_attributes(labels: CaseLabels) -> TypedSearchAttributes:
    """The search attributes a case's workflow starts with (the columns of the Temporal UI list)."""
    return TypedSearchAttributes(
        [
            SearchAttributePair(CASE_ID, labels.case_id),
            SearchAttributePair(CUSTOMER_NAME, labels.customer_name),
            SearchAttributePair(TENANT_CODE, labels.tenant_code),
            SearchAttributePair(OPPORTUNITY_ID, labels.opportunity_id),
            SearchAttributePair(CUSTOMER_TYPE, labels.customer_type),
            SearchAttributePair(WORKFLOW_VERSION, labels.workflow_version),
            SearchAttributePair(CASE_STATUS, labels.status),
        ]
    )


def memo(labels: CaseLabels) -> dict[str, str | int]:
    """The same words as a memo: shown on the workflow's page, and kept even when the search
    attributes are not registered in the namespace."""
    return {
        "case_id": labels.case_id,
        "customer_name": labels.customer_name,
        "tenant_code": labels.tenant_code,
        "opportunity_id": labels.opportunity_id,
        "customer_type": labels.customer_type,
        "workflow_version": labels.workflow_version,
    }


async def load_labels(
    sessions: async_sessionmaker[AsyncSession], case_uid: str
) -> CaseLabels | None:
    """What identifies the case to a person (customer, tenant, opportunity, type, version, status),
    or None when it cannot be read: the workflow then starts with its id only, as before."""
    try:
        async with sessions() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT c.tenant_uid, c.opportunity_id, c.customer_type_uid, "
                        "c.workflow_version_uid, c.status FROM runtime.onboarding_case c "
                        "WHERE c.uid = :c"
                    ),
                    {"c": uuid.UUID(case_uid)},
                )
            ).first()
        if row is None:
            return None
        # the tenant is the user-service's, the customer type and the version the
        # configurator-service's: the runner reads neither schema
        tenants = await current_identity().tenants([row[0]])
        types = await current_catalog().customer_types([row[2]])
        versions = await current_catalog().versions([row[3]])
        if row[0] not in tenants or row[2] not in types or row[3] not in versions:
            return None
    except Exception as exc:
        log.warning("case_labels_unreadable", case_uid=case_uid, error_type=type(exc).__name__)
        return None
    return CaseLabels(
        case_id=case_uid,
        customer_name=tenants[row[0]].name,
        tenant_code=tenants[row[0]].code,
        opportunity_id=str(row[1]),
        customer_type=types[row[2]].key,
        workflow_version=versions[row[3]].version_no,
        status=str(row[4]),
    )


async def wake_case(
    client: Client,
    settings: Settings,
    case_uid: str,
    labels: CaseLabels | None = None,
) -> WorkflowHandle[OnboardingWorkflow, str]:
    """Wake the workflow of a case, starting it if there is none (signal-with-start).

    The workflow's input is only the case id and the signal carries nothing: the event itself is
    already stored in PostgreSQL. ``labels`` (customer name, tenant, opportunity ...) only name the
    workflow in the Temporal UI: they are set when it starts, and ignored for one that is running.
    Search attributes the namespace does not know yet are not an error: the workflow starts with
    the memo alone (``search_attributes_not_registered``), so a missing registration never stops a
    case. A running workflow just gets the wake-up; a finished one starts a new short run."""
    began = time.monotonic()

    async def start(
        attributes: TypedSearchAttributes | None,
    ) -> WorkflowHandle[OnboardingWorkflow, str]:
        return await client.start_workflow(
            OnboardingWorkflow.run,
            case_uid,
            id=workflow_id(case_uid),
            task_queue=settings.temporal_task_queue,
            id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            start_signal=WAKE_SIGNAL,
            memo=memo(labels) if labels is not None else None,
            search_attributes=attributes,
        )

    try:
        handle = await start(search_attributes(labels) if labels is not None else None)
    except RPCError as exc:
        if labels is None or exc.status != RPCStatusCode.INVALID_ARGUMENT:
            raise
        log.warning("search_attributes_not_registered", case_uid=case_uid)
        handle = await start(None)
    log.info(
        "workflow_woken",
        case_uid=case_uid,
        workflow_id=handle.id,
        duration_ms=round((time.monotonic() - began) * 1000, 2),
    )
    return handle
