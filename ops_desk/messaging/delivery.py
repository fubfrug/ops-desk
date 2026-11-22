"""Post one case event to the case's topic, creating the topic on the case's first event.

The `post_case_event` job in `ops_desk/jobs.py` calls this. The job reads the audit entry,
the case, and the topic through the scoping layer as the `post_case_event` system timer.
"""

from __future__ import annotations

import logging

from ops_desk.audit.log import CaseAction
from ops_desk.audit.models import AuditEntry
from ops_desk.cases.models import Case, CaseState
from ops_desk.cases.scoped_reads import case_in_scope
from ops_desk.messaging import configured
from ops_desk.messaging.case_event_text import event_text, topic_title
from ops_desk.messaging.connection_state import record_connected, record_disconnected
from ops_desk.messaging.models import CaseTopic
from ops_desk.messaging.seam import Messenger, MessengerUnavailableError
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.identity import SystemTimer
from ops_desk.tenancy.scoping import get_in_scope, scoped

logger = logging.getLogger(__name__)

DELIVERY_JOB = SystemTimer(job="post_case_event")

# Severities that ring the operator's phone when their case opens or reopens. `ticket` stays
# silent.
NOTIFYING_SEVERITIES = frozenset({"page"})


def deliver_case_event(audit_entry_id: int) -> None:
    """Post the event to its case's topic.

    Raises:
        MessengerUnavailableError: the chat app could not be reached. The job retries later.
    """
    messenger = configured.messenger()
    if messenger is None:
        logger.warning(f"Messaging is off; audit entry {audit_entry_id} not posted")
        return
    entry, case = entry_and_case(audit_entry_id)
    if not current_value(case.environment, "telegram_chat_id"):
        slug = case.environment.slug
        logger.warning(f"{slug} has no telegram_chat_id; audit entry {audit_entry_id} not posted")
        return
    try:
        conversation = topic_for(case, messenger)
        messenger.post(conversation, event_text(entry, case), notify=rings_operator(entry, case))
    except MessengerUnavailableError:
        record_disconnected(messenger.provider)
        raise
    record_connected(messenger.provider)


def entry_and_case(audit_entry_id: int) -> tuple[AuditEntry, Case]:
    """A case event's audit entry and the case it is about, with the case's environment."""
    entry = get_in_scope(AuditEntry.objects.all(), DELIVERY_JOB, pk=audit_entry_id)
    case = case_in_scope(DELIVERY_JOB, int(entry.target_id))
    return entry, case


def topic_for(case: Case, messenger: Messenger) -> str:
    """The case's topic conversation. Create the topic if the case has none yet."""
    topic = scoped(
        CaseTopic.objects.filter(case=case, provider=messenger.provider), DELIVERY_JOB
    ).first()
    if topic is not None:
        return topic.conversation
    group = str(current_value(case.environment, "telegram_chat_id"))
    conversation = messenger.create_topic(topic_title(case), group)
    CaseTopic.objects.create(
        environment=case.environment,
        case=case,
        provider=messenger.provider,
        conversation=conversation,
    )
    return conversation


def notifies_operator(audit_entry_id: int) -> bool:
    """Whether the event would ring the operator's phone. Such events need the email fallback."""
    entry, case = entry_and_case(audit_entry_id)
    return rings_operator(entry, case)


def rings_operator(entry: AuditEntry, case: Case) -> bool:
    """True when a `page` case opens, or reopens because its alert fired again (story 9)."""
    if case.severity not in NOTIFYING_SEVERITIES:
        return False
    return entry.action == CaseAction.OPEN or is_reopen(entry)


def is_reopen(entry: AuditEntry) -> bool:
    payload = entry.payload
    return (
        entry.action == CaseAction.TRANSITION
        and payload.get("from") == CaseState.RESOLVED
        and payload.get("to") == CaseState.OPEN
    )
