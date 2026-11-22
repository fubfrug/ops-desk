"""The runbook PR tools: `open_runbook_pr` (the one write) and `forgejo_pr_state` (a read).

`open_runbook_pr` arguments, all strings:

- `repository` (required): `owner/name`. The policy lists the repositories it may write to.
- `path` (required): the new runbook's path, a relative `.md` path such as `runbooks/x.md`.
- `title` (required): the commit message and the PR title.
- `content` (required): the runbook text, in Markdown.
- `description`: the PR body. Default: empty.

It answers with JSON: the PR number and URL, the branch, the base branch, and the runbook's
web link on each (`draft_url` on the PR branch, `main_url` on the base branch).

`forgejo_pr_state` takes `repository` and `number` (an integer) and answers with
`{"state": "open" | "closed", "merged": bool}`. It reads with the read-only `[forgejo]`
credential; only `open_runbook_pr` uses the `[forgejo_pr]` credential.
"""

from __future__ import annotations

import json
import re

from runner.evidence_backends import EvidenceBackendError
from runner.forgejo_backend import PullRequestStateRequest
from runner.forgejo_tool import split_repository
from runner.held_credentials import HeldCredential
from runner.runbook_pr_backend import OpenedPullRequest, RunbookDraft
from runner.tool_arguments import (
    ToolArgumentError,
    check_all_strings,
    check_argument_names,
    required_string,
)

OPEN_RUNBOOK_PR_TOOL = "open_runbook_pr"
RUNBOOK_PR_CREDENTIAL = "forgejo_pr"
PR_STATE_TOOL = "forgejo_pr_state"
OPEN_ARGUMENTS = frozenset({"repository", "path", "title", "content", "description"})
STATE_ARGUMENTS = frozenset({"repository", "number"})
RUNBOOK_PATH_PATTERN = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_./-]*\.md")


def runbook_draft(arguments: dict[str, object], credential: HeldCredential) -> RunbookDraft:
    """Raises: ToolArgumentError: the arguments do not describe one new Markdown runbook."""
    check_argument_names(OPEN_RUNBOOK_PR_TOOL, arguments, OPEN_ARGUMENTS)
    values = {
        name: required_string(OPEN_RUNBOOK_PR_TOOL, arguments, name)
        for name in ("repository", "path", "title", "content")
    }
    check_all_strings(OPEN_RUNBOOK_PR_TOOL, arguments)
    owner, name = split_repository(values["repository"])
    return RunbookDraft(
        endpoint=credential.endpoint,
        owner=owner,
        repository=name,
        path=checked_runbook_path(values["path"]),
        content=values["content"],
        title=values["title"],
        description=str(arguments.get("description", "")),
        credential=credential,
    )


def checked_runbook_path(path: str) -> str:
    """Raises: ToolArgumentError: `path` leaves the repository or is not a Markdown file."""
    parts = path.split("/")
    if not RUNBOOK_PATH_PATTERN.fullmatch(path) or ".." in parts or "" in parts:
        raise ToolArgumentError(f"path {path!r} must be a relative .md path inside the repository")
    return path


def opened_pull_request_text(draft: RunbookDraft, opened: OpenedPullRequest) -> str:
    web_root = f"{draft.endpoint.rstrip('/')}/{draft.owner}/{draft.repository}/src/branch"
    answer = {
        "repository": f"{draft.owner}/{draft.repository}",
        "path": draft.path,
        "number": opened.number,
        "pull_request_url": opened.url,
        "branch": opened.branch,
        "base": opened.base,
        "draft_url": f"{web_root}/{opened.branch}/{draft.path}",
        "main_url": f"{web_root}/{opened.base}/{draft.path}",
    }
    return json.dumps(answer)


def pull_request_state_request(
    arguments: dict[str, object], credential: HeldCredential
) -> PullRequestStateRequest:
    """Raises: ToolArgumentError: the arguments do not name one pull request."""
    check_argument_names(PR_STATE_TOOL, arguments, STATE_ARGUMENTS)
    owner, name = split_repository(required_string(PR_STATE_TOOL, arguments, "repository"))
    number = arguments.get("number")
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        raise ToolArgumentError(f"{PR_STATE_TOOL} needs a positive integer argument 'number'")
    return PullRequestStateRequest(credential.endpoint, owner, name, number, credential)


def pull_request_state_text(body: str) -> str:
    """Keep only the state and the merged flag of the pull request API's JSON.

    Raises:
        EvidenceBackendError: the body is not a pull request.
    """
    try:
        pull_request = json.loads(body)
    except json.JSONDecodeError as error:
        raise EvidenceBackendError("Forgejo answered with something other than JSON") from error
    if not isinstance(pull_request, dict) or pull_request.get("state") not in ("open", "closed"):
        raise EvidenceBackendError("Forgejo answered with something other than a pull request")
    return json.dumps({"state": pull_request["state"], "merged": bool(pull_request.get("merged"))})
