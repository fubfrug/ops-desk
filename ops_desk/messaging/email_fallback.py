"""Email a case event to the operator when the chat app cannot be reached.

The `email_case_event` job in `ops_desk/jobs.py` calls this. It sends through the
deployment's SMTP provider, which `EMAIL_*` environment variables configure. Like topic
delivery, it acts for the system on the event's own case, so it reads the records directly.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.mail import send_mail

from ops_desk.audit.models import AuditEntry
from ops_desk.cases.models import Case
from ops_desk.messaging.case_event_text import event_text, topic_title

logger = logging.getLogger(__name__)

FALLBACK_FOOTER = "ops-desk could not reach the chat app, so it sent this notification by email."


def email_case_event(audit_entry_id: int) -> None:
    """Email the event to the fallback recipients. Do nothing if none are configured.

    Raises:
        OSError: the SMTP server could not be reached or refused the message.
    """
    recipients = settings.FALLBACK_EMAIL_TO
    if not recipients:
        logger.warning(f"No FALLBACK_EMAIL_TO set; audit entry {audit_entry_id} not emailed")
        return
    entry = AuditEntry.objects.get(pk=audit_entry_id)
    case = Case.objects.select_related("environment").get(pk=int(entry.target_id))
    send_mail(
        subject=f"[ops-desk] {topic_title(case)}",
        message=f"{event_text(entry, case)}\n\n{FALLBACK_FOOTER}",
        from_email=None,
        recipient_list=recipients,
    )
    logger.info(f"Emailed audit entry {audit_entry_id} to {len(recipients)} recipients")
