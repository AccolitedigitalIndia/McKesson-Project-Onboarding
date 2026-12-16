"""Connecting to the Temporal server."""

from __future__ import annotations

import time

from mckesson_logging import get_logger
from temporalio.client import Client, TLSConfig, WorkflowHandle
from temporalio.common import WorkflowIDConflictPolicy
from temporalio.contrib.opentelemetry import TracingInterceptor

from app.config import Settings
from app.temporal.models import WAKE_SIGNAL, workflow_id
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


async def wake_case(
    client: Client, settings: Settings, case_uid: str
) -> WorkflowHandle[OnboardingWorkflow, str]:
    """Wake the workflow of a case, starting it if there is none (signal-with-start).

    The only input is the case id and the signal carries nothing: the event itself is already
    stored in PostgreSQL. A running workflow just gets the wake-up; a finished one starts a new
    short run (it finds nothing to do and ends again). Called by the event door after it stores an
    event."""
    began = time.monotonic()
    handle = await client.start_workflow(
        OnboardingWorkflow.run,
        case_uid,
        id=workflow_id(case_uid),
        task_queue=settings.temporal_task_queue,
        id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
        start_signal=WAKE_SIGNAL,
    )
    log.info(
        "workflow_woken",
        case_uid=case_uid,
        workflow_id=handle.id,
        duration_ms=round((time.monotonic() - began) * 1000, 2),
    )
    return handle
