"""Switches that are for test environments only: the boot stops if one is on anywhere else.

``WF_RUNNER_UI`` (the workflow-runner console: raise events, move case clocks) and
``TEMPORAL_UI_PROXY`` (the Temporal web UI: every tenant's workflow history, with case data) have no
tenant filter, and ``PUBLIC_DOCS`` (``docs/public`` at ``/public-docs``) needs no sign-in.
Like ``PASSWORD_LOGIN`` (ADR-0009) they must not be on in production. An unset
``ENVIRONMENT`` counts as production, as everywhere else.
"""

from __future__ import annotations

import os

TEST_ENVIRONMENTS = frozenset({"local", "development", "dev", "qa"})


def environment() -> str:
    return (os.getenv("ENVIRONMENT") or "").strip().lower()


# Call this at boot (main.py), so a bad setting stops the start-up, not a later request.
def switch_is_on(name: str) -> bool:
    """True if the switch ``name`` is ``true``. Raises ``RuntimeError`` (the boot stops) when it is
    on outside a test environment."""
    on = (os.getenv(name) or "").strip().lower() == "true"
    if on and environment() not in TEST_ENVIRONMENTS:
        raise RuntimeError(
            f"{name}=true is only allowed with ENVIRONMENT in {sorted(TEST_ENVIRONMENTS)}: "
            "it shows data without a tenant filter or a sign-in"
        )
    return on
