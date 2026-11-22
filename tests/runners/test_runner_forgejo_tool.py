"""The runner's Forgejo read tool at the protocol boundary: files, listings, policy, redaction.

A scripted core sends `ToolCall` frames to a real runner session. A fake Forgejo answers with
the JSON the Forgejo contents API returns.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

from scripted_core import call_runner

from runner.evidence_backends import EvidenceBackendError
from runner.forgejo_backend import ForgejoRequest
from runner.toolbox import Toolbox, load_toolbox
from runner_protocol.messages import Refusal, ToolCall, ToolError, ToolResult

FORGEJO_URL = "https://git.floorwatch.test"
FORGEJO_TOKEN = "forgejo-read-token-77ab31"
RUNBOOK = "# HighLoad\n\n1. Check `uptime` on the host.\n"

POLICY = f"""
allowed_tools = ["forgejo_read"]

[credentials.forgejo]
endpoints = ["{FORGEJO_URL}"]
"""

HELD_CREDENTIALS = f"""
[forgejo]
endpoint = "{FORGEJO_URL}"
token = "{FORGEJO_TOKEN}"
"""


def file_body(text: str, path: str = "runbooks/high-load.md") -> str:
    encoded = base64.b64encode(text.encode()).decode()
    return json.dumps({"type": "file", "path": path, "encoding": "base64", "content": encoded})


class FakeForgejo:
    """Records each request and answers with a fixed body, or fails if `failure` is set."""

    def __init__(self, body: str = file_body(RUNBOOK), failure: str | None = None) -> None:
        self.body = body
        self.failure = failure
        self.requests: list[ForgejoRequest] = []

    def contents(self, request: ForgejoRequest) -> str:
        self.requests.append(request)
        if self.failure is not None:
            raise EvidenceBackendError(self.failure)
        return self.body


def toolbox_from_files(tmp_path: Path, forgejo: FakeForgejo, policy: str = POLICY) -> Toolbox:
    (tmp_path / "policy.toml").write_text(policy)
    (tmp_path / "credentials.toml").write_text(HELD_CREDENTIALS)
    return load_toolbox(tmp_path / "policy.toml", tmp_path / "credentials.toml", forgejo=forgejo)


def forgejo_call(**arguments: object) -> ToolCall:
    return ToolCall(tool="forgejo_read", arguments=arguments, correlation_id="call-1")


def test_reading_a_file_returns_its_decoded_text(tmp_path: Path) -> None:
    forgejo = FakeForgejo()
    call = forgejo_call(repository="floorwatch/infra", path="runbooks/high-load.md", ref="main")

    reply = call_runner(toolbox_from_files(tmp_path, forgejo), call)

    assert reply == ToolResult(RUNBOOK, "call-1")
    [request] = forgejo.requests
    assert (request.owner, request.repository) == ("floorwatch", "infra")
    assert (request.path, request.ref) == ("runbooks/high-load.md", "main")
    assert request.endpoint == FORGEJO_URL


def test_reading_a_directory_lists_its_entries(tmp_path: Path) -> None:
    listing = [
        {"type": "file", "path": "runbooks/high-load.md"},
        {"type": "dir", "path": "runbooks/disk"},
        {"type": "symlink", "path": "runbooks/latest.md", "target": "high-load.md"},
    ]
    forgejo = FakeForgejo(body=json.dumps(listing))

    reply = call_runner(
        toolbox_from_files(tmp_path, forgejo),
        forgejo_call(repository="floorwatch/infra", path="runbooks"),
    )

    assert isinstance(reply, ToolResult)
    assert reply.output == (
        "file\trunbooks/high-load.md\ndir\trunbooks/disk\n"
        "symlink\trunbooks/latest.md -> high-load.md"
    )
    [request] = forgejo.requests
    assert request.ref == ""


def test_forgejo_endpoint_missing_from_the_policy_is_refused(tmp_path: Path) -> None:
    policy = 'allowed_tools = ["forgejo_read"]\n'
    forgejo = FakeForgejo()

    reply = call_runner(
        toolbox_from_files(tmp_path, forgejo, policy), forgejo_call(repository="floorwatch/infra")
    )

    assert isinstance(reply, Refusal)
    assert f"may not reach {FORGEJO_URL}" in reply.reason
    assert forgejo.requests == []


def test_secrets_inside_a_file_are_redacted_after_decoding(tmp_path: Path) -> None:
    forgejo = FakeForgejo(body=file_body(f"token: {FORGEJO_TOKEN}\naws AKIAIOSFODNN7EXAMPLE\n"))

    reply = call_runner(
        toolbox_from_files(tmp_path, forgejo),
        forgejo_call(repository="floorwatch/infra", path="vars.yml"),
    )

    assert isinstance(reply, ToolResult)
    assert FORGEJO_TOKEN not in reply.output
    assert "AKIAIOSFODNN7EXAMPLE" not in reply.output
    assert "[REDACTED:held-credential]" in reply.output
    assert "aws [REDACTED:aws-access-key]" in reply.output


def test_path_that_climbs_out_of_the_repository_is_a_tool_error(tmp_path: Path) -> None:
    forgejo = FakeForgejo()

    reply = call_runner(
        toolbox_from_files(tmp_path, forgejo),
        forgejo_call(repository="floorwatch/infra", path="../../admin"),
    )

    assert isinstance(reply, ToolError)
    assert forgejo.requests == []


def test_repository_not_in_owner_name_form_is_a_tool_error(tmp_path: Path) -> None:
    forgejo = FakeForgejo()

    reply = call_runner(toolbox_from_files(tmp_path, forgejo), forgejo_call(repository="infra"))

    assert isinstance(reply, ToolError)
    assert "owner/name" in reply.reason
    assert forgejo.requests == []


def test_forgejo_failure_is_a_redacted_tool_error(tmp_path: Path) -> None:
    forgejo = FakeForgejo(failure=f"HTTP 401 for token {FORGEJO_TOKEN}")

    reply = call_runner(
        toolbox_from_files(tmp_path, forgejo), forgejo_call(repository="floorwatch/infra")
    )

    assert isinstance(reply, ToolError)
    assert FORGEJO_TOKEN not in reply.reason
    assert "[REDACTED:held-credential]" in reply.reason
