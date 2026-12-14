"""The built-in ticket store's tables: one ticket per alert, and its comments."""

from __future__ import annotations

from django.db import models

from ops_desk.tenancy.models import Environment


class Ticket(models.Model):
    """The visible mirror of one alert. The alert, not this row, is the source of truth."""

    environment = models.ForeignKey(Environment, on_delete=models.PROTECT, related_name="+")
    alert = models.OneToOneField("alerts.Alert", on_delete=models.PROTECT, related_name="+")
    title = models.CharField(max_length=500)
    status = models.CharField(max_length=20)
    severity = models.CharField(max_length=50, blank=True)

    def __str__(self) -> str:
        return f"ticket for alert {self.alert_id}: {self.title}"


class Comment(models.Model):
    """One comment on an alert's ticket."""

    environment = models.ForeignKey(Environment, on_delete=models.PROTECT, related_name="+")
    alert = models.ForeignKey("alerts.Alert", on_delete=models.PROTECT, related_name="+")
    author_type = models.CharField(max_length=32)
    author_name = models.CharField(max_length=200)
    body = models.TextField()
    at = models.DateTimeField()

    class Meta:
        ordering = ["at", "id"]
        indexes = [models.Index(fields=["alert", "at"], name="ticket_comment_alert_time")]

    def __str__(self) -> str:
        return f"comment on alert {self.alert_id} by {self.author_name}"
