"""The built-in ticket store adapter: tickets and comments in the core's own database."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ops_desk.tickets.models import Comment, Ticket
from ops_desk.tickets.seam import TicketComment, TicketView

if TYPE_CHECKING:
    from ops_desk.cases.models import Case


class BuiltInTicketStore:
    """Keeps each case's ticket in the `tickets` tables. Callers own the transaction."""

    def mirror(self, case: Case) -> None:
        Ticket.objects.update_or_create(
            case=case,
            defaults={
                "environment_id": case.environment_id,
                "title": case.title,
                "status": case.state,
                "severity": case.severity,
            },
        )

    def add_comment(self, case: Case, comment: TicketComment) -> None:
        Comment.objects.create(
            environment_id=case.environment_id,
            case=case,
            author_type=comment.author_type,
            author_name=comment.author_name,
            body=comment.body,
            at=comment.at,
        )

    def comments(self, case: Case) -> list[TicketComment]:
        rows = Comment.objects.filter(case=case)
        return [
            TicketComment(
                author_type=row.author_type, author_name=row.author_name, body=row.body, at=row.at
            )
            for row in rows
        ]

    def ticket(self, case: Case) -> TicketView | None:
        row = Ticket.objects.filter(case=case).first()
        if row is None:
            return None
        return TicketView(title=row.title, status=row.status, severity=row.severity)
