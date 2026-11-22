"""The alert source table: one row per sender, each with its own bearer token.

The table stores only a SHA-256 of each token. The token itself is shown once, when
`AlertSource.issue` creates the source, so a database dump does not leak working tokens.
"""

from __future__ import annotations

import hashlib
import secrets

from django.db import models

from ops_desk.tenancy.identity import ActorType
from ops_desk.tenancy.models import Environment

TOKEN_BYTES = 32


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AlertSource(models.Model):
    """A sender of alerts, such as one Alertmanager, that belongs to one environment.

    An alert source is also the audit actor for every case it opens.
    """

    environment = models.ForeignKey(
        Environment, on_delete=models.PROTECT, related_name="alert_sources"
    )
    name = models.CharField(max_length=200)
    token_hash = models.CharField(max_length=64, unique=True)

    def __str__(self) -> str:
        return f"{self.environment}: {self.name}"

    @classmethod
    def issue(cls, *, environment: Environment, name: str) -> tuple[AlertSource, str]:
        """Create a source with a new random token. Return the source and the token."""
        token = secrets.token_urlsafe(TOKEN_BYTES)
        source = cls.objects.create(
            environment=environment, name=name, token_hash=token_hash(token)
        )
        return source, token

    @classmethod
    def authenticate(cls, token: str) -> AlertSource | None:
        """Return the source that owns `token`, or None.

        The lookup is by hash. An attacker cannot steer the hash of a guess, so the index
        lookup leaks nothing useful through timing.
        """
        if not token:
            return None
        lookup = cls.objects.select_related("environment")
        return lookup.filter(token_hash=token_hash(token)).first()

    @property
    def actor_type(self) -> ActorType:
        return ActorType.ALERT_SOURCE

    @property
    def actor_id(self) -> str:
        return str(self.pk)
