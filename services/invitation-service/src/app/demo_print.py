"""DEMO ONLY: print every Okta call (the whole request and the whole response) in the terminal.

Switched on with `DEMO_PRINT_OKTA_RESPONSE=true` and only honoured when ENVIRONMENT is
local/development/dev (see `app.config.Settings.demo_print_enabled`). It is a plain `print`, outside
the structured logs, so the demo can show exactly what is sent to Okta and what comes back without
changing what the logs record.

Everything is shown (method, URL, headers, JSON body, status) EXCEPT credentials: the Authorization
header (the Okta admin API token), cookies, and any field that holds a token, a password or an
activation link are replaced with `***`. Emails and names are shown as they are; this is meant for a
local demo with test addresses.

Remove this module and its hook in `app.main` once the demo is over.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

MASK = "***"

# The same blocks are also appended to this file (relative to where the service runs, i.e. the
# service folder, whose `logs/` is git-ignored), so the demo can follow them in a second window
# even if the service's own terminal is busy or buried in other output:
#     Get-Content logs\okta-demo-calls.txt -Wait
# `DEMO_OKTA_CALLS_FILE` picks another path.
DEMO_FILE = Path(os.getenv("DEMO_OKTA_CALLS_FILE", "logs/okta-demo-calls.txt"))

# Header names and JSON keys (matched case-insensitively, as a substring) whose values are secrets.
_SECRET_PARTS = (
    "authorization",
    "cookie",
    "token",
    "secret",
    "password",
    "activationurl",
    "apikey",
)


def _is_secret(name: str) -> bool:
    lowered = name.lower().replace("-", "").replace("_", "")
    return any(part in lowered for part in _SECRET_PARTS)


def mask_headers(headers: httpx.Headers) -> dict[str, str]:
    return {k: (MASK if _is_secret(k) else v) for k, v in headers.items()}


def mask_json(value: Any) -> Any:
    """A copy of `value` with every secret-looking field replaced by `***`."""
    if isinstance(value, dict):
        return {k: (MASK if _is_secret(str(k)) else mask_json(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_json(v) for v in value]
    return value


def _body_text(content: bytes) -> str:
    if not content:
        return "(empty)"
    try:
        return json.dumps(mask_json(json.loads(content)), indent=2)
    except ValueError:
        return f"(non-JSON body, {len(content)} bytes, not shown)"


def _block(title: str, lines: list[str]) -> str:
    return f"--- {title} ---\n" + "\n".join(lines)


async def print_okta_exchange(response: httpx.Response) -> None:
    """httpx response hook: print the request that was sent and the response that came back."""
    await response.aread()  # the client reads the body again afterwards; this just buffers it
    request = response.request
    request_part = _block(
        "REQUEST",
        [
            f"{request.method} {request.url}",
            "headers: " + json.dumps(mask_headers(request.headers), indent=2),
            "body: " + _body_text(request.content),
        ],
    )
    response_part = _block(
        "RESPONSE",
        [
            f"HTTP {response.status_code} {response.reason_phrase}",
            "headers: " + json.dumps(mask_headers(response.headers), indent=2),
            "body: " + _body_text(response.content),
        ],
    )
    text = (
        "\n=== OKTA CALL (demo) ===================================\n"
        f"{request_part}\n\n{response_part}\n"
        "=======================================================\n"
    )
    print(text, flush=True)  # noqa: T201 - deliberate: demo-only terminal output, see docstring
    _append_to_file(text)


def _append_to_file(text: str) -> None:
    try:
        DEMO_FILE.parent.mkdir(parents=True, exist_ok=True)
        with DEMO_FILE.open("a", encoding="utf-8") as fh:
            fh.write(text)
    except OSError:
        pass  # demo output only: never let it break an invitation


def install(okta_client: Any) -> None:
    """Attach the hook to the Okta client's HTTP session."""
    http: httpx.AsyncClient = okta_client._http  # noqa: SLF001 - demo-only, one place
    hooks = http.event_hooks
    http.event_hooks = {
        **hooks,
        "response": [*hooks.get("response", []), print_okta_exchange],
    }
