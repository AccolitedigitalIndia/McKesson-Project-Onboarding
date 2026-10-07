"""Integration-test plumbing.

Default-mocks the /onboarding/save LLM exception path so any test that
opts into the fanout (`resolveExceptions: true`) against an archetype'd
customer with engine exceptions doesn't make real Claude calls when
`ANTHROPIC_API_KEY` happens to be set in the developer's shell. The
route's existing graceful-degradation contract handles the simulated
`APIConnectionError` by returning an empty `exception_resolutions`
list — i.e. tests that don't care about the LLM payload see their
pre-existing behavior preserved (just faster).

Tests that *do* assert on LLM-resolved responses install their own
function-scoped `@patch("app.routes.onboarding.evaluate_exception_via_loop")`,
which overrides this autouse for the duration of the test.

Live-API exercises live under `tests/evals/` and are unaffected — that
directory is a sibling, not a child, so this autouse doesn't reach them.
"""

from __future__ import annotations

from typing import Any

import anthropic
import httpx
import pytest


@pytest.fixture(autouse=True)
def _default_mock_llm_exception_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.routes import onboarding as onboarding_route

    def _fail_offline(*_args: Any, **_kwargs: Any) -> Any:
        raise anthropic.APIConnectionError(
            request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        )

    monkeypatch.setattr(onboarding_route, "evaluate_exception_via_loop", _fail_offline)
