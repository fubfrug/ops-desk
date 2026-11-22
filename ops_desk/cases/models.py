"""The case table, its states, the fingerprint that groups repeat alerts, and received alerts.

The lifecycle transition table lives in `ops_desk.cases.lifecycle`. This module only names
the states.
"""

from __future__ import annotations

import hashlib
import json

from django.db import models

from ops_desk import clock
from ops_desk.tenancy.models import Environment


class CaseState(models.TextChoices):
    """Every lifecycle state in `docs/spec.md`. No slice 1 path enters `remediating`."""

    OPEN = "open"
    TRIAGING = "triaging"
    AWAITING_HUMAN = "awaiting-human"
    REMEDIATING = "remediating"
    RESOLVED = "resolved"
    CLOSED = "closed"


def fingerprint_of(alert_name: str, host: str, service: str) -> str:
    """Return the key that groups repeat alerts into one case.

    The key is a SHA-256 of the three parts as a JSON list, so no part can contain a
    separator that makes two different alerts collide.
    """
    parts = json.dumps([alert_name, host, service])
    return hashlib.sha256(parts.encode()).hexdigest()


class Case(models.Model):
    """One incident in one environment.

    `fingerprint` is empty for a manual case (slice 2), which dedup never matches.
    `alert_name`, `host`, and `service` are the parts the fingerprint was built from.
    `firing_count` counts distinct firings that landed on this case, the first included.
    `resolved_at` is the last time the case moved to `resolved`; the autoclose window
    starts there. It keeps its value after a reopen, so read it only on a resolved case.
    `earlier_case` is the most recent closed case with the same fingerprint when this case
    opened. Its reverse, `later_cases`, lists the cases that link back to this one.
    `runbook_url` is the alert's `runbook_url` annotation when the case opened, or empty.
    """

    environment = models.ForeignKey(Environment, on_delete=models.PROTECT, related_name="cases")
    title = models.CharField(max_length=500)
    state = models.CharField(max_length=20, choices=CaseState, default=CaseState.OPEN)
    severity = models.CharField(max_length=50, blank=True)
    fingerprint = models.CharField(max_length=64, blank=True, db_index=True)
    alert_name = models.CharField(max_length=200, blank=True)
    host = models.CharField(max_length=200, blank=True)
    service = models.CharField(max_length=200, blank=True)
    opened_at = models.DateTimeField(default=clock.now)
    firing_count = models.PositiveIntegerField(default=1)
    resolved_at = models.DateTimeField(null=True, blank=True)
    earlier_case = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="later_cases"
    )
    runbook_url = models.URLField(max_length=1000, blank=True)

    class Meta:
        ordering = ["-opened_at", "-id"]
        indexes = [models.Index(fields=["environment", "-opened_at"], name="case_environment_time")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=CaseState.values), name="case_state_is_known"
            ),
        ]

    def __str__(self) -> str:
        return f"case {self.pk}: {self.title}"


class ReceivedAlert(models.Model):
    """One alert event already ingested, kept so a webhook retry is a no-op.

    The identity is the source's own alert ID (Alertmanager's `fingerprint`), the time the
    alert started firing, and whether this event is the firing or the recovery. `case` is
    empty when the event touched no case, such as a recovery with no live case.
    """

    environment = models.ForeignKey(
        Environment, on_delete=models.PROTECT, related_name="received_alerts"
    )
    source_alert_id = models.CharField(max_length=200)
    starts_at = models.DateTimeField()
    firing = models.BooleanField()
    case = models.ForeignKey(Case, on_delete=models.PROTECT, null=True, related_name="+")
    received_at = models.DateTimeField(default=clock.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["environment", "source_alert_id", "starts_at", "firing"],
                name="received_alert_identity_unique",
            ),
        ]

    def __str__(self) -> str:
        status = "firing" if self.firing else "recovered"
        return f"{self.source_alert_id} {status} from {self.starts_at:%Y-%m-%d %H:%M:%S}"
