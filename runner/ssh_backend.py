"""Read-only SSH: run one command on one host through a `ForceCommand` key.

The key's public half sits on each host behind a `ForceCommand`. The host ignores the command
the client asks for and runs its own forced command instead, which sees the request in
`SSH_ORIGINAL_COMMAND` and answers only the read-only commands it allows. So the runner cannot
change a host even if the core asks it to: read-only is enforced on the host, and the runner's
policy limits which hosts the key may reach.

`OpenSshClient` calls the system `ssh` binary. The private key and the known host keys come
from the held credential and are written to a private temporary directory for each call.
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from runner.evidence_backends import EvidenceBackendError
from runner.held_credentials import HeldCredential

SSH_TIMEOUT_SECONDS = 30
SSH_CONNECT_TIMEOUT_SECONDS = 10
# OpenSSH exits with 255 when SSH itself fails. Any other status comes from the host's command.
SSH_FAILURE_STATUS = 255


@dataclass(frozen=True)
class SshRequest:
    """Run `command` on `host` as `user`, with the key in `credential`."""

    host: str
    command: str
    user: str
    credential: HeldCredential


class SshBackend(Protocol):
    def run(self, request: SshRequest) -> str:
        """Return the command's output. Raises: EvidenceBackendError: SSH failed."""
        ...


@dataclass(frozen=True)
class OpenSshClient:
    """Runs the system `ssh` binary with strict host key checking and no agent or config."""

    program: str = "ssh"

    def run(self, request: SshRequest) -> str:
        with tempfile.TemporaryDirectory(prefix="ops-desk-ssh-") as directory:
            arguments = ssh_arguments(self.program, request, Path(directory))
            try:
                finished = subprocess.run(
                    arguments, capture_output=True, text=True, timeout=SSH_TIMEOUT_SECONDS
                )
            except subprocess.TimeoutExpired as error:
                message = f"SSH to {request.host} took longer than {SSH_TIMEOUT_SECONDS} seconds"
                raise EvidenceBackendError(message) from error
            except OSError as error:
                raise EvidenceBackendError(f"cannot run {self.program}: {error}") from error
        return command_output(request.host, finished)


def ssh_arguments(program: str, request: SshRequest, directory: Path) -> list[str]:
    """The `ssh` command line. Writes the key and known hosts files into `directory`."""
    key_file = write_private_file(directory / "key", request.credential.secrets["private_key"])
    known_hosts = request.credential.secrets.get("known_hosts", "")
    known_hosts_file = write_private_file(directory / "known_hosts", known_hosts)
    options = {
        "BatchMode": "yes",
        "IdentitiesOnly": "yes",
        "StrictHostKeyChecking": "yes",
        "UserKnownHostsFile": str(known_hosts_file),
        "ConnectTimeout": str(SSH_CONNECT_TIMEOUT_SECONDS),
    }
    option_arguments = [
        part for name, value in options.items() for part in ("-o", f"{name}={value}")
    ]
    return [
        program,
        *("-F", "/dev/null", "-i", str(key_file), "-l", request.user),
        *option_arguments,
        "--",
        request.host,
        request.command,
    ]


def write_private_file(path: Path, content: str) -> Path:
    """Write a file only the runner user can read. OpenSSH needs a final newline on keys."""
    path.touch(mode=0o600)
    path.write_text(content if content.endswith("\n") else f"{content}\n")
    return path


def command_output(host: str, finished: subprocess.CompletedProcess[str]) -> str:
    """The command's standard output, with its exit status and standard error when notable."""
    if finished.returncode == SSH_FAILURE_STATUS:
        raise EvidenceBackendError(f"SSH to {host} failed: {finished.stderr.strip()}")
    output = finished.stdout
    if finished.returncode != 0:
        output += f"\n[exit status {finished.returncode}]"
    if finished.stderr:
        output += f"\n[stderr]\n{finished.stderr}"
    return output
