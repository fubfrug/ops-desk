"""The runner's identity on disk: its private key and the core it enrolled with.

Both files live in the runner home directory. The private key file is created with mode 0600
and never leaves the host (ADR 0004).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    load_pem_private_key,
)

PRIVATE_KEY_FILE = "private_key.pem"
IDENTITY_FILE = "runner.json"


@dataclass(frozen=True)
class RunnerCredentials:
    """What the runner needs to connect: its ID, the core's URL, and its private key."""

    runner_id: str
    core_url: str
    private_key: Ed25519PrivateKey


def private_bytes(private_key: Ed25519PrivateKey) -> bytes:
    return private_key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())


def create_private_key(home: Path) -> Ed25519PrivateKey:
    """Generate a key pair and write the private key with mode 0600.

    Raises:
        FileExistsError: the home already holds a private key.
    """
    private_key = Ed25519PrivateKey.generate()
    home.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(home / PRIVATE_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as key_file:
        key_file.write(private_bytes(private_key))
    return private_key


def save_identity(home: Path, runner_id: str, core_url: str) -> None:
    identity = {"runner_id": runner_id, "core_url": core_url}
    (home / IDENTITY_FILE).write_text(json.dumps(identity, indent=2) + "\n")


def load_credentials(home: Path) -> RunnerCredentials:
    """Raises: FileNotFoundError: the runner has not enrolled into this home."""
    identity = json.loads((home / IDENTITY_FILE).read_text())
    private_key = load_pem_private_key((home / PRIVATE_KEY_FILE).read_bytes(), password=None)
    if not isinstance(private_key, Ed25519PrivateKey):
        raise ValueError(f"{home / PRIVATE_KEY_FILE} is not an Ed25519 private key")
    return RunnerCredentials(identity["runner_id"], identity["core_url"], private_key)
