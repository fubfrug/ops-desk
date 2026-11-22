"""Queue a topic post for each case event, in the same transaction as its audit entry.

Every timeline event (the case opening, a state change, a comment, and later a triage
result) writes an audit entry that targets the case. This module listens for those entries,
so the cases app needs no knowledge of messaging.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from ops_desk import jobs
from ops_desk.audit.log import CASE_TARGET
from ops_desk.audit.models import AuditEntry
from ops_desk.messaging import configured
from ops_desk.messaging.case_event_text import UNPOSTED_ACTIONS

# True while the bot turns a chat message into a comment. That comment is already in the
# topic, so posting it back would show it twice.
_from_chat: ContextVar[bool] = ContextVar("messaging_from_chat", default=False)


@contextmanager
def written_from_chat() -> Iterator[None]:
    """Case events written inside this block are not posted back to the topic."""
    token = _from_chat.set(True)
    try:
        yield
    finally:
        _from_chat.reset(token)


def queue_case_event(sender: type, instance: AuditEntry, created: bool, **kwargs: object) -> None:
    """The `post_save` receiver for audit entries. The job runs only if the entry commits."""
    if not created or instance.target_type != CASE_TARGET or _from_chat.get():
        return
    if instance.action in UNPOSTED_ACTIONS:
        return
    if configured.messenger() is None:
        return
    lock = f"case-topic:{instance.target_id}"
    jobs.post_case_event.configure(lock=lock).defer(audit_entry_id=instance.pk)
