"""The systems the runner's evidence tools read from, behind small interfaces tests can fake.

Prometheus lives here. SSH and Forgejo live in `runner.ssh_backend` and
`runner.forgejo_backend`. `HttpPrometheus` talks to a real server with the standard
library, so the runner image needs no extra dependency.
"""

from __future__ import annotations

import base64
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from runner.held_credentials import HeldCredential

PROMETHEUS_TIMEOUT_SECONDS = 30


class EvidenceBackendError(Exception):
    """The backend failed. The message may hold secrets; the toolbox redacts it."""


@dataclass(frozen=True)
class PromqlRequest:
    """One Prometheus HTTP API request: `endpoint` + `path`, with query parameters."""

    endpoint: str
    path: str
    parameters: dict[str, str]
    credential: HeldCredential


class PrometheusBackend(Protocol):
    def query(self, request: PromqlRequest) -> str:
        """Return the response body. Raises: EvidenceBackendError: the request failed."""
        ...


class HttpPrometheus:
    """Calls the Prometheus HTTP API with the credential's bearer token or basic auth."""

    def query(self, request: PromqlRequest) -> str:
        url = f"{request.endpoint.rstrip('/')}{request.path}?"
        url += urllib.parse.urlencode(request.parameters)
        http_request = urllib.request.Request(url, headers=auth_headers(request.credential))
        return send(http_request, "Prometheus", PROMETHEUS_TIMEOUT_SECONDS)


def send(http_request: urllib.request.Request, service: str, timeout: float) -> str:
    """Send one HTTP request and return the body as text.

    An error answer keeps its body in the message, because Prometheus and Forgejo explain a
    bad request there and the agent needs that text. The toolbox redacts the message.

    Raises:
        EvidenceBackendError: the request failed or `service` answered an HTTP error.
    """
    try:
        with urllib.request.urlopen(http_request, timeout=timeout) as reply:
            return reply.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        with error:
            body = error.read().decode("utf-8", errors="replace")
        raise EvidenceBackendError(f"{service} answered HTTP {error.code}: {body}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise EvidenceBackendError(f"{service} request failed: {error}") from error


def auth_headers(credential: HeldCredential) -> dict[str, str]:
    """Bearer token if the credential has one, else basic auth if it has a username."""
    token = credential.secrets.get("bearer_token")
    if token:
        return {"Authorization": f"Bearer {token}"}
    username = credential.secrets.get("username")
    if username:
        password = credential.secrets.get("password", "")
        pair = base64.b64encode(f"{username}:{password}".encode()).decode()
        return {"Authorization": f"Basic {pair}"}
    return {}
