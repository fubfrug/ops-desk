"""Which ticket store the core uses. Every caller gets the store from `ticket_store`."""

from __future__ import annotations

from ops_desk.tickets.built_in import BuiltInTicketStore
from ops_desk.tickets.seam import TicketStore


def ticket_store() -> TicketStore:
    """Return the ticket store. Slice 1 has one adapter, so this needs no configuration."""
    return BuiltInTicketStore()
