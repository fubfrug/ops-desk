"""Draft runbooks: one row per pull request the agent opened for an alert with no usable runbook."""

from __future__ import annotations

from django.db import models

from ops_desk import clock


class DraftState(models.TextChoices):
    """`open` until the runner reports the pull request merged or closed without merging."""

    OPEN = "open"
    MERGED = "merged"
    CLOSED = "closed"


class RunbookDraft(models.Model):
    """A draft runbook on a pull request branch, opened from `case` through the runner.

    `alert_name` lets later cases of the same alert find the draft, so the agent opens one PR
    per alert, not one per case. `draft_url` is the runbook on the PR branch, and `main_url`
    is where it will be on the base branch once the PR merges. `settled_at` is when the
    state left `open`. `replaces_url` is the alert's `runbook_url` annotation the agent found
    dead when it opened the draft, or empty when the alert had no annotation.
    """

    environment = models.ForeignKey(
        "tenancy.Environment", on_delete=models.PROTECT, related_name="runbook_drafts"
    )
    case = models.ForeignKey("cases.Case", on_delete=models.PROTECT, related_name="runbook_drafts")
    alert_name = models.CharField(max_length=200, blank=True)
    repository = models.CharField(max_length=200)
    path = models.CharField(max_length=500)
    pr_number = models.PositiveIntegerField()
    pull_request_url = models.URLField(max_length=1000)
    branch = models.CharField(max_length=300)
    base_branch = models.CharField(max_length=300)
    draft_url = models.URLField(max_length=1000)
    main_url = models.URLField(max_length=1000)
    replaces_url = models.URLField(max_length=1000, blank=True)
    state = models.CharField(max_length=20, choices=DraftState, default=DraftState.OPEN)
    opened_at = models.DateTimeField(default=clock.now)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-opened_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=DraftState.values),
                name="runbook_draft_state_is_known",
            ),
        ]

    def __str__(self) -> str:
        return f"runbook draft {self.repository}#{self.pr_number} ({self.state})"
