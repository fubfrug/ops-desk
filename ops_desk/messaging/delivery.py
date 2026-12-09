"""Post one alert event to the alert's topic, creating the topic on the alert's first event.

The `post_alert_event` job in `ops_desk/jobs.py` calls this. The job reads the audit entry,
the alert, and the topic through the scoping layer as the `post_alert_event` system timer.
"""

from __future__ import annotations

import logging

from ops_desk.alerts.models import Alert, AlertState
from ops_desk.alerts.scoped_reads import alert_in_scope
from ops_desk.audit.log import AlertAction, current_action
from ops_desk.audit.models import AuditEntry
from ops_desk.messaging import configured
from ops_desk.messaging.alert_event_text import event_text, topic_title
from ops_desk.messaging.connection_state import record_connected, record_disconnected
from ops_desk.messaging.models import AlertTopic
from ops_desk.messaging.seam import Messenger, MessengerUnavailableError
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.identity import SystemTimer
from ops_desk.tenancy.scoping import get_in_scope, scoped

logger = logging.getLogger(__name__)

DELIVERY_JOB = SystemTimer(job="post_alert_event")

# Severities that ring the operator's phone when their alert opens or reopens. `ticket` stays
# silent.
NOTIFYING_SEVERITIES = frozenset({"page"})


def deliver_alert_event(audit_entry_id: int) -> None:
    """Post the event to its alert's topic.

    Raises:
        MessengerUnavailableError: the chat app could not be reached. The job retries later.
    """
    messenger = configured.messenger()
    if messenger is None:
        logger.warning(f"Messaging is off; audit entry {audit_entry_id} not posted")
        return
    entry, alert = entry_and_alert(audit_entry_id)
    if not current_value(alert.environment, "telegram_chat_id"):
        slug = alert.environment.slug
        logger.warning(f"{slug} has no telegram_chat_id; audit entry {audit_entry_id} not posted")
        return
    try:
        conversation = topic_for(alert, messenger)
        messenger.post(conversation, event_text(entry, alert), notify=rings_operator(entry, alert))
    except MessengerUnavailableError:
        record_disconnected(messenger.provider)
        raise
    record_connected(messenger.provider)


def entry_and_alert(audit_entry_id: int) -> tuple[AuditEntry, Alert]:
    """An alert event's audit entry and the alert it is about, with the alert's environment."""
    entry = get_in_scope(AuditEntry.objects.all(), DELIVERY_JOB, pk=audit_entry_id)
    alert = alert_in_scope(DELIVERY_JOB, int(entry.target_id))
    return entry, alert


def topic_for(alert: Alert, messenger: Messenger) -> str:
    """The alert's topic conversation. Create the topic if the alert has none yet."""
    topic = scoped(
        AlertTopic.objects.filter(alert=alert, provider=messenger.provider), DELIVERY_JOB
    ).first()
    if topic is not None:
        return topic.conversation
    group = str(current_value(alert.environment, "telegram_chat_id"))
    conversation = messenger.create_topic(topic_title(alert), group)
    AlertTopic.objects.create(
        environment=alert.environment,
        alert=alert,
        provider=messenger.provider,
        conversation=conversation,
    )
    return conversation


def notifies_operator(audit_entry_id: int) -> bool:
    """Whether the event would ring the operator's phone. Such events need the email fallback."""
    entry, alert = entry_and_alert(audit_entry_id)
    return rings_operator(entry, alert)


def rings_operator(entry: AuditEntry, alert: Alert) -> bool:
    """True when a `page` alert opens, or reopens because its source fired again (story 9).

    An entry that release 0.1.0 wrote as `case.*` counts the same as its `alert.*` action.
    """
    if alert.severity not in NOTIFYING_SEVERITIES:
        return False
    return current_action(entry.action) == AlertAction.OPEN or is_reopen(entry)


def is_reopen(entry: AuditEntry) -> bool:
    payload = entry.payload
    return (
        current_action(entry.action) == AlertAction.TRANSITION
        and payload.get("from") == AlertState.RESOLVED
        and payload.get("to") == AlertState.OPEN
    )
