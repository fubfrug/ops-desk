"""Alert topics, chat account links, and the one-time codes that create links."""

from __future__ import annotations

from django.conf import settings
from django.db import models

from ops_desk import clock
from ops_desk.alerts.models import Alert
from ops_desk.tenancy.models import Environment


class AlertTopic(models.Model):
    """The chat conversation that mirrors one alert's timeline.

    `conversation` is the messenger's own reference (see `ops_desk.messaging.seam`).
    """

    environment = models.ForeignKey(Environment, on_delete=models.PROTECT, related_name="+")
    alert = models.OneToOneField(Alert, on_delete=models.PROTECT, related_name="topic")
    provider = models.CharField(max_length=50)
    conversation = models.CharField(max_length=200)
    created_at = models.DateTimeField(default=clock.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "conversation"], name="alert_topic_conversation_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.provider} topic {self.conversation} for alert {self.alert_id}"


class ChatAccountLink(models.Model):
    """A chat app account that speaks for a user. One account speaks for one user only.

    A link belongs to the user, not to an environment. What the user may do in each
    environment still comes from their role there.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_links"
    )
    provider = models.CharField(max_length=50)
    external_id = models.CharField(max_length=200)
    linked_at = models.DateTimeField(default=clock.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "external_id"], name="chat_account_link_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.provider} account {self.external_id} for user {self.user_id}"


class LinkCode(models.Model):
    """A one-time code a user sends to the bot to link a chat account.

    Only the SHA-256 of the code is stored. `used_at` is set when the code is redeemed.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    code_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"link code for user {self.user_id}, expires {self.expires_at:%Y-%m-%d %H:%M}"


class ChatConnection(models.Model):
    """Whether the core last reached a chat app. One row per provider; not environment-owned.

    The bot process and the job worker update it on every poll and every post, so the core
    process can export it as a metric (ADR 0016). `last_connected_at` is empty until the
    first success.
    """

    provider = models.CharField(max_length=50, unique=True)
    connected = models.BooleanField()
    checked_at = models.DateTimeField()
    last_connected_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        state = "connected" if self.connected else "disconnected"
        return f"{self.provider} {state} at {self.checked_at:%Y-%m-%d %H:%M}"
