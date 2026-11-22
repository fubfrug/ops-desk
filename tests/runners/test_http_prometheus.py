"""The real Prometheus backend against a local HTTP server: auth header, query, and errors."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from runner.evidence_backends import EvidenceBackendError, HttpPrometheus, PromqlRequest
from runner.held_credentials import HeldCredential


class PrometheusStub(BaseHTTPRequestHandler):
    """Answers 200 with the request it saw, or 400 when the query is `bad(`."""

    def do_GET(self) -> None:  # noqa: N802 (name set by BaseHTTPRequestHandler)
        status = 400 if "bad%28" in self.path else 200
        body = f"{self.path}|{self.headers.get('Authorization')}".encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return


@pytest.fixture
def prometheus_url() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), PrometheusStub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def request_for(url: str, query: str) -> PromqlRequest:
    credential = HeldCredential("prometheus", url, {"bearer_token": "tok-123"})
    return PromqlRequest(url, "/api/v1/query", {"query": query}, credential)


def test_query_sends_the_bearer_token_and_returns_the_body(prometheus_url: str) -> None:
    body = HttpPrometheus().query(request_for(prometheus_url, "up"))

    assert body == "/api/v1/query?query=up|Bearer tok-123"


def test_http_error_carries_the_prometheus_explanation(prometheus_url: str) -> None:
    with pytest.raises(EvidenceBackendError, match="HTTP 400: /api/v1/query"):
        HttpPrometheus().query(request_for(prometheus_url, "bad("))


def test_unreachable_server_is_a_backend_error() -> None:
    with pytest.raises(EvidenceBackendError, match="request failed"):
        HttpPrometheus().query(request_for("http://127.0.0.1:9", "up"))
