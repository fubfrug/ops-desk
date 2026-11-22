"""The one rule for secret tokens: issue a random url-safe token, and store only its SHA-256.

The `max_length=64` hash columns on alert sources, agent sessions, enrollment tokens, and link
codes hold the hex digest this module returns.
"""

from __future__ import annotations

import hashlib
import secrets

TOKEN_BYTES = 32


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
