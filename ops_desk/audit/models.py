"""The audit entry table.

The table is append-only. A database trigger (migration 0002) refuses every UPDATE and
DELETE, so not even code that bypasses `ops_desk.audit.log.record` can rewrite history.
Check constraints refuse a row with no actor.
"""

from __future__ import annotations

from django.db import models

from ops_desk import clock
from ops_desk.tenancy.identity import ActorType
from ops_desk.tenancy.models import Environment


class AuditEntry(models.Model):
    """One write: who did what to which target, in which environment, and when."""

    # Empty only for a refused unauthenticated request, which names no environment. The
    # scoping layer never returns such an entry to anyone (ADR 0010).
    environment = models.ForeignKey(
        Environment, on_delete=models.PROTECT, related_name="audit_entries", null=True
    )
    actor_type = models.CharField(max_length=32, choices=ActorType)
    actor_id = models.CharField(max_length=200)
    action = models.CharField(max_length=100)
    target_type = models.CharField(max_length=100)
    target_id = models.CharField(max_length=200)
    payload = models.JSONField(default=dict)
    at = models.DateTimeField(default=clock.now)

    class Meta:
        ordering = ["-at", "-id"]
        indexes = [
            models.Index(fields=["environment", "-at"], name="audit_environment_time"),
            # The alert timeline and the chat topic find an alert's events by target.
            models.Index(fields=["target_type", "target_id", "at"], name="audit_target_time"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(actor_type__in=ActorType.values),
                name="audit_actor_type_is_known",
            ),
            models.CheckConstraint(
                condition=~models.Q(actor_id=""), name="audit_actor_id_not_empty"
            ),
            models.CheckConstraint(condition=~models.Q(action=""), name="audit_action_not_empty"),
            models.CheckConstraint(
                condition=models.Q(environment__isnull=False)
                | models.Q(actor_type=ActorType.UNAUTHENTICATED),
                name="audit_environment_only_missing_for_unauthenticated",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.at:%Y-%m-%d %H:%M:%S} {self.actor_type}:{self.actor_id} {self.action}"
