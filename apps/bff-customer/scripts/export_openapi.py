"""Export the FastAPI OpenAPI spec to knowledge/api/openapi.{json,html}.

Run from the repo root:
    apps/bff-customer/.venv/bin/python apps/bff-customer/scripts/export_openapi.py

Re-run after route additions, schema changes, or auth-scheme tweaks so the
checked-in spec stays current. The HTML render is a self-contained Swagger UI
page that loads from unpkg and inlines the spec, so it opens from file://.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# apps/bff-customer uses package-mode = false, so `app` isn't installed in the venv.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# Set dev-mock env BEFORE importing app.main, so create_app's safe-prod
# guard doesn't trip. setdefault preserves caller-supplied values.
# DEMO_MODE=true is intentional: /debug/* is registered conditionally on
# demo mode (see app.main.create_app), so without it the exported spec
# would silently miss the four debug-controls operations.
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("MOCK_AUTH", "true")
os.environ.setdefault("DEMO_MODE", "true")
os.environ.setdefault("JWT_SECRET", "openapi-export-local-only")

from app.main import app  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[3]
_OUT_DIR = _REPO_ROOT / "knowledge" / "api"
_JSON_OUT_PATH = _OUT_DIR / "openapi.json"
_HTML_OUT_PATH = _OUT_DIR / "openapi.html"

_HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>API — OpenAPI</title>
<link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css">
<style>body { margin: 0; }</style>
</head>
<body>
<div id="swagger-ui"></div>
<script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
<script>
const spec = __SPEC__;
window.ui = SwaggerUIBundle({ spec: spec, dom_id: '#swagger-ui' });
</script>
</body>
</html>
"""


def _render_html(spec: dict) -> str:
    # Escape `</` so a `</script>` substring inside any string field of the
    # spec can't break out of the inline <script> tag.
    inline_spec = json.dumps(spec).replace("</", "<\\/")
    return _HTML_TEMPLATE.replace("__SPEC__", inline_spec)


def main() -> None:
    spec = app.openapi()
    _OUT_DIR.mkdir(parents=True, exist_ok=True)

    with _JSON_OUT_PATH.open("w", encoding="utf-8") as f:
        json.dump(spec, f, indent=2, sort_keys=True)
        f.write("\n")

    _HTML_OUT_PATH.write_text(_render_html(spec), encoding="utf-8")

    paths = len(spec["paths"])
    schemas = len(spec.get("components", {}).get("schemas", {}))
    print(f"Wrote {_JSON_OUT_PATH.relative_to(_REPO_ROOT)} ({paths} paths, {schemas} schemas)")
    print(f"Wrote {_HTML_OUT_PATH.relative_to(_REPO_ROOT)}")


if __name__ == "__main__":
    main()
