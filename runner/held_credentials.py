"""The environment credentials the runner holds, read from a TOML file only the runner can read.

These are the credentials for the operated environment, such as a Prometheus token. They are
not the runner's own identity key (see `runner.credentials`). The core never sees them
(ADR 0004). Each table is one credential:

    [prometheus]
    endpoint = "http://prometheus:9090"
    bearer_token = "..."

`endpoint` is where the credential is used. Every other value is a secret: the redactor
scrubs it from all output, and nothing logs it.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


class HeldCredentialsFileError(ValueError):
    """The credentials file is not valid. The message never includes a secret value."""


@dataclass(frozen=True)
class HeldCredential:
    """One credential: its name, the endpoint it is used at, and its secret fields."""

    name: str
    endpoint: str
    secrets: dict[str, str] = field(default_factory=dict, repr=False)


def load_held_credentials(path: Path) -> dict[str, HeldCredential]:
    """Read the credentials file. A missing file means the runner holds no credentials.

    Raises:
        HeldCredentialsFileError: the runner cannot read the file, or the file is not TOML or
            has the wrong shape.
    """
    if not path.exists():
        return {}
    try:
        text = path.read_text()
    except PermissionError:
        raise HeldCredentialsFileError(
            f"cannot read {path}. The runner runs as uid 999. In the runner folder on the host, "
            "run `sudo chown 999 config/held_credentials.toml` and "
            "`sudo chmod 600 config/held_credentials.toml`"
        ) from None
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        # The decode error can quote the line, which may hold a secret. Keep only the place.
        raise HeldCredentialsFileError(
            f"{path} is not valid TOML near line {error.lineno}"
        ) from None
    return {name: parse_credential(name, entry, path) for name, entry in data.items()}


def parse_credential(name: str, entry: object, path: Path) -> HeldCredential:
    if not isinstance(entry, dict):
        raise HeldCredentialsFileError(f"{path}: [{name}] must be a table")
    values = dict(entry)
    endpoint = values.pop("endpoint", None)
    if not isinstance(endpoint, str):
        raise HeldCredentialsFileError(f"{path}: [{name}] needs an endpoint string")
    if not all(isinstance(value, str) for value in values.values()):
        raise HeldCredentialsFileError(f"{path}: every value in [{name}] must be a string")
    return HeldCredential(name, endpoint, values)


def secret_values(credentials: dict[str, HeldCredential]) -> list[str]:
    """Every non-empty secret value the runner holds, for the redactor."""
    return [
        value
        for credential in credentials.values()
        for value in credential.secrets.values()
        if value
    ]
