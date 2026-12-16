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


async def test_a_workflow_runs_an_activity_on_the_worker() -> None:
    settings = Settings(
        database_url="postgresql://x@localhost/db", temporal_task_queue="hello-test"
    )
    # TEMPORAL_TEST_SERVER_PATH: a test-server binary already on the machine (where the download
    # from temporal.download is blocked or cut off); unset, the SDK downloads it on first use.
    existing = os.environ.get("TEMPORAL_TEST_SERVER_PATH") or None
    async with await WorkflowEnvironment.start_time_skipping(
        test_server_existing_path=existing
    ) as env:
        async with build_worker(env.client, settings):
            result = await env.client.execute_workflow(
                HelloWorkflow.run,
                "onboarding",
                id=f"hello-{uuid.uuid4()}",
                task_queue=settings.temporal_task_queue,
            )
    assert result == "Hello, onboarding"
