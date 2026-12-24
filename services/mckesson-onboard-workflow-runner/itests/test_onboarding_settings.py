"""MPL-1081 / MPL-1082 end to end: a saved onboarding setting applies to the next case, with no
restart.

Real case-service (it holds and serves the settings), user-service and database, through the real
event door (``POST /events``), the controller and the executor. A setting is saved the way the
settings screen does: with the staff BFF's key and a person who holds ``configurator.access``, and
the runner reads it back from case-service (``OnboardingSettingsClient``, no cache here).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
from shared_api.onboarding_settings import defaults
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from itests.helpers import (  # noqa: F401  (fixtures)
    SERVICE_SETTINGS,
    STAFF_KEYS,
    client,
    db,
    post,
    settle,
)
from itests.test_release_email_check import STOPPED, check_result, release
from itests.test_workflow_v2 import (
    MANDATORY,
    SALES_REVIEW,
    hibcc_has_a_hin,  # noqa: F401  (fixture)
    open_tasks,
    outbox_calls,
    rows,
    titled,
    v2_start,
)

pytestmark = pytest.mark.usefixtures("hibcc_has_a_hin")

# the seeded portal administrator (006_staff_users.sql)
PORTAL_ADMIN = "00000000-0000-0000-0002-000000000109"
LOOKUPS = {"lexisnexis.lookup", "hibcc.lookup", "npi.lookup"}
DEFAULT_LIST = list(defaults().required_fields)


async def begin(client: httpx.AsyncClient, opportunity: str, **kw: Any) -> str:  # noqa: F811
    """Starts a case. Its customer and contact are its own (the name and contact checks refuse a
    repeat), so two cases of one test, or of two runs, do not meet."""
    unique = uuid.uuid4().hex[:8]
    email = f"dr.patel.{unique}@example.com"
    body = v2_start(opportunity, **kw)
    body["tenant"]["name"] = f"Patel Ophthalmology {unique}"
    body["contact"]["email"] = email
    body["values"]["primary_contact_email"] = email
    response = await post(client, body)
    assert response.status_code == 202, response.text
    return str(response.json()["onboarding_case_uid"])


@pytest_asyncio.fixture
async def settings_api(
    published: AsyncEngine,
    services: object,
) -> AsyncIterator[httpx.AsyncClient]:
    """case-service as the settings screen reaches it: the staff BFF's key and a person who holds
    ``configurator.access`` (roles carry no permission until an administrator maps one: map it for
    this test and take it away again). The defaults are live again afterwards."""
    async with published.begin() as conn:
        # the freeze (Feb 3) holds a save from that day: these tests are about what a LIVE save
        # does, so the date is moved far out of reach for them and put back afterwards
        freeze = (
            await conn.exec_driver_sql(
                "UPDATE config.config_parameter SET value_text = '2099-01-01' "
                "WHERE param_key = 'onboarding_settings_freeze_from' RETURNING 1"
            )
        ).first()
        mapped = (
            await conn.exec_driver_sql(
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = 'portal.admin' AND p.code = 'configurator.access' "
                "ON CONFLICT (group_uid, permission_uid) DO NOTHING RETURNING uid"
            )
        ).first()
    try:
        async with httpx.AsyncClient(
            base_url=SERVICE_SETTINGS["case_service_url"],
            headers={
                "x-service-token": STAFF_KEYS["case-service"],
                "x-actor-uid": PORTAL_ADMIN,
            },
        ) as api:
            yield api
            reset = await api.put("/onboarding-settings", json=defaults().model_dump(mode="json"))
            assert reset.status_code in (200, 201), reset.text
    finally:
        async with published.begin() as conn:
            if freeze is not None:  # the seeded date of the migration
                await conn.exec_driver_sql(
                    "UPDATE config.config_parameter SET value_text = '2027-02-03' "
                    "WHERE param_key = 'onboarding_settings_freeze_from'"
                )
            if mapped is not None:
                await conn.exec_driver_sql(
                    f"DELETE FROM onboard.auth_group_permission WHERE uid = '{mapped[0]}'"
                )


async def save(api: httpx.AsyncClient, **sections: Any) -> int:
    """Change sections of the settings; returns the version now live."""
    response = await api.patch("/onboarding-settings", json=sections)
    assert response.status_code == 201, response.text
    return int(response.json()["version_no"])


async def result_of(db: AsyncConnection, case: str, field: str) -> dict[str, Any]:  # noqa: F811
    found = await rows(
        db,
        "SELECT v.value_json FROM runtime.onboarding_case_value v "
        "JOIN config.data_field f ON f.uid = v.data_field_uid "
        f"WHERE v.onboarding_case_uid = '{case}' AND f.field_key = '{field}' AND v.is_current",
    )
    assert found, f"{field} has no value"
    raw = found[0][0]
    return json.loads(raw) if isinstance(raw, str) else dict(raw)


async def asked_for(client: httpx.AsyncClient, case: str) -> list[str]:  # noqa: F811
    """The fields the open mandatory-fields task asks Sales to correct."""
    tasks = (await client.get("/tasks", params={"onboarding_id": case})).json()
    [task] = [t for t in tasks if t["title"].startswith(MANDATORY)]
    [corrected] = [o for o in task["answer_options"] if o["status"] == "corrected"]
    return list(corrected["ask_values"])


# a) the default list
async def test_a_the_default_list_asks_sales_for_a_missing_specialty(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    settings_api: httpx.AsyncClient,
) -> None:
    case = await begin(client, "oset-a", without=("specialty",))
    await settle(db, case)
    assert titled(await open_tasks(db, case), MANDATORY)
    assert await asked_for(client, case) == DEFAULT_LIST
    assert not LOOKUPS & set(await outbox_calls(db, case)), "the lookups wait for Sales"


# b) a list that drops a field applies to the next case
async def test_b_a_list_without_specialty_lets_the_next_case_through(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    settings_api: httpx.AsyncClient,
) -> None:
    before = await begin(client, "oset-b0", without=("specialty",))
    await settle(db, before)
    assert titled(await open_tasks(db, before), MANDATORY), "under the default list it asks"

    without_specialty = [f for f in DEFAULT_LIST if f != "specialty"]
    await save(settings_api, required_fields=without_specialty)  # no restart, no release

    case = await begin(client, "oset-b1", without=("specialty",))
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert not titled(tasks, MANDATORY), "S01 does not ask"
    assert LOOKUPS <= set(await outbox_calls(db, case)), "the lookups start"
    assert titled(tasks, SALES_REVIEW), "and the case goes on to the Sales review"


# c) a field dropped from the list and put back applies to the next case again
async def test_c_putting_a_dropped_field_back_makes_the_next_case_ask_again(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    settings_api: httpx.AsyncClient,
) -> None:
    without_specialty = [f for f in DEFAULT_LIST if f != "specialty"]
    await save(settings_api, required_fields=without_specialty)
    through = await begin(client, "oset-c0", without=("specialty",))
    await settle(db, through)
    assert not titled(await open_tasks(db, through), MANDATORY), "dropped: not asked"

    await save(settings_api, required_fields=DEFAULT_LIST)
    case = await begin(client, "oset-c1", without=("specialty",))
    await settle(db, case)
    assert titled(await open_tasks(db, case), MANDATORY), "put back: asked again"
    assert await asked_for(client, case) == DEFAULT_LIST
    assert not LOOKUPS & set(await outbox_calls(db, case))


# c2) npi is an identifier of the start event, not a value: it cannot be a required field
async def test_c2_npi_cannot_be_required(settings_api: httpx.AsyncClient) -> None:
    response = await settings_api.patch(
        "/onboarding-settings", json={"required_fields": [*DEFAULT_LIST, "npi"]}
    )
    assert response.status_code == 422, response.text


# d) a lookup source that is switched off
async def test_d_a_disabled_hibcc_is_skipped_and_the_review_says_not_enriched(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    settings_api: httpx.AsyncClient,
) -> None:
    hibcc = defaults().lookups["hibcc"].model_copy(update={"enabled": False})
    await save(settings_api, lookups={"hibcc": hibcc.model_dump()})

    case = await begin(client, "oset-d")
    await settle(db, case)
    assert await result_of(db, case, "hibcc_result") == {"not_enriched": True}
    assert (await result_of(db, case, "lexisnexis_result")).get("not_enriched") is None
    tasks = await open_tasks(db, case)
    [title] = titled(tasks, SALES_REVIEW)
    assert "NOT ENRICHED" in title


# e) the release check stays, whatever the list says
async def test_e_the_release_still_needs_a_valid_contact_email_when_the_list_changes(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    settings_api: httpx.AsyncClient,
) -> None:
    # the list no longer asks for the contact email at the start ...
    await save(
        settings_api, required_fields=[f for f in DEFAULT_LIST if f != "primary_contact_email"]
    )
    # ... the release still refuses a free email provider (the settings cannot turn it off)
    case = await release(client, db, "oset-e", "jane.oset-e@gmail.com")
    assert (await check_result(db, case))["status"] == "free_domain"
    assert titled(await open_tasks(db, case), STOPPED)
    refused = await settings_api.patch(
        "/onboarding-settings", json={"release_check": {"contact_email_check": False}}
    )
    assert refused.status_code == 422 and refused.json()["code"] == "release_check_required"
