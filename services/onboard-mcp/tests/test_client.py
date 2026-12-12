"""ServiceClient against a real local HTTP server (stdlib), including error mapping."""

import asyncio
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from onboard_mcp.clients import ServiceClient
from onboard_mcp.context import Actor
from onboard_mcp.errors import BackendError, BackendUnavailable

SEEN: list[dict] = []
KEY = "k" * 32
UID = uuid.UUID("00000000-0000-0000-0000-00000000a1e0")


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        SEEN.append({"method": self.command, "path": self.path, "body": body,
                     "actor": self.headers.get("X-Actor-Uid"), "key": self.headers.get("X-Service-Token"),
                     "role": self.headers.get("X-Actor-Role")})
        if self.path.startswith("/ok"):
            self._send(200, {"hello": "world"})
        elif self.path.startswith("/invalid"):
            self._send(422, {"error": {"code": "validation_failed", "message": "Fix these.",
                                       "issues": [{"message": "bad"}]}})
        elif self.path.startswith("/fastapi"):
            self._send(422, {"detail": [{"loc": ["body", "reason"], "msg": "Field required"}]})
        else:
            self._send(404, {"error": {"code": "not_found", "message": "Rule 'x' does not exist"}})

    do_GET = do_POST = do_PUT = _handle

    def log_message(self, *a) -> None:
        pass


def serve():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def call(client, *a, **kw):
    return asyncio.run(client.request(*a, **kw))


def test_request_sends_params_body_and_identity() -> None:
    srv, url = serve()
    try:
        c = ServiceClient(url, 5, "rule service", KEY)
        out = call(c, "POST", "/ok", params={"a": 1, "skip": None}, body={"x": 1},
                   actor=Actor(UID))
        assert out == {"hello": "world"}
        seen = SEEN[-1]
        assert seen["path"] == "/ok?a=1" and seen["body"] == {"x": 1}
        # its own key and the person as a uid; a role is never sent
        assert (seen["actor"], seen["key"], seen["role"]) == (str(UID), KEY, None)
    finally:
        srv.shutdown()


def test_error_body_becomes_backend_error_with_issues() -> None:
    srv, url = serve()
    try:
        c = ServiceClient(url, 5, "rule service", KEY)
        for path, code in (("/invalid", "validation_failed"), ("/missing", "not_found")):
            try:
                call(c, "GET", path)
            except BackendError as e:
                assert e.code == code
            else:
                raise AssertionError("expected BackendError")
        try:
            call(c, "GET", "/invalid")
        except BackendError as e:
            assert e.status == 422 and e.issues == [{"message": "bad"}]
    finally:
        srv.shutdown()


def test_fastapi_validation_detail_is_readable() -> None:
    srv, url = serve()
    try:
        try:
            call(ServiceClient(url, 5, "rule service", KEY), "POST", "/fastapi", body={})
        except BackendError as e:
            assert "reason: Field required" in e.message
        else:
            raise AssertionError("expected BackendError")
    finally:
        srv.shutdown()


def test_unreachable_service_says_so() -> None:
    srv, url = serve()
    srv.shutdown()
    srv.server_close()
    try:
        call(ServiceClient(url, 1, "rule service", KEY), "GET", "/ok")
    except BackendUnavailable as e:
        assert "rule service is not reachable" in e.message
    else:
        raise AssertionError("expected BackendUnavailable")


def test_no_service_key_means_no_call_is_made() -> None:
    srv, url = serve()
    before = len(SEEN)
    try:
        try:
            call(ServiceClient(url, 5, "rule service"), "GET", "/ok")
        except BackendError as e:
            assert e.code == "service_key_unset"
        else:
            raise AssertionError("expected BackendError")
        assert len(SEEN) == before  # nothing reached the server
    finally:
        srv.shutdown()
