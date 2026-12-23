"""The intake and document rule routes (MK2-03-02): save a draft, publish it, read back, and the
refusals. Each test runs in a rolled-back savepoint, like the rest of the itests.

The rule of a document type is a draft until a person who made no change in it publishes it.
"""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from app.callers import WORKFLOW_RUNNER
from itests.helpers import build_client, rows

EDITOR = "00000000-0000-0000-0002-000000000102"  # seeded test users (itests/db/006)
PUBLISHER = "00000000-0000-0000-0002-000000000101"

INTAKE = "/configurator/settings/intake/independent_pharmacy"
TYPES = "/configurator/settings/document-types"
RULE = f"{TYPES}/w_9/rule"
RULE_BODY = {"max_file_bytes": 2_000_000, "allowed_content_types": ["application/pdf"]}


def _intake_body() -> dict[str, Any]:
    return {
        "steps": [
            {
                "key": "business",
                "title": "Business details",
                "kind": "questions",
                "questions": [{"field_key": "legal_name", "required": True}],
            },
            {"key": "licences", "title": "Licences", "kind": "documents"},
        ]
    }


async def _save(db: AsyncConnection, body: dict[str, Any], **who: Any) -> int:
    async with build_client(db, **who) as c:
        saved = await c.put(RULE, json=body)
    assert saved.status_code == 200, saved.text
    return int(saved.json()["version_no"])


async def _publish(
    db: AsyncConnection, version: int, *, actor: str | None = PUBLISHER
) -> httpx.Response:
    async with build_client(db, actor=actor) as c:
        return await c.post(f"{RULE}/{version}/publish")


# ------------------------------------------------------------------------------------ intake
async def test_intake_pages_are_saved_then_replaced_as_a_new_version(
    db: AsyncConnection,
) -> None:
    async with build_client(db) as client:
        first = await client.put(INTAKE, json=_intake_body())
        assert first.status_code == 200, first.text
        assert first.json()["created"] is True
        second = await client.put(INTAKE, json=_intake_body())
        assert second.status_code == 200, second.text
        read = await client.get(INTAKE)
    body = read.json()
    assert body["version_no"] == 2
    assert [s["key"] for s in body["steps"]] == ["business", "licences"]
    assert body["steps"][0]["questions"][0]["field_key"] == "legal_name"
    assert body["steps"][0]["questions"][0]["required"] is True


async def test_intake_settings_of_an_unknown_customer_type_are_404(
    db: AsyncConnection,
) -> None:
    async with build_client(db) as client:
        response = await client.put(
            "/configurator/settings/intake/no_such_type", json=_intake_body()
        )
    assert response.status_code == 404


async def test_an_unknown_data_field_is_refused(db: AsyncConnection) -> None:
    body = _intake_body()
    body["steps"][0]["questions"][0]["field_key"] = "not_a_field"
    async with build_client(db) as client:
        response = await client.put(INTAKE, json=body)
    assert response.status_code == 422


# -------------------------------------------------------------------------- document rules
async def test_a_draft_applies_to_nothing_until_it_is_published(
    db: AsyncConnection,
) -> None:
    async with build_client(db) as client:
        saved = await client.put(RULE, json=RULE_BODY)
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "draft"
        published = (await client.get(TYPES)).json()["document_types"]
    assert "w_9" not in [t["document_type"] for t in published] or all(
        t["max_file_bytes"] != 2_000_000 for t in published if t["document_type"] == "w_9"
    )


async def test_a_different_person_publishes_the_draft(db: AsyncConnection) -> None:
    done = await _publish(db, await _save(db, RULE_BODY))
    assert done.status_code == 200, done.text
    async with build_client(db) as client:
        rules = (await client.get(TYPES)).json()["document_types"]
    w9 = next(t for t in rules if t["document_type"] == "w_9")
    assert w9["max_file_bytes"] == 2_000_000
    assert w9["allowed_content_types"] == ["application/pdf"]
    assert w9["allowed_extensions"] == [".pdf"]


async def test_nobody_who_edited_the_draft_can_publish_it(db: AsyncConnection) -> None:
    """The first person saves it, EDITOR changes it, the first person changes it again: EDITOR is
    neither the creator nor the last editor, and is still refused. A third person may publish."""
    version = await _save(db, RULE_BODY)
    assert await _save(db, {**RULE_BODY, "max_file_bytes": 3_000_000}, actor=EDITOR) == version
    assert await _save(db, {**RULE_BODY, "max_file_bytes": 4_000_000}) == version
    async with build_client(db) as author:
        by_author = await author.post(f"{RULE}/{version}/publish")
    for refused in (by_author, await _publish(db, version, actor=EDITOR)):
        assert refused.status_code == 409, refused.text
        assert refused.json()["error"]["code"] == "same_approver"
    done = await _publish(db, version)
    assert done.status_code == 200, done.text


async def test_publishing_needs_a_named_person(db: AsyncConnection) -> None:
    """The staff BFF always names the person; a call that does not is refused."""
    version = await _save(db, RULE_BODY)
    refused = await _publish(db, version, actor=None)
    assert refused.status_code == 400
    assert await _save(db, RULE_BODY) == version  # still the same open draft


async def test_the_workflow_runner_cannot_call_these_routes(db: AsyncConnection) -> None:
    async with build_client(db, caller=WORKFLOW_RUNNER) as runner:
        assert (await runner.get(TYPES)).status_code == 403
        assert (await runner.put(RULE, json=RULE_BODY)).status_code == 403


async def test_each_change_is_in_the_audit_log(db: AsyncConnection) -> None:
    count = "SELECT action, count(*) FROM audit.audit_log WHERE entity_type = '{}' GROUP BY action"
    rule, intake = count.format("document_type_rule"), count.format("intake_wizard")
    before = dict(await rows(db, rule)), dict(await rows(db, intake))
    assert (await _publish(db, await _save(db, RULE_BODY))).status_code == 200
    async with build_client(db) as client:
        assert (await client.put(INTAKE, json=_intake_body())).status_code == 200
    after = dict(await rows(db, rule)), dict(await rows(db, intake))
    assert after[0]["update"] == before[0].get("update", 0) + 1
    assert after[0]["publish"] == before[0].get("publish", 0) + 1
    assert after[1]["publish"] == before[1].get("publish", 0) + 1


async def test_publishing_retires_the_version_published_before(db: AsyncConnection) -> None:
    first = await _save(db, RULE_BODY)
    assert (await _publish(db, first)).status_code == 200
    newer = {"max_file_bytes": 500_000, "allowed_content_types": ["application/pdf", "image/png"]}
    second = await _save(db, newer)
    assert second == first + 1
    assert (await _publish(db, second)).status_code == 200
    async with build_client(db) as client:
        versions = (await client.get(f"{TYPES}/w_9")).json()["versions"]
    by_no = {v["version_no"]: v for v in versions}
    assert by_no[second]["status"] == "published"
    assert by_no[first]["status"] == "retired"
    assert by_no[second]["max_file_bytes"] == 500_000
    assert versions[0]["version_no"] == second  # newest first


async def test_saving_again_changes_the_open_draft_it_does_not_add_another(
    db: AsyncConnection,
) -> None:
    async with build_client(db) as client:
        first = (await client.put(RULE, json=RULE_BODY)).json()["version_no"]
        again = (await client.put(RULE, json={**RULE_BODY, "max_file_bytes": 3_000_000})).json()
        versions = (await client.get(f"{TYPES}/w_9")).json()["versions"]
    assert again["version_no"] == first
    drafts = [v for v in versions if v["status"] == "draft"]
    assert len(drafts) == 1 and drafts[0]["max_file_bytes"] == 3_000_000


async def test_a_version_that_is_not_a_draft_cannot_be_published_again(
    db: AsyncConnection,
) -> None:
    version = await _save(db, RULE_BODY)
    assert (await _publish(db, version)).status_code == 200
    again = await _publish(db, version)
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "rule_not_draft"


async def test_an_unknown_document_type_or_version_is_404(
    db: AsyncConnection,
) -> None:
    async with build_client(db) as client:
        assert (await client.put(f"{TYPES}/no_such_type/rule", json=RULE_BODY)).status_code == 404
        assert (await client.get(f"{TYPES}/no_such_type")).status_code == 404
        assert (await client.post(f"{RULE}/999/publish")).status_code == 404


async def test_a_rule_that_cannot_be_enforced_is_refused(
    db: AsyncConnection,
) -> None:
    async with build_client(db) as client:
        for body in (
            {"max_file_bytes": 0, "allowed_content_types": ["application/pdf"]},
            {"max_file_bytes": 1000, "allowed_content_types": []},
            {"max_file_bytes": 1000, "allowed_content_types": ["application/zip"]},
        ):
            assert (await client.put(RULE, json=body)).status_code == 422


async def test_a_person_without_the_admin_permission_cannot_change_settings(
    db: AsyncConnection,
) -> None:
    """AC4."""
    async with build_client(db, granted=frozenset()) as client:
        assert (await client.put(INTAKE, json=_intake_body())).status_code == 403
        assert (await client.put(RULE, json=RULE_BODY)).status_code == 403
        assert (await client.post(f"{RULE}/1/publish")).status_code == 403
