"""Read-only Forgejo: fetch one path of a repository through the contents API.

The runner only ever sends `GET` requests, and the held token should carry only the
`read:repository` scope, so the tool stays read-only twice over. `HttpForgejo` uses the
standard library, so the runner image needs no extra dependency.
"""

from __future__ import annotations

import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from runner.evidence_backends import EvidenceBackendError
from runner.held_credentials import HeldCredential

FORGEJO_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class ForgejoRequest:
    """Read `path` (a file or a directory) of `owner/repository` at `ref` on `endpoint`.

    An empty `path` means the repository root. An empty `ref` means the default branch.
    """

    endpoint: str
    owner: str
    repository: str
    path: str
    ref: str
    credential: HeldCredential


class ForgejoBackend(Protocol):
    def contents(self, request: ForgejoRequest) -> str:
        """Return the contents API's JSON body. Raises: EvidenceBackendError: it failed."""
        ...


class HttpForgejo:
    """Calls `GET /api/v1/repos/{owner}/{repo}/contents/{path}` with the held token."""

    def contents(self, request: ForgejoRequest) -> str:
        http_request = urllib.request.Request(contents_url(request), headers=auth_headers(request))
        try:
            with urllib.request.urlopen(http_request, timeout=FORGEJO_TIMEOUT_SECONDS) as reply:
                return reply.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as error:
            with error:
                body = error.read().decode("utf-8", errors="replace")
            raise EvidenceBackendError(f"Forgejo answered HTTP {error.code}: {body}") from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise EvidenceBackendError(f"Forgejo request failed: {error}") from error


def contents_url(request: ForgejoRequest) -> str:
    owner = urllib.parse.quote(request.owner, safe="")
    repository = urllib.parse.quote(request.repository, safe="")
    path = urllib.parse.quote(request.path)
    url = f"{request.endpoint.rstrip('/')}/api/v1/repos/{owner}/{repository}/contents/{path}"
    if request.ref:
        url += "?" + urllib.parse.urlencode({"ref": request.ref})
    return url


def auth_headers(request: ForgejoRequest) -> dict[str, str]:
    token = request.credential.secrets.get("token")
    return {"Authorization": f"token {token}"} if token else {}
