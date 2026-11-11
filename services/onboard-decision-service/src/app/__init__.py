"""onboard-decision-service: executes approved rule versions against case facts (MPL-232)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

__version__ = "0.1.0"


def _ensure_rule_schema_importable() -> None:
    """Make the shared `rule_schema` package importable when running from the repo.

    `packages/python/rule-schema` is not an installed package (like `packages/python/schemas`):
    a consumer puts its `src` on the path. pytest does that through `pythonpath`, and the
    Docker image sets PYTHONPATH. For `uvicorn` / `alembic` run from a checkout there is no
    such setting, so add the repo-relative path here, only when the import would fail.
    """
    if importlib.util.find_spec("rule_schema") is not None:
        return
    src = Path(__file__).resolve().parents[4] / "packages" / "python" / "rule-schema" / "src"
    if src.is_dir():
        sys.path.append(str(src))


_ensure_rule_schema_importable()
