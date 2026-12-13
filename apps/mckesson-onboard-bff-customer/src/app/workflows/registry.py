"""Registry for on-disk Markdown workflow definitions.

Workflow Markdown lives under `apps/mckesson-onboard-bff-customer/src/app/workflows/definitions/`
and is parsed once and cached per name. Parse failures surface at first
call — callers should treat a missing workflow as a programmer error,
not a runtime condition.

B1.5 will extend this with per-archetype workflows and richer exception
instructions. For B1.3 we only need:

- verify_customer_data — seed for B1.5 (parsed, but no B1.3 endpoint
  exercises it; `GET /validation` serves the canned fixture).
- classify_archetype — backs the LLM fallback in `POST /intake/classify`.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from app.workflows.markdown_parser import WorkflowDefinition, parse_markdown

_DEFINITIONS_DIR = Path(__file__).parent / "definitions"


@cache
def load_workflow(name: str) -> WorkflowDefinition:
    """Load and parse a Markdown workflow by stem name.

    Args:
        name: Filename stem (e.g. "classify_archetype" → "classify_archetype.md").

    Raises:
        FileNotFoundError: If `definitions/{name}.md` does not exist.
        ValueError: If `name` resolves outside the definitions directory
            (CWE-22 path traversal guard) or the Markdown fails
            `parse_markdown` validation.
    """
    # SECURITY: today all callers pass hardcoded names, but B1.5 may accept
    # user/config-derived workflow identifiers. Resolve the path and assert
    # it still lives under _DEFINITIONS_DIR before we open it; Path.__truediv__
    # happily builds `.../definitions/../../etc/passwd` without complaint.
    definitions_dir = _DEFINITIONS_DIR.resolve()
    path = (_DEFINITIONS_DIR / f"{name}.md").resolve()
    if not path.is_relative_to(definitions_dir):
        raise ValueError(f"Workflow name escapes definitions directory: {name!r}")
    if not path.is_file():
        raise FileNotFoundError(f"Workflow definition not found: {path}")
    text = path.read_text(encoding="utf-8")
    return parse_markdown(text)


def load_all_workflows() -> dict[str, WorkflowDefinition]:
    """Parse every `.md` under `definitions/`. Used by tests to assert all
    workflows parse at import time, paralleling `test_fixtures.py::test_loads`.

    H1: individual entries persist for the process lifetime via
    `load_workflow`'s @cache. If live reload becomes desirable (dev
    iteration, config-driven workflows), expose `load_workflow.cache_clear()`
    or rebuild the registry on a signal.
    """
    return {path.stem: load_workflow(path.stem) for path in sorted(_DEFINITIONS_DIR.glob("*.md"))}
