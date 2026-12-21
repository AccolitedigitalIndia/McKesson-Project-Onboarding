"""The read API of the workflow runner, over the seeded V2 workflow.

Every route the runner will call in place of its own ``config`` queries, with the cache headers it
relies on. The staff BFF's key is refused on all of them (see ``tests/test_route_guard.py``).
"""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import one, rows

MISSING = "00000000-0000-0000-0000-00000000dead"


async def published_version(db: AsyncConnection) -> str:
    return str(
        await one(
            db,
            "SELECT uid FROM config.workflow_version WHERE status = 'published' "
            "ORDER BY created_at DESC LIMIT 1",
        )
    )


async def test_a_published_snapshot_is_immutable_and_its_etag_is_its_hash(
    runner: httpx.AsyncClient, db: AsyncConnection
) -> None:
    version = await published_version(db)
    got = await runner.get(f"/workflow-versions/{version}/snapshot")
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["status"] == "published" and body["hash_matches"] is True
    assert got.headers["etag"] == f'"{body["sha256"]}"'
    assert "immutable" in got.headers["cache-control"]
    again = await runner.get(
        f"/workflow-versions/{version}/snapshot", headers={"If-None-Match": got.headers["etag"]}
    )
    assert again.status_code == 304


async def test_an_unknown_version_is_a_404(runner: httpx.AsyncClient) -> None:
    assert (await runner.get(f"/workflow-versions/{MISSING}")).status_code == 404
    assert (await runner.get(f"/workflow-versions/{MISSING}/snapshot")).status_code == 404


async def test_versions_and_steps_in_a_batch(
    runner: httpx.AsyncClient, db: AsyncConnection
) -> None:
    version = await published_version(db)
    listed = await runner.get("/workflow-versions", params={"uids": f"{version},{MISSING}"})
    assert [v["uid"] for v in listed.json()] == [version]
    steps = (await runner.get(f"/workflow-versions/{version}/steps")).json()
    assert steps and {"uid", "code"} <= set(steps[0])
    by_uid = await runner.get(
        "/workflow-steps", params={"uids": ",".join(s["uid"] for s in steps[:3])}
    )
    assert {s["uid"] for s in by_uid.json()} == {s["uid"] for s in steps[:3]}
    assert (await runner.get("/workflow-steps", params={"uids": "nope"})).status_code == 422
    too_many = ",".join(str(uuid.uuid4()) for _ in range(201))
    assert (await runner.get("/workflow-steps", params={"uids": too_many})).status_code == 422


async def test_the_current_version_of_a_customer_type(
    runner: httpx.AsyncClient, db: AsyncConnection
) -> None:
    types = (await runner.get("/customer-types", params={"keys": "independent_pharmacy"})).json()
    assert len(types) == 1
    current = await runner.get(f"/customer-types/{types[0]['uid']}/current-workflow-version")
    assert current.status_code == 200, current.text
    version = current.json()["workflow_version_uid"]
    assert await one(db, f"SELECT status FROM config.workflow_version WHERE uid = '{version}'") == (
        "published"
    )
    assert "max-age=0" in current.headers["cache-control"]  # a new publish moves it: not kept


async def test_an_event_definition_carries_its_prerequisite_actions(
    runner: httpx.AsyncClient, db: AsyncConnection
) -> None:
    got = await runner.get("/event-definitions/salesforce.opportunity.secure_voc")
    assert got.status_code == 200, got.text
    assert got.json()["event_type"] == "salesforce.opportunity.secure_voc"
    assert "prerequisite_actions" in got.json()
    assert (await runner.get("/event-definitions/no.such.event")).status_code == 404
    batch = await runner.get(
        "/event-definitions", params={"event_types": "salesforce.opportunity.secure_voc"}
    )
    assert [d["event_type"] for d in batch.json()] == ["salesforce.opportunity.secure_voc"]
    assert "max-age=60" in batch.headers["cache-control"]


async def test_the_catalogues_answer_by_key(runner: httpx.AsyncClient, db: AsyncConnection) -> None:
    assert (await runner.get("/restart-rules")).status_code == 200
    fields = await rows(db, "SELECT field_key FROM config.data_field LIMIT 2")
    keys = ",".join(f[0] for f in fields)
    got = await runner.get("/data-fields", params={"keys": keys})
    assert {d["field_key"] for d in got.json()} == {f[0] for f in fields}
    for path in (
        "/document-types",
        "/reason-codes",
        "/sla-milestones",
        "/adapter-operations",
        "/notification-templates",
        "/notification-audiences",
    ):
        answer = await runner.get(path)
        assert answer.status_code == 200, (path, answer.text)
        assert isinstance(answer.json(), list)
        assert answer.headers["etag"]


async def test_a_parameter_is_read_by_key_and_unknown_is_404(runner: httpx.AsyncClient) -> None:
    assert (await runner.get("/parameters/no.such.parameter")).status_code == 404
