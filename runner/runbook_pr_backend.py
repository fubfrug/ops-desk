"""Open a draft runbook pull request: a signed commit on a new branch, then the Forgejo PR.

This is the runner's only write to Forgejo, and it can do one thing: add a new file on a new
branch and open a pull request for it (ADR 0004, ADR 0020). It never pushes to an existing
branch and never changes an existing file. The commit is signed with the deployment's agent
signing key, an SSH key that only the runner holds.

The held credential is the `[forgejo_pr]` table: `endpoint` is the Forgejo base URL, `token`
may push branches and open pull requests, `signing_key` is the SSH private key text, and
`author_email` is the commit author's address.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from runner.evidence_backends import EvidenceBackendError
from runner.held_credentials import HeldCredential

GIT_TIMEOUT_SECONDS = 60
FORGEJO_TIMEOUT_SECONDS = 30
COMMIT_AUTHOR_NAME = "ops-desk agent"
BRANCH_PREFIX = "ops-desk/runbook-"


@dataclass(frozen=True)
class RunbookDraft:
    """A new runbook file at `path` in `owner/repository`, and the PR that proposes it."""

    endpoint: str
    owner: str
    repository: str
    path: str
    content: str
    title: str
    description: str
    credential: HeldCredential


@dataclass(frozen=True)
class OpenedPullRequest:
    number: int
    url: str
    branch: str
    base: str


class RunbookPullRequests(Protocol):
    def open_pull_request(self, draft: RunbookDraft) -> OpenedPullRequest:
        """Raises: EvidenceBackendError: the branch or the pull request could not be made."""
        ...


class GitRunbookPullRequests:
    """Commits with the system `git` binary, then opens the PR through the Forgejo API."""

    def open_pull_request(self, draft: RunbookDraft) -> OpenedPullRequest:
        branch = f"{BRANCH_PREFIX}{Path(draft.path).stem}-{secrets.token_hex(3)}"
        with tempfile.TemporaryDirectory(prefix="ops-desk-runbook-") as scratch:
            base = publish_signed_branch(draft, Path(scratch), branch)
        number, url = create_pull_request(draft, branch, base)
        return OpenedPullRequest(number=number, url=url, branch=branch, base=base)


def publish_signed_branch(draft: RunbookDraft, workspace: Path, branch: str) -> str:
    """Push a signed commit that adds the runbook on `branch`. Return the base branch name.

    Raises:
        EvidenceBackendError: git failed, or the file already exists on the base branch.
    """
    environment = git_environment(workspace, draft.credential)
    clone = workspace / "clone"
    run_git(environment, workspace, "clone", "--depth", "1", clone_url(draft), str(clone))
    base = run_git(environment, clone, "symbolic-ref", "--short", "HEAD").strip()
    target = clone / draft.path
    if target.exists():
        raise EvidenceBackendError(f"{draft.path} already exists on {base}; edit it by hand")
    run_git(environment, clone, "checkout", "-b", branch)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(draft.content)
    run_git(environment, clone, "add", "--", draft.path)
    signing = signing_options(workspace, draft.credential)
    run_git(environment, clone, *signing, "commit", "--message", draft.title)
    run_git(environment, clone, "push", "origin", f"HEAD:refs/heads/{branch}")
    return base


def git_environment(workspace: Path, credential: HeldCredential) -> dict[str, str]:
    """The environment for each git call. The token goes here, never onto the command line."""
    environment = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(workspace),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    token = credential.secrets.get("token")
    if token:
        environment |= {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: token {token}",
        }
    return environment


def signing_options(workspace: Path, credential: HeldCredential) -> list[str]:
    """`git -c` options that sign the commit with the held SSH key, written to a private file."""
    key_text = credential.secrets.get("signing_key")
    author_email = credential.secrets.get("author_email")
    if not key_text or not author_email:
        raise EvidenceBackendError("[forgejo_pr] needs signing_key and author_email")
    key_file = workspace / "signing_key"
    key_file.touch(mode=0o600)
    key_file.write_text(key_text.rstrip("\n") + "\n")
    settings = {
        "user.name": COMMIT_AUTHOR_NAME,
        "user.email": author_email,
        "gpg.format": "ssh",
        "user.signingkey": str(key_file),
        "commit.gpgsign": "true",
    }
    return [option for key, value in settings.items() for option in ("-c", f"{key}={value}")]


def run_git(environment: dict[str, str], directory: Path, *arguments: str) -> str:
    """Raises: EvidenceBackendError: git is missing, failed, or took too long."""
    try:
        finished = subprocess.run(
            ["git", *arguments],
            cwd=directory,
            env=environment,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=True,
        )
    except subprocess.CalledProcessError as error:
        raise EvidenceBackendError(f"git {arguments[0]} failed: {error.stderr.strip()}") from None
    except (subprocess.TimeoutExpired, OSError) as error:
        raise EvidenceBackendError(f"git {arguments[0]} failed: {error}") from None
    return finished.stdout


def clone_url(draft: RunbookDraft) -> str:
    return f"{draft.endpoint.rstrip('/')}/{draft.owner}/{draft.repository}.git"


def create_pull_request(draft: RunbookDraft, branch: str, base: str) -> tuple[int, str]:
    """`POST /api/v1/repos/{owner}/{repo}/pulls`. Return the PR number and its web URL.

    Raises:
        EvidenceBackendError: Forgejo refused the request or answered unexpected JSON.
    """
    body = {"head": branch, "base": base, "title": draft.title, "body": draft.description}
    http_request = urllib.request.Request(
        pulls_url(draft),
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"token {draft.credential.secrets.get('token', '')}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    created = send_json(http_request)
    number, url = created.get("number"), created.get("html_url")
    if not isinstance(number, int) or not isinstance(url, str):
        raise EvidenceBackendError("Forgejo answered the new pull request without number or URL")
    return number, url


def pulls_url(draft: RunbookDraft) -> str:
    owner = urllib.parse.quote(draft.owner, safe="")
    repository = urllib.parse.quote(draft.repository, safe="")
    return f"{draft.endpoint.rstrip('/')}/api/v1/repos/{owner}/{repository}/pulls"


def send_json(http_request: urllib.request.Request) -> dict[str, object]:
    try:
        with urllib.request.urlopen(http_request, timeout=FORGEJO_TIMEOUT_SECONDS) as reply:
            answer = json.loads(reply.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as error:
        with error:
            body = error.read().decode("utf-8", errors="replace")
        raise EvidenceBackendError(f"Forgejo answered HTTP {error.code}: {body}") from error
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
        raise EvidenceBackendError(f"Forgejo request failed: {error}") from error
    if not isinstance(answer, dict):
        raise EvidenceBackendError("Forgejo answered with unexpected JSON")
    return answer
