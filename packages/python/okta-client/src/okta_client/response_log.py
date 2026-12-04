"""A record of what Okta answers, one JSON line per call.

Every Okta call is logged with its HTTP status and, on an error, the Okta error code and summary,
so a failed call can be explained after the fact (for example
`user_activation_failure_due_to_limit`: the org's active-user cap was reached).

Two outputs:
* the structured log (structlog, event `okta_response`), which the host service configures;
* optionally a rotating file, when a `file_path` is given (for example `logs/okta-responses.log`;
  the invitation-service passes OKTA_RESPONSE_LOG_FILE). A file that cannot be opened is reported
  once and then skipped; it never breaks a call.

Never logged: the API token, request or response bodies, activation links or tokens, and the
person's email (paths are logged as templates such as `/api/v1/users/{id}/lifecycle/activate`).
Okta's own error summaries are kept (truncated); they describe the problem, not the user.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger(__name__)

_MAX_TEXT = 300
_SEGMENT_AFTER_USERS = re.compile(r"^(/api/v1/users)/[^/]+(/.*)?$")
_FACTOR_SEGMENT = re.compile(r"/factors/[^/]+")


def endpoint_template(path: str) -> str:
    """`/api/v1/users/00u1/lifecycle/activate` -> `/api/v1/users/{id}/lifecycle/activate`.

    The segment after `/users/` is a user id or a login (an email), and the one after `/factors/`
    is a factor id, so neither is logged.
    """
    match = _SEGMENT_AFTER_USERS.match(path)
    if match is None:
        return path
    templated = f"{match.group(1)}/{{id}}{match.group(2) or ''}"
    return _FACTOR_SEGMENT.sub("/factors/{factor_id}", templated)


def _clip(value: object) -> str | None:
    if value is None:
        return None
    return str(value)[:_MAX_TEXT]


class OktaResponseLog:
    def __init__(self, file_path: str | None = None) -> None:
        self._file: logging.Logger | None = None
        if file_path:
            self._file = self._open(Path(file_path))

    @staticmethod
    def _open(path: Path) -> logging.Logger | None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        except OSError as exc:
            log.warning("okta_response_log_file_unavailable", error=type(exc).__name__)
            return None
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger = logging.getLogger(f"okta_response_log.{path.resolve()}")
        logger.setLevel(logging.INFO)
        logger.propagate = False  # keep these lines out of the root/console handlers
        logger.handlers = [handler]
        return logger

    def record(
        self,
        *,
        method: str,
        path: str,
        status_code: int | None,
        duration_ms: float,
        okta_error_code: str | None = None,
        okta_error_summary: str | None = None,
        okta_error_causes: list[str] | None = None,
        failure: str | None = None,
    ) -> None:
        """Log one Okta call. `status_code` is None when Okta could not be reached at all."""
        entry: dict[str, Any] = {
            "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "method": method,
            "endpoint": endpoint_template(path),
            "status_code": status_code,
            "duration_ms": round(duration_ms, 1),
        }
        if okta_error_code:
            entry["okta_error_code"] = okta_error_code
        if okta_error_summary:
            entry["okta_error_summary"] = _clip(okta_error_summary)
        if okta_error_causes:
            entry["okta_error_causes"] = [_clip(c) for c in okta_error_causes[:5]]
        if failure:
            entry["failure"] = failure  # e.g. a network error class name

        ok = status_code is not None and status_code < 400
        (log.info if ok else log.warning)(
            "okta_response", **{k: v for k, v in entry.items() if k != "time"}
        )
        if self._file is not None:
            self._file.info(json.dumps(entry, ensure_ascii=False))
