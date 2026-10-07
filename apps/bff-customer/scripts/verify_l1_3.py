"""L1.3 acceptance verification against the real Claude API.

Run from the repo root:
    set -a && source apps/bff-customer/.env && set +a && \
    LOG_LEVEL=INFO LOG_FORMAT=pretty \
    apps/bff-customer/.venv/bin/python apps/bff-customer/scripts/verify_l1_3.py [--haiku]

Checks:
  1. evaluate_exception completes in under 3 seconds
  2. Claude uses one of the provided tools (suggest_next_steps / request_clarification)
  3. Prompt caching is observable in response usage fields
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# apps/bff-customer uses package-mode = false, so `app` isn't installed in the venv.
# Add apps/bff-customer/src to sys.path so the script is runnable from any cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from app.llm.client import MODEL_HAIKU  # noqa: E402
from app.llm.tools import extract_text, extract_tool_calls  # noqa: E402
from app.logging import configure_logging  # noqa: E402
from app.workflows.markdown_parser import parse_markdown  # noqa: E402
from app.workflows.runtime import WorkflowContext, evaluate_exception  # noqa: E402

SAMPLE_WORKFLOW = """# Workflow: Verify Customer Data

This workflow validates the customer's regulatory identity before advancing to
requirements configuration. It applies to all archetypes (healthcare network,
GPO, independent pharmacy, LTC facility, and other) with archetype-specific
field requirements determined at runtime.

## Required Fields

- legal_name
- dba (optional — only if different from legal_name)
- tax_id
- address_line_1
- address_line_2 (optional)
- city
- state
- zip
- phone
- email
- npi (when archetype in [independent_pharmacy, ltc_facility, healthcare_network])
- dea (when archetype is independent_pharmacy)
- state_license_number (when archetype in [independent_pharmacy, ltc_facility])
- state_license_expiry (when state_license_number is present)
- gln (when archetype in [healthcare_network, gpo])
- hin (when archetype in [healthcare_network, gpo])
- contact_first_name
- contact_last_name
- contact_title
- contact_phone
- contact_email

## Validation Rules

- tax_id: matches `\\d{2}-\\d{7}`
- npi: matches `\\d{10}`
- dea: matches `[A-Z]{2}\\d{7}`
- state_license_number: matches `[A-Z0-9-]{6,20}`
- state_license_expiry: matches `\\d{4}-\\d{2}-\\d{2}`
- gln: matches `\\d{13}`
- hin: matches `\\d{9}`
- zip: matches `\\d{5}(-\\d{4})?`
- phone: matches `\\+?\\d{10,15}`
- contact_phone: matches `\\+?\\d{10,15}`
- email: matches `[^@\\s]+@[^@\\s]+\\.[^@\\s]+`
- contact_email: matches `[^@\\s]+@[^@\\s]+\\.[^@\\s]+`
- state: matches `[A-Z]{2}`

## Exceptions

### missing_required_field
Identify which required field is missing given the customer's archetype, and
propose concrete next steps for the user to obtain it. For each missing field,
briefly explain why it is required for that archetype and how the customer
typically acquires the information. If a field might be optional depending on
the specific business structure (e.g., DBA, address_line_2), reflect that in
can_defer. For regulatory identifiers (NPI, DEA, state license), never mark
can_defer true — these are compliance-critical.

### invalid_format
Explain the expected format plainly in terms a non-technical user would
understand. Suggest the closest likely correct value by inspecting the
provided input — for example, if a tax_id was entered without a dash, offer
the dashed version. If the user appears to have entered the wrong type of
identifier (e.g., NPI where DEA was expected), name the confusion and guide
them to the correct field. For state fields, normalize full state names to
two-letter codes. For phone numbers, normalize to E.164.

### ambiguous_archetype
The submitted customer profile could be classified as multiple archetypes.
Ask a clarifying question that would disambiguate (using request_clarification).
Offer the candidate archetypes as candidate_values. Consider the legal_name,
any provided practice details, and the regulatory identifiers present when
framing the question — for instance, a standalone pharmacy with no GLN/HIN
but with DEA and state license is very likely independent_pharmacy.

### cross_field_conflict
Two or more fields contradict each other (e.g., state license is from
California but address is in New York). Identify the specific conflict and
propose a resolution path. If one value is clearly a typo or stale entry,
suggest the likely correct value. If both are plausible (e.g., multi-state
operation), ask the user which is the primary site of business.

### data_quality_warning
The values parse validly but are suspicious (e.g., sequential or repeating
digits, placeholder text like "TBD" or "N/A", tax_id that matches known
test-data patterns). Flag the specific field and request the user confirm
or correct the value. Do not block onboarding for warnings — set can_defer
to true and provide a summary the reviewer can act on later.
"""


def main() -> None:
    configure_logging()

    parser = argparse.ArgumentParser(description="L1.3 acceptance verification")
    parser.add_argument(
        "--haiku",
        action="store_true",
        help=(
            "Run with Haiku instead of the default (Sonnet). Note: Haiku 4.5 "
            "has a 4096-token minimum for prompt cache entries (Sonnet 4.5 is "
            "1024), so the cached workflow Markdown in this script may not be "
            "large enough to trigger cache hits on Haiku."
        ),
    )
    args = parser.parse_args()
    model_override = MODEL_HAIKU if args.haiku else None

    workflow_def = parse_markdown(SAMPLE_WORKFLOW)

    print("=== L1.3 Acceptance: evaluate_exception against real Claude API ===")
    print(f"Model: {model_override or 'default (Sonnet)'}\n")

    # --- Call 1: missing_required_field ---
    ctx = WorkflowContext(
        fields={"tax_id": "12-3456789"},
        metadata={"archetype": "independent_pharmacy", "customer_id": "CUST-001"},
    )
    print("Call 1: missing_required_field (legal_name, dea absent)")

    start = time.monotonic()
    response = evaluate_exception(ctx, "missing_required_field", workflow_def, model=model_override)
    duration_s = time.monotonic() - start

    tool_calls = extract_tool_calls(response)
    text = extract_text(response)

    print(f"  Duration: {duration_s:.2f}s")
    print(f"  Stop reason: {response.stop_reason}")
    print(f"  Tool calls: {[t.name for t in tool_calls]}")
    if text:
        print(f"  Text: {text[:200]}")
    if tool_calls:
        print(f"  Tool input: {tool_calls[0].input}")

    cache_read = getattr(response.usage, "cache_read_input_tokens", 0)
    cache_create = getattr(response.usage, "cache_creation_input_tokens", 0)
    print(f"  Cache creation tokens: {cache_create}")
    print(f"  Cache read tokens: {cache_read}")

    acceptance_3s = duration_s < 3.0
    used_tool = len(tool_calls) > 0 and tool_calls[0].name in {
        "suggest_next_steps",
        "request_clarification",
    }

    print()
    print(f"  <3s acceptance: {'PASS' if acceptance_3s else 'FAIL'} ({duration_s:.2f}s)")
    print(f"  Tool used: {'PASS' if used_tool else 'FAIL'}")

    # --- Call 2: invalid_format (should hit cache) ---
    print("\nCall 2: invalid_format (tax_id malformed) — expect cache hit")
    ctx2 = WorkflowContext(
        fields={"legal_name": "Patel Ophthalmology", "tax_id": "not-a-tax-id", "dea": "AB1234567"},
        metadata={"archetype": "independent_pharmacy"},
    )

    start = time.monotonic()
    response2 = evaluate_exception(ctx2, "invalid_format", workflow_def, model=model_override)
    duration_s2 = time.monotonic() - start

    print(f"  Duration: {duration_s2:.2f}s")
    print(f"  Cache read tokens: {getattr(response2.usage, 'cache_read_input_tokens', 0)}")

    print("\n=== Done ===")


if __name__ == "__main__":
    main()
