"""The alert lifecycle: the transition table, state changes, and comments.

Every state change and every comment goes through this module, so each one writes its
audit entry and reaches the ticket store (ADR 0003). The table follows `docs/spec.md`,
plus the person-driven resolve from `open` that ADR 0012 records and the reopen from
`resolved` that ADR 0013 records.
"""

from __future__ import annotations

from django.db import transaction

from ops_desk import clock
from ops_desk.alerts.models import Alert, AlertState
from ops_desk.alerts.scoped_reads import lock_alert
from ops_desk.audit.log import AlertAction, record_on_alert
from ops_desk.tenancy.identity import Actor, Identity, SystemTimer, UserIdentity
from ops_desk.tickets.configured import ticket_store
from ops_desk.tickets.seam import TicketComment

# Each state, and the states an alert may move to from it. A move not listed here is refused.
# Nothing in slice 1 moves an alert to `remediating`; the entry is here for slice 2.
TRANSITIONS: dict[AlertState, frozenset[AlertState]] = {
    AlertState.OPEN: frozenset({AlertState.TRIAGING, AlertState.RESOLVED}),
    AlertState.TRIAGING: frozenset({AlertState.AWAITING_HUMAN, AlertState.REMEDIATING}),
    AlertState.AWAITING_HUMAN: frozenset({AlertState.RESOLVED}),
    AlertState.REMEDIATING: frozenset({AlertState.RESOLVED}),
    AlertState.RESOLVED: frozenset({AlertState.OPEN, AlertState.CLOSED}),
    AlertState.CLOSED: frozenset(),
}


class TransitionRefusedError(Exception):
    """The transition table does not allow this move from the alert's current state."""

    def __init__(self, from_state: str, to_state: str) -> None:
        super().__init__(f"an alert may not move from {from_state} to {to_state}")
        self.from_state = from_state
        self.to_state = to_state


def transition(alert: Alert, to_state: AlertState, actor: Actor) -> Alert:
    """Move the alert to `to_state`, audit the move, and mirror it to the ticket.

    The alert row is locked first, so two concurrent moves see each other's result.
    Returns the alert as stored after the move.

    Raises:
        TransitionRefusedError: the table does not allow the move.
    """
    with transaction.atomic():
        locked = lock_alert(identity_for_lock(actor), alert.pk)
        from_state = AlertState(locked.state)
        if to_state not in TRANSITIONS[from_state]:
            raise TransitionRefusedError(from_state, to_state)
        locked.state = to_state
        if to_state == AlertState.RESOLVED:
            locked.resolved_at = clock.now()
        locked.save(update_fields=["state", "resolved_at"])
        payload = {"from": from_state.value, "to": to_state.value}
        record_on_alert(actor, locked, AlertAction.TRANSITION, payload)
        ticket_store().mirror(locked)
    return locked


# An alert source is an actor but not a scoping identity (ADR 0008). It moves only the alert
# that ingestion found in its own environment, so its moves lock that alert as this job.
ALERT_INGESTION = SystemTimer(job="alert_ingestion")


def identity_for_lock(actor: Actor) -> Identity:
    """The identity that locks the alert for `actor`'s move through the scoping layer."""
    if hasattr(actor, "readable_environments"):
        return actor
    return ALERT_INGESTION


def add_comment(alert: Alert, author: Actor, body: str) -> None:
    """Add a comment to the alert's ticket, and audit it with the comment's text."""
    comment = TicketComment(
        author_type=str(author.actor_type),
        author_name=author_name(author),
        body=body,
        at=clock.now(),
    )
    with transaction.atomic():
        ticket_store().add_comment(alert, comment)
        record_on_alert(author, alert, AlertAction.COMMENT, {"body": body})


def author_name(author: Actor) -> str:
    """The name people see on a comment: a username, a source's name, or the actor ID."""
    if isinstance(author, UserIdentity):
        return author.user.get_username()
    return str(getattr(author, "name", author.actor_id))
