"""Rule API package.

Runtime sys.path bootstrap for `rule_schema`: the shared rule format lives in
`packages/python/rule-schema`, a sibling package, not an installed dependency (both poetry
projects use `package-mode = false`). Pytest and mypy find it through `pyproject.toml`, but
`uvicorn` (`pnpm dev:rule-api`) and a plain `poetry run python` do not, so without this the first
`import rule_schema` fails.

This runs when the package is imported, so every entry point gets the same resolution. Same pattern
as apps/bff-customer/src/app/__init__.py. In the Docker image `rule_schema` is copied next to this
package (`/app/src/rule_schema`), so the walk finds no `packages/` tree and does nothing.
"""

from __future__ import annotations

import sys
from pathlib import Path

__version__ = "0.1.0"

# Walk up from onboard_rules/ looking for a repo root that has the shared package. Bounded so a
# shallow layout (the image's /app/src/onboard_rules) fails the search cheaply and does nothing.
_here = Path(__file__).resolve()
for _parent in _here.parents[: min(6, len(_here.parents))]:
    _candidate = _parent / "packages" / "python" / "rule-schema" / "src"
    if _candidate.is_dir():
        if str(_candidate) not in sys.path:
            sys.path.insert(0, str(_candidate))
        break
