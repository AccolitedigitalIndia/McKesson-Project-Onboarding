"""Step 4 of the V2.1 flow: one task per document, for the team that owns its type.

Each document the intake needs is asked of the customer as a task of its own. Once the upload scans
clean (and the automatic check ran), a separate task goes to the team that owns the document type:
Valid, or Not valid with a note, which asks the customer to upload it again.
"""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import client, db, settle, step_status  # noqa: F401  (fixtures)
from itests.test_evaluation import rows
from itests.test_workflow_v2 import (  # noqa: F401  (fixtures)
    DOCUMENTS,
    INTAKE,
    INTAKE_ANSWERS,
    all_documents_valid,
    answer,
    hibcc_has_a_hin,
    open_tasks,
    signed_in,
    titled,
    upload_document,
)

NAME, TEAM = 0, 1


async def at_step_4(client: httpx.AsyncClient, db: AsyncConnection, opp: str) -> str:  # noqa: F811
    case = await signed_in(client, db, opp)
    assert (
        await answer(client, db, case, INTAKE, "submitted", values=INTAKE_ANSWERS)
    ).status_code == 200
    await settle(db, case)
    return case


async def test_every_document_is_asked_of_the_customer_as_its_own_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_4(client, db, "v21-s4-1")
    tasks = await open_tasks(db, case)
    for name, _ in DOCUMENTS.values():
        (title,) = titled(tasks, f"Upload {name}")
        assert tasks[title] == "primary"


async def test_an_uploaded_document_goes_to_its_own_team_one_task_per_document(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_4(client, db, "v21-s4-2")
    for key in ("w_9", "credit_application"):
        await upload_document(client, db, case, key)
    tasks = await open_tasks(db, case)
    # two documents of the same team: two tasks, not one
    assert tasks["Validate W-9"] == "credit.specialist"
    assert tasks["Validate Credit application"] == "credit.specialist"
    assert not titled(tasks, "Validate State license copy"), "not uploaded yet"


async def test_not_valid_asks_the_customer_again_and_valid_verifies_the_new_version(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_4(client, db, "v21-s4-3")
    await upload_document(client, db, case, "w_9")
    no_note = await answer(client, db, case, "Validate W-9", "not_valid")
    assert no_note.status_code == 422, "Not valid needs a note"
    refused = await answer(client, db, case, "Validate W-9", "not_valid", note="Page 2 is missing")
    assert refused.status_code == 200, refused.text
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert titled(tasks, "Upload W-9"), "asked again"
    assert not titled(tasks, "Validate W-9")
    await upload_document(client, db, case, "w_9", "w9_complete.pdf")
    assert (await answer(client, db, case, "Validate W-9", "valid")).status_code == 200
    await settle(db, case)
    found = await rows(
        db,
        "SELECT version_no, validation_status FROM runtime.onboarding_case_document "
        f"WHERE onboarding_case_uid = '{case}' AND document_key = 'w_9' AND is_current",
    )
    assert found == [(2, "resolved")]


async def test_step_4_is_done_when_every_document_is_valid(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_4(client, db, "v21-s4-4")
    await all_documents_valid(client, db, case)
    status = await step_status(db, case)
    assert status["S04"] == "done"
