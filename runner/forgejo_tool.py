"""The `forgejo_read` tool: its arguments, and the contents API answer made readable.

Arguments, all strings:

- `repository` (required): `owner/name`, such as `example-org/infra`.
- `path`: a file or directory in the repository. Default: the repository root.
- `ref`: a branch, tag, or commit. Default: the repository's default branch.

A file comes back as its decoded text, so the redactor sees the real content and not base64.
A directory comes back as one line per entry. The held credential is the `[forgejo]` table:
`endpoint` is the Forgejo base URL, and `token` is a read-only access token.
"""

from __future__ import annotations

import base64
import binascii
import json
import re

from runner.evidence_backends import EvidenceBackendError
from runner.forgejo_backend import ForgejoRequest
from runner.held_credentials import HeldCredential
from runner.tool_arguments import (
    ToolArgumentError,
    check_all_strings,
    check_argument_names,
    required_string,
)
from runner_protocol.tool_names import FORGEJO_READ_TOOL

FORGEJO_CREDENTIAL = "forgejo"
KNOWN_ARGUMENTS = frozenset({"repository", "path", "ref"})
NAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]+")


def forgejo_request(arguments: dict[str, object], credential: HeldCredential) -> ForgejoRequest:
    """Raises: ToolArgumentError: the arguments do not name one repository path."""
    check_argument_names(FORGEJO_READ_TOOL, arguments, KNOWN_ARGUMENTS)
    repository = required_string(FORGEJO_READ_TOOL, arguments, "repository")
    check_all_strings(FORGEJO_READ_TOOL, arguments)
    owner, name = split_repository(repository)
    path = str(arguments.get("path", "")).strip("/")
    if ".." in path.split("/"):
        raise ToolArgumentError("path may not contain '..'")
    ref = str(arguments.get("ref", ""))
    return ForgejoRequest(credential.endpoint, owner, name, path, ref, credential)


def split_repository(repository: str) -> tuple[str, str]:
    """Raises: ToolArgumentError: `repository` is not `owner/name`."""
    owner, _, name = repository.partition("/")
    if not (NAME_PATTERN.fullmatch(owner) and NAME_PATTERN.fullmatch(name)):
        raise ToolArgumentError(f"repository {repository!r} is not in the form owner/name")
    return owner, name


def readable_contents(body: str) -> str:
    """Turn the contents API's JSON into text for the agent.

    Raises:
        EvidenceBackendError: the body is not the JSON the contents API returns.
    """
    try:
        contents = json.loads(body)
    except json.JSONDecodeError as error:
        raise EvidenceBackendError("Forgejo answered with something other than JSON") from error
    if isinstance(contents, list):
        return "\n".join(directory_line(entry) for entry in contents)
    if not isinstance(contents, dict):
        raise EvidenceBackendError("Forgejo answered with unexpected JSON")
    if contents.get("type") == "file":
        return decoded_file(contents)
    return directory_line(contents)


def directory_line(entry: object) -> str:
    if not isinstance(entry, dict):
        raise EvidenceBackendError("Forgejo listed an entry that is not an object")
    line = f"{entry.get('type', '?')}\t{entry.get('path', '?')}"
    target = entry.get("target")
    return f"{line} -> {target}" if target else line


def decoded_file(contents: dict[str, object]) -> str:
    encoded = contents.get("content")
    if contents.get("encoding") != "base64" or not isinstance(encoded, str):
        raise EvidenceBackendError(f"Forgejo sent {contents.get('path')} without base64 content")
    try:
        return base64.b64decode(encoded).decode("utf-8", errors="replace")
    except binascii.Error as error:
        raise EvidenceBackendError(f"Forgejo sent bad base64 for {contents.get('path')}") from error
