"""Runners and the one-time tokens that enroll them (ADR 0004).

A runner belongs to exactly one environment. The core stores only its public key. The private
key is generated on the runner host and never leaves it.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.conf import settings
from django.db import models

from runner_protocol.messages import HEARTBEAT_INTERVAL_SECONDS

# A runner that has sent nothing for this long counts as offline, even if the core never saw
# the connection close (for example, after the core process restarted).
ONLINE_GRACE = timedelta(seconds=3 * HEARTBEAT_INTERVAL_SECONDS)


class RunnerState(models.TextChoices):
    """What the runner page shows. Derived from the runner's fields, never stored."""

    NEVER_CONNECTED = "never connected"
    ONLINE = "online"
    OFFLINE = "offline"
    REVOKED = "revoked"


class Runner(models.Model):
    """An enrolled runner. Revoking it is permanent; enroll a new runner to replace it."""

    environment = models.ForeignKey(
        "tenancy.Environment", on_delete=models.PROTECT, related_name="runners"
    )
    name = models.CharField(max_length=200)
    public_key = models.CharField(max_length=100)
    enrolled_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    connected = models.BooleanField(default=False)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    protocol_version = models.PositiveIntegerField(null=True, blank=True)
    runner_version = models.CharField(max_length=50, blank=True)

    def __str__(self) -> str:
        return f"{self.name} ({self.environment})"

    def state(self, now: datetime) -> RunnerState:
        if self.revoked_at is not None:
            return RunnerState.REVOKED
        if self.last_seen_at is None:
            return RunnerState.NEVER_CONNECTED
        if self.connected and now - self.last_seen_at <= ONLINE_GRACE:
            return RunnerState.ONLINE
        return RunnerState.OFFLINE


class EnrollmentToken(models.Model):
    """A one-time token. The core stores only its SHA-256 hash, never the token itself."""

    environment = models.ForeignKey(
        "tenancy.Environment", on_delete=models.PROTECT, related_name="enrollment_tokens"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    # Empty when a setup command made the token. Its audit entry names the command.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    runner = models.OneToOneField(
        Runner, on_delete=models.PROTECT, null=True, blank=True, related_name="enrollment_token"
    )

    def __str__(self) -> str:
        return f"enrollment token {self.pk} for {self.environment}"
