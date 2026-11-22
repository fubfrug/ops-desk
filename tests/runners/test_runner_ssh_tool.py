"""The runner's read-only SSH tool at the protocol boundary: host policy, arguments, redaction.

A scripted core sends `ToolCall` frames to a real runner session. The runner loads its policy
and held credentials from files, and a fake SSH client stands in for OpenSSH.
"""

from __future__ import annotations

from pathlib import Path

from scripted_core import call_runner

from runner.evidence_backends import EvidenceBackendError
from runner.ssh_backend import SshRequest
from runner.toolbox import Toolbox, load_toolbox
from runner_protocol.messages import Refusal, ToolCall, ToolError, ToolResult

ALLOWED_HOST = "web-1.floorwatch.test"
LOGIN_USER = "ops-desk-ro"
PRIVATE_KEY = (
    "-----BEGIN OPENSSH PRIVATE KEY-----\n"
    "c3NoLWtleS1ib2R5LTkxYzM=\n"
    "-----END OPENSSH PRIVATE KEY-----"
)

POLICY = f"""
allowed_tools = ["ssh"]

[credentials.ssh]
hosts = ["{ALLOWED_HOST}"]
"""

HELD_CREDENTIALS = f'''
[ssh]
endpoint = "{LOGIN_USER}"
private_key = """{PRIVATE_KEY}"""
'''


class FakeSsh:
    """Records each request and answers with fixed output, or fails if `failure` is set."""

    def __init__(self, output: str = "load average: 0.10", failure: str | None = None) -> None:
        self.output = output
        self.failure = failure
        self.requests: list[SshRequest] = []

    def run(self, request: SshRequest) -> str:
        self.requests.append(request)
        if self.failure is not None:
            raise EvidenceBackendError(self.failure)
        return self.output


def toolbox_from_files(tmp_path: Path, ssh: FakeSsh, policy: str = POLICY) -> Toolbox:
    (tmp_path / "policy.toml").write_text(policy)
    (tmp_path / "credentials.toml").write_text(HELD_CREDENTIALS)
    return load_toolbox(tmp_path / "policy.toml", tmp_path / "credentials.toml", ssh=ssh)


def ssh_call(**arguments: object) -> ToolCall:
    return ToolCall(tool="ssh", arguments=arguments, correlation_id="call-1")


def test_allowed_host_runs_the_command_through_the_forced_command_key(tmp_path: Path) -> None:
    ssh = FakeSsh(output=" 12:00:01 up 3 days, load average: 0.10")

    reply = call_runner(
        toolbox_from_files(tmp_path, ssh), ssh_call(host=ALLOWED_HOST, command="uptime")
    )

    assert reply == ToolResult(" 12:00:01 up 3 days, load average: 0.10", "call-1")
    [request] = ssh.requests
    assert (request.host, request.command) == (ALLOWED_HOST, "uptime")
    assert request.user == LOGIN_USER
    assert request.credential.secrets["private_key"] == PRIVATE_KEY


def test_host_missing_from_the_policy_is_refused_before_any_connection(tmp_path: Path) -> None:
    ssh = FakeSsh()

    reply = call_runner(
        toolbox_from_files(tmp_path, ssh), ssh_call(host="db-1.floorwatch.test", command="uptime")
    )

    assert isinstance(reply, Refusal)
    assert "may not reach host db-1.floorwatch.test" in reply.reason
    assert ssh.requests == []


def test_ssh_missing_from_allowed_tools_is_refused(tmp_path: Path) -> None:
    policy = f'allowed_tools = ["promql"]\n[credentials.ssh]\nhosts = ["{ALLOWED_HOST}"]\n'
    ssh = FakeSsh()

    reply = call_runner(
        toolbox_from_files(tmp_path, ssh, policy), ssh_call(host=ALLOWED_HOST, command="uptime")
    )

    assert isinstance(reply, Refusal)
    assert ssh.requests == []


def test_host_that_looks_like_an_ssh_option_is_rejected(tmp_path: Path) -> None:
    policy = 'allowed_tools = ["ssh"]\n[credentials.ssh]\nhosts = ["-oProxyCommand=id"]\n'
    ssh = FakeSsh()

    reply = call_runner(
        toolbox_from_files(tmp_path, ssh, policy),
        ssh_call(host="-oProxyCommand=id", command="uptime"),
    )

    assert isinstance(reply, ToolError)
    assert ssh.requests == []


def test_call_without_a_command_is_a_tool_error(tmp_path: Path) -> None:
    ssh = FakeSsh()

    reply = call_runner(toolbox_from_files(tmp_path, ssh), ssh_call(host=ALLOWED_HOST))

    assert isinstance(reply, ToolError)
    assert "command" in reply.reason
    assert ssh.requests == []


def test_held_private_key_in_the_output_is_redacted_and_marked(tmp_path: Path) -> None:
    ssh = FakeSsh(output=f"cat says:\n{PRIVATE_KEY}\ndone")

    reply = call_runner(
        toolbox_from_files(tmp_path, ssh), ssh_call(host=ALLOWED_HOST, command="cat key")
    )

    assert isinstance(reply, ToolResult)
    assert "c3NoLWtleS1ib2R5LTkxYzM" not in reply.output
    assert "cat says:\n[REDACTED:held-credential]\ndone" in reply.output


def test_ssh_failure_is_a_redacted_tool_error(tmp_path: Path) -> None:
    ssh = FakeSsh(failure=f"Permission denied using\n{PRIVATE_KEY}")

    reply = call_runner(
        toolbox_from_files(tmp_path, ssh), ssh_call(host=ALLOWED_HOST, command="uptime")
    )

    assert isinstance(reply, ToolError)
    assert "Permission denied" in reply.reason
    assert "c3NoLWtleS1ib2R5LTkxYzM" not in reply.reason
