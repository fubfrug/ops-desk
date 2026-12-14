"""The built-in ticket store adapter: tickets and comments in the core's own database."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ops_desk.tenancy.scoping import within
from ops_desk.tickets.models import Comment, Ticket
from ops_desk.tickets.seam import TicketComment, TicketView

if TYPE_CHECKING:
    from ops_desk.alerts.models import Alert


class BuiltInTicketStore:
    """Keeps each alert's ticket in the `tickets` tables. Callers own the transaction.

    Callers pass an alert they read through the scoping layer, and reads stay in its environment.
    """

    def mirror(self, alert: Alert) -> None:
        Ticket.objects.update_or_create(
            alert=alert,
            defaults={
                "environment_id": alert.environment_id,
                "title": alert.title,
                "status": alert.state,
                "severity": alert.severity,
            },
        )

    def add_comment(self, alert: Alert, comment: TicketComment) -> None:
        Comment.objects.create(
            environment_id=alert.environment_id,
            alert=alert,
            author_type=comment.author_type,
            author_name=comment.author_name,
            body=comment.body,
            at=comment.at,
        )

    def comments(self, alert: Alert) -> list[TicketComment]:
        rows = within(Comment.objects.filter(alert=alert), alert)
        return [
            TicketComment(
                author_type=row.author_type, author_name=row.author_name, body=row.body, at=row.at
            )
            for row in rows
        ]

    def ticket(self, alert: Alert) -> TicketView | None:
        row = within(Ticket.objects.filter(alert=alert), alert).first()
        if row is None:
            return None
        return TicketView(title=row.title, status=row.status, severity=row.severity)
