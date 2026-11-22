"""Scrub secrets from everything the runner sends to the core (ADR 0004).

Two passes, in this order:

1. The exact values of the credentials the runner holds, longest first, so a value that
   contains another is removed whole.
2. Known secret patterns, such as private key blocks and cloud access keys.

Each removed secret becomes a marker like `[REDACTED:aws-access-key]`, so a reader knows
something was there. Redaction is best-effort: a secret that matches no pattern and is not
held by the runner gets through.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

HELD_CREDENTIAL_LABEL = "held-credential"

# Each pattern's `secret` group is the part replaced. Text around it stays readable.
SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "private-key": re.compile(
        r"(?P<secret>-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----)",
        re.DOTALL,
    ),
    "aws-access-key": re.compile(r"(?P<secret>\b(?:AKIA|ASIA)[0-9A-Z]{16}\b)"),
    "github-token": re.compile(r"(?P<secret>\bgh[pousr]_[A-Za-z0-9]{36,}\b)"),
    "slack-token": re.compile(r"(?P<secret>\bxox[abposr]-[A-Za-z0-9-]{10,})"),
    "jwt": re.compile(r"(?P<secret>\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"),
    "bearer-token": re.compile(r"\bBearer\s+(?P<secret>[A-Za-z0-9._~+/=-]+)", re.IGNORECASE),
    "password-assignment": re.compile(
        # The optional quotes also catch JSON such as `"password": "x"`.
        r"\b(?:password|passwd|pwd|secret|api_key|apikey|token)[\"']?\s*[=:]\s*[\"']?"
        # The secret may not start with "[", so an earlier marker is never redacted again.
        r"(?P<secret>[^\s\"',;&\[][^\s\"',;&]*)",
        re.IGNORECASE,
    ),
}


def marker(label: str) -> str:
    return f"[REDACTED:{label}]"


@dataclass(frozen=True)
class Redactor:
    """Redacts the given held secret values and every known pattern."""

    held_values: tuple[str, ...] = ()

    @classmethod
    def holding(cls, values: list[str]) -> Redactor:
        unique = sorted({value for value in values if value}, key=len, reverse=True)
        return cls(tuple(unique))

    def redact(self, text: str) -> str:
        for value in self.held_values:
            text = text.replace(value, marker(HELD_CREDENTIAL_LABEL))
        for label, pattern in SECRET_PATTERNS.items():
            text = pattern.sub(lambda match, label=label: replace_secret(match, label), text)
        return text


def replace_secret(match: re.Match[str], label: str) -> str:
    """Replace only the `secret` group of the match, keeping the text around it."""
    start, end = match.span("secret")
    whole_start = match.start()
    whole = match.group(0)
    return whole[: start - whole_start] + marker(label) + whole[end - whole_start :]
