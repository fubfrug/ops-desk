"""Queue a topic post for each alert event, in the same transaction as its audit entry.

Every timeline event (the alert opening, a state change, a comment, and later a triage
result) writes an audit entry that targets the alert. This module listens for those entries,
so the alerts app needs no knowledge of messaging.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from ops_desk import jobs
from ops_desk.audit.log import ALERT_TARGETS, current_action
from ops_desk.audit.models import AuditEntry
from ops_desk.messaging import configured
from ops_desk.messaging.alert_event_text import UNPOSTED_ACTIONS

# True while the bot turns a chat message into a comment. That comment is already in the
# topic, so posting it back would show it twice.
_from_chat: ContextVar[bool] = ContextVar("messaging_from_chat", default=False)


@contextmanager
def written_from_chat() -> Iterator[None]:
    """Alert events written inside this block are not posted back to the topic."""
    token = _from_chat.set(True)
    try:
        yield
    finally:
        _from_chat.reset(token)


def queue_alert_event(sender: type, instance: AuditEntry, created: bool, **kwargs: object) -> None:
    """The `post_save` receiver for audit entries. The job runs only if the entry commits."""
    if not created or instance.target_type not in ALERT_TARGETS or _from_chat.get():
        return
    if current_action(instance.action) in UNPOSTED_ACTIONS:
        return
    if configured.messenger() is None:
        return
    lock = f"alert-topic:{instance.target_id}"
    jobs.post_alert_event.configure(lock=lock).defer(audit_entry_id=instance.pk)
