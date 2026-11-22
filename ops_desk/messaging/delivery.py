"""Post one case event to the case's topic, creating the topic on the case's first event.

The `post_case_event` job in `ops_desk/jobs.py` calls this. The job acts for the system on
the event's own case, so it reads the audit entry and the case directly, not through the
scoping layer: it never reads another environment's records.
"""

from __future__ import annotations

import logging

from ops_desk.audit.log import CaseAction
from ops_desk.audit.models import AuditEntry
from ops_desk.cases.models import Case
from ops_desk.messaging import configured
from ops_desk.messaging.case_event_text import event_text, topic_title
from ops_desk.messaging.connection_state import record_connected, record_disconnected
from ops_desk.messaging.models import CaseTopic
from ops_desk.messaging.seam import Messenger, MessengerUnavailableError

logger = logging.getLogger(__name__)

# Severities that ring the operator's phone when their case opens. `ticket` stays silent.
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
    try:
        conversation = topic_for(case, messenger)
        messenger.post(conversation, event_text(entry, case), notify=rings_operator(entry, case))
    except MessengerUnavailableError:
        record_disconnected(messenger.provider)
        raise
    record_connected(messenger.provider)


def entry_and_case(audit_entry_id: int) -> tuple[AuditEntry, Case]:
    """A case event's audit entry and the case it is about, with the case's environment."""
    entry = AuditEntry.objects.get(pk=audit_entry_id)
    case = Case.objects.select_related("environment").get(pk=int(entry.target_id))
    return entry, case


def topic_for(case: Case, messenger: Messenger) -> str:
    """The case's topic conversation. Create the topic if the case has none yet."""
    topic = CaseTopic.objects.filter(case=case, provider=messenger.provider).first()
    if topic is not None:
        return topic.conversation
    conversation = messenger.create_topic(topic_title(case))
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
    return entry.action == CaseAction.OPEN and case.severity in NOTIFYING_SEVERITIES
