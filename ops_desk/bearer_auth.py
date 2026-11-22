"""Read a bearer token from a request's `Authorization` header."""

from __future__ import annotations

from django.http import HttpRequest

BEARER_PREFIX = "Bearer "


def bearer_token(request: HttpRequest) -> str:
    """Return the token from the `Authorization: Bearer` header, or an empty string."""
    header = request.headers.get("Authorization", "")
    if not header.startswith(BEARER_PREFIX):
        return ""
    return header.removeprefix(BEARER_PREFIX).strip()
