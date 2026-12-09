"""Django app config for messaging: alert topics and chat account links."""

from __future__ import annotations

from django.apps import AppConfig
from django.db.models.signals import post_save


class MessagingConfig(AppConfig):
    """Registers the messaging models, and queues a topic post for every alert audit entry."""

    name = "ops_desk.messaging"
    label = "messaging"

    def ready(self) -> None:
        from ops_desk.audit.models import AuditEntry
        from ops_desk.messaging.signals import queue_alert_event

        post_save.connect(
            queue_alert_event, sender=AuditEntry, dispatch_uid="messaging-alert-event"
        )
