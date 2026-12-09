"""The alert sources, the alert table and its states, and the events that sources send.

An alert source stores only a SHA-256 of each token. The token itself is shown once, when
`AlertSource.issue` creates the source, so a database dump does not leak working tokens.

The lifecycle transition table lives in `ops_desk.alerts.lifecycle`. This module only names
the states. The `Alert` and `Event` tables were the `cases` app's `Case` and `ReceivedAlert`
through release 0.1.0; the migrations moved them here with their rows and IDs (ADR 0024).
"""

from __future__ import annotations

import hashlib
import json

from django.db import models

from ops_desk import clock
from ops_desk.stored_tokens import new_token, token_hash
from ops_desk.tenancy.identity import ActorType
from ops_desk.tenancy.models import Environment


class AlertSource(models.Model):
    """A sender of alerts, such as one Alertmanager, that belongs to one environment.

    An alert source is also the audit actor for every alert it opens.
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
        token = new_token()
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


class AlertState(models.TextChoices):
    """Every lifecycle state in `docs/spec.md`. No slice 1 path enters `remediating`."""

    OPEN = "open"
    TRIAGING = "triaging"
    AWAITING_HUMAN = "awaiting-human"
    REMEDIATING = "remediating"
    RESOLVED = "resolved"
    CLOSED = "closed"


def fingerprint_of(alert_name: str, host: str, service: str) -> str:
    """Return the key that groups repeat alerts into one alert.

    The key is a SHA-256 of the three parts as a JSON list, so no part can contain a
    separator that makes two different alerts collide.
    """
    parts = json.dumps([alert_name, host, service])
    return hashlib.sha256(parts.encode()).hexdigest()


class Alert(models.Model):
    """An event that needs attention, in one environment, and the repeats that join it.

    `fingerprint` is empty for a manual alert (slice 2), which dedup never matches.
    `alert_name`, `host`, and `service` are the parts the fingerprint was built from.
    `firing_count` counts distinct firings that landed on this alert, the first included.
    `resolved_at` is the last time the alert moved to `resolved`; the autoclose window
    starts there. It keeps its value after a reopen, so read it only on a resolved alert.
    `earlier_alert` is the most recent closed alert with the same fingerprint when this alert
    opened. Its reverse, `later_alerts`, lists the alerts that link back to this one.
    `runbook_url` is the alert's `runbook_url` annotation when the alert opened, or empty.
    """

    environment = models.ForeignKey(Environment, on_delete=models.PROTECT, related_name="alerts")
    title = models.CharField(max_length=500)
    state = models.CharField(max_length=20, choices=AlertState, default=AlertState.OPEN)
    severity = models.CharField(max_length=50, blank=True)
    fingerprint = models.CharField(max_length=64, blank=True, db_index=True)
    alert_name = models.CharField(max_length=200, blank=True)
    host = models.CharField(max_length=200, blank=True)
    service = models.CharField(max_length=200, blank=True)
    opened_at = models.DateTimeField(default=clock.now)
    firing_count = models.PositiveIntegerField(default=1)
    resolved_at = models.DateTimeField(null=True, blank=True)
    earlier_alert = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="later_alerts"
    )
    runbook_url = models.URLField(max_length=1000, blank=True)

    class Meta:
        ordering = ["-opened_at", "-id"]
        indexes = [
            models.Index(fields=["environment", "-opened_at"], name="alert_environment_time")
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=AlertState.values), name="alert_state_is_known"
            ),
        ]

    def __str__(self) -> str:
        return f"alert {self.pk}: {self.title}"


class Event(models.Model):
    """One event already ingested, kept so a webhook retry is a no-op.

    The identity is the source's own alert ID (Alertmanager's `fingerprint`), the time the
    source's alert started firing, and whether this event is the firing or the recovery.
    `alert` is empty when the event touched no alert, such as a recovery with no live alert.
    """

    environment = models.ForeignKey(Environment, on_delete=models.PROTECT, related_name="events")
    source_alert_id = models.CharField(max_length=200)
    starts_at = models.DateTimeField()
    firing = models.BooleanField()
    alert = models.ForeignKey(Alert, on_delete=models.PROTECT, null=True, related_name="+")
    received_at = models.DateTimeField(default=clock.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["environment", "source_alert_id", "starts_at", "firing"],
                name="event_identity_unique",
            ),
        ]

    def __str__(self) -> str:
        status = "firing" if self.firing else "recovered"
        return f"{self.source_alert_id} {status} from {self.starts_at:%Y-%m-%d %H:%M:%S}"
