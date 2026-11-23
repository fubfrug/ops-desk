"""The one rule for secret tokens: issue a random url-safe token, and store only its SHA-256.

The `max_length=64` hash columns on alert sources, agent sessions, enrollment tokens, and link
codes hold the hex digest this module returns.

New tokens start with `TOKEN_PREFIX`, so none starts with `-` and a command line never reads one
as a flag. Tokens issued before the prefix still work: lookup goes by hash, whatever the text.
"""

from __future__ import annotations

import hashlib
import secrets

TOKEN_BYTES = 32
TOKEN_PREFIX = "odt_"


def new_token() -> str:
    return f"{TOKEN_PREFIX}{secrets.token_urlsafe(TOKEN_BYTES)}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
