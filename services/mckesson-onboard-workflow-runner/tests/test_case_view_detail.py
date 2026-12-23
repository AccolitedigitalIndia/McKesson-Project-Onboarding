"""MPL-1078: a full case view whose detail cannot be built now is still answered (detail None)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from structlog.testing import capture_logs
from workflow_engine.snapshot import SnapshotError

from app.config_client import ConfigUnavailable
from app.errors import ApiError
from app.routes import case_views

CASE = uuid.UUID("0b6f2a4e-8c1d-4f3a-9e7b-2d5c6a1f0e34")
VIEWER: Any = object()


def _failing(exc: Exception) -> Any:
    async def build(session: Any, case_id: uuid.UUID, viewer: Any) -> Any:
        raise exc

    return build


@pytest.mark.parametrize(
    ("exc", "error_type"),
    [
        (ConfigUnavailable("down"), "ConfigUnavailable"),
        (SnapshotError(["bad"]), "SnapshotError"),
        (ApiError(409, "snapshot_invalid", "The pinned snapshot is not valid"), "snapshot_invalid"),
    ],
)
async def test_a_detail_that_cannot_be_built_now_is_none_and_logged(
    monkeypatch: pytest.MonkeyPatch, exc: Exception, error_type: str
) -> None:
    monkeypatch.setattr(case_views, "build_case_detail", _failing(exc))
    with capture_logs() as logs:
        assert await case_views.detail_or_none(object(), CASE, VIEWER) is None  # type: ignore[arg-type]
    [line] = [x for x in logs if x["event"] == "case_detail_unavailable"]
    assert line["log_level"] == "warning"
    assert {k: v for k, v in line.items() if k not in ("event", "log_level")} == {
        "case_id": str(CASE),
        "error_type": error_type,
    }


async def test_any_other_error_still_fails_the_view(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        case_views, "build_case_detail", _failing(ApiError(500, "other", "Something else"))
    )
    with pytest.raises(ApiError):
        await case_views.detail_or_none(object(), CASE, VIEWER)  # type: ignore[arg-type]


async def test_a_detail_that_builds_is_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    detail = object()

    async def build(session: Any, case_id: uuid.UUID, viewer: Any) -> Any:
        return detail

    monkeypatch.setattr(case_views, "build_case_detail", build)
    assert await case_views.detail_or_none(object(), CASE, VIEWER) is detail  # type: ignore[arg-type]
