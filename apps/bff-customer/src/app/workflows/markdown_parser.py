"""Parse Markdown workflow definitions into structured representations.

Expected Markdown schema (see L1.3 spec):

    # Workflow: <name>

    ## Required Fields
    - field_name
    - field_name (conditional text)

    ## Validation Rules
    - field_name: matches `regex`

    ## Exceptions

    ### exception_name
    Natural language instruction for Claude.

    ### another_exception
    Another instruction.

Produces a WorkflowDefinition that is JSON-serializable for debugging.
B1.5 will flesh out the exact Markdown shape; this parser accepts a
minimal but extensible subset.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class WorkflowDefinition:
    """Structured representation of a Markdown workflow definition."""

    name: str
    required_fields: list[str] = field(default_factory=list)
    validation_rules: dict[str, str] = field(default_factory=dict)
    exception_instructions: dict[str, str] = field(default_factory=dict)
    raw_markdown: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict. raw_markdown is included for debugging."""
        return asdict(self)

    def exception_names(self) -> list[str]:
        return list(self.exception_instructions.keys())


# SECURITY: bound Markdown input size. raw_markdown ends up embedded verbatim
# in every evaluate_exception system prompt, so an oversized workflow would
# balloon every cached prompt and each per-request context. 64 KB ≈ ~16k tokens —
# ample headroom vs. the ~4 KB sample workflow, and fails fast on misconfig.
_MAX_MARKDOWN_BYTES = 64_000

# Regex patterns for section headers
_WORKFLOW_TITLE_RE = re.compile(r"^#\s+Workflow:\s*(.+?)\s*$", re.MULTILINE)
_H2_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
_H3_RE = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
_BULLET_RE = re.compile(r"^\s*[-*]\s+(.+?)\s*$", re.MULTILINE)
_VALIDATION_RE = re.compile(r"^\s*[-*]\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*:\s*(.+?)\s*$", re.MULTILINE)


def parse_markdown(text: str) -> WorkflowDefinition:
    """Parse a Markdown workflow definition into a WorkflowDefinition.

    Args:
        text: Markdown source text.

    Returns:
        A WorkflowDefinition with populated sections. Unknown sections are ignored.

    Raises:
        ValueError: If the required `# Workflow: <name>` title is missing.
    """
    encoded_len = len(text.encode("utf-8"))
    if encoded_len > _MAX_MARKDOWN_BYTES:
        raise ValueError(
            f"Markdown workflow exceeds {_MAX_MARKDOWN_BYTES} bytes "
            f"({encoded_len} received); reduce size or split the definition."
        )

    title_match = _WORKFLOW_TITLE_RE.search(text)
    if not title_match:
        raise ValueError("Markdown workflow must begin with '# Workflow: <name>'")

    name = title_match.group(1).strip()
    sections = _split_sections(text)

    required_fields = _parse_required_fields(sections.get("Required Fields", ""))
    validation_rules = _parse_validation_rules(sections.get("Validation Rules", ""))
    exception_instructions = _parse_exception_instructions(sections.get("Exceptions", ""))

    return WorkflowDefinition(
        name=name,
        required_fields=required_fields,
        validation_rules=validation_rules,
        exception_instructions=exception_instructions,
        raw_markdown=text,
    )


def _split_sections(text: str) -> dict[str, str]:
    """Split Markdown into H2 sections keyed by heading text."""
    sections: dict[str, str] = {}
    h2_positions = [(m.start(), m.group(1).strip()) for m in _H2_RE.finditer(text)]
    for i, (start, heading) in enumerate(h2_positions):
        # If the header has no trailing newline (e.g. final header at EOF),
        # treat the body as empty rather than letting -1 + 1 wrap to 0.
        nl_pos = text.find("\n", start)
        content_start = nl_pos + 1 if nl_pos != -1 else len(text)
        content_end = h2_positions[i + 1][0] if i + 1 < len(h2_positions) else len(text)
        sections[heading] = text[content_start:content_end].strip()
    return sections


def _parse_required_fields(section: str) -> list[str]:
    """Extract field names from bullet list, keeping only the field (pre-condition).

    Parenthesized conditions like `(optional)` or
    `(when archetype is independent_pharmacy)` are intentionally dropped here.
    resolve() will flag such fields as missing whenever they're absent,
    regardless of whether the condition actually applies — archetype- and
    dependency-conditional requirements are over-reported by design.

    Reconciliation happens LLM-side: evaluate_exception receives the full
    raw Markdown (including the conditions) and the runtime archetype/context,
    and refines the over-report against them. Callers of resolve() should
    group ResolveResult.exceptions by exception_type and issue one
    evaluate_exception call per type so refinement amortizes across fields.
    B1.5 may replace this with deterministic condition evaluation.
    """
    fields = []
    for match in _BULLET_RE.finditer(section):
        item = match.group(1).strip()
        field_name = re.split(r"\s*\(", item, maxsplit=1)[0].strip()
        if field_name:
            fields.append(field_name)
    return fields


def _parse_validation_rules(section: str) -> dict[str, str]:
    """Extract validation rules from `field: rule` bullets."""
    rules: dict[str, str] = {}
    for match in _VALIDATION_RE.finditer(section):
        field_name = match.group(1).strip()
        rule = match.group(2).strip()
        rules[field_name] = rule
    return rules


def _parse_exception_instructions(section: str) -> dict[str, str]:
    """Extract exception instructions from H3 subsections."""
    instructions: dict[str, str] = {}
    h3_positions = [(m.start(), m.group(1).strip()) for m in _H3_RE.finditer(section)]
    for i, (start, heading) in enumerate(h3_positions):
        nl_pos = section.find("\n", start)
        content_start = nl_pos + 1 if nl_pos != -1 else len(section)
        content_end = h3_positions[i + 1][0] if i + 1 < len(h3_positions) else len(section)
        body = section[content_start:content_end].strip()
        if body:
            instructions[heading] = body
    return instructions
