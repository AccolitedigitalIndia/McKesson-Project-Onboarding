"""Test infrastructure for the L1.5 live-API eval suite.

The eval suite makes real Anthropic API calls (Sonnet for the
under-test invocation, Haiku for grading). It is excluded from the
default `pytest` run via the `not evals` addopts in pyproject.toml.
Two pieces of plumbing here:

- Auto-load `apps/bff-customer/.env` so contributors don't have to remember to
  `export ANTHROPIC_API_KEY=...` before `pytest -m evals tests/evals/`.
- Skip the suite cleanly when no key is configured — keeps a manual
  run on a key-less machine from blowing up at first request and
  leaving partial artifacts.

The parent conftest's autouse `_mock_auth_env` is harmless here; the
LLM client reads `ANTHROPIC_API_KEY` directly and ignores the
mock-auth env vars.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.evals.runner import EvalResult, write_session_artifact

_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"


def _maybe_load_dotenv() -> None:
    """Best-effort .env load — silent on missing file or missing dep."""
    if not _ENV_PATH.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(dotenv_path=_ENV_PATH, override=False)


_maybe_load_dotenv()


@pytest.fixture(autouse=True)
def _require_anthropic_api_key(request: pytest.FixtureRequest) -> None:
    """Skip live-API tests cleanly when ANTHROPIC_API_KEY is unset.

    Gated on the `evals` marker, not directory location, so a pure-
    function test (e.g. the renderer) can co-locate under tests/evals/
    without inheriting the live-API gate it doesn't need. Tests outside
    this directory are unaffected — pytest only loads autouse fixtures
    from conftests on the path leading to the test.
    """
    if request.node.get_closest_marker("evals") is None:
        return
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY not set; skipping live eval suite")


# Stash key for handing artifact paths from the session-scope fixture
# finalizer over to `pytest_terminal_summary`. Plain `print` from the
# finalizer lands in pytest's captured-stdout buffer and only renders
# when a test fails or `-v` is set; the terminalreporter writes
# directly to the user's terminal regardless of capture state.
_EVALS_ARTIFACTS_KEY: pytest.StashKey[tuple[Path, Path]] = pytest.StashKey()


@pytest.fixture(scope="session")
def eval_session_results(request: pytest.FixtureRequest) -> Iterator[list[EvalResult]]:
    """Session-scoped accumulator for eval results.

    Per-test parametrization gives us pytest-native pass/fail granularity
    (one line per case), but we still want a single aggregate JSON +
    HTML artifact pair at the end of the session. Each test appends its
    result to this list; the finalizer writes the artifacts once all
    parametrized cases have run, and stashes the paths for the
    terminal-summary hook to surface to the user.

    `started_at` is captured the first time the fixture yields; it
    represents the wall-clock start of the eval session. Skipped runs
    (no API key, parametrize-empty datasets) silently produce no
    artifacts.
    """
    started_at = datetime.now(UTC).isoformat()
    results: list[EvalResult] = []
    yield results
    completed_at = datetime.now(UTC).isoformat()
    artifacts = write_session_artifact(
        results,
        started_at=started_at,
        completed_at=completed_at,
    )
    if artifacts is not None:
        request.config.stash[_EVALS_ARTIFACTS_KEY] = artifacts


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter,
    exitstatus: int,
    config: pytest.Config,
) -> None:
    """Surface the eval artifact paths after pytest's summary line.

    Writing through `terminalreporter` instead of `print` skips
    capture-by-default and lands the path on screen even when every
    test passed. No-op when no artifacts were produced (e.g. a default
    pytest run that didn't collect any eval cases).
    """
    artifacts = config.stash.get(_EVALS_ARTIFACTS_KEY, None)
    if artifacts is None:
        return
    json_path, html_path = artifacts
    terminalreporter.write_sep("=", "evals artifacts")
    terminalreporter.write_line(f"results: {json_path}")
    terminalreporter.write_line(f"report:  {html_path}")
