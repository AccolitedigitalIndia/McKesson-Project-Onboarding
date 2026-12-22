"""The onboarding settings routes of the staff API: every one declares ``configurator.access`` and
the
router has no catch-all (no database, no network)."""

from __future__ import annotations

from app.main import app as real_app
from app.routes.onboarding_settings import PERMISSION, router
from authz_core import declaration_of
from authz_core.audit import _entries


def test_every_route_needs_the_configurator_permission_and_nothing_else() -> None:
    seen = 0
    for route in router.routes:
        declaration = declaration_of(route.endpoint)  # type: ignore[attr-defined]
        assert declaration is not None, route.path  # type: ignore[attr-defined]
        assert (declaration.kind, declaration.codes) == ("all", (PERMISSION,)), route.path  # type: ignore[attr-defined]
        seen += 1
    assert seen == 14


def test_the_router_is_on_the_app_under_api_and_has_no_catch_all() -> None:
    paths = {
        e.path for e in _entries(real_app.routes) if e.path.startswith("/api/onboarding-settings")
    }
    assert "/api/onboarding-settings" in paths
    assert not any("{path:path}" in p for p in paths)
    assert (
        len(paths) == 11
    )  # 14 routes: PUT, PATCH and GET share a path, and so do GET and POST of reasons
