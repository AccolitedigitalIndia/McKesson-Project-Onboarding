"""Connecting to the Temporal server."""

from __future__ import annotations

import time

from mckesson_logging import get_logger
from temporalio.client import Client, WorkflowHandle
from temporalio.common import WorkflowIDConflictPolicy

from app.config import Settings
from app.temporal.models import WAKE_SIGNAL, workflow_id
from app.temporal.workflows import OnboardingWorkflow

log = get_logger(__name__)


async def connect(settings: Settings) -> Client:
    """A client for the configured server and namespace. No TLS or API key yet: the local dev
    server needs none (deployed environments are phase 8)."""
    began = time.monotonic()
    client = await Client.connect(settings.temporal_address, namespace=settings.temporal_namespace)
    log.info(
        "temporal_connected",
        namespace=settings.temporal_namespace,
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
