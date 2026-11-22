"""The runner's local policy file: the final word on what the core may ask for (ADR 0004).

The environment owner writes the file, and Ansible deploys it. The runner refuses any tool
call outside it, whatever the core says. The file is TOML:

    # Tools the core may call. The runner refuses every other tool.
    allowed_tools = ["promql", "ssh", "forgejo_read"]

    # The endpoints each held credential may reach. A credential with no entry reaches nothing.
    [credentials.prometheus]
    endpoints = ["http://prometheus:9090"]

    # The hosts the read-only SSH key may reach, as exact names.
    [credentials.ssh]
    hosts = ["web-1.floorwatch.internal"]

    # The repositories the runbook PR credential may open pull requests in, as owner/name.
    [credentials.forgejo_pr]
    endpoints = ["https://git.floorwatch.internal"]
    repositories = ["floorwatch/infra"]

A missing file means an empty policy, which refuses everything. A malformed file stops the
runner from starting, so an owner's mistake is loud instead of silently permissive.
"""

from __future__ import annotations

import logging
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


class PolicyFileError(ValueError):
    """The policy file exists but is not valid. The message names the file and the problem."""


class PolicyRefusalError(Exception):
    """The policy forbids the call. The message is the reason sent to the core."""


@dataclass(frozen=True)
class Policy:
    """Allowed tool names, and the endpoints, hosts, and repositories each credential reaches."""

    allowed_tools: frozenset[str] = frozenset()
    endpoints: dict[str, frozenset[str]] = field(default_factory=dict)
    hosts: dict[str, frozenset[str]] = field(default_factory=dict)
    repositories: dict[str, frozenset[str]] = field(default_factory=dict)

    def check_tool(self, tool: str) -> None:
        """Raises: PolicyRefusalError: the tool is not in `allowed_tools`."""
        if tool not in self.allowed_tools:
            raise PolicyRefusalError(f"tool {tool!r} is not allowed by the local policy")

    def check_endpoint(self, credential_name: str, endpoint: str) -> None:
        """Raises: PolicyRefusalError: the credential may not reach this endpoint."""
        allowed = self.endpoints.get(credential_name, frozenset())
        if normalized_endpoint(endpoint) not in allowed:
            raise PolicyRefusalError(
                f"credential {credential_name!r} may not reach {endpoint} under the local policy"
            )

    def check_host(self, credential_name: str, host: str) -> None:
        """Raises: PolicyRefusalError: the credential may not reach this host."""
        if host not in self.hosts.get(credential_name, frozenset()):
            raise PolicyRefusalError(
                f"credential {credential_name!r} may not reach host {host} under the local policy"
            )

    def check_repository(self, credential_name: str, repository: str) -> None:
        """Raises: PolicyRefusalError: the credential may not write to this repository."""
        if repository not in self.repositories.get(credential_name, frozenset()):
            raise PolicyRefusalError(
                f"credential {credential_name!r} may not reach repository {repository} "
                "under the local policy"
            )


def normalized_endpoint(endpoint: str) -> str:
    """Compare endpoints without a trailing slash, so `http://a/` and `http://a` match."""
    return endpoint.rstrip("/")


def load_policy(path: Path) -> Policy:
    """Read the policy file. A missing file gives the empty policy.

    Raises:
        PolicyFileError: the file is not TOML or has the wrong shape.
    """
    if not path.exists():
        logger.warning(f"No policy file at {path}; the runner refuses every tool call")
        return Policy()
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as error:
        raise PolicyFileError(f"{path} is not valid TOML: {error}") from error
    credentials = credential_tables(data.get("credentials", {}), path)
    return Policy(
        allowed_tools=frozenset(string_list(data, "allowed_tools", path)),
        endpoints={name: endpoint_set(entry, path) for name, entry in credentials.items()},
        hosts={
            name: frozenset(string_list(entry, "hosts", path))
            for name, entry in credentials.items()
        },
        repositories={
            name: frozenset(string_list(entry, "repositories", path))
            for name, entry in credentials.items()
        },
    )


def endpoint_set(entry: dict[str, object], path: Path) -> frozenset[str]:
    listed = string_list(entry, "endpoints", path)
    return frozenset(normalized_endpoint(endpoint) for endpoint in listed)


def credential_tables(section: object, path: Path) -> dict[str, dict[str, object]]:
    if not isinstance(section, dict):
        raise PolicyFileError(f"{path}: [credentials] must be a table")
    for name, entry in section.items():
        if not isinstance(entry, dict):
            raise PolicyFileError(f"{path}: [credentials.{name}] must be a table")
    return section


def string_list(table: dict[str, object], key: str, path: Path) -> list[str]:
    value = table.get(key, [])
    is_list_of_strings = isinstance(value, list) and all(isinstance(item, str) for item in value)
    if not is_list_of_strings:
        raise PolicyFileError(f"{path}: {key} must be a list of strings")
    return value
