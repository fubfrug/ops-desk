"""The ticket store interface. Every change to a ticket's visible fields goes through it.

A ticket mirrors only what people see of an alert: title, status, severity, and comments
(ADR 0003). Approvals, agent sessions, and the audit log never go through this seam; the
core keeps them on the alert.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from ops_desk.alerts.models import Alert


@dataclass(frozen=True)
class TicketView:
    """A ticket's visible fields, as the ticket store holds them."""

    title: str
    status: str
    severity: str


@dataclass(frozen=True)
class TicketComment:
    """One comment on a ticket. `author_type` is an audit actor type, such as `user`."""

    author_type: str
    author_name: str
    body: str
    at: datetime


class TicketStore(Protocol):
    """Where tickets live. The built-in store is the only adapter in slice 1."""

    def mirror(self, alert: Alert) -> None:
        """Copy the alert's title, state, and severity to its ticket. Create the ticket."""
        ...

    def add_comment(self, alert: Alert, comment: TicketComment) -> None: ...

    def comments(self, alert: Alert) -> list[TicketComment]:
        """The alert's comments, oldest first."""
        ...

    def ticket(self, alert: Alert) -> TicketView | None:
        """The alert's ticket, or None if the alert was never mirrored."""
        ...
