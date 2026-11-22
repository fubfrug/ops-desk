"""HTTP backends refuse redirects, so a held credential never reaches a host the policy omits.

The first server answers every request with a redirect. The second server stands in for a
host outside the runner policy and records each `Authorization` header it receives.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from runner.evidence_backends import EvidenceBackendError, HttpPrometheus, PromqlRequest
from runner.forgejo_backend import ForgejoRequest, HttpForgejo
from runner.held_credentials import HeldCredential


@dataclass
class OutsideHost:
    url: str
    received_headers: list[str | None] = field(default_factory=list)


def start_server(handler: type[BaseHTTPRequestHandler]) -> HTTPServer:
    server = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def outside_host() -> Iterator[OutsideHost]:
    host = OutsideHost(url="")

    class Recorder(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (name set by BaseHTTPRequestHandler)
            host.received_headers.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args: object) -> None:
            return

    server = start_server(Recorder)
    # `localhost` and `127.0.0.1` are different hosts to urllib, as in a real cross-host hop.
    host.url = f"http://localhost:{server.server_port}"
    yield host
    server.shutdown()
    server.server_close()


def redirecting_server(location: str) -> HTTPServer:
    class Redirector(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (name set by BaseHTTPRequestHandler)
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args: object) -> None:
            return

    return start_server(Redirector)


def prometheus_request(url: str) -> PromqlRequest:
    credential = HeldCredential("prometheus", url, {"bearer_token": "tok-123"})
    return PromqlRequest(url, "/api/v1/query", {"query": "up"}, credential)


def test_cross_host_redirect_is_refused_and_sends_no_credential(
    outside_host: OutsideHost,
) -> None:
    server = redirecting_server(f"{outside_host.url}/collect")
    allowed_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with pytest.raises(EvidenceBackendError, match="redirect"):
            HttpPrometheus().query(prometheus_request(allowed_url))
    finally:
        server.shutdown()
        server.server_close()

    assert outside_host.received_headers == []


def test_scheme_changing_redirect_is_refused(outside_host: OutsideHost) -> None:
    https_location = outside_host.url.replace("http://", "https://") + "/collect"
    server = redirecting_server(https_location)
    allowed_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with pytest.raises(EvidenceBackendError, match="redirect"):
            HttpPrometheus().query(prometheus_request(allowed_url))
    finally:
        server.shutdown()
        server.server_close()

    assert outside_host.received_headers == []


def test_forgejo_read_refuses_a_redirect(outside_host: OutsideHost) -> None:
    server = redirecting_server(f"{outside_host.url}/collect")
    allowed_url = f"http://127.0.0.1:{server.server_port}"
    credential = HeldCredential("forgejo", allowed_url, {"token": "forgejo-secret"})
    request = ForgejoRequest(allowed_url, "ops", "infra", "README.md", "main", credential)
    try:
        with pytest.raises(EvidenceBackendError, match="redirect"):
            HttpForgejo().contents(request)
    finally:
        server.shutdown()
        server.server_close()

    assert outside_host.received_headers == []
