"""The record of each evidence tool call on an alert: who asked, what, and what came back.

The output is the runner's redacted text. The core never sees the unredacted output, because
the runner redacts before anything leaves it (ADR 0004).
"""

from __future__ import annotations

from django.db import models

from ops_desk import clock
from ops_desk.tenancy.identity import ActorType


class ToolCallStatus(models.TextChoices):
    """`pending` until the runner answers. `refused` means the runner's policy said no.

    `timed_out` means the core stopped waiting. The runner may still deliver the reply after
    a dropped link, and then the record takes the reply's status (ADR 0017).
    """

    PENDING = "pending"
    COMPLETED = "completed"
    REFUSED = "refused"
    FAILED = "failed"
    TIMED_OUT = "timed_out"


# A reply from the runner may still replace a record in these states.
AWAITING_REPLY = (ToolCallStatus.PENDING, ToolCallStatus.TIMED_OUT)


class ToolCallRecord(models.Model):
    """One tool call on one alert.

    `output` holds the redacted result when completed, and the reason when refused or failed.
    `runner` is empty when no runner was connected for the alert's environment.
    `correlation_id` is the protocol ID of the call, so a late reply finds its record.
    """

    environment = models.ForeignKey(
        "tenancy.Environment", on_delete=models.PROTECT, related_name="tool_calls"
    )
    alert = models.ForeignKey("alerts.Alert", on_delete=models.PROTECT, related_name="tool_calls")
    tool = models.CharField(max_length=100)
    arguments = models.JSONField()
    correlation_id = models.CharField(max_length=64, blank=True, db_index=True)
    status = models.CharField(max_length=20, choices=ToolCallStatus, default=ToolCallStatus.PENDING)
    output = models.TextField(blank=True)
    runner = models.ForeignKey(
        "runners.Runner", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    actor_type = models.CharField(max_length=20, choices=ActorType)
    actor_id = models.CharField(max_length=100)
    requested_at = models.DateTimeField(default=clock.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["requested_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=ToolCallStatus.values),
                name="tool_call_status_is_known",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tool} call {self.pk} on alert {self.alert_id}"
