"""B1.3 acceptance verification against the real Claude API.

Exercises POST /intake/classify end-to-end via an in-process TestClient,
targeting Anthropic for the ambiguous path. The deterministic path is
verified to short-circuit (no Claude call).

Run from the repo root:
    set -a && source apps/bff-customer/.env && set +a && \
    LOG_LEVEL=INFO LOG_FORMAT=pretty \
    apps/bff-customer/.venv/bin/python apps/bff-customer/scripts/verify_b1_3_classify.py [--haiku]

Checks:
  1. Deterministic Patel-shaped body returns archetype=independent_pharmacy
     with confidence=high and does NOT call Claude.
  2. Ambiguous body triggers the LLM fallback, completes under 3 seconds,
     and returns a commit_archetype or request_clarification tool call.
  3. A second ambiguous call reports cache_read_input_tokens from the
     Anthropic usage object. Hits depend on the workflow prompt clearing
     the model's cache threshold (Sonnet 4.5: 1024, Haiku 4.5: 4096) —
     classify_archetype.md is small, so cache hits are informational,
     not required for pass.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

# apps/bff-customer uses package-mode = false, so `app` isn't installed in the venv.
# Add apps/bff-customer/src to sys.path so the script is runnable from any cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# Dev-mock auth so TestClient can mint a token. Use setdefault so a caller
# who already exported different values (e.g. to exercise OIDC against a
# real IdP) isn't overridden.
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("MOCK_AUTH", "true")
os.environ.setdefault("JWT_SECRET", "verify-script-local-secret")

from anthropic.types import Message  # noqa: E402
from app.llm.client import MODEL_HAIKU  # noqa: E402
from app.llm.tools import extract_tool_calls  # noqa: E402
from app.logging import configure_logging  # noqa: E402
from app.main import app  # noqa: E402
from app.routes import intake as intake_module  # noqa: E402
from app.workflows.runtime import evaluate_exception as _real_evaluate_exception  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def main() -> None:
    configure_logging()

    parser = argparse.ArgumentParser(description="B1.3 acceptance verification")
    parser.add_argument(
        "--haiku",
        action="store_true",
        help=(
            "Run with Haiku instead of the default (Sonnet). Note: Haiku 4.5 "
            "has a 4096-token minimum for prompt cache entries (Sonnet 4.5 is "
            "1024); classify_archetype.md is small enough that cache hits are "
            "unlikely on either model."
        ),
    )
    args = parser.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ERROR: ANTHROPIC_API_KEY is not set. Source apps/bff-customer/.env first.")
        sys.exit(1)

    # Wrap runtime.evaluate_exception so we can (a) force Haiku when
    # requested and (b) capture the Message to read usage fields that the
    # HTTP response body doesn't expose. Patching the reference in
    # intake_module's namespace works because Python resolves the name at
    # call time, not at import time.
    captured: list[Message] = []
    intake_module.evaluate_exception = _make_eval_wrapper(args.haiku, captured)

    print("=== B1.3 Acceptance: /intake/classify against real Claude API ===")
    print(f"Model: {'Haiku' if args.haiku else 'default (Sonnet)'}")
    print()

    with TestClient(app) as client:
        token = _mint_mock_token(client)
        auth = {"Authorization": f"Bearer {token}"}

        _check_deterministic_short_circuit(client, auth, captured)
        _check_ambiguous_llm_path(client, auth, captured, call_num=1)
        _check_ambiguous_llm_path(client, auth, captured, call_num=2)

    print("=== Done ===")


def _make_eval_wrapper(use_haiku: bool, captured: list[Message]) -> Callable[..., Message]:
    def wrapper(*args: Any, **kwargs: Any) -> Message:
        if use_haiku:
            kwargs.setdefault("model", MODEL_HAIKU)
        msg = cast(Message, _real_evaluate_exception(*args, **kwargs))
        captured.append(msg)
        return msg

    return wrapper


def _mint_mock_token(client: TestClient) -> str:
    # Use a .com TLD — Pydantic's EmailStr (email-validator) rejects
    # reserved-but-unroutable TLDs like .test even though RFC 2606 carves
    # them out for examples.
    r = client.post("/auth/mock-token", json={"email": "verify@example.com"})
    r.raise_for_status()
    return str(r.json()["token"])


def _check_deterministic_short_circuit(
    client: TestClient, auth: dict[str, str], captured: list[Message]
) -> None:
    print("Call A: deterministic Patel-shaped body (must NOT call Claude)")
    body = {
        "dea": "AB1234567",
        "npi": "1234567890",
        "stateLicenseNumber": "PH-12345",
        "legalName": "Patel Retina Specialists, LLC",
    }

    baseline = len(captured)
    start = time.monotonic()
    r = client.post("/intake/classify", json=body, headers=auth)
    duration_s = time.monotonic() - start
    r.raise_for_status()
    resp = r.json()

    claude_calls = len(captured) - baseline
    archetype_ok = resp["archetype"] == "independent_pharmacy"
    confidence_ok = resp["confidence"] == "high"
    no_llm = claude_calls == 0

    print(f"  Status: {r.status_code}")
    print(f"  Duration: {duration_s:.3f}s")
    print(f"  archetype={resp['archetype']} confidence={resp['confidence']}")
    print()
    print(f"  archetype=independent_pharmacy: {'PASS' if archetype_ok else 'FAIL'}")
    print(f"  confidence=high:                {'PASS' if confidence_ok else 'FAIL'}")
    claude_verdict = "PASS" if no_llm else f"FAIL ({claude_calls} call(s))"
    print(f"  zero Claude calls:              {claude_verdict}")
    print()


def _check_ambiguous_llm_path(
    client: TestClient,
    auth: dict[str, str],
    captured: list[Message],
    *,
    call_num: int,
) -> None:
    print(f"Call B{call_num}: ambiguous body (expects LLM fallback)")
    body = {
        "legalName": "Regional Medical Group",
        "specialty": "multi-specialty clinic",
        "freeTextDescription": "we coordinate purchasing across several hospital sites",
    }

    baseline = len(captured)
    start = time.monotonic()
    r = client.post("/intake/classify", json=body, headers=auth)
    duration_s = time.monotonic() - start
    r.raise_for_status()
    resp = r.json()

    print(f"  Status: {r.status_code}")
    print(f"  Duration: {duration_s:.2f}s")
    print(f"  archetype={resp['archetype']} confidence={resp['confidence']}")
    print(f"  reasoning: {resp['reasoning'][:140]}")
    if resp.get("clarifyingQuestion"):
        print(f"  clarifyingQuestion: {resp['clarifyingQuestion']}")

    new_messages = captured[baseline:]
    if not new_messages:
        print("  FAIL: no Claude call captured — LLM fallback did not fire")
        print()
        return

    msg = new_messages[0]
    tool_calls = extract_tool_calls(msg)
    tool_names = [t.name for t in tool_calls]
    cache_read = getattr(msg.usage, "cache_read_input_tokens", 0)
    cache_create = getattr(msg.usage, "cache_creation_input_tokens", 0)

    print(f"  Tool calls: {tool_names}")
    print(f"  Cache creation tokens: {cache_create}")
    print(f"  Cache read tokens: {cache_read}")

    used_tool = bool(tool_calls) and tool_calls[0].name in {
        "commit_archetype",
        "request_clarification",
    }
    under_3s = duration_s < 3.0

    print()
    print(f"  <3s acceptance: {'PASS' if under_3s else 'FAIL'} ({duration_s:.2f}s)")
    print(f"  Tool used:      {'PASS' if used_tool else 'FAIL'}")
    print()


if __name__ == "__main__":
    main()
