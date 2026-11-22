"""The real SSH client against a fake `ssh` program: command line, key file, and exit statuses."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from runner.evidence_backends import EvidenceBackendError
from runner.held_credentials import HeldCredential
from runner.ssh_backend import OpenSshClient, SshRequest

# The fake prints what it was given. The host name picks its exit status.
FAKE_SSH = f"""#!{sys.executable}
import json, os, stat, sys
arguments = sys.argv[1:]
key_file = arguments[arguments.index("-i") + 1]
host = arguments[arguments.index("--") + 1]
mode = stat.S_IMODE(os.stat(key_file).st_mode)
print(json.dumps({{"arguments": arguments, "key": open(key_file).read(), "mode": mode}}))
if host == "unreachable":
    print("ssh: connect to host unreachable port 22: refused", file=sys.stderr)
    sys.exit(255)
if host == "grep-no-match":
    print("nothing found", file=sys.stderr)
    sys.exit(1)
"""


@pytest.fixture
def client(tmp_path: Path) -> OpenSshClient:
    program = tmp_path / "ssh"
    program.write_text(FAKE_SSH)
    program.chmod(0o700)
    return OpenSshClient(program=str(program))


def request_for(host: str) -> SshRequest:
    secrets = {"private_key": "KEY-BODY", "known_hosts": "web-1 ssh-ed25519 AAAA"}
    return SshRequest(host, "uptime", "ops-desk-ro", HeldCredential("ssh", "ops-desk-ro", secrets))


def test_runs_ssh_with_the_held_key_strict_host_checking_and_the_command(
    client: OpenSshClient,
) -> None:
    seen = json.loads(client.run(request_for("web-1")))

    arguments = seen["arguments"]
    assert arguments[-3:] == ["--", "web-1", "uptime"]
    assert arguments[arguments.index("-l") + 1] == "ops-desk-ro"
    assert "StrictHostKeyChecking=yes" in arguments
    assert "BatchMode=yes" in arguments
    assert seen["key"] == "KEY-BODY\n"
    assert seen["mode"] == 0o600


def test_ssh_failure_is_a_backend_error(client: OpenSshClient) -> None:
    with pytest.raises(EvidenceBackendError, match="SSH to unreachable failed: ssh: connect"):
        client.run(request_for("unreachable"))


def test_command_failure_returns_the_output_with_its_exit_status(client: OpenSshClient) -> None:
    output = client.run(request_for("grep-no-match"))

    assert "[exit status 1]" in output
    assert "[stderr]\nnothing found" in output


def test_missing_program_is_a_backend_error(tmp_path: Path) -> None:
    client = OpenSshClient(program=str(tmp_path / "absent"))

    with pytest.raises(EvidenceBackendError, match="cannot run"):
        client.run(request_for("web-1"))
