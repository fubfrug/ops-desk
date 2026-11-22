"""The record of each evidence tool call on a case: who asked, what, and what came back.

The output is the runner's redacted text. The core never sees the unredacted output, because
the runner redacts before anything leaves it (ADR 0004).
"""

from __future__ import annotations

from django.db import models
from django.utils import timezone

from ops_desk.tenancy.identity import ActorType


class ToolCallStatus(models.TextChoices):
    """`pending` until the runner answers. `refused` means the runner's policy said no."""

    PENDING = "pending"
    COMPLETED = "completed"
    REFUSED = "refused"
    FAILED = "failed"


class ToolCallRecord(models.Model):
    """One tool call on one case.

    `output` holds the redacted result when completed, and the reason when refused or failed.
    `runner` is empty when no runner was connected for the case's environment.
    """

    environment = models.ForeignKey(
        "tenancy.Environment", on_delete=models.PROTECT, related_name="tool_calls"
    )
    case = models.ForeignKey("cases.Case", on_delete=models.PROTECT, related_name="tool_calls")
    tool = models.CharField(max_length=100)
    arguments = models.JSONField()
    status = models.CharField(max_length=20, choices=ToolCallStatus, default=ToolCallStatus.PENDING)
    output = models.TextField(blank=True)
    runner = models.ForeignKey(
        "runners.Runner", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    actor_type = models.CharField(max_length=20, choices=ActorType)
    actor_id = models.CharField(max_length=100)
    requested_at = models.DateTimeField(default=timezone.now)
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
        return f"{self.tool} call {self.pk} on case {self.case_id}"
