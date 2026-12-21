"""The two-person rule: the person who approves a draft made no change in it.

The database refuses an approval by the draft's creator only; the route also refuses anyone who
edited the draft (a step, a fact, ...), found in the audit columns and in the change log. The draft
is made by the system user (a dev call with no person), so the creator is not the test person; the
test person then edits it, and must not approve it.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from app.repository.configurator import AUTHOR
from itests.helpers import build_client, one


async def _system_draft(db: AsyncConnection) -> str:
    """A draft made by the system user (no X-Actor-Uid, the dev actor allowed)."""
    async with build_client(db, allow_dev_actor=True) as system:
        system.headers.pop("X-Actor-Uid")
        made = await system.post("/configurator/workflows/onboarding_v2/draft")
    assert made.status_code == 200, made.text
    return str(made.json()["version_id"])


async def _a_step(db: AsyncConnection, draft: str) -> str:
    return str(
        await one(
            db,
            f"SELECT uid FROM config.workflow_step WHERE workflow_version_uid = '{draft}' LIMIT 1",
        )
    )


async def test_a_person_who_made_no_change_can_approve(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    draft = await _system_draft(db)
    got = await client.post(f"/configurator/versions/{draft}/approve")
    assert got.status_code == 200, got.text
    assert got.json()["status"] == "approved"


async def test_a_person_who_edited_the_draft_cannot_approve_it(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    draft = await _system_draft(db)
    step = await _a_step(db, draft)
    edited = await client.patch(f"/configurator/steps/{step}", json={"name": "Edited by me"})
    assert edited.status_code == 200, edited.text
    got = await client.post(f"/configurator/versions/{draft}/approve")
    assert got.status_code == 409, got.text
    assert got.json()["error"]["code"] == "approver_is_editor"
    assert await one(db, f"SELECT status FROM config.workflow_version WHERE uid = '{draft}'") == (
        "draft"
    )


async def test_a_later_edit_by_someone_else_does_not_hide_the_first_editor(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    """The audit column of the row names the last editor only: the change log keeps the rest."""
    draft = await _system_draft(db)
    step = await _a_step(db, draft)
    assert (
        await client.patch(f"/configurator/steps/{step}", json={"name": "Edited by me"})
    ).status_code == 200
    async with build_client(db, allow_dev_actor=True) as system:
        system.headers.pop("X-Actor-Uid")
        again = await system.patch(f"/configurator/steps/{step}", json={"name": "Then by system"})
    assert again.status_code == 200, again.text
    last = await one(db, f"SELECT updated_by FROM config.workflow_step WHERE uid = '{step}'")
    assert str(last) == AUTHOR  # the audit column now names the system user, not the first editor
    got = await client.post(f"/configurator/versions/{draft}/approve")
    assert got.status_code == 409, got.text
    assert got.json()["error"]["code"] == "approver_is_editor"


async def test_a_fact_edit_counts_too(client: httpx.AsyncClient, db: AsyncConnection) -> None:
    draft = await _system_draft(db)
    fact = await one(
        db, f"SELECT uid FROM config.fact_definition WHERE workflow_version_uid = '{draft}' LIMIT 1"
    )
    assert (
        await client.patch(f"/configurator/facts/{fact}", json={"label": "Mine"})
    ).status_code == 200
    got = await client.post(f"/configurator/versions/{draft}/approve")
    assert got.status_code == 409
    assert got.json()["error"]["code"] == "approver_is_editor"


@pytest.mark.parametrize("action", ["approve", "publish"])
async def test_the_system_user_is_still_refused(db: AsyncConnection, action: str) -> None:
    draft = await _system_draft(db)
    async with build_client(db, allow_dev_actor=True) as system:
        system.headers.pop("X-Actor-Uid")
        got = await system.post(f"/configurator/versions/{draft}/{action}")
    assert got.status_code == 403
    assert got.json()["error"]["code"] == "person_required"
