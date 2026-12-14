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
    """A draft runbook on a pull request branch, opened from `alert` through the runner.

    `alert_name` lets later alerts of the same alert find the draft, so the agent opens one PR
    per alert, not one per alert. `draft_url` is the runbook on the PR branch, and `main_url`
    is where it will be on the base branch once the PR merges. `settled_at` is when the
    state left `open`. The `runbook_url` annotations the draft replaces as dead are its
    `dead_links`.
    """

    environment = models.ForeignKey(
        "tenancy.Environment", on_delete=models.PROTECT, related_name="runbook_drafts"
    )
    alert = models.ForeignKey(
        "alerts.Alert", on_delete=models.PROTECT, related_name="runbook_drafts"
    )
    alert_name = models.CharField(max_length=200, blank=True)
    repository = models.CharField(max_length=200)
    path = models.CharField(max_length=500)
    pr_number = models.PositiveIntegerField()
    pull_request_url = models.URLField(max_length=1000)
    branch = models.CharField(max_length=300)
    base_branch = models.CharField(max_length=300)
    draft_url = models.URLField(max_length=1000)
    main_url = models.URLField(max_length=1000)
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


class DeadRunbookLink(models.Model):
    """An alert's `runbook_url` annotation the agent found dead, and the draft that replaces it.

    The agent finds the link dead on `alert`. That alert's draft replaces it, or, when the alert
    already had an open or merged draft, that existing draft does. While `draft` is open or
    merged, an alert of the same alert annotated with `url` shows the draft instead.
    """

    environment = models.ForeignKey(
        "tenancy.Environment", on_delete=models.PROTECT, related_name="dead_runbook_links"
    )
    draft = models.ForeignKey(RunbookDraft, on_delete=models.PROTECT, related_name="dead_links")
    alert = models.ForeignKey(
        "alerts.Alert", on_delete=models.PROTECT, related_name="dead_runbook_links"
    )
    url = models.URLField(max_length=1000)
    recorded_at = models.DateTimeField(default=clock.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["draft", "url"], name="dead_runbook_link_once_per_draft"
            ),
        ]

    def __str__(self) -> str:
        return f"dead runbook link {self.url} replaced by {self.draft}"
