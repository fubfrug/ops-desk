"""Read-only Forgejo: fetch one path of a repository, or one pull request's state.

The runner only ever sends `GET` requests, and the held token should carry only the
`read:repository` scope, so the tool stays read-only twice over. `HttpForgejo` uses the
standard library, so the runner image needs no extra dependency.
"""

from __future__ import annotations

import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from runner.evidence_backends import send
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


@dataclass(frozen=True)
class PullRequestStateRequest:
    """Read pull request `number` of `owner/repository` on `endpoint`."""

    endpoint: str
    owner: str
    repository: str
    number: int
    credential: HeldCredential


class ForgejoBackend(Protocol):
    def contents(self, request: ForgejoRequest) -> str:
        """Return the contents API's JSON body. Raises: EvidenceBackendError: it failed."""
        ...

    def pull_request(self, request: PullRequestStateRequest) -> str:
        """Return the pull request API's JSON body. Raises: EvidenceBackendError: it failed."""
        ...


class HttpForgejo:
    """Sends `GET` requests to the Forgejo API with the held token, and nothing else."""

    def contents(self, request: ForgejoRequest) -> str:
        return get_json_text(contents_url(request), request.credential)

    def pull_request(self, request: PullRequestStateRequest) -> str:
        return get_json_text(pull_request_url(request), request.credential)


def get_json_text(url: str, credential: HeldCredential) -> str:
    """Raises: EvidenceBackendError: the request failed or Forgejo answered an error."""
    http_request = urllib.request.Request(url, headers=auth_headers(credential))
    return send(http_request, "Forgejo", FORGEJO_TIMEOUT_SECONDS)


def repository_api_url(endpoint: str, owner: str, repository: str) -> str:
    """The API base for one repository. Owner and name are quoted so neither can add a path."""
    owner = urllib.parse.quote(owner, safe="")
    repository = urllib.parse.quote(repository, safe="")
    return f"{endpoint.rstrip('/')}/api/v1/repos/{owner}/{repository}"


def contents_url(request: ForgejoRequest) -> str:
    base = repository_api_url(request.endpoint, request.owner, request.repository)
    url = f"{base}/contents/{urllib.parse.quote(request.path)}"
    if request.ref:
        url += "?" + urllib.parse.urlencode({"ref": request.ref})
    return url


def pull_request_url(request: PullRequestStateRequest) -> str:
    base = repository_api_url(request.endpoint, request.owner, request.repository)
    return f"{base}/pulls/{request.number}"


def auth_headers(credential: HeldCredential) -> dict[str, str]:
    """The Forgejo `Authorization` header for the held token, or no header without one."""
    token = credential.secrets.get("token")
    return {"Authorization": f"token {token}"} if token else {}
