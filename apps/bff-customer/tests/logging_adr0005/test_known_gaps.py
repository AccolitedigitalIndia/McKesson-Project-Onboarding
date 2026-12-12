"""Gaps found in review that are NOT fixed yet, pinned as strict expected failures.

Each test states the behaviour we want. It is marked `xfail(strict=True)`, so:
  - CI stays green today;
  - when someone fixes the gap the test XPASSes, strict mode fails the run, and the marker must be
    removed. The test then becomes a normal regression test.
Reviewers can skip this file: `pytest --ignore=tests/logging_adr0005/test_known_gaps.py`.
"""

from __future__ import annotations

import pytest
from mckesson_logging import scrub
from mckesson_logging.masking import mask_text
from mckesson_logging.telemetry import MaskingSpanProcessor, build_tracer_provider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode


@pytest.mark.xfail(
    strict=True,
    reason="_KV_SECRET_RE starts with \\b, which does not match after '_', so prefixed names leak",
)
@pytest.mark.parametrize("text", ["db_password=hunter2", "DATABASE_PASSWORD=hunter2"])
def test_prefixed_secret_pairs_in_free_text_are_masked(text: str) -> None:
    assert "hunter2" not in mask_text(text)


@pytest.mark.xfail(
    strict=True,
    reason="scrub() has no depth limit: a self-referencing object raises RecursionError",
)
def test_scrub_survives_a_self_referencing_structure() -> None:
    cyclic: list[object] = []
    cyclic.append(cyclic)
    scrub({"x": cyclic})  # must not raise inside a logging processor


@pytest.mark.xfail(
    strict=True,
    reason="_DSN_RE stops at the first '@' or '/', so such a password is only partly masked",
)
def test_dsn_password_containing_at_and_slash_is_fully_masked() -> None:
    masked = mask_text("postgresql+asyncpg://u:p@ss/word@host:5432/db")
    assert "ss/word" not in masked


@pytest.mark.xfail(
    strict=True,
    reason="mask_span copies span.status unmasked; its description holds the exception message",
)
def test_span_status_description_is_masked() -> None:
    exporter = InMemorySpanExporter()
    provider = build_tracer_provider("t")
    provider.add_span_processor(MaskingSpanProcessor(SimpleSpanProcessor(exporter)))
    with provider.get_tracer("t").start_as_current_span("work") as span:
        span.set_status(Status(StatusCode.ERROR, "ValueError: no record for jane.doe@example.com"))
    description = exporter.get_finished_spans()[0].status.description or ""
    assert "jane.doe@example.com" not in description
