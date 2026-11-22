"""The real Forgejo backend against a local HTTP server: URL, token header, and errors."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from runner.evidence_backends import EvidenceBackendError
from runner.forgejo_backend import ForgejoRequest, HttpForgejo
from runner.held_credentials import HeldCredential


class ForgejoStub(BaseHTTPRequestHandler):
    """Answers 200 with the request it saw, or 404 for a path containing `missing`."""

    def do_GET(self) -> None:  # noqa: N802 (name set by BaseHTTPRequestHandler)
        status = 404 if "missing" in self.path else 200
        body = f"{self.path}|{self.headers.get('Authorization')}".encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return


@pytest.fixture
def forgejo_url() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), ForgejoStub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def request_for(url: str, path: str, ref: str = "") -> ForgejoRequest:
    credential = HeldCredential("forgejo", url, {"token": "tok-456"})
    return ForgejoRequest(url, "floorwatch", "infra", path, ref, credential)


def test_contents_request_sends_the_token_and_the_ref(forgejo_url: str) -> None:
    body = HttpForgejo().contents(request_for(forgejo_url, "runbooks/high load.md", ref="main"))

    expected_path = "/api/v1/repos/floorwatch/infra/contents/runbooks/high%20load.md?ref=main"
    assert body == f"{expected_path}|token tok-456"


def test_http_error_is_a_backend_error(forgejo_url: str) -> None:
    with pytest.raises(EvidenceBackendError, match="HTTP 404"):
        HttpForgejo().contents(request_for(forgejo_url, "missing.md"))


def test_unreachable_server_is_a_backend_error() -> None:
    with pytest.raises(EvidenceBackendError, match="request failed"):
        HttpForgejo().contents(request_for("http://127.0.0.1:9", "a.md"))
