"""A case's timeline: its comments and its state changes, oldest first.

Comments come from the ticket store. State changes come from the audit log, which the core
keeps and the ticket store never sees. The JSON API and the case page show the same items.
"""

from __future__ import annotations

from datetime import datetime

from ops_desk.audit.log import entries_in_scope
from ops_desk.audit.models import AuditEntry
from ops_desk.cases.models import Case, CaseState
from ops_desk.tenancy.identity import Identity
from ops_desk.tickets.configured import ticket_store
from ops_desk.tickets.seam import TicketComment

STATE_ACTIONS = ("case.open", "case.transition")


def timeline_for(case: Case, identity: Identity) -> list[dict[str, object]]:
    """Every comment and state change on the case, as JSON-ready dicts, oldest first.

    A comment is `{"kind": "comment", "at", "author": {"type", "name"}, "body"}`.
    A state change is `{"kind": "state_change", "at", "actor": {"type", "id"}, "from", "to"}`;
    the case opening is a state change from None to `open`.
    """
    comments = [comment_item(comment) for comment in ticket_store().comments(case)]
    entries = entries_in_scope(identity).filter(
        target_type="case", target_id=str(case.pk), action__in=STATE_ACTIONS
    )
    changes = [state_change_item(entry) for entry in entries]
    return sorted(changes + comments, key=lambda item: datetime.fromisoformat(item["at"]))


def comment_item(comment: TicketComment) -> dict[str, object]:
    return {
        "kind": "comment",
        "at": comment.at.isoformat(),
        "author": {"type": comment.author_type, "name": comment.author_name},
        "body": comment.body,
    }


def state_change_item(entry: AuditEntry) -> dict[str, object]:
    opened = entry.action == "case.open"
    return {
        "kind": "state_change",
        "at": entry.at.isoformat(),
        "actor": {"type": entry.actor_type, "id": entry.actor_id},
        "from": None if opened else entry.payload["from"],
        "to": CaseState.OPEN.value if opened else entry.payload["to"],
    }
