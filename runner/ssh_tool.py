"""The `ssh` tool's arguments, checked and turned into one read-only SSH request.

Arguments, all strings:

- `host` (required): the host to inspect. The local policy lists the hosts the key may reach.
- `command` (required): the read-only command to ask for. The host's `ForceCommand` decides
  what actually runs (see `runner.ssh_backend`).

The held credential is the `[ssh]` table: `endpoint` is the login user, `private_key` is the
key, and `known_hosts` holds the hosts' public keys in `known_hosts` format.
"""

from __future__ import annotations

import re

from runner.evidence_backends import EvidenceBackendError
from runner.held_credentials import HeldCredential
from runner.ssh_backend import SshRequest
from runner.tool_arguments import (
    ToolArgumentError,
    check_all_strings,
    check_argument_names,
    required_string,
)
from runner_protocol.tool_names import SSH_TOOL

SSH_CREDENTIAL = "ssh"
KNOWN_ARGUMENTS = frozenset({"host", "command"})
# A host name or address. It may not start with "-", so it can never read as an ssh option.
HOST_PATTERN = re.compile(r"[A-Za-z0-9_.:\[\]][A-Za-z0-9_.:\[\]-]*")


def ssh_request(arguments: dict[str, object], credential: HeldCredential) -> SshRequest:
    """Check the arguments and build the request.

    Raises:
        ToolArgumentError: the arguments do not describe one valid request.
        EvidenceBackendError: the held credential has no key.
    """
    check_argument_names(SSH_TOOL, arguments, KNOWN_ARGUMENTS)
    host = required_string(SSH_TOOL, arguments, "host")
    command = required_string(SSH_TOOL, arguments, "command")
    check_all_strings(SSH_TOOL, arguments)
    if not HOST_PATTERN.fullmatch(host):
        raise ToolArgumentError(f"ssh host {host!r} is not a host name or address")
    if "private_key" not in credential.secrets:
        raise EvidenceBackendError("the held ssh credential has no private_key")
    return SshRequest(host, command, credential.endpoint, credential)
