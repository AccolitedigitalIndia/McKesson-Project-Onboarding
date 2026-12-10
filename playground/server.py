"""Local playground for the document-validation skill.

    python playground/server.py [--port 8765]

Then open http://127.0.0.1:8765. The page has two kinds of test:

- The exact parts (fingerprint, date checks, result shape, ledger) call the skill's own scripts
  in this process. They need nothing but Python.
- "Validate documents" runs the whole skill through the Claude Code CLI (`claude -p`), because
  reading a document and deciding the verdict is Claude's part. It needs `claude` on the PATH
  and a signed-in Claude Code. Each run takes a minute or more and uses your Claude usage.

This is a developer tool, not a service: it listens on 127.0.0.1 only, has no sign-in, and must
not be deployed. Uploaded files are written to playground/.uploads/<run>/ (git-ignored) for the
length of one run and then deleted. Standard library only.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

PLAYGROUND = Path(__file__).resolve().parent
REPO = PLAYGROUND.parent
SKILL = REPO / ".claude" / "skills" / "document-validation"
SAMPLES = SKILL / "evals" / "samples"
UPLOADS = PLAYGROUND / ".uploads"

sys.path.insert(0, str(SKILL / "scripts"))

import check_dates  # noqa: E402
import fingerprint  # noqa: E402
import ledger  # noqa: E402
import validate_result  # noqa: E402

MAX_BODY = 60 * 1024 * 1024
MAX_FILES = 10
MAX_FILE_BYTES = 15 * 1024 * 1024
ALLOWED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg"}
CLAUDE_TIMEOUT_SECONDS = 900
_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]")


class BadRequest(ValueError):
    """The request cannot be served as sent. The message is shown to the user."""


# --- helpers ----------------------------------------------------------------------------------


def catalog_types() -> list[dict[str, str]]:
    """The types and time models, read from the table at the top of the catalog."""
    text = (SKILL / "references" / "document-types.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| `([a-z0-9_]+)` \| `(lifetime|expiring|periodic)` \|", text, flags=re.M)
    return [{"type": name, "time_model": model} for name, model in rows]


def safe_name(name: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", Path(name.replace("\\", "/")).name).lstrip(".")
    if not cleaned or Path(cleaned).suffix.lower() not in ALLOWED_SUFFIXES:
        raise BadRequest(f"'{name}': only PDF, PNG and JPEG files are accepted")
    return cleaned


def decode_files(items: Any) -> list[tuple[str, bytes]]:
    if not isinstance(items, list):
        raise BadRequest("files must be a list")
    if len(items) > MAX_FILES:
        raise BadRequest(f"at most {MAX_FILES} files in one run")
    files: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise BadRequest("each file needs a name")
        name = safe_name(item["name"])
        try:
            data = base64.b64decode(item.get("data", ""), validate=True)
        except (ValueError, TypeError) as exc:
            raise BadRequest(f"'{name}': the file content could not be decoded") from exc
        if not data:
            raise BadRequest(f"'{name}' is empty")
        if len(data) > MAX_FILE_BYTES:
            raise BadRequest(f"'{name}' is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
        while name in seen:
            name = f"{Path(name).stem}_{len(seen)}{Path(name).suffix}"
        seen.add(name)
        files.append((name, data))
    return files


def sample_path(name: Any) -> Path:
    if not isinstance(name, str) or _SAFE_NAME_RE.search(name) or name.startswith("."):
        raise BadRequest("unknown sample")
    path = SAMPLES / name
    if not path.is_file():
        raise BadRequest(f"unknown sample: {name}")
    return path


def optional_date(body: dict[str, Any], key: str) -> date | None:
    value = body.get(key)
    if value in (None, ""):
        return None
    return check_dates.parse_date(key, str(value))


def extract_result(text: str) -> dict[str, Any] | None:
    """The result object inside Claude's answer: the last JSON object that has 'overall'."""
    candidates = re.findall(r"```(?:json)?\s*\n(.*?)```", text, flags=re.S) + [text]
    decoder = json.JSONDecoder()
    for candidate in reversed(candidates):
        for match in re.finditer(r"\{", candidate):
            try:
                value, _ = decoder.raw_decode(candidate[match.start() :])
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict) and "overall" in value and "documents" in value:
                return value
    return None


# --- the exact parts --------------------------------------------------------------------------


def api_info(_: dict[str, Any]) -> dict[str, Any]:
    cases_file = SKILL / "evals" / "cases.json"
    cases = json.loads(cases_file.read_text(encoding="utf-8")) if cases_file.exists() else {}
    samples = sorted(path.name for path in SAMPLES.glob("*.pdf")) if SAMPLES.is_dir() else []
    return {
        "claude_available": shutil.which("claude") is not None,
        "catalog_version": ledger.read_catalog_version(),
        "types": catalog_types(),
        "samples": samples,
        "cases": cases.get("cases", []),
        "cases_validation_date": cases.get("validation_date"),
        "today": date.today().isoformat(),
        "max_age_days": check_dates.DEFAULT_MAX_AGE_DAYS,
    }


def api_fingerprint(body: dict[str, Any]) -> dict[str, Any]:
    version = ledger.read_catalog_version()
    out = []
    for name, data in decode_files(body.get("files")):
        value = fingerprint.fingerprint_bytes(data)
        out.append(
            {
                "file": name,
                "bytes": len(data),
                "fingerprint": value,
                "ledger": ledger.lookup(ledger.default_ledger_dir(), value, version),
            }
        )
    return {"files": out, "catalog_version": version}


def api_dates(body: dict[str, Any]) -> dict[str, Any]:
    command = body.get("command")
    if command == "time-checks":
        model = str(body.get("time_model", ""))
        return {
            "time_model": model,
            "time_checks": check_dates.time_checks_for(model, bool(body.get("duration_given"))),
        }
    today = optional_date(body, "today") or date.today()
    max_age = int(body.get("max_age_days") or check_dates.DEFAULT_MAX_AGE_DAYS)
    if command == "expiry":
        expiry = optional_date(body, "expiry_date")
        if expiry is None:
            raise BadRequest("give an expiry date")
        out = check_dates.check_expiry(expiry, today, optional_date(body, "valid_from"))
    elif command == "recency":
        end = optional_date(body, "period_end")
        if end is None:
            raise BadRequest("give the period end")
        out = check_dates.check_recency(end, today, max_age)
    elif command == "coverage":
        periods = [check_dates.parse_period(str(value)) for value in body.get("periods") or []]
        out = check_dates.check_coverage(periods, int(body.get("months") or 0), today, max_age)
    else:
        raise BadRequest("unknown date check")
    out["today"] = today.isoformat()
    return out


def api_validate_result(body: dict[str, Any]) -> dict[str, Any]:
    try:
        parsed = json.loads(str(body.get("text", "")))
    except json.JSONDecodeError as exc:
        return {"ok": False, "errors": [f"not JSON: {exc}"]}
    errors = validate_result.validate_result(parsed)
    return {"ok": not errors, "errors": errors}


def api_ledger(_: dict[str, Any]) -> dict[str, Any]:
    directory = ledger.default_ledger_dir()
    out = ledger.list_entries(directory)
    out["path"] = str((directory / ledger.LEDGER_NAME).relative_to(REPO))
    out["catalog_version"] = ledger.read_catalog_version()
    return out


def api_ledger_clear(_: dict[str, Any]) -> dict[str, Any]:
    """Empty the memory. The salt stays, so identity keys keep their meaning."""
    path = ledger.default_ledger_dir() / ledger.LEDGER_NAME
    existed = path.exists()
    if existed:
        path.unlink()
    return {"cleared": existed}


# --- the full run through Claude --------------------------------------------------------------


def build_prompt(
    files: list[Path], expected_type: str | None, months: int | None, today: date | None
) -> str:
    lines = [
        "Validate these documents with the document-validation skill. Follow",
        "`.claude/skills/document-validation/SKILL.md` exactly, including the ledger lookup and",
        "record steps.",
        "",
        "Files:",
        *[f"- {path.relative_to(REPO).as_posix()}" for path in files],
        "",
        f"Expected type: {expected_type or 'none stated: identify each document from contents'}",
        f"Duration: {f'{months} months' if months else 'none'}",
        f"Validation date: {today.isoformat() if today else 'today'}",
        "",
        f"Write any temporary file (for example the result to check) inside "
        f"`{files[0].parent.relative_to(REPO).as_posix()}/` and nowhere else.",
        "This run may use only Read, Write and commands that start with `python`. Run each",
        "script as one plain command from the repo root, exactly in the form",
        "`python .claude/skills/document-validation/scripts/<name>.py ...`: no `cd`, no pipes,",
        "no `&&`, no other program. If a command is refused, retry it in that plain form.",
        "Do not ask questions. End your answer with the JSON result in one fenced json block,",
        "followed by the summary sentence.",
    ]
    return "\n".join(lines)


def api_validate(body: dict[str, Any]) -> dict[str, Any]:
    claude = shutil.which("claude")
    if claude is None:
        raise BadRequest(
            "The Claude Code CLI ('claude') is not on the PATH, so a full validation cannot run "
            "here. The other tabs still work."
        )
    expected_type = body.get("expected_type") or None
    if expected_type is not None and not _TYPE_RE.match(str(expected_type)):
        raise BadRequest("expected type must be a catalog type")
    months = body.get("months") or None
    if months is not None:
        months = int(months)
        if not 1 <= months <= 60:
            raise BadRequest("duration must be between 1 and 60 months")
    today = optional_date(body, "today")

    uploads = decode_files(body.get("files") or [])
    samples = [sample_path(name) for name in body.get("samples") or []]
    if not uploads and not samples:
        raise BadRequest("choose at least one file or sample")
    if len(uploads) + len(samples) > MAX_FILES:
        raise BadRequest(f"at most {MAX_FILES} files in one run")

    run_dir = UPLOADS / uuid.uuid4().hex[:12]
    run_dir.mkdir(parents=True)
    try:
        files: list[Path] = []
        for name, data in uploads:
            (run_dir / name).write_bytes(data)
            files.append(run_dir / name)
        for sample in samples:
            target = run_dir / sample.name
            if not target.exists():
                shutil.copyfile(sample, target)
                files.append(target)

        command = [
            claude,
            "-p",
            "--output-format",
            "json",
            "--allowedTools",
            "Read",
            "Write",
            "Bash(python:*)",
            "Bash(python3:*)",
            "PowerShell(python:*)",
        ]
        started = time.monotonic()
        try:
            done = subprocess.run(  # noqa: S603 - fixed argument list, no shell
                command,
                input=build_prompt(files, expected_type, months, today),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=REPO,
                timeout=CLAUDE_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise BadRequest(
                f"Claude did not finish within {CLAUDE_TIMEOUT_SECONDS // 60} minutes."
            ) from exc
        elapsed = round(time.monotonic() - started, 1)
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)

    answer, meta = done.stdout, {}
    try:
        envelope = json.loads(done.stdout)
        if isinstance(envelope, dict):
            answer = str(envelope.get("result", ""))
            meta = {
                "cost_usd": envelope.get("total_cost_usd"),
                "turns": envelope.get("num_turns"),
                "is_error": envelope.get("is_error"),
                # Commands Claude was refused. Any at all means the run was not script-checked.
                "refused": len(envelope.get("permission_denials") or []),
            }
    except json.JSONDecodeError:
        pass
    if done.returncode != 0 and not answer.strip():
        raise BadRequest(
            "Claude Code exited with an error: " + (done.stderr.strip()[-600:] or "no message")
        )

    result = extract_result(answer)
    shape = None
    if result is not None:
        errors = validate_result.validate_result(result)
        shape = {"ok": not errors, "errors": errors}
    return {
        "result": result,
        "shape": shape,
        "answer": answer,
        "seconds": elapsed,
        "meta": meta,
    }


# --- HTTP -------------------------------------------------------------------------------------

GET_ROUTES = {"/api/info": api_info, "/api/ledger": api_ledger}
POST_ROUTES = {
    "/api/fingerprint": api_fingerprint,
    "/api/dates": api_dates,
    "/api/validate-result": api_validate_result,
    "/api/ledger/clear": api_ledger_clear,
    "/api/validate": api_validate,
}


class Handler(BaseHTTPRequestHandler):
    server_version = "DocValPlayground/1"

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: Any) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def _local_only(self) -> bool:
        """Refuse requests that another website could make this page's server do."""
        port = self.server.server_address[1]
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in allowed:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {f"http://{host}" for host in allowed}

    def _run(self, handler: Any, body: dict[str, Any]) -> None:
        try:
            self._json(HTTPStatus.OK, handler(body))
        except (
            BadRequest,
            check_dates.DateInputError,
            ledger.LedgerError,
            TypeError,
            ValueError,
        ) as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if not self._local_only():
            self._json(HTTPStatus.FORBIDDEN, {"error": "local requests only"})
            return
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(
                HTTPStatus.OK, (PLAYGROUND / "index.html").read_bytes(), "text/html; charset=utf-8"
            )
        elif path in GET_ROUTES:
            self._run(GET_ROUTES[path], {})
        elif path.startswith("/samples/"):
            try:
                sample = sample_path(path.removeprefix("/samples/"))
            except BadRequest:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            self._send(HTTPStatus.OK, sample.read_bytes(), "application/pdf")
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        if not self._local_only():
            self._json(HTTPStatus.FORBIDDEN, {"error": "local requests only"})
            return
        handler = POST_ROUTES.get(self.path.split("?", 1)[0])
        if handler is None:
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "send JSON"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "request too large"})
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "the request is not JSON"})
            return
        if not isinstance(body, dict):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "the request must be a JSON object"})
            return
        self._run(handler, body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - http.server API
        # Method, path and status only. Never a body: uploads can hold personal data.
        sys.stderr.write(f"{self.log_date_time_string()} {format % args}\n")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Document validation playground")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    shutil.rmtree(UPLOADS, ignore_errors=True)  # leftovers of a run that was killed
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Document validation playground: http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    if shutil.which("claude") is None:
        print("Note: 'claude' is not on the PATH. Full validation is off; the other tabs work.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
