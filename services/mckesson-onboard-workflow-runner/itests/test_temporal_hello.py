"""Phase 0 of the Temporal spike: the worker, a workflow and an activity connect.

It starts Temporal's own test server (downloaded on first use, with time skipping), so it lives in
``itests/`` (docs/testing-standard.md: a test that needs a running service). It needs no database.
"""

from __future__ import annotations

import os
import uuid

from temporalio.testing import WorkflowEnvironment

from app.config import Settings
from app.temporal.worker import build_worker
from app.temporal.workflows import HelloWorkflow


async def _environment() -> WorkflowEnvironment:
    """A throwaway Temporal server. ``TEMPORAL_CLI_PATH``: a ``temporal`` CLI already on the machine
    (no download, no time skipping); ``TEMPORAL_TEST_SERVER_PATH``: a test-server binary (time
    skipping). With neither, the SDK downloads the time-skipping test server on first use."""
    cli = os.environ.get("TEMPORAL_CLI_PATH")
    if cli:
        return await WorkflowEnvironment.start_local(dev_server_existing_path=cli)
    existing = os.environ.get("TEMPORAL_TEST_SERVER_PATH") or None
    return await WorkflowEnvironment.start_time_skipping(test_server_existing_path=existing)


async def test_a_workflow_runs_an_activity_on_the_worker() -> None:
    settings = Settings(
        database_url="postgresql://x@localhost/db", temporal_task_queue="hello-test"
    )
    async with await _environment() as env:
        async with build_worker(env.client, settings):
            result = await env.client.execute_workflow(
                HelloWorkflow.run,
                "onboarding",
                id=f"hello-{uuid.uuid4()}",
                task_queue=settings.temporal_task_queue,
            )
    assert result == "Hello, onboarding"
