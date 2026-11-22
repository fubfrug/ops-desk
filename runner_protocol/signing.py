"""Runner keys and the hello signature, in the one format both ends must agree on.

A runner key is an Ed25519 key pair. The public key travels as base64 of its 32 raw bytes.
The runner proves its identity by signing the core's one-time challenge nonce together with
its runner ID and protocol version, so a signature cannot be replayed on another connection.
"""

from __future__ import annotations

import base64
import binascii

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


class InvalidPublicKeyError(ValueError):
    """The text is not a base64 Ed25519 public key."""


def public_key_text(private_key: Ed25519PrivateKey) -> str:
    raw = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def parse_public_key(text: str) -> Ed25519PublicKey:
    """Raises: InvalidPublicKeyError: `text` is not base64 of 32 raw key bytes."""
    try:
        raw = base64.b64decode(text, validate=True)
        return Ed25519PublicKey.from_public_bytes(raw)
    except (binascii.Error, ValueError) as error:
        raise InvalidPublicKeyError("public key must be base64 of a raw Ed25519 key") from error


def hello_payload(nonce: str, runner_id: str, protocol_version: int) -> bytes:
    return f"ops-desk-runner-hello\n{nonce}\n{runner_id}\n{protocol_version}".encode()


def sign_hello(
    private_key: Ed25519PrivateKey, nonce: str, runner_id: str, protocol_version: int
) -> str:
    signature = private_key.sign(hello_payload(nonce, runner_id, protocol_version))
    return base64.b64encode(signature).decode("ascii")


def hello_signature_is_valid(
    stored_public_key: str, signature: str, nonce: str, runner_id: str, protocol_version: int
) -> bool:
    """Check a hello signature. Any malformed key or signature counts as invalid."""
    try:
        public_key = parse_public_key(stored_public_key)
        public_key.verify(
            base64.b64decode(signature, validate=True),
            hello_payload(nonce, runner_id, protocol_version),
        )
    except InvalidPublicKeyError, InvalidSignature, binascii.Error, ValueError:
        return False
    return True
