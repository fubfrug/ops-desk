"""The runner's runbook PR tools at the protocol boundary: open a draft PR, report its state.

A scripted core sends `ToolCall` frames to a real runner session. A fake pull request
backend stands in for git and the Forgejo API, and a fake Forgejo answers PR state reads.
"""

from __future__ import annotations

import json
from pathlib import Path

from scripted_core import call_runner

from runner.evidence_backends import EvidenceBackendError
from runner.forgejo_backend import ForgejoRequest, PullRequestStateRequest
from runner.runbook_pr_backend import OpenedPullRequest, RunbookDraft
from runner.toolbox import Toolbox, load_toolbox
from runner_protocol.messages import Refusal, ToolCall, ToolError, ToolResult

FORGEJO_URL = "https://git.floorwatch.test"
PR_TOKEN = "forgejo-pr-token-5c19e2d7"
SIGNING_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nagent-signing-key-81f3\n-----END-----"
READ_TOKEN = "forgejo-read-token-77ab31"

POLICY = f"""
allowed_tools = ["open_runbook_pr", "forgejo_pr_state"]

[credentials.forgejo_pr]
endpoints = ["{FORGEJO_URL}"]
repositories = ["floorwatch/infra"]

[credentials.forgejo]
endpoints = ["{FORGEJO_URL}"]
"""

HELD_CREDENTIALS = f"""
[forgejo_pr]
endpoint = "{FORGEJO_URL}"
token = "{PR_TOKEN}"
signing_key = '''{SIGNING_KEY}'''
author_email = "agent-7f2c@floorwatch.test"

[forgejo]
endpoint = "{FORGEJO_URL}"
token = "{READ_TOKEN}"
"""

RUNBOOK = "# HighLoad\n\n1. Check `uptime` on the host.\n"


class FakePullRequests:
    """Records each draft and answers as Forgejo would for PR number 42."""

    def __init__(self, failure: str | None = None) -> None:
        self.failure = failure
        self.drafts: list[RunbookDraft] = []

    def open_pull_request(self, draft: RunbookDraft) -> OpenedPullRequest:
        self.drafts.append(draft)
        if self.failure is not None:
            raise EvidenceBackendError(self.failure)
        url = f"{FORGEJO_URL}/{draft.owner}/{draft.repository}/pulls/42"
        return OpenedPullRequest(number=42, url=url, branch="ops-desk/runbook-1", base="main")


class FakeForgejo:
    """Answers a PR read with a fixed Forgejo pull request body."""

    def __init__(self, state: str = "closed", merged: bool = True) -> None:
        self.body = json.dumps({"number": 42, "state": state, "merged": merged, "title": "x"})
        self.requests: list[PullRequestStateRequest] = []

    def contents(self, request: ForgejoRequest) -> str:
        raise AssertionError("the PR tools never read contents")

    def pull_request(self, request: PullRequestStateRequest) -> str:
        self.requests.append(request)
        return self.body


def toolbox_from_files(
    tmp_path: Path,
    pull_requests: FakePullRequests | None = None,
    forgejo: FakeForgejo | None = None,
    policy: str = POLICY,
) -> Toolbox:
    (tmp_path / "policy.toml").write_text(policy)
    (tmp_path / "credentials.toml").write_text(HELD_CREDENTIALS)
    return load_toolbox(
        tmp_path / "policy.toml",
        tmp_path / "credentials.toml",
        forgejo=forgejo or FakeForgejo(),
        pull_requests=pull_requests or FakePullRequests(),
    )


def open_pr_call(**overrides: object) -> ToolCall:
    arguments: dict[str, object] = {
        "repository": "floorwatch/infra",
        "path": "runbooks/high-load.md",
        "title": "Runbook for HighLoad",
        "content": RUNBOOK,
    }
    return ToolCall("open_runbook_pr", arguments | overrides, correlation_id="call-1")


def test_opening_a_runbook_pr_returns_the_draft_and_main_links(tmp_path: Path) -> None:
    pull_requests = FakePullRequests()

    reply = call_runner(toolbox_from_files(tmp_path, pull_requests), open_pr_call())

    assert isinstance(reply, ToolResult)
    assert json.loads(reply.output) == {
        "repository": "floorwatch/infra",
        "path": "runbooks/high-load.md",
        "number": 42,
        "pull_request_url": f"{FORGEJO_URL}/floorwatch/infra/pulls/42",
        "branch": "ops-desk/runbook-1",
        "base": "main",
        "draft_url": f"{FORGEJO_URL}/floorwatch/infra/src/branch/ops-desk/runbook-1/runbooks/high-load.md",
        "main_url": f"{FORGEJO_URL}/floorwatch/infra/src/branch/main/runbooks/high-load.md",
    }
    [draft] = pull_requests.drafts
    assert (draft.owner, draft.repository, draft.path) == (
        "floorwatch",
        "infra",
        "runbooks/high-load.md",
    )
    assert draft.content == RUNBOOK
    assert draft.credential.name == "forgejo_pr"
    assert draft.credential.secrets["signing_key"] == SIGNING_KEY


def test_the_policy_refuses_the_pr_tool_when_it_is_not_allowed(tmp_path: Path) -> None:
    pull_requests = FakePullRequests()
    read_only_policy = POLICY.replace('"open_runbook_pr", ', "")

    reply = call_runner(
        toolbox_from_files(tmp_path, pull_requests, policy=read_only_policy), open_pr_call()
    )

    assert isinstance(reply, Refusal)
    assert "open_runbook_pr" in reply.reason
    assert pull_requests.drafts == []


def test_the_policy_refuses_a_repository_it_does_not_list(tmp_path: Path) -> None:
    pull_requests = FakePullRequests()

    reply = call_runner(
        toolbox_from_files(tmp_path, pull_requests), open_pr_call(repository="floorwatch/app")
    )

    assert isinstance(reply, Refusal)
    assert "floorwatch/app" in reply.reason
    assert pull_requests.drafts == []


def test_the_pr_tool_only_adds_markdown_files_inside_the_repository(tmp_path: Path) -> None:
    pull_requests = FakePullRequests()
    toolbox = toolbox_from_files(tmp_path, pull_requests)

    escaping = call_runner(toolbox, open_pr_call(path="../etc/passwd.md"))
    not_markdown = call_runner(toolbox, open_pr_call(path="ansible/site.yml"))

    assert isinstance(escaping, ToolError)
    assert isinstance(not_markdown, ToolError)
    assert pull_requests.drafts == []


def test_a_backend_failure_is_a_tool_error_with_the_secrets_redacted(tmp_path: Path) -> None:
    pull_requests = FakePullRequests(failure=f"push refused for token {PR_TOKEN}")

    reply = call_runner(toolbox_from_files(tmp_path, pull_requests), open_pr_call())

    assert isinstance(reply, ToolError)
    assert PR_TOKEN not in reply.reason
    assert "[REDACTED:" in reply.reason


def test_pr_state_reports_whether_the_pr_merged(tmp_path: Path) -> None:
    forgejo = FakeForgejo(state="closed", merged=True)
    call = ToolCall("forgejo_pr_state", {"repository": "floorwatch/infra", "number": 42}, "call-2")

    reply = call_runner(toolbox_from_files(tmp_path, forgejo=forgejo), call)

    assert isinstance(reply, ToolResult)
    assert json.loads(reply.output) == {"state": "closed", "merged": True}
    [request] = forgejo.requests
    assert (request.owner, request.repository, request.number) == ("floorwatch", "infra", 42)
    assert request.credential.name == "forgejo"
