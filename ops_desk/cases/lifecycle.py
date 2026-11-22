"""The case lifecycle: the transition table, state changes, and comments.

Every state change and every comment goes through this module, so each one writes its
audit entry and reaches the ticket store (ADR 0003). The table follows `docs/spec.md`,
plus the person-driven resolve from `open` that ADR 0012 records and the reopen from
`resolved` that ADR 0013 records.
"""

from __future__ import annotations

from django.db import transaction

from ops_desk import clock
from ops_desk.audit.log import CaseAction, record_on_case
from ops_desk.cases.models import Case, CaseState
from ops_desk.cases.scoped_reads import lock_case
from ops_desk.tenancy.identity import Actor, Identity, SystemTimer, UserIdentity
from ops_desk.tickets.configured import ticket_store
from ops_desk.tickets.seam import TicketComment

# Each state, and the states a case may move to from it. A move not listed here is refused.
# Nothing in slice 1 moves a case to `remediating`; the entry is here for slice 2.
TRANSITIONS: dict[CaseState, frozenset[CaseState]] = {
    CaseState.OPEN: frozenset({CaseState.TRIAGING, CaseState.RESOLVED}),
    CaseState.TRIAGING: frozenset({CaseState.AWAITING_HUMAN, CaseState.REMEDIATING}),
    CaseState.AWAITING_HUMAN: frozenset({CaseState.RESOLVED}),
    CaseState.REMEDIATING: frozenset({CaseState.RESOLVED}),
    CaseState.RESOLVED: frozenset({CaseState.OPEN, CaseState.CLOSED}),
    CaseState.CLOSED: frozenset(),
}


class TransitionRefusedError(Exception):
    """The transition table does not allow this move from the case's current state."""

    def __init__(self, from_state: str, to_state: str) -> None:
        super().__init__(f"a case may not move from {from_state} to {to_state}")
        self.from_state = from_state
        self.to_state = to_state


def transition(case: Case, to_state: CaseState, actor: Actor) -> Case:
    """Move the case to `to_state`, audit the move, and mirror it to the ticket.

    The case row is locked first, so two concurrent moves see each other's result.
    Returns the case as stored after the move.

    Raises:
        TransitionRefusedError: the table does not allow the move.
    """
    with transaction.atomic():
        locked = lock_case(identity_for_lock(actor), case.pk)
        from_state = CaseState(locked.state)
        if to_state not in TRANSITIONS[from_state]:
            raise TransitionRefusedError(from_state, to_state)
        locked.state = to_state
        if to_state == CaseState.RESOLVED:
            locked.resolved_at = clock.now()
        locked.save(update_fields=["state", "resolved_at"])
        payload = {"from": from_state.value, "to": to_state.value}
        record_on_case(actor, locked, CaseAction.TRANSITION, payload)
        ticket_store().mirror(locked)
    return locked


# An alert source is an actor but not a scoping identity (ADR 0008). It moves only the case
# that ingestion found in its own environment, so its moves lock that case as this job.
ALERT_INGESTION = SystemTimer(job="alert_ingestion")


def identity_for_lock(actor: Actor) -> Identity:
    """The identity that locks the case for `actor`'s move through the scoping layer."""
    if hasattr(actor, "readable_environments"):
        return actor
    return ALERT_INGESTION


def add_comment(case: Case, author: Actor, body: str) -> None:
    """Add a comment to the case's ticket, and audit it with the comment's text."""
    comment = TicketComment(
        author_type=str(author.actor_type),
        author_name=author_name(author),
        body=body,
        at=clock.now(),
    )
    with transaction.atomic():
        ticket_store().add_comment(case, comment)
        record_on_case(author, case, CaseAction.COMMENT, {"body": body})


def author_name(author: Actor) -> str:
    """The name people see on a comment: a username, a source's name, or the actor ID."""
    if isinstance(author, UserIdentity):
        return author.user.get_username()
    return str(getattr(author, "name", author.actor_id))
